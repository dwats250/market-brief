"""Returns with payouts counted, beside the price rows (MI-CHRISTMAS-02, DB-01 step 5). Off by default."""
import copy
import json
import re
from datetime import datetime, timezone

import exchange_calendars as xcals
import pytest
from test_pipeline import fixture_packet

from market_brief import context, ex_dates, experiments, payouts, state
from market_brief.evidence import ROOT, canonical, digest, read_json, timestamp
from market_brief.metrics import annotate_magnitude, derive, rank_by_spread
from market_brief.render import count_payouts, render

UNIVERSE = read_json(ROOT / "config/universe.json")
SECTORS = UNIVERSE["groups"]["SECTORS"]
KNOWN = "2026-12-18T01:00:00+00:00"
CAL = xcals.get_calendar("XNYS")
MONDAY = "2026-12-21"


def amount(symbol, day=MONDAY, value="1.000000", known=KNOWN, source="s", nav="100"):
    before = CAL.previous_session(day).date().isoformat()
    return dict(symbol=symbol, ex_date=day, amount=value, known_at=known, source=source,
                nav=dict(dollars=nav, date=before, source="n"))


ALL = [amount("SPY", "2026-12-18"), *(amount(s) for s in SECTORS)]


@pytest.fixture
def table(tmp_path, monkeypatch):
    def write(records=ALL, dates=(), on=True, **extra):
        source = dict(kind="issuer_per_share", issuer="I", document="D", url="https://example.com", sha256="0" * 64,
                      retrieved_at="2026-12-17T00:00:00+00:00")
        value = dict(schema=payouts.SCHEMA, funds=["SPY", *SECTORS], records=list(records),
                     sources=dict(s=source, n=source | dict(kind="issuer_fund_data")),
                     calendar={"from": "2026-09-22", "through": "2026-12-31"}) | extra
        (tmp_path / "payouts.json").write_text(json.dumps(value))
        (tmp_path / "ex_dates.json").write_text(json.dumps(dict(
            schema=ex_dates.SCHEMA, sources=dict(i=dict(kind="issuer_schedule")), records=[
                dict(symbols=[s], ex_date=d, status=status, admitted_at=KNOWN, source="i") for s, d, status in dates])))
        (tmp_path / "experiments.json").write_text(json.dumps(dict(analysis=dict(payout_companion=on,
                                                                                 distribution_context=True))))
        monkeypatch.setattr(payouts, "CONFIG", tmp_path / "payouts.json")
        monkeypatch.setattr(ex_dates, "CONFIG", tmp_path / "ex_dates.json")
        monkeypatch.setattr(experiments, "CONFIG", tmp_path / "experiments.json")
    write()
    return write


def edition(day=MONDAY, prints=None, clock="15:02:30", drift=None):
    """The fixture edition moved to `day`: sixty flat closes at 100 (a fund in `drift` ends that many percent away),
    and this session's prints in percent."""
    pack = fixture_packet()
    previous = CAL.previous_session(day).date().isoformat()
    dates = [s.date().isoformat() for s in CAL.sessions_window(previous, -60)]
    pack["history"] = [dict(pack["history"][0], id=f"h-{s}", symbol=s, dates=dates,
                            closes=[100.0] * 59 + [100.0 + (drift or {}).get(s, 0)],
                            retrieved_at=f"{day}T12:00:00+00:00") for s in ("SPY", *SECTORS, "GLD", "GDX")]
    pack["run"].update(target_time=f"{day}T{clock}+00:00", checkpoint="OPEN_30M")
    pack["run"]["session"].update(date=day, previous_session=previous, trading_day=True)
    pack["run"]["session"].update({k: CAL.session_open(day).isoformat() if k == "open" else
                                   CAL.session_close(day).isoformat() for k in ("open", "close")})
    pack["observations"] = [row for row in pack["observations"] if row.get("frequency") != "intraday"] + [
        dict(id=f"{s}-intraday", topic=s, metric="premarket return", value=v, unit="%", frequency="intraday",
             baseline="price", status="AVAILABLE", observed_at=f"{day}T15:02:00+00:00", source_id="sample-prices",
             retrieved_at=f"{day}T15:02:10+00:00", freshness="CURRENT",
             reason=f"feed=IEX; prior close {previous} regular session")
        for s, v in (prints or {}).items()]
    derive(pack, UNIVERSE)
    assert not pack["history_errors"]
    return annotate_magnitude(pack)


FALL = {"SPY": 0.2, **{s: -0.5 for s in SECTORS}}
DATA_ONLY = dict(basis="no_accepted_analysis", scheduled_at=f"{MONDAY}T15:00:00+00:00")
SECTORS_SORTED = sorted(SECTORS)
PRICE_ONLY = ("payouts", "sector_leadership", "attention")


