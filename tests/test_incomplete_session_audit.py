"""MI-FOUNDATION-02 DB-02: the receipt audit never passes an incomplete session.

Before this, with every receipt present, the audit exited 0 for a session with 8 of 9 pages (a red run that pushed
nothing, a page committed but superseded before deployment), for a rejected OPEN_30M or PREMARKET analysis whose page
was data only or degraded, and it had no view of the benchmarks or of a recorded delivery failure. Now the `SESSION /`
line counts the session as N of M checkpoints complete, keeps a page, an accepted analysis, a retained run and a
delivery as four facts, names every shortfall with its own reason, and any shortfall fails the audit with exit 7
unless a higher-precedence verdict already fails it. Seeded negative cases, each alone and all together.
"""

import json
from datetime import datetime, timezone

import pytest
from test_data_only_recovery import Payloads, payload, zipped
from test_receipt_audit import FakeGitHub, run_details, utc, woke
from test_sustained_failure_audit import DAY, World, headline

from market_brief import audit, receipts

CURRENT = dict(current=True, status="AVAILABLE", observed_at="2026-11-24T15:00:01Z")
BENCH = dict(benchmarks=dict(version=1, SPY=CURRENT, QQQ=CURRENT))
NO_SPY = dict(benchmarks=dict(version=1, SPY=dict(current=False, status=None, observed_at=None), QQQ=CURRENT))
STALE_QQQ = dict(benchmarks=dict(version=1, SPY=dict(current=False, status=None, observed_at=None),
                                 QQQ=dict(current=False, status="STALE", observed_at="2026-11-24T14:31:49Z")))
RED_PUSH = dict(outcome="push_failed", page="not_published", deployed=False, delivery="none")
DATA_ONLY = dict(outcome="published_data_only", page="published_data_only", synthesis=dict(status="rejected", calls=1))
DEGRADED = dict(outcome="published_degraded", page="published", synthesis=dict(status="rejected_degraded", calls=1))


def recorded(changes=None, checkpoints=audit.CHECKPOINTS):
    """Every checkpoint's receipt records current benchmarks, merged with the per-checkpoint changes."""
    changes = changes or {}
    return {c: {**BENCH, "delivery": "pending", **changes.get(c, {})} for c in checkpoints}


def session_line(lines):
    return next(text for text in lines if text.startswith("SESSION /"))


def shortfalls(lines):
    return session_line(lines).split("SHORTFALLS: ", 1)[1] if "SHORTFALLS: " in session_line(lines) else ""


# --- a complete session -----------------------------------------------------------------------------------------------

def test_a_complete_session_passes_and_says_nine_of_nine_without_claiming_delivery():
    world = World()
    world.day(recorded())
    code, lines = world.audit()
    assert code == 0 and headline(lines, "INCOMPLETE SESSION") is None
    line = session_line(lines)
    assert line.startswith(f"SESSION / {DAY} / 9 of 9 checkpoints complete")
    assert "pages: 9 of 9 published" in line and "analyses: 2 of 2 accepted" in line and "runs: 9 of 9 retained" in line
    assert "current SPY and QQQ at 8 of 8 regular-hours pages" in line and "premarket exempt" in line
    assert "delivery not checked by this audit" in line and "SHORTFALLS" not in line
    assert not any("delivered" in text for text in lines)
    assert "delivery not checked (receipt: pending)" in next(t for t in lines if t.startswith("  OPEN_30M:"))


def test_receipts_without_a_benchmark_record_are_not_checked_never_counted_as_present_or_complete():
    world = World()
    world.day()  # receipts written before the record existed
    code, lines = world.audit()
    assert code == 0, "a receipt with no benchmark record at all is not checked, not a shortfall"
    line = session_line(lines)
    assert line.startswith(f"SESSION / {DAY} / 1 of 9 checkpoints complete; 8 more with no shortfall found but "
                           "benchmarks not checked")
    assert ("current SPY and QQQ at 0 of 8 regular-hours pages; not checked at 8 (receipts written before the "
            "benchmark record existed)") in line
    assert "9 of 9 checkpoints complete" not in line
    assert "benchmarks not checked (no record in this receipt)" in next(t for t in lines if t.startswith("  OPEN_1M:"))


