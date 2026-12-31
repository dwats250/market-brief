"""The daily receipt audit says when the kept payout dates run out (`audit.payout_dates_verdict`, MI-CHRISTMAS-03).

After the last covered day of `config/ex_dates.json` a page without a payout note says nothing, and no reader or run
would notice. One line from ten sessions before; the audit of the last covered session fails once, so that the existing
failure email goes out. Everything else about an audit is unchanged."""

import json
from datetime import datetime, timezone

import exchange_calendars as xcals
import pytest
from test_data_only_recovery import Payloads, payload, zipped
from test_incomplete_session_audit import BENCH
from test_receipt_audit import REPO, FakeGitHub, run_details, woke

from market_brief import audit, ex_dates
from market_brief.collect import ALPACA_UNIVERSE

LATE = datetime(2027, 6, 1, tzinfo=timezone.utc)
SECTORS = sorted(ex_dates.SECTOR_FUNDS)
FUNDS = ["SPY", "GDX", *SECTORS]


def period(symbols, start, through, added="2026-12-22T14:00:00+00:00"):
    return dict(symbols=symbols, **{"from": start, "through": through}, sources=[], admitted_at=added)


@pytest.fixture
def table(monkeypatch, tmp_path):
    """Replace the committed table's periods."""
    committed = json.loads(ex_dates.CONFIG.read_text())

    def use(*periods, **changes):
        path = tmp_path / "ex_dates.json"
        path.write_text(json.dumps(committed | dict(covered=list(periods)) | changes))
        monkeypatch.setattr(ex_dates, "CONFIG", path)
    return use


def sessions(first, last):
    return [day.date().isoformat() for day in xcals.get_calendar("XNYS").sessions_in_range(first, last)]


def audited(session, conclusion="success", skip=(), read=True):
    """A whole audit of `session` with every receipt healthy, read two hours after its last checkpoint."""
    infos, close = audit.expected_checkpoints(session)
    artifacts, archives, runs = [], {}, {}
    opening = datetime.fromisoformat(infos[0]["exchange_open"]).astimezone(timezone.utc).isoformat()
    print_ = dict(status="AVAILABLE", value=0.4, observed_at=opening, received_at=opening)
    for number, info in enumerate(infos):
        checkpoint, run_id = info["checkpoint"], 9000 + number
        if checkpoint in skip:
            continue
        artifacts.append(woke(session, checkpoint, run_id) | dict(id=run_id))
        record = dict(BENCH, benchmarks=dict(BENCH["benchmarks"], SPY=print_, QQQ=print_), delivery="pending")
        archives[run_id] = zipped(dict(payload(checkpoint, run_id, **record), session_date=session))
        runs[run_id] = run_details(run_id, conclusion=conclusion)
    return audit.audit(LATE, FakeGitHub(artifacts, runs), REPO, session,
                       gh_bytes=Payloads(archives) if read else None)


def payout_lines(lines):
    return [line for line in lines if line.startswith("PAYOUT DATES")]


def test_the_funds_are_those_the_table_holds_by_their_issuers_year_ahead():
    spans = json.loads(ex_dates.CONFIG.read_text())["covered"]
    named = {symbol for span in spans for symbol in span["symbols"]}
    assert audit.PAYOUT_FUNDS == {symbol for symbol in named if not ex_dates._share(symbol)}
    assert audit.PAYOUT_FUNDS <= set(ALPACA_UNIVERSE) and "QQQ" not in audit.PAYOUT_FUNDS


def test_the_line_begins_ten_sessions_before_the_end_and_only_the_last_session_fails(table):
    table(period(FUNDS, "2026-08-20", "2026-12-31"))
    window = sessions("2026-12-16", "2026-12-31")
    assert len(window) == audit.PAYOUT_NOTICE + 1
    for day in sessions("2026-08-20", "2027-01-15"):
        line, last = audit.payout_dates_verdict(day, LATE)
        assert last is (day == "2026-12-31")
        if day < window[0]:
            assert line is None
        else:
            assert line.startswith(f"PAYOUT DATES / {day} / {'end' if day <= window[-1] else 'ended'} Dec 31, 2026 for "
                                   "GDX, SPY and the eleven sector funds: from Jan 4 a missing payout note "
                                   "says nothing")


