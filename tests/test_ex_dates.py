"""DB-01 disclosure (MI-CHRISTMAS-01): which moves may include a payout, told to analyst and reader, both off."""
import json
import re
from datetime import datetime, timedelta

import pytest
from test_pipeline import fixture_packet, narrative

from market_brief import context, ex_dates, experiments
from market_brief.evidence import ROOT, canonical, timestamp
from market_brief.render import render

SECTORS = sorted(ex_dates.SECTOR_FUNDS)
ADMITTED = "2026-12-17T00:00:00+00:00"
SOURCES = {"issuer": {"kind": "issuer_schedule"}, "vendors": {"kind": "vendor"}}


def record(symbols, day, status="scheduled", admitted=ADMITTED):
    return dict(symbols=list(symbols), ex_date=day, status=status, admitted_at=admitted,
                source="vendors" if status == "unconfirmed" else "issuer")


RECORDS = [record(["SPY"], "2026-12-18"), record(SECTORS, "2026-12-21"), record(["QQQ"], "2026-12-21", "unconfirmed"),
           record(["SPY", *SECTORS], "2026-12-31", "possible"), record(SECTORS, "2026-12-25")]


@pytest.fixture
def table(tmp_path, monkeypatch):
    def write(records=RECORDS, **extra):
        path = tmp_path / "ex_dates.json"
        path.write_text(json.dumps(dict(schema=ex_dates.SCHEMA, sources=SOURCES, records=records) | extra))
        monkeypatch.setattr(ex_dates, "CONFIG", path)
    write()
    return write


@pytest.fixture
def switches(tmp_path, monkeypatch):
    def write(reader=False, analyst=False, start="2026-12-18"):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps(dict(flags=dict(distribution_note=reader),
                                        analysis=dict(distribution_context=analyst),
                                        distribution_note=dict(from_session=start))))
        monkeypatch.setattr(experiments, "CONFIG", path)
    write()
    return write


def packet(day, previous, symbols=("SPY", "QQQ", *SECTORS, "GDX"), trading=True, clock="15:02", printed=None, **row):
    return dict(run=dict(target_time=f"{day}T{clock}:30+00:00",
                         session=dict(date=day, previous_session=previous, trading_day=trading)),
                observations=[dict(topic=s, frequency="intraday", status="AVAILABLE", value=-0.5,
                                   observed_at=f"{printed or day}T{clock}:00+00:00", **row) for s in symbols])


MONDAY = ("2026-12-21", "2026-12-18")


def table_view(kind="intraday", day="2026-12-21", cited=()):
    """A page view: the sector table's Change column, a cited daily row or two, and the ledger that holds everything."""
    def cell(symbol, kind):
        return dict(id=f"{symbol}-{kind}", observed_at=day)
    return dict(sectors=dict(rows=[dict(symbol=s, today=cell(s, kind), daily=cell(s, "daily")) for s in SECTORS]),
                summary=[dict(refs=[cell(s, "daily") for s in cited])],
                evidence=[cell(s, "daily") for s in ("SPY", "QQQ", "GDX", *SECTORS)])


VIEW = table_view()


# --- the committed table and switches ---