# --- case 1: one page missing --------------------------------------------------------------------------------------

@pytest.mark.parametrize(("checkpoint", "change", "conclusion", "reason"), [
    ("HOURLY_1300", RED_PUSH, "failure", "HOURLY_1300: page not published (push failed, run concluded failure)"),
    ("CLOSE_1M", dict(outcome="not_deployed", page="published", deployed=False, delivery="none"), "success",
     "CLOSE_1M: page committed but never deployed (a newer page was already live)"),
    ("CLOSE_1M", dict(outcome="recorded_without_page", page="not_published", deployed=False), "success",
     "CLOSE_1M: no page (the close was recorded without one)"),
    ("HOURLY_1100", dict(outcome="deploy_failed", page="not_published", deployed=False, delivery="none",
                         steps=dict(deploy="failure")), "failure",
     "HOURLY_1100: page not published (deploy failed, run concluded failure), delivery failed (the Pages deployment "
     "failed)"),
])
def test_eight_of_nine_pages_is_incomplete_with_its_own_reason(checkpoint, change, conclusion, reason):
    world = World()
    world.day(recorded({checkpoint: change}), conclusions={checkpoint: conclusion})
    code, lines = world.audit()
    assert code == audit.INCOMPLETE_SESSION == 7
    assert headline(lines, "INCOMPLETE SESSION").startswith(f"INCOMPLETE SESSION / {DAY} / 8 of 9 checkpoints complete")
    assert "pages: 8 of 9 published" in session_line(lines)
    assert shortfalls(lines) == reason


def test_an_early_close_counts_against_its_own_six_checkpoints():
    early, now = "2026-11-27", utc("2026-11-27T18:30:00-05:00")
    expected = ["PREMARKET", "OPEN_1M", "OPEN_30M", "HOURLY_1100", "HOURLY_1200", "CLOSE_1M"]
    artifacts, archives, runs = [], {}, {}
    for index, checkpoint in enumerate(expected):
        run_id = 7000 + index
        artifact = woke(early, checkpoint, run_id)
        artifact["id"] = run_id
        artifacts.append(artifact)
        change = {**BENCH, **(RED_PUSH if checkpoint == "HOURLY_1200" else {})}
        archives[run_id] = zipped(dict(payload(checkpoint, run_id, **change), session_date=early))
        runs[run_id] = run_details(run_id, conclusion="failure" if checkpoint == "HOURLY_1200" else "success")
    code, lines = audit.audit(now, FakeGitHub(artifacts, runs), "owner/repo", gh_bytes=Payloads(archives))
    assert code == 7 and session_line(lines).startswith(f"SESSION / {early} / 5 of 6 checkpoints complete")
    assert "pages: 5 of 6 published" in session_line(lines) and shortfalls(lines).startswith("HOURLY_1200: page not")
    # The same day complete passes, out of six, not nine.
    archives[7004] = zipped(dict(payload("HOURLY_1200", 7004, **BENCH), session_date=early))
    runs[7004] = run_details(7004)
    code, lines = audit.audit(now, FakeGitHub(artifacts, runs), "owner/repo", gh_bytes=Payloads(archives))
    assert code == 0 and "6 of 6 checkpoints complete" in session_line(lines)


def test_a_holiday_audits_nothing_and_passes():
    code, lines = audit.audit(utc("2026-11-26T18:30:00-05:00"), FakeGitHub([], fail=True), "owner/repo",
                              session_date="2026-11-26", gh_bytes=Payloads({}))
    assert code == 0 and "not a trading session" in lines[0]


# --- case 2: a page is not an accepted analysis -------------------------------------------------------------------

@pytest.mark.parametrize(("checkpoint", "change", "reason"), [
    ("OPEN_30M", DATA_ONLY, "OPEN_30M: analysis rejected (the page is data only)"),
    ("OPEN_30M", DEGRADED, "OPEN_30M: analysis rejected (the page fell back to the refresh)"),
    ("PREMARKET", DATA_ONLY, "PREMARKET: analysis rejected (the page is data only)"),
])
def test_a_rejected_analysis_with_a_published_page_is_incomplete(checkpoint, change, reason):
    world = World()
    world.day(recorded({checkpoint: change}))
    code, lines = world.audit()
    assert code == 7 and headline(lines, "SYNTHESIS FAILURE") is None, "one rejection alone is not a sustained one"
    line = session_line(lines)
    assert "8 of 9 checkpoints complete" in line and "pages: 9 of 9 published" in line
    assert "analyses: 1 of 2 accepted" in line and shortfalls(lines) == reason


