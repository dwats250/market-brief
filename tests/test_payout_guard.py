"""One guard for every comparison a payout can spoil: the corrected figure, or silence with the reason."""
import json

import pytest
from payout_tables_2026 import freeze
from shared_base import FUNDS, KNOWN, LATER, history, packet, tables

from market_brief import beneath, ex_dates, payout_coverage, payouts
from market_brief.evidence import SECTOR_ETFS, timestamp
from market_brief.payout_guard import Guard

RUN = "2026-12-21T15:02:00+00:00"
FRI, MON, THU = "2026-12-18", "2026-12-21", "2026-12-17"


@pytest.fixture
def invented(tmp_path, monkeypatch):
    def write(**kw):
        tables(tmp_path, monkeypatch, **kw)
    write()
    return write


def study(day=MON, run=RUN, **kw):
    return Guard(run, history(day, **kw), as_of=LATER)


def test_a_payout_day_is_corrected_and_every_other_day_is_left_as_it_is(invented):
    fixed = study().correct("XLP", -1.2, FRI, MON)
    assert (fixed["change_pct"], fixed["price_pct"], fixed["payout_pct"]) == (pytest.approx(-0.2), -1.2, 1.0)
    assert fixed["ex_dates"] == [MON] and fixed["hindsight"] == LATER
    plain = study().correct("SPY", 0.36, FRI, MON)
    assert plain["change_pct"] == 0.36 and plain["payout_pct"] == 0 and plain["ex_dates"] == []


def test_a_window_of_many_sessions_counts_each_payout_against_the_close_it_starts_from(invented):
    guard = Guard("2026-12-22T15:00:00+00:00", history("2026-12-22", dict(XLP=[98.0]), 65), as_of=LATER)
    assert guard.correct("XLP", -2.0, "2026-11-20", MON)["change_pct"] == pytest.approx(-1.0)
    assert guard.correct("XLP", -2.0, "2026-11-19", "2026-12-18")["payout_pct"] == 0


def test_what_the_run_itself_knew_is_the_default_and_an_unlisted_day_is_then_not_called_free(invented):
    # On the morning itself no table existed: the older table alone would answer "no payout" here.
    assert payouts._Known(payouts.load(), timestamp(RUN), history(MON)).paid("XLP", FRI, MON) == 0
    silent = Guard(RUN, history(MON)).correct("XLP", -1.2, FRI, MON)
    assert silent["silent"] == "uncovered" and "change_pct" not in silent and silent["price_pct"] == -1.2
    assert "hindsight" not in silent
    assert Guard("2026-12-22T15:02:00+00:00", history(MON)).correct("XLP", -1.2, FRI, MON)["payout_pct"] == 1.0


@pytest.mark.parametrize("setup, code", [
    (dict(amounts={}, dates={("XLP", MON): "scheduled"}), "amount"),
    (dict(amounts={}, dates={("XLP", MON): "possible"}), "possible"),
    (dict(covered=("2026-12-21", "2026-12-31"), known="2026-12-23T01:00:00+00:00"), "uncovered")])
def test_a_payout_that_cannot_be_counted_is_silence_with_its_reason(invented, setup, code):
    invented(**setup)
    found = study().correct("XLP", -1.2, FRI, MON)
    assert found["silent"] == code and found["why"] and "change_pct" not in found


def test_a_day_the_issuer_later_says_paid_nothing_is_a_plain_day(invented):
    invented(amounts={("XLP", MON): "0.000000"}, dates={("XLP", MON): "possible"})
    assert study().correct("XLP", -1.2, FRI, MON)["change_pct"] == -1.2


def test_a_split_or_a_missing_close_or_an_adjusted_history_is_silence(invented):
    assert study(closes=dict(XLP=[50.0])).correct("XLP", 0.1, FRI, MON)["silent"] == "shares"
    rows = [h for h in history(MON) if h["symbol"] != "XLP"]
    assert Guard(RUN, rows, as_of=LATER).correct("XLP", 0.1, FRI, MON)["silent"] in ("shares", "price")
    rows = [dict(h, adjustment="all") for h in history(MON)]
    assert "silent" in Guard(RUN, rows, as_of=LATER).correct("XLP", 0.1, FRI, MON)