def test_only_the_analyst_switch_is_on_as_committed_and_the_committed_table_is_valid():
    assert experiments.load()["distribution_note"] is False
    assert experiments.analysis_enabled("distribution_context") is True
    assert ex_dates.reader_from() is None
    records, sources = ex_dates.load()
    # What issuers have published of 2027. More dates may join these; none of these may change unseen.
    published = {("MSFT", "2027-02-18", "scheduled"), ("GDX", "2027-12-20", "scheduled"),
                 ("GDX", "2027-12-28", "possible")}
    assert published <= {(symbol, r["ex_date"], r["status"]) for r in records for symbol in r["symbols"]}
    records = [r for r in records if r["ex_date"] <= "2026-12-31"]
    assert sources["ssga-schedule-2026"]["sha256"].startswith("7453b14ef380")
    shares = {(r["symbols"][0], r["ex_date"]) for r in records
              if set(r["symbols"]) <= {"AAPL", "GOOG", "META", "MSFT", "NVDA"}}
    assert shares == {("MSFT", "2026-08-20"), ("GOOG", "2026-09-04"), ("NVDA", "2026-09-10"), ("META", "2026-09-21"),
                      ("AAPL", "2026-11-12"), ("MSFT", "2026-11-19"), ("NVDA", "2026-12-02"), ("GOOG", "2026-12-07"),
                      ("META", "2026-12-14")}
    records = [r for r in records if (r["symbols"][0], r["ex_date"]) not in shares]  # the funds, below
    scheduled = {r["ex_date"]: r["symbols"] for r in records if r["status"] == "scheduled"}
    assert scheduled == {"2026-12-18": ["SPY"], "2026-12-21": ["GDX"],  # the last Dec 21 record; both are checked next
                         "2026-09-18": ["SPY"], "2026-09-21": SECTORS}
    assert [r["symbols"] for r in records if r["ex_date"] == "2026-12-21"] == [SECTORS, ["GDX"], ["QQQ"]]
    # VanEck reserves its own late-December date, two sessions before State Street's.
    assert {r["ex_date"]: r["symbols"] for r in records if r["status"] == "possible"} == {
        "2026-12-31": ["SPY", *SECTORS], "2026-12-29": ["GDX"]}
    # Dates added after their sessions say so in the time they were added.
    assert all(r["admitted_at"] >= "2026-12-22T20" for r in records if r["ex_date"] < "2026-12-18")
    text = (ROOT / "config/ex_dates.json").read_text()
    assert [(r["ex_date"], r["symbols"]) for r in records if r["status"] == "possible"] == [
        ("2026-12-31", ["SPY", *SECTORS]), ("2026-12-29", ["GDX"])]  # a "potential" date in VanEck's schedule
    assert "amount" not in json.dumps(records) and "$" not in text


def test_every_period_names_its_issuers_document_and_holds_the_records_of_its_days():
    """`covered` says for whom, for which days and since when; a listed date inside it cannot be newer than it."""
    table = json.loads((ROOT / "config/ex_dates.json").read_text())
    named = {symbol for span in table["covered"] for symbol in span["symbols"]}
    assert named == {"SPY", "GDX", *SECTORS, "AAPL", "GOOG", "META", "MSFT", "NVDA"}  # never QQQ: vendors only
    for span in table["covered"]:
        assert set(span) == {"symbols", "from", "through", "sources", "admitted_at"} and span["from"] < span["through"]
        assert span["sources"] and all(table["sources"][name]["kind"] == "issuer_schedule" for name in span["sources"])
        assert "T" in span["admitted_at"]
        for row in table["records"]:
            if span["from"] <= row["ex_date"] <= span["through"] and set(row["symbols"]) & set(span["symbols"]):
                # The first period missed GDX's possible Dec 29; the second, added with that record, holds it.
                assert row["admitted_at"] <= span["admitted_at"] or (span, row["ex_date"]) == (
                    table["covered"][0], "2026-12-29")


@pytest.mark.parametrize("symbols, said", [
    (["NVDA"], "On Mar 10, by the company’s announcement, Nvidia NVDA was due"),
    (["NVDA", "META"], "On Mar 10, by the companies’ announcements, Nvidia NVDA and Meta Platforms META were due"),
    (["SPY"], "On Mar 10, by the issuer’s schedule, the S&P 500 fund SPY was due"),
    (["SPY", "NVDA"],
     "On Mar 10, by the issuers’ schedules and announcements, the S&P 500 fund SPY and Nvidia NVDA were due"),
])
def test_a_shares_date_comes_from_its_companys_announcement(symbols, said):
    """A company announces a payout, and usually gives only the record date: that is no schedule of ex-dates."""
    text, = ex_dates._sentences(dict(scheduled={s: s for s in symbols}), "2027-03-10", lambda on, one: "changes")
    assert text.startswith(said)


def test_the_adjustment_is_untouched():
    assert not experiments.load()["distribution_adjusted_proxies"]
    assert not experiments.analysis_enabled("distribution_adjusted_prints")
    assert json.loads((ROOT / "config/issuer_distributions.json").read_text())["records"] == []


@pytest.mark.parametrize("bad", [dict(status="certain"), dict(source="nobody"), dict(ex_date="Dec 21"),
                                 dict(symbols=[]), dict(admitted_at="later"), dict(status="unconfirmed"),
                                 dict(source="vendors")])  # a vendor listing never counts as the issuer's schedule
def test_one_malformed_record_switches_the_table_off(table, bad):
    table([RECORDS[0], RECORDS[1] | bad])
    assert ex_dates.load() == ([], {})


GOOD = dict(schema=ex_dates.SCHEMA, sources=SOURCES, records=[RECORDS[0]])
WRONG = (None, True, 7, 1.5, "", "x", [], ["x"], [None], {}, {"x": 1}, [[]], [{}])