def test_an_audit_fails_once_and_says_why_first(table):
    table(period(FUNDS, "2026-08-20", "2026-12-31"))
    for day, code in (("2026-12-15", 0), ("2026-12-16", 0), ("2026-12-24", 0), ("2026-12-30", 0),
                      ("2026-12-31", audit.PAYOUT_DATES_END), ("2027-01-04", 0)):
        got, lines = audited(day)
        assert (got, len(payout_lines(lines))) == (code, 2 if code else 0 if day == "2026-12-15" else 1), day
        assert lines[0].startswith("PAYOUT DATES END / 2026-12-31 / " if code else "AUDIT / ")
    assert audit.PAYOUT_DATES_END == 8 and audit.reached_verdict(8, lines=["PAYOUT DATES END / x"])


def test_it_ranks_below_every_other_verdict_and_hides_none(table):
    table(period(FUNDS, "2026-08-20", "2026-12-31"))
    code, lines = audited("2026-12-31", skip=("HOURLY_1100",))
    assert code == 1 and lines[0].startswith("MISSED /") and len(payout_lines(lines)) == 1
    code, lines = audited("2026-12-31", conclusion="failure")
    assert code == audit.INCOMPLETE_SESSION and lines[0].startswith("INCOMPLETE SESSION /")
    assert lines[1].startswith("PAYOUT DATES END /")
    code, lines = audited("2026-12-31", read=False)  # "this exit 0 is not a pass"
    assert code == 0 and lines[0].startswith("NOT AUDITED /") and len(payout_lines(lines)) == 1


def test_the_next_schedule_ends_the_warning(table):
    year = period(FUNDS, "2026-08-20", "2026-12-31")
    table(year, period(FUNDS, "2027-01-04", "2027-12-31"))  # no session lies between the two
    assert audited("2026-12-31") == audited("2026-12-31") and audited("2026-12-31")[0] == 0
    assert payout_lines(audited("2026-12-31")[1]) == []
    table(year, period(FUNDS, "2027-01-05", "2027-12-31"))  # one session is held by neither
    assert audited("2026-12-31")[0] == audit.PAYOUT_DATES_END
    table(year, period(FUNDS, "2027-01-04", "2027-12-31", added="2027-06-02T00:00:00+00:00"))  # not added yet
    assert audited("2026-12-31")[0] == audit.PAYOUT_DATES_END


def test_a_fund_that_ran_out_does_not_hide_the_next_end(table):
    table(period(FUNDS, "2026-08-20", "2026-12-31"), period(["SPY"], "2026-08-20", "2027-03-18"))
    line, last = audit.payout_dates_verdict("2026-12-31", LATE)
    assert last and "for GDX and the eleven sector funds: from Jan 4" in line and "SPY" not in line
    line, last = audit.payout_dates_verdict("2027-03-18", LATE)
    assert last and "ended Dec 31, 2026 for GDX and the eleven sector funds" in line
    assert "end Mar 18, 2027 for SPY: from Mar 19" in line
    assert [day for day in sessions("2026-12-01", "2027-04-30") if audit.payout_dates_verdict(day, LATE)[1]] == [
        "2026-12-31", "2027-03-18"]


def test_a_period_to_the_end_of_next_year_does_not_stop_the_warning(table):
    """The calendar ends a year from today. A fund held to a later day must not cost the other funds their line."""
    last = xcals.get_calendar("XNYS").last_session.date().isoformat()
    table(period(FUNDS, "2026-08-20", "2026-12-31"), period(["GDX"], "2026-08-20", "2099-12-31"),
          period(FUNDS, "2026-12-18", "2026-12-31"))
    assert last < "2099-12-31"
    line, ends = audit.payout_dates_verdict("2026-12-31", LATE)
    assert ends and "for SPY and the eleven sector funds: from Jan 4" in line and "GDX" not in line


def test_a_company_that_has_announced_one_quarter_is_no_reason_to_fail(table):
    table(period(FUNDS, "2026-08-20", "2027-12-31"), period(["NVDA", "AAPL"], "2026-08-20", "2026-12-31"))
    assert audited("2026-12-31")[0] == 0 and payout_lines(audited("2026-12-31")[1]) == []


@pytest.mark.parametrize("changes", [dict(covered=None), dict(covered=[{}]), dict(records=None), dict(schema="other")])
def test_a_table_that_cannot_be_read_is_said_and_costs_no_audit(table, changes):
    table(**changes)
    code, lines = audited("2026-12-31")
    line, = payout_lines(lines)
    assert code == 0 and "not checked" in line


def test_a_session_from_before_the_table_has_nothing_to_run_out():
    for day in ("2026-01-05", "2026-08-19", "2026-08-20", "2026-11-24"):
        assert audit.payout_dates_verdict(day, LATE) == (None, False)
