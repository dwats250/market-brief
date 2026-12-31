"""What is known of each instrument's payout dates: covered until a day, never pays, or unknown (`payout_coverage`).

Unknown must reach the page, the analyst and the watch outcomes as unknown, never as "no payout". Days and periods here
are those of the committed tables, up to the end of 2026, unless a test says that it invents them."""

import json
import re
from datetime import datetime, timedelta, timezone

import exchange_calendars as xcals
import pytest
from payout_tables_2026 import freeze

from market_brief import beneath, ex_dates, experiments, glance, payout_coverage, verdict_check
from market_brief.collect import ALPACA_UNIVERSE

NOW = datetime(2026, 12, 23, 14, 0, tzinfo=timezone.utc)
NEW_YEAR = datetime(2027, 1, 4, 15, 0, tzinfo=timezone.utc)
SECTORS = sorted(ex_dates.SECTOR_FUNDS)


@pytest.fixture(autouse=True)
def tables(monkeypatch, tmp_path_factory):
    freeze(monkeypatch, tmp_path_factory.mktemp("tables"))


@pytest.fixture
def switch(monkeypatch, tmp_path):
    def use(analysis=False, page=None):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps(dict(
            analysis=dict(payout_coverage=analysis, distribution_context=True),
            flags=dict(payout_coverage=page is not None), payout_coverage=dict(from_session=page))))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return use


# --- the calendar beneath it -----------------------------------------------------------------------------------------

def test_a_reserved_year_end_day_is_still_possible_once_the_schedule_has_ended():
    """State Street reserves the last session of a year for SPY (Dec 31 2026). After its schedule ended the window of
    days 15 to 21 alone answered "no payout expected" for Dec 31 2027."""
    table = beneath.load()
    for day in ("2027-12-31", "2027-12-30", "2028-12-29"):
        assert beneath.payout("SPY", day, table), day
    assert beneath.payout("SPY", "2027-03-19", table) and beneath.payout("SPY", "2027-02-10", table) is None


@pytest.mark.parametrize("symbol, last", [("GDX", "2026-12-31"), ("SPY", "2027-03-18")])
def test_after_an_issuers_dates_end_a_fund_is_unknown_on_every_day(symbol, last):
    """The window of the usual months answered "no payout" for GDX from Jan 5, 2027 and for SPY from Mar 22 (F-17)."""
    table, days = beneath.load(), [day.date().isoformat() for day in xcals.get_calendar("XNYS").sessions_in_range(
        "2026-12-28", "2027-12-10")]
    for day in days:
        known = payout_coverage.standing(symbol, day, NEW_YEAR)["state"] == "covered"
        assert known is (day <= last)
        if day > last:
            assert beneath.payout(symbol, day, table) == "its payout dates are not held for this day", day
    quiet = [day for day in days if day <= last and beneath.payout(symbol, day, table)]
    assert quiet == (["2026-12-29"] if symbol == "GDX" else ["2026-12-31"])
    assert max(beneath.moves(symbol, days, [100.0] * len(days), table)) <= last  # nor does its history hold them


def test_a_fund_without_any_issuers_date_still_goes_by_its_usual_months():
    """RSP and UUP: no document names a date ahead, so nothing of theirs can end (docs/beneath-rules.md, unchanged)."""
    table = beneath.load()
    for symbol, free, due in (("RSP", "2027-02-10", "2027-03-22"), ("UUP", "2027-02-10", "2027-12-20")):
        assert beneath.payout(symbol, free, table) is None and beneath.payout(symbol, due, table)


def test_the_two_calendars_end_on_the_same_day_for_a_fund_both_hold():
    table = beneath.load()
    for symbol in ("SPY", "GDX"):
        assert table["payouts"][symbol]["covered"][1] == payout_coverage.standing(symbol, "2026-12-23", NOW)["through"]


def test_a_fund_the_calendar_lists_is_never_answered_as_a_company():
    table = beneath.load()
    assert beneath.payout("EWJ", "2027-06-10", table) == "it began trading without a payout today"
    assert beneath.payout("EWY", "2027-12-14", table) and beneath.payout("EWY", "2027-06-10", table) is None
    assert beneath.payout("EWG", "2026-12-30", table) == "a payout is possible today"
    assert beneath.payout("EWG", "2028-07-03", table) == "its payout dates are not held for this day"
    assert beneath.payout("AVGO", "2027-06-10", table) is None  # a company: read every day, by its rule