def _malformed():
    """`(name, text)`: every level of a good table replaced by each wrong type or removed, then other bad files."""
    for value in WRONG:
        yield f"table={value!r}", json.dumps(value)
        for key in GOOD:
            if (key, value) != ("records", []):  # an empty list is a good table with nothing in it
                yield f"{key}={value!r}", json.dumps(GOOD | {key: value})
        yield f"record={value!r}", json.dumps(GOOD | dict(records=[RECORDS[0], value]))
        for key in RECORDS[0]:
            if (key, value) != ("symbols", ["x"]):  # a well-formed symbol
                yield f"record.{key}={value!r}", json.dumps(GOOD | dict(records=[RECORDS[0] | {key: value}]))
        yield f"source={value!r}", json.dumps(GOOD | dict(sources=dict(issuer=value)))
        yield f"source.kind={value!r}", json.dumps(GOOD | dict(sources=dict(issuer=dict(kind=value))))
    for key in GOOD:
        yield f"no {key}", json.dumps({k: v for k, v in GOOD.items() if k != key})
    for key in RECORDS[0]:
        yield f"no record.{key}", json.dumps(GOOD | dict(records=[{k: v for k, v in RECORDS[0].items() if k != key}]))
    for key, value in (("admitted_at", "0001-01-01T00:00:00+01:00"), ("admitted_at", "9999-12-31T23:59:59-01:00"),
                       ("admitted_at", "2026-12-17T00:00:00"), ("ex_date", "2026-02-30"), ("ex_date", "20261221"),
                       ("ex_date", "0000-01-01"), ("symbols", "SPY"), ("symbols", {"SPY": 1}), ("symbols", ["SPY", 1])):
        yield f"record.{key}={value!r}", json.dumps(GOOD | dict(records=[RECORDS[0] | {key: value}]))
    yield "an empty file", ""
    yield "cut short", json.dumps(GOOD)[:-5]
    yield "nested too deeply", "[" * 200_000
    yield "a number too long", '{"schema": ' + "9" * 5000 + "}"
    yield "not UTF-8", b"\xff\xfe{}"


@pytest.mark.parametrize("text", [pytest.param(text, id=name) for name, text in _malformed()])
def test_a_malformed_table_gives_nothing_and_never_raises(tmp_path, monkeypatch, switches, text):
    path = tmp_path / "bad.json"
    path.write_bytes(text if isinstance(text, bytes) else text.encode())
    monkeypatch.setattr(ex_dates, "CONFIG", path)
    switches(reader=True, analyst=True)
    assert ex_dates.load() == ([], {})
    friday = packet("2026-12-18", "2026-12-17")
    assert ex_dates.reader(friday, VIEW) is None and ex_dates.analyst(friday, ["SPY"]) is None


def test_a_missing_table_or_a_folder_in_its_place_gives_nothing(tmp_path):
    assert ex_dates.load(tmp_path / "none.json") == ([], {}) == ex_dates.load(tmp_path)


def test_the_table_the_malformed_ones_are_made_from_is_good(table):
    table([RECORDS[0]])
    assert ex_dates.load() == ([RECORDS[0]], SOURCES)


# --- the reader ---

def test_reader_on_the_ex_date(table, switches):
    switches(reader=True)
    assert ex_dates.reader(packet(*MONDAY), VIEW) == dict(sectors=True, text=(
        "On Dec 21, by the issuer’s schedule, all eleven sector funds were due to begin trading without a payout to "
        "their holders, which would lower their prices whatever the market does; the changes shown here are not "
        "adjusted for it, and its size is not given here. The Nasdaq-100 fund QQQ may also have been due to begin "
        "trading without a payout that day: data vendors list the date, but we have not confirmed it with the issuer."))
    friday = ex_dates.reader(packet("2026-12-18", "2026-12-17"), VIEW)
    assert friday == dict(sectors=False, text=(
        "On Dec 18, by the issuer’s schedule, the S&P 500 fund SPY was due to begin trading without a payout to its "
        "holders, which would lower its price whatever the market does; the change shown here is not adjusted for it, "
        "and its size is not given here."))


def test_reader_on_a_date_the_issuer_lists_only_as_possible(table, switches):
    switches(reader=True)
    assert ex_dates.reader(packet("2026-12-31", "2026-12-30"), VIEW) == dict(sectors=True, text=(
        "The S&P 500 fund SPY and all eleven sector funds may have begun trading without a payout on Dec 31, which "
        "would lower their prices whatever the market does: the issuer lists the date only as possible, and the "
        "changes shown here are not adjusted for it."))


