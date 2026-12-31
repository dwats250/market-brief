"""Entering a year of payout dates (`tools/payout_schedule.py`): a wrong or partial entry is refused, nothing changed.

The documents here are invented: the two issuers' layouts with dates worked out by their rules, not their schedules."""

import importlib.util
from datetime import datetime, timezone
from pathlib import Path

import pytest
from payout_tables_2026 import freeze

from market_brief import beneath, ex_dates, payout_coverage, payouts

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("payout_schedule", ROOT / "tools/payout_schedule.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)

ALL = " ".join(tool.SECTORS)
HEAD = "      Dividend Distribution Schedule\n      {}\n      Quarterly\n"
COLUMNS = "      Ex Date      Record Date Payable Date\n"
SPY = """March       3/19/2027   3/19/2027   4/30/2027   Invented S&P 500 ETF Trust (SPY)
June        6/17/2027   6/17/2027   7/30/2027   Invented Mid Cap ETF Trust (MDY)
September   9/17/2027   9/17/2027  10/29/2026
December   12/17/2027  12/17/2027   1/31/2028
Potential Excise Distribution   12/31/2027  12/31/2027   1/31/2028
"""
SECTOR = """March       3/22/2027   3/22/2027   3/24/2027   Invented Other ETF (XAR)
June        6/21/2027   6/21/2027   6/23/2027   Invented Premium Income ETF (XLKI)
September   9/20/2027   9/20/2027   9/22/2027
December   12/20/2027  12/20/2027  12/22/2027
Potential Excise Distribution   12/31/2027  12/31/2027   1/5/2028
""" + "".join(f"          Invented Sector ETF ({fund})     Invented ETF (Q{fund})\n" for fund in tool.SECTORS)
OTHER = "June   6/1/2027   6/1/2027   6/3/2027   Invented Half-Year ETF (GII)\n"
SCHEDULE = (HEAD.format("Calendar Year 2027") + COLUMNS + SPY + "\n" + COLUMNS + SECTOR
            + HEAD.format("Calendar Year 2027") + COLUMNS + OTHER)
TYPED = f"""SPY 2027-03-19 scheduled
SPY 2027-06-17 scheduled
SPY 2027-09-17 scheduled
SPY 2027-12-17 scheduled
{ALL} 2027-03-22 scheduled
{ALL} 2027-06-21 scheduled
{ALL} 2027-09-20 scheduled
{ALL} 2027-12-20 scheduled
SPY {ALL} 2027-12-31 possible
"""
GOLD = """2027 Distribution Schedule
 Monthly Distributions                 Annual Distributions
 Invented Muni ETF      ITM            Invented Miners ETF     GDX
 Quarterly Distributions               Invented Moat ETF       MOAT
                                       ⌂ Excludes CMCI, EINC and NODE.
                                       ◊ Applicable for CMCI only.
                                       ∆ Applicable for EINC and NODE and also a potential income distribution for
                                       excise purposes for all other Annual Equity Funds.
 Quarterly Distribution Dates1
 3/31/2027   4/1/2027   4/1/2027   4/7/2027
 Annual Distribution Dates   1
 Declaration   Ex-Date   Record Date   Payable Date
 12/17/2027⌂   12/20/2027⌂   12/20/2027⌂   12/22/2027⌂
 12/23/2027◊   12/27/2027◊   12/27/2027◊   12/30/2027◊    words beside it
 12/28/2027∆   12/29/2027∆   12/29/2027∆   12/31/2027∆    words beside it

 CLOIX Quarterly Distribution Dates1
 12/28/2027   12/29/2027   12/29/2027   12/31/2027
"""
GOLD_TYPED = "GDX 2027-12-20 scheduled\nGDX 2027-12-29 possible\n"


@pytest.fixture
def desk(tmp_path, monkeypatch):
    freeze(monkeypatch, tmp_path)
    monkeypatch.setattr(tool, "text_of", lambda path: path.read_text())

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 29, 20, tzinfo=tz)
    monkeypatch.setattr(tool, "datetime", Later)

    def run(schedule=SCHEDULE, typed=TYPED, issuer="ssga", name="schedule_20261229T190000Z.pdf", year=2027, write=True):
        (tmp_path / name).write_text(schedule)
        (tmp_path / "typed.txt").write_text(typed)
        return tool.main(["--issuer", issuer, "--year", str(year), "--typed", str(tmp_path / "typed.txt"),
                          str(tmp_path / name), *(["--write"] if write else [])])
    run.files = lambda: {name: (tmp_path / f"{name}.json").read_text() for name in ("ex_dates", "beneath", "payouts")}
    return run