# --- one answer for each instrument ----------------------------------------------------------------------------------

def test_every_instrument_the_publication_compares_has_an_answer():
    names = payout_coverage.compared()
    assert set(names) >= set(ALPACA_UNIVERSE) | set(glance.CODES) | set(beneath.NAMES)
    found = {name: payout_coverage.standing(name, "2026-12-23", NOW) for name in names}
    assert {row["state"] for row in found.values()} == {"covered", "never", "unknown"}
    by = {state: {name for name, row in found.items() if row["state"] == state} for state in payout_coverage.STATES}
    assert by["never"] == {"GLD", "SLV", "USO"}
    # A new instrument lands here until its dates are entered: change this set only with the entry that explains it.
    assert by["unknown"] == {"QQQ", "AMZN", "RSP", "UUP", "AVGO", "AMD", "MU", "TSLA"}
    assert {found[name]["through"] for name in SECTORS + ["GDX", "AAPL", "MSFT"]} == {"2026-12-31"}
    assert found["SPY"]["through"] == "2027-03-18" and found["EWY"]["through"] == "2028-06-30"
    assert all(row["why"] for row in found.values() if row["state"] == "unknown")


def test_after_the_last_covered_day_a_fund_is_unknown_and_not_free_of_a_payout():
    for name in SECTORS + ["GDX", "NVDA"]:
        row = payout_coverage.standing(name, "2027-01-04", NEW_YEAR)
        assert row["state"] == "unknown" and "ended" in row["why"] and row["ended"] == "2026-12-31"
    assert payout_coverage.standing("SPY", "2027-01-04", NEW_YEAR)["state"] == "covered"
    assert payout_coverage.standing("SPY", "2027-03-19", NEW_YEAR)["state"] == "unknown"


def test_an_issuers_list_of_what_it_paid_covers_the_days_before_it_was_read_and_none_after():
    """Invesco's lists for RSP and UUP, read on Dec 30."""
    for symbol in ("RSP", "UUP"):
        assert payout_coverage.standing(symbol, "2026-12-23", NOW)["state"] == "unknown"  # not read yet
        assert payout_coverage.standing(symbol, "2026-12-23", NEW_YEAR) == dict(state="covered", through="2026-12-30")
        later = payout_coverage.standing(symbol, "2026-12-31", NEW_YEAR)
        assert later["state"] == "unknown" and later["ended"] == "2026-12-30"


def test_a_vendors_pattern_covers_nothing_and_an_unnamed_symbol_is_unknown(monkeypatch):
    table = beneath.load()
    table["payouts"]["RSP"] = dict(table["payouts"]["RSP"], source="pattern")
    monkeypatch.setattr(beneath, "load", lambda path=None: table)
    assert payout_coverage.standing("RSP", "2026-12-23", NEW_YEAR)["state"] == "unknown"
    assert payout_coverage.standing("ZZZZ", "2026-12-23", NOW)["state"] == "unknown"


def test_a_run_knows_only_the_periods_entered_before_it():
    early = datetime(2026, 12, 21, 15, 0, tzinfo=timezone.utc)
    assert payout_coverage.standing("SPY", "2026-12-21", early)["state"] == "unknown"
    assert payout_coverage.standing("EWJ", "2026-12-21", early)["state"] == "unknown"
    assert payout_coverage.standing("GLD", "2026-12-21", early)["state"] == "never"


def test_a_window_is_covered_only_from_its_first_day():
    assert payout_coverage.standing("SPY", "2026-12-23", NOW, since="2026-08-20")["state"] == "covered"
    assert payout_coverage.standing("SPY", "2026-12-23", NOW, since="2026-08-19")["state"] == "unknown"


def test_two_periods_join_only_when_no_session_lies_between_them(monkeypatch, tmp_path):
    table = json.loads(ex_dates.CONFIG.read_text())
    def use(start):
        added = dict(symbols=["GDX"], sources=["vaneck-schedule-2026"], admitted_at="2026-12-22T20:03:00+00:00")
        added |= {"from": start, "through": "2027-12-31"}
        path = tmp_path / "ex.json"
        path.write_text(json.dumps(table | dict(covered=[*table["covered"], added])))
        monkeypatch.setattr(ex_dates, "CONFIG", path)
        return payout_coverage.standing("GDX", "2026-12-23", NOW)["through"]
    assert use("2027-01-04") == "2027-12-31"
    assert use("2027-01-05") == "2026-12-31"