# --- case 3: a benchmark absent ------------------------------------------------------------------------------------

def test_a_regular_hours_page_without_a_current_spy_print_is_incomplete():
    world = World()
    world.day(recorded(dict(HOURLY_1400=NO_SPY)))
    code, lines = world.audit()
    assert code == 7
    assert shortfalls(lines) == "HOURLY_1400: no current SPY print on a regular-hours page"
    assert "current SPY and QQQ at 7 of 8 regular-hours pages" in session_line(lines)
    assert "benchmarks SPY no current print, QQQ current (AVAILABLE)" in next(
        t for t in lines if t.startswith("  HOURLY_1400:"))


def test_premarket_without_a_current_etf_print_is_not_a_shortfall():
    """2026-12-17 09:02 ET: no SPY row and a STALE QQQ row. Routine before the open on this feed."""
    world = World()
    world.day(recorded(dict(PREMARKET=STALE_QQQ)))
    code, lines = world.audit()
    assert code == 0 and "9 of 9 checkpoints complete" in session_line(lines)
    assert "QQQ no current print (STALE)" in next(t for t in lines if t.startswith("  PREMARKET:"))


def test_open_1m_without_both_benchmarks_names_both():
    world = World()
    world.day(recorded(dict(OPEN_1M=STALE_QQQ)))
    code, lines = world.audit()
    assert code == 7 and shortfalls(lines) == "OPEN_1M: no current SPY or QQQ print on a regular-hours page"


def test_an_unreadable_benchmark_record_is_a_shortfall_and_stays_in_the_denominator():
    """Review B1: the receipt carries a record, but it says the evidence could not be read. That is a shortfall."""
    world = World()
    world.day(recorded(dict(HOURLY_1200=dict(benchmarks=dict(version=1, error="evidence unreadable")))))
    code, lines = world.audit()
    assert code == 7
    line = session_line(lines)
    assert "8 of 9 checkpoints complete" in line and "current SPY and QQQ at 7 of 8 regular-hours pages" in line
    assert "not checked" not in line.split("benchmarks: ", 1)[1].split(" (premarket exempt)")[0]
    assert shortfalls(lines) == "HOURLY_1200: benchmark record unreadable (evidence unreadable)"
    assert "benchmarks unreadable (evidence unreadable)" in next(t for t in lines if t.startswith("  HOURLY_1200:"))


@pytest.mark.parametrize("record", ["garbage", ["SPY"], dict(version=1, error="boom", SPY=CURRENT, QQQ=CURRENT)])
def test_any_benchmark_record_that_cannot_be_read_is_a_shortfall(record):
    world = World()
    world.day(recorded(dict(HOURLY_1200=dict(benchmarks=record))))
    code, lines = world.audit()
    assert code == 7 and shortfalls(lines).startswith("HOURLY_1200: benchmark record unreadable")
    assert "current SPY and QQQ at 7 of 8 regular-hours pages" in session_line(lines)


def test_an_unreadable_record_before_the_open_stays_exempt():
    world = World()
    world.day(recorded(dict(PREMARKET=dict(benchmarks=dict(version=1, error="evidence unreadable")))))
    code, lines = world.audit()
    assert code == 0 and "9 of 9 checkpoints complete" in session_line(lines)


def test_a_partial_record_never_hides_a_recorded_absence():
    """Review B2: SPY recorded not current, QQQ missing. Each symbol is judged; neither makes the record unknown."""
    world = World()
    world.day(recorded(dict(HOURLY_1200=dict(benchmarks=dict(SPY=dict(current=False))))))
    code, lines = world.audit()
    assert code == 7
    assert shortfalls(lines) == ("HOURLY_1200: no current SPY print on a regular-hours page, "
                                 "no QQQ result in the receipt's benchmark record")
    line = session_line(lines)
    assert "8 of 9 checkpoints complete" in line and "current SPY and QQQ at 7 of 8 regular-hours pages" in line
    assert "SPY no current print, QQQ not recorded" in next(t for t in lines if t.startswith("  HOURLY_1200:"))