@pytest.mark.parametrize("day,previous", [("2026-12-17", "2026-12-16"), ("2026-12-22", "2026-12-21")])
def test_reader_says_nothing_the_day_before_or_after(table, switches, day, previous):
    switches(reader=True)
    assert ex_dates.reader(packet(day, previous), VIEW) is None


def test_reader_next_premarket_page_names_the_ex_date_when_it_shows_its_moves(table, switches):
    switches(reader=True)
    tuesday = packet("2026-12-22", "2026-12-21")
    assert ex_dates.reader(tuesday, table_view("daily")) is None  # only the premarket page
    tuesday["run"]["checkpoint"] = "PREMARKET"
    assert ex_dates.reader(tuesday, table_view("daily")) == dict(sectors=True, text=(
        "On Dec 21, by the issuer’s schedule, all eleven sector funds were due to begin trading without a payout to "
        "their holders, which would lower their prices whatever the market does; the Dec 21 changes shown here are not "
        "adjusted for it, and its size is not given here."))
    # A table on today's prints shows none of Monday's moves; the ledger and the background cells do not count.
    assert ex_dates.reader(tuesday, table_view("intraday")) is None
    cited = ex_dates.reader(tuesday, table_view("intraday", cited=["XLU"]))
    assert "the Utilities sector fund XLU" in cited["text"] and "the Dec 21 change shown here is" in cited["text"]
    assert cited["sectors"] is False
    assert ex_dates.reader(tuesday, table_view("daily", day="2026-12-18")) is None  # an older bar
    switches(reader=True, start="2026-12-23")
    assert ex_dates.reader(tuesday, table_view("daily")) is None


def test_reader_after_a_possible_date(table, switches):
    switches(reader=True)
    monday = packet("2027-01-04", "2026-12-31")
    monday["run"]["checkpoint"] = "PREMARKET"
    note = ex_dates.reader(monday, table_view("daily", day="2026-12-31"))
    assert note["sectors"] is True and note["text"].endswith(
        "lists the date only as possible, and the Dec 31 changes shown here are not adjusted for it.")


def test_two_issuers_are_named_as_two(table, switches):
    switches(reader=True)
    table([RECORDS[1], record(["GDX"], "2026-12-21") | dict(source="other")],
          sources=SOURCES | dict(other=dict(kind="issuer_schedule")))
    assert ex_dates.reader(packet(*MONDAY), VIEW)["text"].startswith(
        "On Dec 21, by the issuers’ schedules, the gold-miners fund GDX and all eleven sector funds were due to begin")


def test_no_sentence_or_note_claims_the_amount_is_unknown(table, switches):
    switches(reader=True)
    said = " ".join([ex_dates.reader(packet(*MONDAY), VIEW)["text"], ex_dates.ANALYST_NOTE, ex_dates.GUIDE_ENTRY[1]])
    assert not re.search(r"not known (?!to be)|do not have|unknown", said) and "$" not in said


def test_nothing_says_that_a_payout_happened(table, switches):
    """A schedule shows that a payout was due, not that it took place (review finding A1)."""
    switches(reader=True)
    tuesday = packet("2026-12-22", "2026-12-21")
    tuesday["run"]["checkpoint"] = "PREMARKET"
    pages = [ex_dates.reader(packet(*MONDAY), VIEW), ex_dates.reader(packet("2026-12-18", "2026-12-17"), VIEW),
             ex_dates.reader(packet("2026-12-31", "2026-12-30"), VIEW), ex_dates.reader(tuesday, table_view("daily"))]
    for said in [page["text"] for page in pages]:
        assert not re.search(r"(?<!have )(?<!to )beg[au]n trading|which lowers|lowered", said), said
        assert "would lower" in said
    assert "None of them shows that it happened. If it did," in ex_dates.ANALYST_NOTE
    assert "a payout was due or possible" in ex_dates.GUIDE_ENTRY[1]