def price_rows(pack):
    return canonical({key: value for key, value in pack.items() if key not in PRICE_ONLY})


# --- as committed ---

def test_the_switch_is_off_and_the_committed_table_is_valid():
    assert experiments.analysis_enabled("payout_companion") is False
    table = payouts.load()
    assert {"SPY", *SECTORS} == set(table["funds"])
    assert {(r["symbol"], r["ex_date"]) for r in table["records"][:12]} == {
        ("SPY", "2026-12-18"), *((s, "2026-12-21") for s in SECTORS)}  # later dates are added below them
    # Every amount was first held on the evening of Dec 21: no edition of Dec 18 or 21 may be shown to have known one.
    assert min(timestamp(r["known_at"]) for r in table["records"]) == datetime(2026, 12, 22, 2, 35, 37,
                                                                              tzinfo=timezone.utc)


def test_off_changes_nothing(table):
    table(on=False)
    pack = edition(prints=FALL)
    before = canonical(pack)
    assert payouts.attach(pack) is pack and canonical(pack) == before
    assert payouts.watch_marks(pack, dict(status="available", watches=[dict(id="w")], snapshots={})) == {}
    assert "payouts" not in context.analyst_context(pack, context.edition_profile("PREMARKET"))


# --- the numbers ---

def test_companions_sit_beside_unchanged_price_rows(table):
    pack = edition(prints=FALL)
    before = price_rows(pack)
    payouts.attach(pack)
    assert price_rows(pack) == before
    rows = pack["payouts"]["rows"]
    assert rows["XLU-intraday"] == dict(payout_pct=1.0, with_payout=0.5)
    assert "SPY-intraday" not in rows  # its ex-date was the session before
    assert rows["SPY-daily"]["with_payout"] == 1.0
    assert rows["XLU-spread20"] == dict(payout_pct=-1.0, with_payout=-1.0)  # only SPY's side has paid yet
    assert not any(key.endswith(("-sma50", "-dma50", "-close")) for key in rows)
    assert pack["payouts"]["basis"] == dict(spreads="with_payout", prints="with_payout")
    assert payouts.up_counts(pack) == dict(price=0, with_payout=11, of=11)


def test_twenty_session_spread_counts_both_sides_from_the_start_of_the_window(table):
    table([amount("SPY", "2026-12-18", "2.000000"), *(amount(s) for s in SECTORS)])
    pack = payouts.attach(edition("2026-12-22", drift={"SPY": 10}))
    assert pack["payouts"]["rows"]["XLU-r20"]["payout_pct"] == 1.0  # of the close twenty sessions ago, not the last
    assert pack["payouts"]["rows"]["SPY-r20"]["with_payout"] == 12.0
    assert pack["payouts"]["rows"]["XLU-spread20"] == dict(payout_pct=-1.0, with_payout=-11.0)


@pytest.mark.parametrize("day,held", [("2026-12-18", False), ("2026-12-21", True), ("2027-01-20", True),
                                      ("2027-01-21", False)])
def test_the_window_is_exact(table, day, held):
    # Closes through the session before `day`; SPY's payout of Dec 18 leaves with the twenty-first later close.
    table([amount("SPY", "2026-12-18")], calendar={"from": "2026-09-22", "through": "2027-03-01"})
    assert ("SPY-r20" in payouts.companions(payouts.attach(edition(day)))) is held


# --- what a run may know ---

def test_a_run_uses_only_what_was_known_at_its_own_time(table):
    late = f"{MONDAY}T15:02:31+00:00"
    table([amount("SPY", "2026-12-18", known=late), *(amount(s, known=late) for s in SECTORS)])
    pack = edition(prints=FALL)
    before = canonical(pack)
    assert canonical(payouts.attach(pack)) == before
    study = payouts.attach(copy.deepcopy(pack), as_of=timestamp(late))
    assert study["payouts"]["hindsight"] == timestamp(late).isoformat()  # can never be read as what the run knew
    assert "hindsight" not in payouts.attach(edition(prints=FALL, clock="15:02:31"))["payouts"]


def test_a_correction_applies_from_its_own_time(table):
    table([*ALL, amount("XLU", value="2.000000", known=f"{MONDAY}T16:00:00+00:00")])
    assert payouts.attach(edition(prints=FALL))["payouts"]["rows"]["XLU-intraday"]["payout_pct"] == 1.0
    assert payouts.attach(edition(prints=FALL, clock="16:00:00"))["payouts"]["rows"]["XLU-intraday"][
        "payout_pct"] == 2.0


def short_of(symbol="XLP"):
    return [r for r in ALL if r["symbol"] != symbol]