def standing(fund, day, since=None):
    return payout_coverage.standing(fund, day, datetime(2026, 12, 30, tzinfo=timezone.utc), since)["state"]


def test_a_whole_year_is_entered_everywhere_and_only_added(desk):
    before = desk.files()
    assert standing("XLK", "2027-01-04") == "unknown" and desk() == 0
    after = desk.files()
    assert set(before["ex_dates"].splitlines()) - set(after["ex_dates"].splitlines()) <= {
        line for line in before["ex_dates"].splitlines() if line.endswith("}")}  # a comma after the last of a list
    for fund in tool.ISSUERS["ssga"]["funds"]:
        # Covered across the new year too, for a comparison that began before it.
        assert standing(fund, "2027-01-04", "2026-12-30") == standing(fund, "2027-12-31") == "covered"
        assert standing(fund, "2028-01-03") == "unknown"
    assert standing("GDX", "2027-01-04") == "unknown"  # the other issuer's fund stays unknown
    as_of = datetime(2027, 3, 22, 14, tzinfo=timezone.utc)
    assert ex_dates.listed("2027-03-22", as_of, {"XLK", "SPY"}) == {"XLK": "scheduled"}
    assert beneath.payout("SPY", "2027-06-17", beneath.load()) == "it began trading without a payout today"
    assert beneath.payout("SPY", "2027-06-18", beneath.load()) is None
    assert payouts.load()["calendar"]["through"] == "2027-12-31" and payout_coverage.contradictions() == []


def test_before_it_is_entered_a_run_knows_nothing_of_it(desk):
    desk()
    earlier = datetime(2026, 12, 29, 19, 59, tzinfo=timezone.utc)
    assert payout_coverage.standing("XLK", "2027-01-04", earlier)["state"] == "unknown"


def test_gdx_is_entered_from_its_own_issuer(desk):
    assert desk(GOLD, GOLD_TYPED, "vaneck") == 0
    assert standing("GDX", "2027-01-04", "2026-12-30") == standing("GDX", "2027-12-31") == "covered"
    assert standing("SPY", "2027-04-01") == "unknown"
    assert desk() == 0  # and the two together, in either order
    assert standing("SPY", "2027-04-01") == standing("GDX", "2027-04-01") == "covered"


def test_gdx_is_read_from_the_layout_of_the_document_for_2027(desk):
    """There the heading's footnote number touches the word, and a control character stands before a note's words."""
    gold = GOLD.replace("Annual Distribution Dates   1", "Annual Distribution Dates1")
    assert gold != GOLD and desk(gold.replace("∆ Applic", "∆ \x07Applic"), GOLD_TYPED, "vaneck") == 0
    assert standing("GDX", "2027-01-04", "2026-12-30") == standing("GDX", "2027-12-31") == "covered"


def test_without_write_nothing_is_written_and_a_second_entry_is_refused(desk):
    before = desk.files()
    assert desk(write=False) == 0 and desk.files() == before
    assert desk() == 0
    once = desk.files()
    assert desk() == 2 and desk.files() == once