@pytest.mark.parametrize("text", ["", "{}", '{"schema": "mb-ex-dates/1", "records": [], "sources": {}}'])
def test_a_table_that_cannot_be_read_makes_everything_it_holds_unknown(monkeypatch, tmp_path, text):
    path = tmp_path / "ex.json"
    path.write_text(text)
    monkeypatch.setattr(ex_dates, "CONFIG", path)
    assert payout_coverage.standing("XLK", "2026-12-23", NOW)["state"] == "unknown"
    assert payout_coverage.standing("GLD", "2026-12-23", NOW)["state"] == "never"


def test_the_real_calendars_do_not_contradict_each_other():
    """Three files hold dates. For a day two of them cover, they must list the same payouts of the same fund."""
    assert payout_coverage.contradictions() == []


def test_a_contradiction_is_found(monkeypatch, tmp_path):
    table = json.loads(ex_dates.CONFIG.read_text())
    table["records"] = [row for row in table["records"] if row["ex_date"] != "2026-12-29"]
    path = tmp_path / "ex.json"
    path.write_text(json.dumps(table))
    monkeypatch.setattr(ex_dates, "CONFIG", path)
    assert [line for line in payout_coverage.contradictions() if "GDX" in line and "2026-12-29" in line]


# --- the watch outcomes ----------------------------------------------------------------------------------------------

def test_the_outcomes_judge_reads_an_uncovered_fund_as_one_that_may_have_paid():
    """`verdict_check._may_have_paid` serves both the check and the outcomes: it agrees with the one answer here."""
    for day, now in (("2026-12-23", NOW), ("2027-01-04", NEW_YEAR), ("2027-03-19", NEW_YEAR)):
        names = [name for name in payout_coverage.compared() if name in ALPACA_UNIVERSE or name in glance.CODES]
        paid = verdict_check._may_have_paid(names, day, now)
        for name in names:
            state = payout_coverage.standing(name, day, now)["state"]
            if state == "unknown":
                assert paid[name] in ("unknown", "listed"), (name, day)
            if name in paid and paid[name] == "unknown" and name not in glance.CODES:
                assert state == "unknown", (name, day)


# --- the analyst and the page ----------------------------------------------------------------------------------------

def run_of(day, at, previous, symbols=("SPY", "QQQ", "XLK", "GDX", "GLD")):
    return dict(run=dict(target_time=at.isoformat(), checkpoint="OPEN_30M",
                         session=dict(date=day, previous_session=previous, trading_day=True)),
                observations=[dict(id=f"{s}-intraday", topic=s, frequency="intraday", status="AVAILABLE", value=-0.4,
                                   observed_at=at.isoformat()) for s in symbols])


def test_off_adds_nothing(switch):
    switch()
    packet = run_of("2027-01-04", NEW_YEAR, "2026-12-31")
    assert payout_coverage.analyst(packet, {"SPY", "XLK"}) is None and payout_coverage.reader(packet) is None


def test_the_analyst_is_told_what_is_unknown_when_no_fund_is_listed(switch):
    switch(analysis=True)
    packet = run_of("2027-01-05", NEW_YEAR + timedelta(days=1), "2027-01-04")
    assert ex_dates.analyst(packet, {"SPY", "QQQ", "XLK", "GDX", "GLD"}) is None  # today's whole answer: nothing
    told = payout_coverage.analyst(packet, {"SPY", "QQQ", "XLK", "GDX", "GLD", "NOT-A-SYMBOL"})
    assert told["unknown"] == ["GDX", "QQQ", "XLK"] and told["covered"] == {"2027-03-18": ["SPY"]}
    assert told["no_payouts"] == ["GLD"]
    assert "not known to be free of a payout" in told["note"]
    assert len(json.dumps(told)) < 900


def test_the_analysts_windows_begin_at_the_session_before(switch):
    """The daily return of a premarket edition is the previous session's: both days must be covered."""
    switch(analysis=True)
    packet = run_of("2026-12-31", datetime(2026, 12, 31, 15, tzinfo=timezone.utc), "2026-12-30")
    assert "XLK" not in payout_coverage.analyst(packet, {"XLK", "QQQ"})["unknown"]