def test_one_missing_amount_keeps_the_whole_comparison_on_price(table):
    table(short_of(), dates=[("XLP", MONDAY, "scheduled")])
    pack = payouts.attach(edition(prints=dict(FALL, XLP=-3.0)))
    record = pack["payouts"]
    assert record["missing"] == [dict(symbol="XLP", ex_date=MONDAY, reason="amount")]
    assert record["basis"] == dict(spreads="with_payout", prints="price") and payouts.up_counts(pack) is None
    assert record["withheld"] == dict(prints=dict(XLP="amount"))
    assert not any(ident.endswith("-intraday") for ident in record["rows"]) and "XLU-spread20" in record["rows"]
    tuesday = payouts.attach(edition("2026-12-22"))
    assert tuesday["payouts"]["basis"]["spreads"] == "price" and payouts.ranking(tuesday) == {}
    assert tuesday["payouts"]["rows"] == {}


def test_the_analyst_is_told_which_fund_keeps_a_comparison_on_price(table):
    """Review of 053f591, finding 2: ten funds with payouts, "compare funds on these values", and no word of XLP."""
    table(short_of(), dates=[(s, MONDAY, "scheduled") for s in SECTORS])
    for day in ("2026-12-22", "2026-12-23"):
        told = context.analyst_context(payouts.attach(edition(day)), context.edition_profile("PREMARKET"))
        record = told["payouts"]
        assert record["ranked_on"] == "price" and record["cols"] == ["fund", "vs_average"]
        assert record["on_price"]["spread20"] == ["XLP"] and record["unconfirmed"] == {MONDAY: ["XLP"]}
        assert "Compare funds on" not in record["note"] and "withheld here for every fund" in record["note"]
    # While the date note speaks of that day it keeps every fund, not XLP alone.
    told = context.analyst_context(payouts.attach(edition("2026-12-22")), context.edition_profile("PREMARKET"))
    assert told["distributions"]["funds"] == [dict(symbols=SECTORS, ex_date=MONDAY, status="scheduled")]


def test_no_trigger_reads_a_payout_while_its_comparison_is_on_price(table):
    """Finding 2: XLB's trigger was dropped on its payout while the ranking stood on price."""
    dates, drift = [("XLP", MONDAY, "scheduled")], {"XLB": -3.5}
    table([*short_of()[1:], amount("SPY", "2026-12-18", "0.000000")], dates=dates)
    pack = edition("2026-12-23", drift=drift)
    before = canonical(pack["attention"])
    payouts.attach(pack)
    assert canonical(pack["attention"]) == before and "attention-XLB-spread" in before
    assert "triggers" not in pack["payouts"]
    table([amount("SPY", "2026-12-18", "0.000000"), *(amount(s) for s in SECTORS)], dates=dates)
    pack = payouts.attach(edition("2026-12-23", drift=drift))
    assert dict(id="attention-XLB-spread", change="dropped") in pack["payouts"]["triggers"]  # the same, all known


def test_the_page_says_why_a_comparison_is_on_price(table):
    """Finding 2: ten brackets and no reason for the eleventh fund."""
    table(short_of(), dates=[("XLP", MONDAY, "scheduled")])
    pack = payouts.attach(edition("2026-12-23"))
    markdown, page = render(pack, data_only=DATA_ONLY | dict(scheduled_at="2026-12-23T15:00:00+00:00"))
    for text in (markdown, page):
        assert "not counted for any fund in the 20-session returns, the spreads and the order" in text
        assert "payout listed for XLP (Dec 21)" in text
        assert "with the payout counted" not in text and "In brackets" not in text


def test_without_a_benchmark_print_the_counts_stay_on_price(table):
    pack = payouts.attach(edition(prints={s: -0.5 for s in SECTORS}))
    assert pack["payouts"]["basis"]["prints"] == "price" and payouts.up_counts(pack) is None


def test_an_earlier_state_is_not_compared_with_a_withheld_one(table):
    table(short_of(), dates=[("XLP", MONDAY, "scheduled")])
    assert "with_payout" not in state.snapshot(payouts.attach(edition(prints=FALL)))


def test_the_reader_note_claims_a_bracketed_value_only_where_one_is_shown(table, monkeypatch):
    listed = [(s, MONDAY, "scheduled") for s in SECTORS]
    monkeypatch.setattr(ex_dates, "reader_applies", lambda packet: True)
    table(dates=listed)
    told = ex_dates.reader(payouts.attach(edition(prints=FALL)), {})["text"]
    assert "with the payout counted is given" in told
    table(short_of(), dates=listed)
    told = ex_dates.reader(payouts.attach(edition(prints=FALL)), {})["text"]
    assert "with the payout counted is given" not in told and "its size is not given here" in told


