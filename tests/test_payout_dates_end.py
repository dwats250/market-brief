"""The daily receipt audit says when the kept payout dates run out (`audit.payout_dates_line`, MI-CHRISTMAS-03).

After the last covered day of `config/ex_dates.json` a page without a payout note says nothing, and no reader or run
would notice. One line from fifteen sessions before. MI-CHRISTMAS-04: it never decides the audit of a session, which is
about that session; on the first session of each week inside the notice, and until the next schedule is entered, the
audit's workflow runs a job of its own that fails, so that the existing failure email goes out while there is time."""

import json
import re
from datetime import datetime, timezone

import exchange_calendars as xcals
import pytest
from test_data_only_recovery import Payloads, payload, zipped
from test_incomplete_session_audit import BENCH
from test_receipt_audit import REPO, FakeGitHub, run_details, woke

from market_brief import audit, cli, ex_dates, payout_coverage
from market_brief.collect import ALPACA_UNIVERSE
from market_brief.glance import CODES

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


def test_the_funds_are_those_whose_issuers_publish_a_year_ahead():
    spans = json.loads(ex_dates.CONFIG.read_text())["covered"]
    named = {symbol for span in spans for symbol in span["symbols"]}
    assert payout_coverage.YEAR_AHEAD - set(CODES) == {symbol for symbol in named if not ex_dates._share(symbol)}
    assert payout_coverage.YEAR_AHEAD <= {*ALPACA_UNIVERSE, *CODES} and "QQQ" not in payout_coverage.YEAR_AHEAD


def test_the_line_begins_fifteen_sessions_before_the_end(table):
    table(period(FUNDS, "2026-08-20", "2026-12-31"))
    window = sessions("2026-12-09", "2026-12-31")
    assert len(window) == audit.PAYOUT_NOTICE + 1
    for day in sessions("2026-08-20", "2027-01-15"):
        line = audit.payout_dates_line(day, LATE)
        if day < window[0]:
            assert line is None
        else:
            assert line.startswith(f"PAYOUT DATES / {day} / {'end' if day <= window[-1] else 'ended'} Dec 31, 2026 for "
                                   "GDX, SPY and the eleven sector funds: from Jan 4 their payouts are unknown")


def test_no_session_fails_for_the_payout_dates(table):
    """Dec 31 2026 with nine good pages is a good day: its audit passed or failed on the calendar of the next year."""
    table(period(FUNDS, "2026-08-20", "2026-12-31"))
    for day in ("2026-12-08", "2026-12-09", "2026-12-24", "2026-12-30", "2026-12-31", "2027-01-04"):
        code, lines = audited(day)
        assert (code, len(payout_lines(lines))) == (0, 0 if day == "2026-12-08" else 1), day
        assert lines[0].startswith("AUDIT / ")
    assert not hasattr(audit, "PAYOUT_DATES_END") and 8 not in audit.VERDICT_CODES


def test_another_fault_keeps_its_own_code_and_headline(table):
    table(period(FUNDS, "2026-08-20", "2026-12-31"))
    code, lines = audited("2026-12-31", skip=("HOURLY_1100",))
    assert code == 1 and lines[0].startswith("MISSED /") and len(payout_lines(lines)) == 1
    code, lines = audited("2026-12-31", conclusion="failure")
    assert code == audit.INCOMPLETE_SESSION and lines[0].startswith("INCOMPLETE SESSION /")
    code, lines = audited("2026-12-31", read=False)  # "this exit 0 is not a pass"
    assert code == 0 and lines[0].startswith("NOT AUDITED /") and len(payout_lines(lines)) == 1


def test_the_email_is_due_each_week_from_well_before_the_end_until_the_schedule_is_entered(table):
    year = period(FUNDS, "2026-08-20", "2026-12-31")
    table(year)
    due = [day for day in sessions("2026-11-02", "2027-01-29") if audit.upkeep_due(day, LATE)]
    assert due == ["2026-12-14", "2026-12-21", "2026-12-28", "2027-01-04", "2027-01-11", "2027-01-19", "2027-01-25"]
    table(year, period(FUNDS, "2027-01-04", "2027-12-31", added="2027-01-06T00:00:00+00:00"))
    early = datetime(2027, 1, 4, 23, 30, tzinfo=timezone.utc)
    assert audit.upkeep_due("2027-01-04", early) and not audit.upkeep_due("2027-01-11", LATE)


def test_as_committed_the_year_end_is_told_before_it_comes():
    now = datetime(2026, 12, 28, 23, 30, tzinfo=timezone.utc)
    if payout_coverage.ends("2026-12-28", now)["XLK"] != "2026-12-31":
        pytest.skip("the next schedule is entered")
    said = audit.upkeep_due("2026-12-28", now)  # GDX's issuer may publish, and be entered, before the other one
    assert "Dec 31, 2026 for " in said and "the eleven sector funds" in said


def test_the_next_schedule_ends_the_warning(table):
    year = period(FUNDS, "2026-08-20", "2026-12-31")
    table(year, period(FUNDS, "2027-01-04", "2027-12-31"))  # no session lies between the two
    assert payout_lines(audited("2026-12-31")[1]) == []
    table(year, period(FUNDS, "2027-01-05", "2027-12-31"))  # one session is held by neither
    assert len(payout_lines(audited("2026-12-31")[1])) == 1
    table(year, period(FUNDS, "2027-01-04", "2027-12-31", added="2027-06-02T00:00:00+00:00"))  # not added yet
    assert len(payout_lines(audited("2026-12-31")[1])) == 1