def test_one_comparison_is_corrected_whole_or_not_at_all(invented):
    fixed = study().together(dict(SPY=0.3, XLP=-1.2, XLF=-0.5), FRI, MON)
    assert {s: round(v, 2) for s, v in fixed["changes"].items()} == dict(SPY=0.3, XLP=-0.2, XLF=0.5)
    assert fixed["corrected"] == ["XLF", "XLP"]
    invented(amounts={("XLP", MON): "1.000000"}, dates={("XLF", MON): "scheduled"})
    silent = study().together(dict(SPY=0.3, XLP=-1.2, XLF=-0.5), FRI, MON)
    assert silent["silent"] == "amount" and list(silent["funds"]) == ["XLF"] and "changes" not in silent


def test_other_funds_are_judged_by_the_calendar_that_lists_them():
    guard = Guard(LATER)
    assert guard.payout("TLT", "2026-11-30", "2026-12-01")["silent"] == "amount"
    assert guard.payout("TLT", "2026-12-01", "2026-12-08")["payout_pct"] == 0
    assert guard.payout("GLD", FRI, MON)["payout_pct"] == 0
    assert guard.payout("QQQ", "2026-12-01", "2026-12-02")["silent"] == "uncovered"
    assert guard.payout("AMD", "2026-12-01", "2026-12-02")["silent"] == "uncovered"
    assert guard.payout("NVDA", "2026-12-01", "2026-12-02")["silent"] == "amount"
    assert Guard("2026-12-01T15:00:00+00:00").payout("TLT", "2026-12-01", "2026-12-08")["silent"] == "uncovered"


def test_a_window_that_holds_no_session_is_an_error_and_a_broken_table_is_silence(invented, tmp_path):
    for after, through in ((MON, MON), (MON, FRI), ("2026-12-19", "2026-12-20")):
        with pytest.raises(ValueError):
            study().payout("SPY", after, through)
    (tmp_path / "payouts.json").write_text("{")
    assert study().payout("XLP", FRI, MON)["silent"] == "amount"
    (tmp_path / "ex_dates.json").write_text("{")
    assert study().payout("XLP", FRI, MON)["silent"]
    # Invesco's list of what RSP paid was read on Dec 30: from then on its date is known, before that only its months.
    assert Guard(RUN, history(MON), as_of="2026-12-31T00:00:00+00:00").payout("RSP", FRI, MON)["silent"] == "amount"
    assert study().payout("RSP", FRI, MON)["silent"] == "possible"


def test_the_guard_agrees_with_the_companion_a_packet_carries(invented, monkeypatch):
    """`payouts.attach` and the guard must give one figure for one print."""
    monkeypatch.setattr(payouts.experiments, "analysis_enabled", lambda name: True)
    pack = packet(MON, {s: -0.5 for s in FUNDS}, closes=dict(XLF=[101.0]))
    pack["attention"] = []
    rows = payouts.attach(pack, as_of=timestamp(LATER))["payouts"]["rows"]
    guard = Guard.of(pack, as_of=LATER)
    assert set(rows) == {f"{s}-intraday" for s in SECTOR_ETFS}
    for s in SECTOR_ETFS:
        assert guard.correct(s, -0.5, FRI, MON)["change_pct"] == pytest.approx(rows[f"{s}-intraday"]["with_payout"],
                                                                               abs=1e-6)


def test_the_real_tables_list_the_same_days_for_every_fund_two_of_them_hold():
    assert KNOWN < LATER
    dated = {}
    for row in ex_dates.load()[0]:
        for symbol in row["symbols"]:
            dated.setdefault(symbol, {})[row["ex_date"]] = row["status"]
    calendar = beneath.load()["payouts"]
    for symbol in set(dated) & set(calendar):
        assert calendar[symbol]["dates"] == dated[symbol], symbol
    for row in payouts.load()["records"]:
        assert row["ex_date"] in dated[row["symbol"]]


def test_the_real_december_payouts_are_counted():
    """Dec 18 for SPY and Dec 21 for the eleven sector funds, on invented closes near each issuer's own value."""
    nav = {row["symbol"]: float(row["nav"]["dollars"]) for row in payouts.load()["records"]}
    for day, run, funds in ((FRI, "2026-12-18T15:02:00+00:00", ["SPY"]), (MON, RUN, sorted(SECTOR_ETFS))):
        rows = history(day, {s: [value] * 65 for s, value in nav.items()})
        after = THU if day == FRI else FRI
        found = Guard(run, rows, as_of=LATER).together({s: 0.0 for s in nav}, after, day)
        assert found["corrected"] == funds and all(0.1 < found["changes"][s] < 1.1 for s in funds)
        assert Guard(run, rows).together({s: 0.0 for s in nav}, after, day)["silent"] == "uncovered"