def test_when_only_spy_is_counted_the_page_gives_the_value_its_note_promises(table, monkeypatch):
    """The page of SPY's own ex-date: the date note says the value is given, and no sector row holds one."""
    monkeypatch.setattr(ex_dates, "reader_applies", lambda packet: True)
    table([amount("SPY")], dates=[("SPY", MONDAY, "scheduled")])
    pack = payouts.attach(edition(prints=FALL))
    assert [ident for ident in pack["payouts"]["rows"]] == ["SPY-intraday"]
    markdown, page = render(pack, data_only=DATA_ONLY, target="amon_hen")
    assert "the value with the payout counted is given" in page
    line = "SPY today: +0.20% on price, +1.20% with its payout."
    assert line in page and line in markdown.replace("\\", "")
    assert "In brackets" not in page and "Sector funds up today" not in page  # no row of the table has one


def test_the_guide_does_not_deny_the_values_with_payouts_counted(table, monkeypatch):
    monkeypatch.setattr(ex_dates, "reader_applies", lambda packet: True)
    denial = "Every change on this page compares prices alone."
    pack = edition(prints=FALL)
    assert denial in render(pack, data_only=DATA_ONLY, target="amon_hen")[1]
    counted = render(payouts.attach(pack), data_only=DATA_ONLY, target="amon_hen")[1]
    assert denial not in counted and "The main figures on this page compare prices alone; a value that" in counted


# --- a changed share count ---

def test_a_split_after_the_payout_is_never_counted_at_the_old_amount(table):
    """Finding 3: history is restated for a split, the amount is not; XLP then showed twice its payout."""
    split = [amount(s, nav="200" if s == "XLP" else "100") for s in SECTORS]
    table([ALL[0], *split], dates=[(s, MONDAY, "scheduled") for s in SECTORS])
    pack = payouts.attach(edition("2026-12-23"))  # the history now shows 100 for the session XLP closed at 200
    record = pack["payouts"]
    assert record["withheld"] == dict(spreads=dict(XLP="shares")) and record["rows"] == {}
    assert record["missing"] == [dict(symbol="XLP", ex_date=MONDAY, reason="shares")]
    assert "XLP" not in record["averages"] and "XLU" in record["averages"]
    page = render(pack, data_only=DATA_ONLY | dict(scheduled_at="2026-12-23T15:00:00+00:00"))[1]
    assert "as after a share split, for XLP (Dec 21)" in page
    marks = payouts.watch_marks(edition(prints=FALL), carried(["XLP-intraday"]))
    assert marks == {}


def test_a_restated_record_counts_again_after_a_split(table):
    old = [amount(s, value="2.000000", nav="200") if s == "XLP" else amount(s) for s in SECTORS]
    table([ALL[0], *old, amount("XLP", known="2026-12-23T09:00:00+00:00")])
    record = payouts.attach(edition("2026-12-23"))["payouts"]
    assert "withheld" not in record and record["rows"]["XLP-r20"]["with_payout"] == 1.0


@pytest.mark.parametrize("shares", [1.05, 1.25, 1.5, 2, 3, 10, 0.5, 0.1])
def test_every_usual_split_is_seen_at_every_price(table, shares):
    """The issuer's value is kept in whole dollars; the largest error of that rounding is at the cheapest fund."""
    for close in (42.51, 43.49, 57.5, 114.0, 727.4):
        row = amount("XLU", nav=str(round(close)))
        day = row["nav"]["date"]
        known = [payouts._Known(payouts.load(), timestamp("2026-12-23T00:00:00+00:00"),
                                [dict(symbol="XLU", dates=[day], closes=[round(c, 4)], adjustment="split")])
                 for c in (close, close * 1.003, close / shares)]
        assert [k._same_shares(row) for k in known] == [True, True, False]


def test_without_the_close_of_that_day_nothing_is_counted(table):
    pack = edition("2026-12-23")
    history = next(h for h in pack["history"] if h["symbol"] == "XLU")
    at = history["dates"].index("2026-12-18")
    history.update({key: history[key][:at] + history[key][at + 1:] for key in ("dates", "closes")})
    assert payouts.attach(pack)["payouts"]["withheld"]["spreads"] == dict(XLU="shares")


def test_a_history_the_vendor_adjusted_for_payouts_is_not_counted_twice(table):
    pack = edition("2026-12-22")
    for history in pack["history"]:
        history["adjustment"] = "all"
    before = canonical(pack)
    assert canonical(payouts.attach(pack)) == before