def test_a_required_symbol_missing_from_a_present_record_is_a_shortfall():
    world = World()
    world.day(recorded(dict(HOURLY_1500=dict(benchmarks=dict(version=1, SPY=CURRENT)))))
    code, lines = world.audit()
    assert code == 7 and shortfalls(lines) == "HOURLY_1500: no QQQ result in the receipt's benchmark record"


# --- case 4: delivery ------------------------------------------------------------------------------------------------

def test_a_failed_delivery_recorded_in_a_receipt_is_incomplete():
    world = World()
    world.day(recorded(dict(HOURLY_1200=dict(delivery="failed"))))
    code, lines = world.audit()
    assert code == 7
    assert shortfalls(lines) == "HOURLY_1200: delivery failed (recorded failed in the receipt)"
    assert "delivery: 1 recorded failure; otherwise delivery not checked by this audit" in session_line(lines)


def test_an_unknown_delivery_value_is_never_read_as_delivered():
    world = World()
    world.day(recorded(dict(HOURLY_1200=dict(delivery="verified"))))
    code, lines = world.audit()
    assert code == 0 and "delivery not checked (receipt: verified)" in next(
        t for t in lines if t.startswith("  HOURLY_1200:"))


# --- the retained run -------------------------------------------------------------------------------------------------

def test_a_run_whose_evidence_was_not_retained_is_incomplete():
    world = World()
    world.day(recorded(dict(HOURLY_1500=dict(evidence="not_preserved"))))
    code, lines = world.audit()
    assert code == 7 and shortfalls(lines) == "HOURLY_1500: run not retained (evidence not preserved)"
    assert "runs: 8 of 9 retained" in session_line(lines)


# --- none masks another -------------------------------------------------------------------------------------------

def test_all_four_cases_together_are_each_reported_separately():
    world = World()
    world.day(recorded(dict(HOURLY_1300=RED_PUSH, OPEN_30M=DATA_ONLY, HOURLY_1400=NO_SPY,
                            HOURLY_1200=dict(delivery="failed"))), conclusions=dict(HOURLY_1300="failure"))
    code, lines = world.audit()
    assert code == 7
    assert shortfalls(lines) == ("OPEN_30M: analysis rejected (the page is data only); "
                                 "HOURLY_1200: delivery failed (recorded failed in the receipt); "
                                 "HOURLY_1300: page not published (push failed, run concluded failure); "
                                 "HOURLY_1400: no current SPY print on a regular-hours page")
    line = session_line(lines)
    for part in ("5 of 9 checkpoints complete", "pages: 8 of 9", "analyses: 1 of 2", "runs: 9 of 9",
                 "at 6 of 7 regular-hours pages", "delivery: 1 recorded failure"):
        assert part in line, part


def test_a_missed_wake_keeps_exit_1_and_still_lists_the_other_shortfalls():
    world = World()
    world.day(recorded(dict(OPEN_30M=DATA_ONLY)), skip=("HOURLY_1500",))
    code, lines = world.audit()
    assert code == 1 and lines[0].startswith("MISSED /") and headline(lines, "INCOMPLETE SESSION") is None
    assert shortfalls(lines) == ("OPEN_30M: analysis rejected (the page is data only); HOURLY_1500: no receipt from "
                                 "its wake (page, analysis, run and delivery unknown)")
    assert "7 of 9 checkpoints complete" in session_line(lines)


def test_a_higher_verdict_keeps_its_code_and_the_incomplete_session_still_has_its_headline():
    world = World()
    world.day(recorded(dict(PREMARKET=DATA_ONLY, OPEN_30M=DEGRADED)))
    code, lines = world.audit()
    assert code == audit.SYNTHESIS_FAILURE
    assert lines[0].startswith("SYNTHESIS FAILURE /") and lines[1].startswith("INCOMPLETE SESSION /")