def test_the_sector_pointer_needs_one_affected_row_and_fits_any_number(table, switches):
    """Review finding A3: one fund of eleven, mixed statuses and none."""
    switches(reader=True)
    table([record(["XLK"], "2026-12-21")])
    assert ex_dates.reader(packet(*MONDAY), VIEW)["sectors"] is True
    table([record(["XLK"], "2026-12-21"), record(["XLF"], "2026-12-21", "possible")])
    assert ex_dates.reader(packet(*MONDAY), VIEW)["sectors"] is True
    table([record(["GDX"], "2026-12-21")])
    assert ex_dates.reader(packet(*MONDAY), VIEW)["sectors"] is False
    for name in ("_amon_composed.html.j2", "brief.html.j2"):
        text = (ROOT / "templates" / name).read_text()
        assert text.count('Some of these changes may be lowered by a payout: <a href="#payout-note">') == 1
        assert "distribution_note.sectors }}" not in text  # one wording, never chosen from the rows


def test_reader_names_only_funds_the_page_shows_today(table, switches):
    switches(reader=True)
    note = ex_dates.reader(packet(*MONDAY, symbols=("XLF", "GDX")), VIEW)
    assert "the Financials sector fund XLF was due to begin trading without a payout to its holders" in note["text"]
    assert "eleven" not in note["text"]
    assert ex_dates.reader(packet(*MONDAY, symbols=("GDX", "NVDA")), VIEW) is None  # unknown to the table
    # A premarket page whose only moves are Friday's: they hold no payout of Monday's.
    assert ex_dates.reader(packet(*MONDAY, printed="2026-12-18"), VIEW) is None


def test_reader_is_silent_on_a_holiday(table, switches):
    switches(reader=True)
    assert ex_dates.reader(packet("2026-12-25", "2026-12-24", trading=False), VIEW) is None


def test_reader_leaves_out_a_move_already_adjusted(table, switches):
    switches(reader=True)
    assert ex_dates.reader(packet(*MONDAY, symbols=SECTORS, adjustment="split_dividend"), VIEW) is None


@pytest.mark.parametrize("start,shown", [("2026-12-21", True), ("2026-12-22", False), (None, False), ("soon", False),
                                         (20261221, False)])
def test_reader_needs_a_valid_start_date_and_never_reaches_an_earlier_session(table, switches, start, shown):
    switches(reader=True, start=start)
    assert ex_dates.reader_applies(packet(*MONDAY)) is shown
    assert (ex_dates.reader(packet(*MONDAY), VIEW) is not None) is shown


def test_a_record_admitted_after_the_run_is_never_used(table, switches):
    switches(reader=True, analyst=True)
    late = (timestamp("2026-12-21T15:02:30+00:00") + timedelta(seconds=1)).isoformat()
    table([record(SECTORS, "2026-12-21", admitted=late)])
    assert ex_dates.reader(packet(*MONDAY), VIEW) is None and ex_dates.analyst(packet(*MONDAY), SECTORS) is None


def test_the_guide_does_not_claim_a_complete_list():
    assert "we do not hold them for every fund" in ex_dates.GUIDE_ENTRY[1]
    assert not re.search(r"ex-d|ex-dis|distribution|dividend", " ".join(ex_dates.GUIDE_ENTRY), re.I)


# --- the analyst ---

def test_analyst_reads_this_session_and_the_one_before(table, switches):
    switches(analyst=True)
    topics = ["SPY", "QQQ", *SECTORS, "GDX"]
    assert ex_dates.analyst(packet(*MONDAY), topics) == dict(note=ex_dates.ANALYST_NOTE, funds=[
        dict(symbols=["SPY"], ex_date="2026-12-18", status="scheduled"),
        dict(symbols=SECTORS, ex_date="2026-12-21", status="scheduled"),
        dict(symbols=["QQQ"], ex_date="2026-12-21", status="unconfirmed")])
    after = ex_dates.analyst(packet("2026-12-22", "2026-12-21"), topics)  # reads and judges Monday's returns
    assert [f["ex_date"] for f in after["funds"]] == ["2026-12-21"] * 2
    for day, previous in (("2026-12-17", "2026-12-16"), ("2026-12-23", "2026-12-22")):
        assert ex_dates.analyst(packet(day, previous), topics) is None
    assert ex_dates.analyst(packet(*MONDAY), ["GDX", "NVDA"]) is None
    assert ex_dates.analyst(packet("2026-12-25", "2026-12-24", trading=False), topics) is None


def test_analyst_note_gives_no_amount_and_claims_no_completeness():
    assert not re.search(r"\d", ex_dates.ANALYST_NOTE)
    assert "not complete" in ex_dates.ANALYST_NOTE and "must not be inferred" in ex_dates.ANALYST_NOTE


# --- through the real context and page ---