def test_the_public_table_holds_no_market_price():
    """Brief is public: the issuer's amounts, dates and whole-dollar net asset values, and nothing from a vendor."""
    table = read_json(payouts.ROOT / "config/payouts.json")
    for row in table["records"]:
        assert set(row) == {"symbol", "ex_date", "amount", "known_at", "source", "nav"}
        assert set(row["nav"]) == {"dollars", "date", "source"} and row["nav"]["dollars"].isdigit()
    assert all("ssga.com" in source["url"] for source in table["sources"].values())


# --- the averages ---

def test_the_analyst_keeps_the_averages_warning(table):
    """Finding 1: a fund in the table leaves the date note, the only text on what a payout does to an average."""
    table(dates=[("SPY", "2026-12-18", "scheduled"), *((s, MONDAY, "scheduled") for s in SECTORS)])
    pack = payouts.attach(edition("2026-12-22", drift={"XLU": -0.5}))
    told = context.analyst_context(pack, context.edition_profile("PREMARKET"))
    assert "distributions" not in told
    record = told["payouts"]
    for words in ("distance from an average", "a cross of it", "include a drop of about the payout",
                  "not evidence of selling"):
        assert words in record["note"]
    assert record["ex_dates"] == {"2026-12-18": ["SPY"], MONDAY: SECTORS_SORTED}
    column = record["cols"].index("vs_average")
    row = next(row for row in record["rows"] if row[0] == "XLU")
    price = next(r for r in pack["derived"] if r["id"] == "XLU-dma50")["value"]
    full = 100 * (100.5 / ((49 * 100 + 100.5) / 50) - 1)
    assert price < 0 < full and row[column] == round(full, 2)  # below its average on price, above with the payout
    assert {row[0] for row in record["rows"] if row[column] is not None} == {"SPY", *SECTORS}


def test_the_average_counts_a_payout_from_its_ex_date_on(table):
    table(calendar={"from": "2026-06-23", "through": "2027-02-01"})
    held = payouts.attach(edition("2026-12-30"))["payouts"]["averages"]
    # Six closes since the ex-date of XLU, seven of SPY, each a dollar higher.
    assert held["XLU"] == round(100 * (101 / (100 + 6 / 50) - 1), 6)
    assert held["SPY"] == round(100 * (101 / (100 + 7 / 50) - 1), 6)


def test_the_page_says_the_average_includes_the_drop(table):
    markdown = render(payouts.attach(edition(prints=FALL)), data_only=DATA_ONLY)[0]
    assert "distance from the 50-day average, which still includes the drop a payout causes" in markdown


def test_a_possible_date_is_settled_only_by_a_record(table):
    listed = [("SPY", "2026-12-21", "possible")]
    table(dates=listed)
    assert payouts.attach(edition("2026-12-22"))["payouts"]["basis"]["spreads"] == "price"
    table([*ALL, amount("SPY", value="0.000000")], dates=listed)
    assert payouts.attach(edition("2026-12-22"))["payouts"]["basis"]["spreads"] == "with_payout"


def test_a_merely_possible_payout_is_never_called_a_listed_one(table):
    """Review of 68c428a: for the possible Dec 31 date the page spoke of "the payout listed"."""
    table(short_of(), dates=[("XLP", MONDAY, "scheduled"), ("SPY", MONDAY, "possible")])
    pack = payouts.attach(edition("2026-12-23"))
    assert pack["payouts"]["missing"] == [dict(symbol="SPY", ex_date=MONDAY, reason="amount", possible=True),
                                          dict(symbol="XLP", ex_date=MONDAY, reason="amount")]
    said = "lists a payout only as possible for SPY (Dec 21), and we have not confirmed whether one was made"
    for text in render(pack, data_only=DATA_ONLY | dict(scheduled_at="2026-12-23T15:00:00+00:00")):
        assert "the payout listed for XLP (Dec 21); " in text and said in text
    told = context.analyst_context(pack, context.edition_profile("PREMARKET"))["payouts"]
    assert told["possible"] == [MONDAY] and "whether one was made is not known" in told["note"]
    # The issuer's schedule names the date later: no longer merely possible.
    table(dates=[("SPY", MONDAY, "possible"), ("SPY", MONDAY, "scheduled")])
    pack = payouts.attach(edition("2026-12-23"))
    assert pack["payouts"]["missing"] == [dict(symbol="SPY", ex_date=MONDAY, reason="amount")]
    told = context.analyst_context(pack, context.edition_profile("PREMARKET"))["payouts"]
    assert "possible" not in told and "whether one was made" not in told["note"]


def test_nothing_is_counted_outside_the_calendar(table):
    table(calendar={"from": "2026-09-22", "through": MONDAY})
    assert "payouts" in payouts.attach(edition("2026-12-22"))
    assert "payouts" not in payouts.attach(edition("2026-12-23"))