def test_an_unreadable_receipt_is_a_shortfall_of_its_own():
    world = World()
    world.day(recorded())
    run_id = next(a["workflow_run"]["id"] for a in world.artifacts if "HOURLY_1300" in a["name"])
    world.archives[run_id] = b"corrupt"
    code, lines = world.audit()
    assert code == audit.SILENT_FAILURE
    assert shortfalls(lines) == "HOURLY_1300: receipt unreadable (page, analysis, run and delivery unknown)"


def test_unread_payloads_leave_the_session_unverified_with_the_wake_answer_unchanged():
    world = World()
    world.day(recorded())
    code, lines = audit.audit(datetime(2026, 11, 24, 23, 30, tzinfo=timezone.utc),
                              FakeGitHub(world.artifacts, world.runs), "owner/repo")
    assert code == 0 and session_line(lines).startswith(f"SESSION / {DAY} / UNVERIFIED: receipt payloads not read")


# --- the receipt records the benchmark prints ------------------------------------------------------------------------

def write_run(tmp_path, observations, session="2026-11-24", checkpoint="HOURLY_1100"):
    folder = tmp_path / "runs" / session / f"live-{checkpoint.lower()}-160100-abcd1234"
    folder.mkdir(parents=True)
    (folder / "metadata.json").write_text(json.dumps(dict(validation="PASS", published=True, kind="refresh")))
    if observations is not None:
        (folder / "evidence.json").write_text(json.dumps(dict(observations=observations)))
    return folder


def row(symbol, status, frequency="intraday"):
    return dict(id=f"{symbol}-{frequency}", topic=symbol, frequency=frequency, status=status,
                observed_at="2026-11-24T16:00:59Z")


def test_benchmark_prints_reads_the_runs_own_evidence(tmp_path):
    folder = write_run(tmp_path, [row("SPY", "AVAILABLE"), row("QQQ", "STALE"), row("SPY", "AVAILABLE", "daily")])
    record = receipts.benchmark_prints(folder)
    assert record["version"] == 1
    assert record["SPY"] == dict(current=True, status="AVAILABLE", observed_at="2026-11-24T16:00:59Z")
    assert record["QQQ"]["current"] is False and record["QQQ"]["status"] == "STALE"
    assert receipts.benchmark_prints(write_run(tmp_path, [], checkpoint="OPEN_1M"))["SPY"] == dict(
        current=False, status=None, observed_at=None)
    assert receipts.benchmark_prints(write_run(tmp_path, None, checkpoint="CLOSE_1M")) == dict(
        version=1, error="evidence unreadable")
    assert receipts.benchmark_prints(None) is None


def test_a_delayed_closing_print_is_current_but_never_an_official_close(tmp_path):
    record = receipts.benchmark_prints(write_run(tmp_path, [row("SPY", "DELAYED"), row("QQQ", "DELAYED")]))
    assert record["SPY"]["current"] is True and record["SPY"]["status"] == "DELAYED"


def test_build_receipt_carries_the_record_only_when_the_run_wrote_a_folder(tmp_path):
    now = datetime(2026, 11, 24, 16, 2, tzinfo=timezone.utc)
    env = dict(RECEIPT_CHECKPOINT="HOURLY_1100", GITHUB_RUN_ID="1", GITHUB_RUN_ATTEMPT="1")
    assert "benchmarks" not in receipts.build_receipt(env, tmp_path, now)
    write_run(tmp_path, [row("SPY", "AVAILABLE"), row("QQQ", "AVAILABLE")])
    built = receipts.build_receipt(env, tmp_path, now)
    assert built["benchmarks"]["SPY"]["current"] is True and built["benchmarks"]["QQQ"]["current"] is True
    assert built["schema_version"] == receipts.RECEIPT_SCHEMA == "market-brief.receipt.v2"


def test_the_incomplete_session_code_is_distinct_and_ranks_last():
    codes = [1, 2, audit.SILENT_FAILURE, audit.SYNTHESIS_FAILURE, audit.SOURCE_FAILURE, audit.ARCHIVE_FAILURE,
             audit.INCOMPLETE_SESSION]
    assert len(set(codes)) == len(codes) and audit.INCOMPLETE_SESSION == 7