def test_the_page_says_it_of_the_funds_it_shows(switch):
    switch(page="2027-01-04")
    found = payout_coverage.reader(run_of("2027-01-04", NEW_YEAR, "2026-12-31", ("SPY", "QQQ", "GDX", "GLD", *SECTORS)))
    assert found["text"] == ("We hold no payout dates for this session for the gold-miners fund GDX and all eleven "
                             "sector funds: our dates for them ended Dec 31, 2026. A fall shown here may include a "
                             "payout.")
    assert found["sectors"] is True
    name, text = found["guide"]
    assert name == "Payout dates we hold"
    assert "the S&P 500 fund SPY to Mar 18, 2027" in text and "Not held" in text and "Nasdaq-100 fund QQQ" in text
    assert "The gold fund GLD makes no regular payouts." in text


def test_a_covered_session_has_the_list_and_no_warning(switch):
    switch(page="2026-12-23")
    found = payout_coverage.reader(run_of("2026-12-23", NOW, "2026-12-22", ("SPY", "QQQ", "GDX", "GLD", *SECTORS)))
    assert found["text"] is None and found["sectors"] is False and "to Dec 31, 2026" in found["guide"][1]


def test_no_page_before_its_first_session_changes(switch):
    switch(page="2027-01-05")
    assert payout_coverage.reader(run_of("2027-01-04", NEW_YEAR, "2026-12-31")) is None


def test_a_fault_costs_no_edition(switch, monkeypatch):
    switch(analysis=True, page="2026-12-23")
    monkeypatch.setattr(payout_coverage, "standing", lambda *a, **k: 1 / 0)
    packet = run_of("2026-12-23", NOW, "2026-12-22")
    assert payout_coverage.analyst(packet, {"SPY"}) is None and payout_coverage.reader(packet) is None


def test_the_context_gains_one_key_and_the_page_two_statements(switch, monkeypatch):
    from test_render import fixture_packet, narrative

    from market_brief import context
    from market_brief.evidence import canonical
    from market_brief.render import render
    pack, profile = fixture_packet(), context.edition_profile("PREMARKET")
    day = pack["run"]["session"]["date"]
    pack["run"]["session"]["trading_day"] = True
    pack["observations"].append(dict(
        id="XLK-intraday", topic="XLK", metric="premarket return", value=-0.5, unit="%", frequency="intraday",
        status="AVAILABLE", observed_at=pack["run"]["target_time"], source_id=pack["sources"][0]["id"],
        baseline="versus previous regular close"))

    def bare(html):  # the desk's own list of candidate flags, which the publisher strips
        return re.sub(r'<p class="recorded">Review replay[^<]+</p>', "", html)

    def made():
        read = context.analyst_context(pack, profile)
        return read, *(render(pack, narrative(), {k: v for k, v in read.items() if k != "payout_dates"}, target=t)[1]
                       for t in ("amon_hen", "legacy"))
    switch()
    off, page, legacy = made()
    switch(analysis=True, page=(datetime.fromisoformat(day) + timedelta(days=1)).date().isoformat())
    on, early, _ = made()
    assert set(on) - set(off) == {"payout_dates"} and "XLK" in on["payout_dates"]["unknown"]
    assert canonical({k: v for k, v in on.items() if k != "payout_dates"}) == canonical(off)
    assert bare(early).split() == bare(page).split()
    ended = dict(state="unknown", why="its dates ended 2020-12-31", ended="2020-12-31")
    monkeypatch.setattr(payout_coverage, "standing", lambda *a, **k: ended)
    switch(page=day)
    _, shown, same = made()
    assert shown.count('id="payout-note"') == 1 and "ended Dec 31, 2020. A fall shown here may include" in shown
    assert "<dt><dfn>Payout dates we hold</dfn></dt>" in shown and same == legacy


def test_the_committed_switches_are_off():
    listed = json.loads(experiments.CONFIG.read_text())
    assert "payout_coverage" in experiments.FLAGS and "payout_coverage" in experiments.ANALYSIS_FLAGS
    assert listed["flags"]["payout_coverage"] is False and listed["analysis"]["payout_coverage"] is False
    assert listed["payout_coverage"] == dict(from_session=None)


def test_days_ahead(switch):
    """How long each fund whose issuer publishes a year ahead is still covered: the audit's question."""
    ends = payout_coverage.ends("2026-12-23", NOW)
    assert ends["XLK"] == "2026-12-31" and ends["SPY"] == "2027-03-18" and ends["EWJ"] == "2028-06-30"
    assert "QQQ" not in ends and "AAPL" not in ends
    assert payout_coverage.ends("2027-02-01", NOW + timedelta(days=40))["XLK"] == "2026-12-31"  # over, still named