def test_a_print_already_adjusted_is_not_counted_twice(table):
    pack = edition(prints=FALL)
    next(r for r in pack["observations"] if r["id"] == "XLU-intraday")["adjustment"] = "split_dividend"
    payouts.attach(pack)
    assert "XLU-intraday" not in pack["payouts"]["rows"] and pack["payouts"]["basis"]["prints"] == "price"


@pytest.mark.parametrize("change", [
    dict(nav=None), dict(nav=dict(dollars="100", date="2026-12-17", source="s")),
    dict(nav=dict(dollars="100.00", date="2026-12-17", source="n")),
    dict(nav=dict(dollars=100, date="2026-12-17", source="n")),
    dict(nav=dict(dollars="0", date="2026-12-17", source="n")),
    dict(nav=dict(dollars="100", date="2026-12-18", source="n")),
    dict(nav=dict(dollars="100", date="2026-12-03", source="n")), dict(source="n"),
    dict(amount=1.0), dict(amount="-1.00"), dict(amount="1"), dict(ex_date="2026-1-1"), dict(symbol="QQQ"),
    dict(known_at="2026-12-16T00:00:00+00:00"), dict(known_at="2026-12-18T00:00:00"), dict(source="vendor"),
    dict(ex_date="2027-01-04")])
def test_one_malformed_record_switches_the_table_off(table, change):
    table([*ALL, amount("SPY", "2026-12-18", known="2026-12-19T00:00:00+00:00") | change])
    assert payouts.load() is None
    assert "payouts" not in payouts.attach(edition(prints=FALL))


def test_a_vendor_document_is_refused(table):
    value = read_json(payouts.CONFIG)
    value["sources"]["s"]["kind"] = "vendor"
    payouts.CONFIG.write_text(json.dumps(value))
    assert payouts.load() is None


def test_a_failure_leaves_the_price_only_edition(table, monkeypatch, capsys):
    pack = edition(prints=FALL)
    before = canonical(pack)
    monkeypatch.setattr(payouts, "_triggers", lambda *args: 1 / 0)
    assert canonical(payouts.attach(pack)) == before
    assert "ZeroDivisionError" in capsys.readouterr().out


# --- what is decided on it ---

def test_ranking_and_trigger_read_the_companion(table):
    table([amount("SPY", "2026-12-18"), *(amount(s, value="0.000000") for s in SECTORS)])
    pack = edition(drift={"XLK": 3.5, "XLE": -2.5, "XLC": 9})
    assert {a["id"] for a in pack["attention"] if "spread" in a["id"]} == {"attention-XLK-spread",
                                                                          "attention-XLC-spread"}
    payouts.attach(pack)
    assert pack["payouts"]["triggers"] == [dict(id="attention-XLE-spread", change="added"),
                                           dict(id="attention-XLK-spread", change="dropped")]
    added = next(a for a in pack["attention"] if a["id"] == "attention-XLE-spread")
    assert added["reason"].endswith("versus SPY, payouts counted") and added["evidence_ids"] == ["XLE-spread20"]
    table([amount("SPY", "2026-12-18", "0.000000"), *(amount(s, value="0.000000") for s in SECTORS),
           amount("XLB", "2026-12-14", "5.000000")])
    pack = edition(drift={"XLK": 3.5, "XLC": 9})
    assert [r["topic"] for r in pack["sector_leadership"]["top"]][:2] == ["XLC", "XLK"]
    payouts.attach(pack)
    assert [r["topic"] for r in pack["sector_leadership"]["top"]] == ["XLC", "XLB", "XLK"]
    assert pack["sector_leadership"]["top"][1]["value"] == 0  # the row it lists is still the price row


def test_rank_by_spread_without_companions_is_as_before():
    rows = [dict(symbol=s, relative=dict(id=f"{s}-spread20", value=v)) for s, v in (("A", 1), ("B", 2), ("C", None))]
    assert [r["symbol"] for r in rank_by_spread(rows, ["A", "B", "C"])] == ["B", "A", "C"]
    assert [r["symbol"] for r in rank_by_spread(rows, ["A", "B", "C"], {"A-spread20": 3})] == ["A", "B", "C"]


def test_the_market_state_counts_both_sides_or_neither(table):
    rise = {"SPY": 1.0, **{s: 0.4 for s in SECTORS}}
    first, last = edition(prints=dict(FALL)), edition(prints=rise, clock="17:02:30")
    for row in last["observations"]:
        if row["frequency"] == "intraday":
            row["observed_at"] = f"{MONDAY}T17:02:00+00:00"
    plain = state.divergence(state.snapshot(first), state.snapshot(last))
    assert (plain["before"]["up"], plain["after"]["up"], plain["kind"]) == (0, 11, "reversal")
    paid = [payouts.attach(pack) for pack in (copy.deepcopy(first), copy.deepcopy(last))]
    both = state.divergence(*map(state.snapshot, paid))
    assert both["status"] == "quiet"  # all eleven were up already
    assert state.divergence(state.snapshot(first), state.snapshot(paid[1])) == plain
    assert state.snapshot(paid[0])["rows"] == state.snapshot(first)["rows"]