def test_it_says_through_which_day_the_payout_dates_of_all_funds_are_held(invented, tmp_path):
    guard = Guard("2026-12-28T15:02:00+00:00", as_of=LATER)
    assert guard.held_through(("SPY", "XLU"), "2026-12-28") == "2026-12-31"
    assert guard.held_through(("SPY", "XLU"), "2027-01-04") is None
    assert guard.held_through(("SPY", "QQQ"), "2026-12-28") is None
    assert Guard("2026-12-21T15:02:00+00:00").held_through(("SPY",), "2026-12-21") is None  # not entered by then
    table = json.loads(ex_dates.CONFIG.read_text())  # the next year's schedule is entered as a period of its own
    table["covered"].append(table["covered"][0] | {"from": "2027-01-01", "through": "2027-12-31"})
    ex_dates.CONFIG.write_text(json.dumps(table))
    assert guard.held_through(("SPY", "XLU"), "2026-12-28") == "2027-12-31"
    ex_dates.CONFIG.write_text("{")
    assert guard.held_through(("SPY",), "2026-12-28") is None


# --- one answer with `payout_coverage` (integration of MI-CHRISTMAS-04) ---------------------------------------------

# No yearly schedule: beyond the issuer's list of what it paid, `beneath` leaves only the months they pay in open.
BY_SEASON = {"RSP", "UUP"}


def test_a_fund_whose_dates_have_ended_is_unknown_and_not_judged_by_a_season(monkeypatch, tmp_path):
    """GDX and SPY stand in both calendars. The guard fell through to the season of `config/beneath.json` once their
    dates ended, and called January free of a payout."""
    freeze(monkeypatch, tmp_path)
    guard = Guard("2027-04-01T15:00:00+00:00")
    assert guard.held_through(("GDX",), "2026-12-28") == "2026-12-31"
    assert guard.payout("GDX", "2027-01-04", "2027-01-05")["silent"] == "uncovered"
    assert guard.payout("SPY", "2027-03-22", "2027-03-23")["silent"] == "uncovered"


def test_a_date_counts_from_the_moment_its_own_entry_was_added():
    """The country funds were entered on Dec 23, after the file's newest source had been read."""
    window = "2026-12-15", "2026-12-16"
    assert Guard("2026-12-22T21:01:00+00:00").payout("EWG", *window)["silent"] == "uncovered"
    assert Guard("2026-12-23T15:02:00+00:00").payout("EWG", *window)["payout_pct"] == 0
    assert Guard("2026-12-22T21:01:00+00:00").payout("TLT", *window)["payout_pct"] == 0


@pytest.mark.parametrize("when", ["2026-12-22T21:01:00+00:00", "2026-12-23T15:02:00+00:00",
                                  "2027-04-01T15:00:00+00:00"])
def test_the_guard_and_the_coverage_know_the_same_funds(when):
    guard, at = Guard(when), timestamp(when)
    for symbol in sorted(set(payout_coverage.compared()) - BY_SEASON):
        for after, day in (("2026-12-09", "2026-12-10"), ("2027-01-06", "2027-01-07"), ("2027-03-23", "2027-03-24")):
            known = payout_coverage.standing(symbol, day, at)["state"] != payout_coverage.UNKNOWN
            assert (guard.payout(symbol, after, day).get("silent") != "uncovered") is known, (symbol, day)


def test_the_last_day_held_is_the_one_the_audit_warns_of():
    for when in ("2026-12-23T15:02:00+00:00", "2026-12-31T21:01:00+00:00"):
        guard, day = Guard(when), when[:10]
        for symbol, through in payout_coverage.ends(day, timestamp(when)).items():
            assert guard.held_through((symbol,), day) == through, symbol


def test_a_next_year_that_begins_with_its_first_session_joins_the_last(invented):
    table = json.loads(ex_dates.CONFIG.read_text())
    table["covered"].append(table["covered"][0] | {"from": "2027-01-04", "through": "2027-12-31"})
    ex_dates.CONFIG.write_text(json.dumps(table))
    guard = Guard("2027-01-04T15:02:00+00:00")
    assert guard.held_through(("SPY", "XLU"), "2026-12-28") == "2027-12-31"
    assert guard.payout("XLU", "2026-12-24", "2027-01-05").get("silent") != "uncovered"