@pytest.mark.parametrize("schedule,typed,why", [
    # The person's reading: one date short, one fund short, one digit wrong, one status wrong, a line unread.
    (SCHEDULE, TYPED.replace("SPY 2027-06-17 scheduled\n", ""), "the two readings differ"),
    (SCHEDULE, TYPED.replace("XLRE ", ""), "XLRE 2027-03-22: scheduled in the document, not typed"),
    (SCHEDULE, TYPED.replace("2027-09-20", "2027-09-21"), "the two readings differ"),
    (SCHEDULE, TYPED.replace("possible", "scheduled"), "the two readings differ"),
    (SCHEDULE, TYPED.replace("SPY 2027-03-19 scheduled", "SPY Mar 19 2027"), "typed line 1"),
    (SCHEDULE, TYPED + "SPY 2027-03-19 scheduled\n", "repeats SPY"),
    # The document: last year's, half of it, a fund missing or twice, a row missing.
    (SCHEDULE.replace("Calendar Year 2027", "Calendar Year 2026"), TYPED, "calendar year 2026, not 2027"),
    (SCHEDULE.replace("Calendar Year 2027", "Calendar Year 2026", 1), TYPED, "2026, 2027"),
    (SCHEDULE.replace("Calendar Year 2027", ""), TYPED, "unknown"),
    (SCHEDULE.replace("(XLRE)", ""), TYPED, "XLRE stands in 0 blocks"),
    (SCHEDULE.replace("(GII)", "(XLK)"), TYPED, "XLK stands in 2 blocks"),
    (SCHEDULE.replace("June        6/17/2027   6/17/2027", "June         TBD         TBD   "), TYPED, "exactly"),
    # Misprints both readings would repeat.
    (SCHEDULE.replace("9/17/2027   9/17/2027", "9/10/2027   9/10/2027"), TYPED.replace("09-17", "09-10"),
     "its prospectus gives 2027-09-17"),
    (SCHEDULE.replace("9/20/2027   9/20/2027", "9/21/2027   9/21/2027"), TYPED.replace("09-20", "09-21"),
     "have followed SPY by one"),
    (SCHEDULE.replace("6/17/2027   6/17/2027", "6/18/2027   6/18/2027"), TYPED.replace("06-17", "06-18"),
     "not a trading day"),
    (SCHEDULE.replace("3/19/2027   3/19/2027", "3/19/2026   3/19/2026"), TYPED.replace("2027-03-19", "2026-03-19"),
     "not a trading day of 2027"),
    (SCHEDULE.replace("3/19/2027   3/19/2027", "3/19/2027   3/22/2027"), TYPED, "differ"),
    (SCHEDULE.replace("March       3/19/2027   3/19/2027", "March       4/16/2027   4/16/2027"), TYPED,
     "stands in the row of March"),
])
def test_a_wrong_or_partial_state_street_entry_is_refused_and_changes_nothing(desk, capsys, schedule, typed, why):
    before = desk.files()
    assert desk(schedule, typed) == 2
    assert why in capsys.readouterr().err and desk.files() == before


@pytest.mark.parametrize("schedule,typed,why", [
    (GOLD.replace("2027 Distribution", "2026 Distribution"), GOLD_TYPED, "not headed 2027"),
    (GOLD.replace("Miners ETF     GDX", "Miners ETF"), GOLD_TYPED, "GDX does not stand"),
    (GOLD.replace("Excludes CMCI", "Excludes GDX, CMCI"), GOLD_TYPED, "GDX does not stand"),
    (GOLD.replace("⌂ Excludes", "⌂ Only"), GOLD_TYPED, "no footnote"),
    (GOLD.replace("and also a potential income distribution for", "and, by special notice, for"), GOLD_TYPED,
     "not one this reader knows"),
    (GOLD.replace("12/28/2027∆   12/29/2027∆", "12/28/2027    12/29/2027∆"), GOLD_TYPED, "one scheduled and one"),
    (GOLD, "GDX 2027-12-20 scheduled\n", "the two readings differ"),
])
def test_a_wrong_or_partial_gdx_entry_is_refused_and_changes_nothing(desk, capsys, schedule, typed, why):
    before = desk.files()
    assert desk(schedule, typed, "vaneck") == 2
    assert why in capsys.readouterr().err and desk.files() == before


@pytest.mark.parametrize("name,why", [("schedule.pdf", "does not end in the time"),
                                      ("schedule_20261230T190000Z.pdf", "in the future")])
def test_the_time_of_the_retrieval_comes_from_the_file(desk, capsys, name, why):
    assert desk(name=name) == 2 and why in capsys.readouterr().err


def test_a_conflict_with_a_date_already_held_puts_every_file_back(desk, capsys, monkeypatch):
    before = desk.files()
    monkeypatch.setattr(payout_coverage, "contradictions", lambda: ["XLK 2027-03-22: two answers"])
    assert desk() == 2 and "contradict" in capsys.readouterr().err and desk.files() == before
    monkeypatch.undo()


def test_the_calendars_of_the_two_consumers_end_together():
    """`config/payouts.json` may not promise a day on which `config/ex_dates.json` no longer knows its funds' dates."""
    book, now = payouts.load(), datetime.now(timezone.utc)
    for fund in book["funds"]:
        assert payout_coverage.standing(fund, book["calendar"]["through"], now)["state"] == "covered", fund
    assert payout_coverage.contradictions() == []