# --- the analyst's request ---

def test_the_context_gains_a_small_table_and_loses_the_date_note(table):
    table(dates=[(s, MONDAY, "scheduled") for s in SECTORS])
    pack, profile = edition(prints=FALL), context.edition_profile("PREMARKET")
    off = context.analyst_context(pack, profile)
    on = context.analyst_context(payouts.attach(copy.deepcopy(pack)), profile)
    assert "distributions" in off and "distributions" not in on
    told = on["payouts"]
    assert told["cols"] == ["fund", "print", "daily", "spread20", "vs_average"]
    assert ["XLU", 0.5, None, -1.0, None] in told["rows"] and "on_price" not in told
    assert "Compare funds on the return columns given" in told["note"]
    assert told["sectors_up"] == dict(price=0, with_payout=11, of=11)
    assert len(canonical(told).encode()) < 1700
    assert not any(ch.isdigit() for ch in payouts.ANALYST_NOTE + payouts.COMPARE_NOTE + payouts.WITHHELD_NOTE)
    same = ("payouts", "distributions", "evidence_hash", "sector_leadership", "attention")
    assert {k: v for k, v in on.items() if k not in same} == {k: v for k, v in off.items() if k not in same}


# --- carried watches ---

def carried(refs, confirmation="", **extra):
    return dict(status="available", snapshots={}, relationships=[], watches=[dict(
        id="w1", lifecycle="active", evidence_refs=refs, confirmation=confirmation, contradiction="") | extra])


def test_a_watch_is_marked_when_the_payout_changes_the_answer(table):
    pack = edition(prints=dict(FALL, XLK=0.1))
    marks = payouts.watch_marks(pack, carried(["XLU-intraday"], "XLU beats SPY"))
    assert marks == {"w1": ["XLU is down on price, up with its payout counted",
                            "SPY ahead of XLU on price, XLU ahead of SPY with payouts counted"]}
    assert payouts.watch_marks(pack, carried(["XLU-intraday", "XLP-intraday"], "")) == {
        "w1": [f"{s} is down on price, up with its payout counted" for s in ("XLP", "XLU")]}
    # A level test stays on price, and a fund whose payout is not known gets no mark.
    assert payouts.watch_marks(pack, carried(["XLU-intraday", "XLU-sma50"])) == {}
    assert payouts.watch_marks(pack, carried(["GDX-intraday"], "GDX beats GLD")) == {}
    assert payouts.watch_marks(pack, carried(["XLU-intraday"], lifecycle="expired")) == {}


def test_the_next_morning_judges_the_mark_on_the_horizon_prints(table):
    row = {r["id"]: r for r in edition(prints=FALL)["observations"]}["XLU-intraday"]
    saved = {k: row[k] for k in ("topic", "metric", "value", "unit", "frequency", "status")}
    prior = carried(["XLU-intraday"], lifecycle="expired", first_observed_at=f"{MONDAY}T15:02:30+00:00",
                    origin_run_id="r1", horizon=dict(expires_at=f"{MONDAY}T21:00:00+00:00", expires_session=MONDAY))
    prior["snapshots"] = dict(previous_close={"XLU-intraday": dict(
        saved, run_id="r2", observed_at=f"{MONDAY}T20:59:50+00:00")})
    assert payouts.watch_marks(edition("2026-12-22"), prior) == {
        "w1": ["XLU is down on price, up with its payout counted"]}


# --- the page ---

def test_the_page_shows_both_values_and_the_reason_for_the_order(table):
    pack = payouts.attach(edition(prints=FALL))
    rows = [dict(symbol="XLU", **{name: dict(id=f"XLU-{key}", display="x") for name, key in (
        ("intraday", "intraday"), ("daily", "daily"), ("r20", "r20"), ("relative", "spread20"), ("dma", "dma50"))})]
    notes = count_payouts(rows, pack)
    assert rows[0]["intraday"]["with_payout"] == "+0.50%" and rows[0]["relative"]["with_payout"] == "−1.00 pp"
    assert "with_payout" not in rows[0]["dma"]
    assert "0 of 11 on price, 11 of 11 with payouts counted" in " ".join(notes)
    markdown, page = render(pack, data_only=DATA_ONLY)
    assert "(+0.50%)" in page and "| −0.50% (+0.50%) |" in markdown