@pytest.fixture
def edition():
    pack = fixture_packet()

    def page(target):
        read = context.analyst_context(pack, context.edition_profile("PREMARKET"))
        read.pop("distributions", None)
        return render(pack, narrative(), read, target=target)[1]
    return dict(packet=pack, page=page)


def test_context_is_identical_off_and_only_gains_one_key_on(edition, table, switches):
    pack, profile = edition["packet"], context.edition_profile("PREMARKET")
    day = pack["run"]["session"]["date"]
    table([record(["SPY"], day, admitted="2020-01-01T00:00:00+00:00")])
    off = context.analyst_context(pack, profile)
    switches(analyst=True)
    on = context.analyst_context(pack, profile)
    assert "distributions" not in off and set(on) - set(off) == {"distributions"}
    assert canonical({k: v for k, v in on.items() if k != "distributions"}) == canonical(off)
    table([])
    assert canonical(context.analyst_context(pack, profile)) == canonical(off)  # an ordinary day: the same request


def test_a_fund_supplied_only_by_the_earlier_sessions_saved_prints_is_disclosed(edition, table, switches):
    # The daily source failed: Monday's watch on GDX is still judged on the saved closing print, so its date is told.
    pack, profile = json.loads(json.dumps(edition["packet"])), context.edition_profile("PREMARKET")
    for key in ("observations", "derived", "history"):
        pack[key] = [row for row in pack[key] if "GDX" not in (row.get("topic"), row.get("symbol"))]
    day = pack["run"]["session"]["previous_session"]
    table([record(["GDX"], day, admitted="2020-01-01T00:00:00+00:00")])
    switches(analyst=True)
    prior = dict(status="available", watches=[], relationships=[], snapshots=dict(
        previous_close={"GDX-intraday": dict(topic="GDX", value=-0.78)}))
    assert "distributions" not in context.analyst_context(pack, profile)
    told = context.analyst_context(pack, profile, prior=prior)["distributions"]["funds"]
    assert told == [dict(symbols=["GDX"], ex_date=day, status="scheduled")]


@pytest.mark.parametrize("prior", [None, {}, [], dict(snapshots=None), dict(snapshots=[]), dict(snapshots="GDX"),
                                   dict(snapshots=dict(previous_close=None)), dict(snapshots=dict(previous_close=[1])),
                                   dict(snapshots=dict(previous_close=dict(x=None, y={}, z=dict(topic=["GDX"]))))])
def test_malformed_saved_prints_name_no_fund_and_never_raise(table, switches, prior):
    table([record(["GDX"], "2026-12-21")])
    assert ex_dates.analyst(packet("2026-12-22", "2026-12-21"), [], prior) is None  # off
    switches(analyst=True)
    assert ex_dates.analyst(packet("2026-12-22", "2026-12-21"), [], prior) is None
    assert ex_dates.analyst(packet("2026-12-22", "2026-12-21"), ["GDX"], prior)["funds"][0]["symbols"] == ["GDX"]


def test_page_is_identical_off_or_before_the_start_and_says_it_on(edition, table, switches):
    pack, page = edition["packet"], edition["page"]
    day = pack["run"]["session"]["date"]
    dated = datetime.fromisoformat(day)
    pack["observations"].append(dict(  # a print of the fixture's own session
        id="XLK-intraday", topic="XLK", metric="premarket return", value=-0.5, unit="%", frequency="intraday",
        status="AVAILABLE", observed_at=pack["run"]["target_time"], source_id=pack["sources"][0]["id"],
        baseline="versus previous regular close"))
    pack["run"]["session"]["trading_day"] = True
    table([record(["SPY", "QQQ", *SECTORS], day, admitted="2020-01-01T00:00:00+00:00")])

    def bare(html):  # the desk's own list of candidate flags, which the publisher strips
        return re.sub(r'<p class="recorded">Review replay[^<]+</p>', "", html)
    off, legacy = page("amon_hen"), page("legacy")
    assert "payout" not in off
    switches(reader=True, start=(dated + timedelta(days=1)).date().isoformat())
    assert bare(page("amon_hen")).split() == bare(off).split()
    switches(reader=True, start=day)
    on = page("amon_hen")
    assert on.count('id="payout-note"') == 1 and "<dt><dfn>Payouts</dfn></dt>" in on
    assert page("legacy") == legacy
    table([])
    quiet = page("amon_hen")
    assert 'id="payout-note"' not in quiet and "<dt><dfn>Payouts</dfn></dt>" in quiet