def test_a_fund_that_ran_out_does_not_hide_the_next_end(table):
    table(period(FUNDS, "2026-08-20", "2026-12-31"), period(["SPY"], "2026-08-20", "2027-03-18"))
    line = audit.payout_dates_line("2026-12-31", LATE)
    assert "for GDX and the eleven sector funds: from Jan 4" in line and "SPY" not in line
    line = audit.payout_dates_line("2027-03-18", LATE)
    assert "ended Dec 31, 2026 for GDX and the eleven sector funds" in line
    assert "end Mar 18, 2027 for SPY: from Mar 19" in line


def test_a_period_to_the_end_of_next_year_does_not_stop_the_warning(table):
    """The calendar ends a year from today. A fund held to a later day must not cost the other funds their line."""
    last = xcals.get_calendar("XNYS").last_session.date().isoformat()
    table(period(FUNDS, "2026-08-20", "2026-12-31"), period(["GDX"], "2026-08-20", "2099-12-31"),
          period(FUNDS, "2026-12-18", "2026-12-31"))
    assert last < "2099-12-31"
    line = audit.payout_dates_line("2026-12-31", LATE)
    assert "for SPY and the eleven sector funds: from Jan 4" in line and "GDX" not in line


def test_a_company_that_has_announced_one_quarter_is_no_reason_to_warn(table):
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
        assert audit.payout_dates_line(day, LATE) is None and audit.upkeep_due(day, LATE) is None


# --- the command and the workflow ------------------------------------------------------------------------------------

def outputs(monkeypatch, tmp_path, code, lines, due):
    path = tmp_path / "out"
    path.write_text("")
    monkeypatch.setenv("GITHUB_OUTPUT", str(path))
    monkeypatch.setattr(cli.receipt_audit, "audit", lambda *a, **k: (code, lines))
    monkeypatch.setattr(cli.receipt_audit, "upkeep_due", lambda *a: due)
    args = type("Args", (), dict(repository=REPO, date="2026-12-28", branch="main", once=False))
    return cli.audit_receipts(args), path.read_text()


def test_the_command_hands_the_warning_to_the_workflow_and_keeps_its_own_verdict(monkeypatch, tmp_path):
    said = "PAYOUT DATES / 2026-12-28 / end Dec 31, 2026"
    good = ["AUDIT / 2026-12-28 / all 9 checkpoints left a receipt"]
    assert outputs(monkeypatch, tmp_path, 0, good, said) == (0, f"verdict=0\nupkeep={said}\n")
    assert outputs(monkeypatch, tmp_path, 0, good, None) == (0, "verdict=0\n")
    assert outputs(monkeypatch, tmp_path, 7, ["INCOMPLETE SESSION / x"], said) == (7, f"verdict=7\nupkeep={said}\n")
    assert outputs(monkeypatch, tmp_path, 0, ["NOT AUDITED / x"], said) == (0, "")
    assert "\n" not in outputs(monkeypatch, tmp_path, 0, good, "one\ntwo")[1].split("upkeep=")[1].rstrip("\n")


def test_the_warning_is_an_annotation_too_that_the_outside_watch_can_read(monkeypatch, tmp_path, capsys):
    """That watch may read this repository's annotations and not its logs, and knows this headline."""
    good = ["AUDIT / 2026-12-28 / all 9 checkpoints left a receipt"]
    said = "PAYOUT DATES / 2026-12-28 / end Dec 31, 2026 for GDX. Enter the next schedule (docs/payout-schedule.md)"
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert outputs(monkeypatch, tmp_path, 0, good, said)[0] == 0
    line, = [line for line in capsys.readouterr().out.splitlines() if line.startswith("::")]
    assert line.startswith("::warning title=Market Brief upkeep::PAYOUT DATES END / 2026-12-28 / end Dec 31, 2026")
    outputs(monkeypatch, tmp_path, 0, good, None), outputs(monkeypatch, tmp_path, 0, ["NOT AUDITED / x"], said)
    monkeypatch.delenv("GITHUB_ACTIONS")
    outputs(monkeypatch, tmp_path, 0, good, said)
    assert "::" not in capsys.readouterr().out


def test_the_workflow_sends_the_email_from_a_job_of_its_own():
    text = (ex_dates.ROOT / ".github/workflows/receipt-audit.yml").read_text()
    audit_job, upkeep = text.split("\n  upkeep:\n")
    assert "upkeep: ${{ steps.audit.outputs.upkeep }}" in audit_job and "outputs:" in audit_job
    assert "needs: audit" in upkeep and "needs.audit.outputs.upkeep != ''" in upkeep and "!cancelled()" in upkeep
    assert "name: Not a fault of this session" in upkeep and "exit 1" in upkeep
    # The line comes from a file of the repository, but it is still passed as data, never pasted into the script.
    assert re.search(r"UPKEEP: \$\{\{ needs\.audit\.outputs\.upkeep \}\}", upkeep) and 'echo "$UPKEEP"' in upkeep
    assert "uses:" not in upkeep and "GH_TOKEN" not in upkeep and "permissions: {}" in upkeep