def test_a_packet_without_the_record_renders_the_same_page_whatever_the_switch(table):
    pack = edition(prints=FALL)
    on = digest(render(pack, data_only=DATA_ONLY))
    table(on=False)
    assert digest(render(pack, data_only=DATA_ONLY)) == on


# --- the day a change belongs to ---

def at_close(day, **kwargs):
    """A close page of `day` while its daily bar is not out: the history ends at the session before."""
    pack = edition(day, clock="21:05:00", **kwargs)
    for row in pack["observations"]:
        if row["frequency"] == "intraday":
            row["observed_at"] = f"{day}T20:59:50+00:00"
    pack["run"].update(checkpoint="CLOSE_1M")
    pack["run"]["session"]["previous_session"] = day
    derive(pack, UNIVERSE)
    assert not pack["history_errors"] and pack["history_lag"]
    return annotate_magnitude(pack)


def spy_lines(pack):
    _, page = render(pack, data_only=DATA_ONLY)
    return re.findall(r"SPY (?:on|today|at|in)\b[^<:]*: [^<]*?with its payout\.", page)


@pytest.mark.parametrize("ex_date,after,said", [("2026-12-18", MONDAY, "Dec 18"),  # a weekend between
                                                ("2026-12-24", "2026-12-28", "Dec 24")])  # a holiday and a weekend
def test_the_close_page_after_an_ex_date_names_the_day_of_the_older_change(table, ex_date, after, said):
    table([amount("SPY", ex_date), *(amount(s, after, "0.000000") for s in SECTORS)])
    pack = payouts.attach(at_close(after, prints=FALL, drift={"SPY": 1}))
    assert spy_lines(pack) == [f"SPY on {said}: +1.00% on price, +2.00% with its payout."]


def test_the_page_on_the_ex_date_itself_says_today(table):
    table([amount("SPY", "2026-12-18")])
    pack = payouts.attach(edition("2026-12-18", prints=FALL))
    assert spy_lines(pack) == ["SPY today: +0.20% on price, +1.20% with its payout."]


@pytest.mark.parametrize("observed", [None, "", "2026-12-18T21:00:00+00:00"])
def test_a_change_whose_day_is_not_known_is_given_none(table, observed):
    table([amount("SPY", "2026-12-18")])
    pack = payouts.attach(at_close(MONDAY, prints=FALL))
    next(r for r in pack["derived"] if r["id"] == "SPY-daily")["observed_at"] = observed
    assert count_payouts([], pack) == [
        "SPY in its latest daily change (day not known): 0.00% on price, +1.00% with its payout."]


def test_the_note_on_a_withheld_daily_comparison_names_the_day(table):
    table([amount("SPY", "2026-12-18"), amount("XLU", "2026-12-18", source="s", nav="200")])
    pack = payouts.attach(at_close(MONDAY, prints=FALL))
    assert "daily" in payouts.withheld(pack)
    note = count_payouts([], pack)[0]
    assert note.startswith("Payouts are not counted for any fund in the changes on Dec 18")
    assert "last close" not in note
    # Funds whose latest changes are of different days, and rows that do not say: no single day is claimed.
    next(r for r in pack["derived"] if r["id"] == "XLK-daily")["observed_at"] = MONDAY
    assert "any fund in each fund’s latest daily change" in count_payouts([], pack)[0]


# --- through the command itself ---

@pytest.mark.parametrize("on", [True, False])
def test_a_whole_run_saves_the_record_only_when_on(table, tmp_path, monkeypatch, on):
    from market_brief import cli
    monkeypatch.setattr(payouts, "SAME_SHARE", 100)  # the fixture's own prices are not looked up here
    table([amount("SPY", "2026-09-04", known="2026-09-01T00:00:00+00:00")], on=on, funds=["SPY", "QQQ"],
          calendar={"from": "2026-06-23", "through": "2026-12-31"},
          sources={name: source | dict(retrieved_at="2026-08-31T00:00:00+00:00")
                   for name, source in read_json(payouts.CONFIG)["sources"].items()})
    monkeypatch.setattr(cli, "RUN_ROOT", tmp_path)
    cli.main(["premarket", "--replay", "--checkpoint", "PREMARKET"])
    evidence, told = (read_json(next(tmp_path.rglob(name))) for name in ("evidence.json", "analyst_context.json"))
    assert ("payouts" in evidence) is ("payouts" in told) is on
    if on:
        assert {"SPY-daily", "SPY-r20", "QQQ-spread20"} <= set(evidence["payouts"]["rows"])
        assert evidence["payouts"]["amounts"][0]["amount"] == "1.000000" and told["evidence_hash"] == digest(evidence)
