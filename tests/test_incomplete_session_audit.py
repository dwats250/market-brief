"""MI-FOUNDATION-02 DB-02: the receipt audit never passes an incomplete session.

Before this, with every receipt present, the audit exited 0 for a session with 8 of 9 pages (a red run that pushed
nothing, a page committed but superseded before deployment), for a rejected OPEN_30M or PREMARKET analysis whose page
was data only or degraded, and it had no view of the benchmarks or of a recorded delivery failure. Now the `SESSION /`
line counts the session as N of M checkpoints complete, keeps a page, an accepted analysis, a retained run and a
delivery as four facts, names every shortfall with its own reason, and any shortfall fails the audit with exit 7
unless a higher-precedence verdict already fails it. Seeded negative cases, each alone and all together.

MI-FOUNDATION-02-R1 (Astra's DB-02 probes): the audit judges each benchmark print itself from the versioned record's
facts (status, finite value, source and receipt time in order, on the session date, inside the regular session), a
receipt that declares the record's version must carry a valid record, a legacy session's benchmark fact is unknown
(neither complete nor failed), and paths that audit nothing say `NOT AUDITED`.
"""

import json
from datetime import datetime, timezone

import pytest
from test_data_only_recovery import Payloads, payload, zipped
from test_receipt_audit import FakeGitHub, run_details, utc, woke
from test_sustained_failure_audit import DAY, World, headline

from market_brief import audit, receipts

V = receipts.BENCHMARK_RECORD_VERSION
DECLARED = {receipts.BENCHMARK_DECLARATION: V}


def valid(at=f"{DAY}T16:00:01Z", status="AVAILABLE", value=0.42, received=None):
    return dict(status=status, value=value, observed_at=at, received_at=received or at)


CURRENT = valid()
NOTHING = dict(status=None, value=None, observed_at=None, received_at=None)
BENCH = dict(DECLARED, benchmarks=dict(version=V, SPY=CURRENT, QQQ=CURRENT))
NO_SPY = dict(DECLARED, benchmarks=dict(version=V, SPY=NOTHING, QQQ=CURRENT))
STALE_QQQ = dict(DECLARED, benchmarks=dict(version=V, SPY=NOTHING, QQQ=valid(f"{DAY}T14:31:49Z", "STALE")))
NO_SPY_REASON = ("no valid SPY print collected at the checkpoint (no status, no finite value, no source time, no "
                 "receipt time)")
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
    assert "valid current SPY and QQQ collected at 8 of 8 regular-hours checkpoints" in line
    assert "(premarket exempt; collected at the checkpoint, not proof that the page displayed them)" in line
    assert "delivery not checked by this audit" in line and "SHORTFALLS" not in line
    assert not any("delivered" in text for text in lines)
    assert "delivery not checked (receipt: pending)" in next(t for t in lines if t.startswith("  OPEN_30M:"))


def test_a_legacy_session_is_unknown_never_complete_and_never_failed():
    """Astra: the original December 16 and 17 receipts gave "1/9 complete, exit 0", read as success. A legacy session
    (no receipt declares the record) now says its completeness is not established, under its own headline. Exit 0 is
    kept deliberately: a red run for every session before the record would read as failed."""
    world = World()
    world.day()  # receipts written before the record existed
    code, lines = world.audit()
    assert code == 0 and headline(lines, "INCOMPLETE SESSION") is None
    assert lines[0] == (f"LEGACY SESSION / {DAY} / completeness not established: the benchmark fact is UNKNOWN at 8 "
                        "regular-hours checkpoints (receipts written before the benchmark record existed; unknown is "
                        "neither complete nor failed); pages, analyses and retained runs are judged on their own; an "
                        "exit 0 from this audit does not certify this session")
    line = session_line(lines)
    assert line.startswith(f"SESSION / {DAY} / 1 of 9 checkpoints complete; completeness not established for 8 more "
                           "(no other shortfall, benchmark fact UNKNOWN: legacy receipts)")
    assert ("valid current SPY and QQQ collected at 0 of 8 regular-hours checkpoints; UNKNOWN at 8 (legacy receipts, "
            "written before the benchmark record existed: neither present nor absent)") in line
    assert "pages: 9 of 9 published" in line and "analyses: 2 of 2 accepted" in line and "runs: 9 of 9 retained" in line
    assert "9 of 9 checkpoints complete" not in line and "SHORTFALLS" not in line
    assert "benchmarks UNKNOWN (legacy receipt" in next(t for t in lines if t.startswith("  OPEN_1M:"))


def test_a_legacy_session_still_fails_on_its_other_three_facts():
    world = World()
    world.day(dict(OPEN_30M=DATA_ONLY, HOURLY_1500=dict(evidence="not_preserved")))
    code, lines = world.audit()
    assert code == 7 and headline(lines, "LEGACY SESSION") is not None
    assert shortfalls(lines) == ("OPEN_30M: analysis rejected (the page is data only); "
                                 "HOURLY_1500: run not retained (evidence not preserved)")
    line = session_line(lines)
    assert "analyses: 1 of 2 accepted" in line and "runs: 8 of 9 retained" in line and "UNKNOWN at 8" in line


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
    bench = dict(DECLARED, benchmarks=dict(version=V, SPY=valid(f"{early}T17:30:00Z"),
                                           QQQ=valid(f"{early}T17:59:30Z", "PROVISIONAL")))
    for index, checkpoint in enumerate(expected):
        run_id = 7000 + index
        artifact = woke(early, checkpoint, run_id)
        artifact["id"] = run_id
        artifacts.append(artifact)
        change = {**bench, **(RED_PUSH if checkpoint == "HOURLY_1200" else {})}
        archives[run_id] = zipped(dict(payload(checkpoint, run_id, **change), session_date=early))
        runs[run_id] = run_details(run_id, conclusion="failure" if checkpoint == "HOURLY_1200" else "success")
    code, lines = audit.audit(now, FakeGitHub(artifacts, runs), "owner/repo", gh_bytes=Payloads(archives))
    assert code == 7 and session_line(lines).startswith(f"SESSION / {early} / 5 of 6 checkpoints complete")
    assert "pages: 5 of 6 published" in session_line(lines) and shortfalls(lines).startswith("HOURLY_1200: page not")
    # The same day complete passes, out of six, not nine.
    archives[7004] = zipped(dict(payload("HOURLY_1200", 7004, **bench), session_date=early))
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
    assert shortfalls(lines) == f"HOURLY_1400: {NO_SPY_REASON}"
    assert "valid current SPY and QQQ collected at 7 of 8 regular-hours checkpoints" in session_line(lines)
    assert ("benchmarks collected: SPY not valid (no status, no finite value, no source time, no receipt time), "
            "QQQ valid (AVAILABLE)") in next(t for t in lines if t.startswith("  HOURLY_1400:"))


def test_premarket_without_a_current_etf_print_is_not_a_shortfall():
    """2026-12-17 09:02 ET: no SPY row and a STALE QQQ row. Routine before the open on this feed."""
    world = World()
    world.day(recorded(dict(PREMARKET=STALE_QQQ)))
    code, lines = world.audit()
    assert code == 0 and "9 of 9 checkpoints complete" in session_line(lines)
    assert "QQQ not valid (status STALE)" in next(t for t in lines if t.startswith("  PREMARKET:"))


def test_open_1m_without_both_benchmarks_names_both():
    world = World()
    world.day(recorded(dict(OPEN_1M=STALE_QQQ)))
    code, lines = world.audit()
    assert code == 7 and shortfalls(lines) == (f"OPEN_1M: {NO_SPY_REASON}, no valid QQQ print collected at the "
                                               "checkpoint (status STALE)")


def test_an_unreadable_benchmark_record_is_a_shortfall_and_stays_in_the_denominator():
    """Review B1: the receipt carries a record, but it says the evidence could not be read. That is a shortfall."""
    world = World()
    world.day(recorded(dict(HOURLY_1200=dict(benchmarks=dict(version=V, error="evidence unreadable")))))
    code, lines = world.audit()
    assert code == 7
    line = session_line(lines)
    assert "8 of 9 checkpoints complete" in line and "collected at 7 of 8 regular-hours checkpoints" in line
    assert "UNKNOWN" not in line.split("benchmarks: ", 1)[1].split(" (premarket exempt;")[0]
    assert shortfalls(lines) == "HOURLY_1200: benchmark record unreadable (evidence unreadable)"
    assert "benchmarks unreadable (evidence unreadable)" in next(t for t in lines if t.startswith("  HOURLY_1200:"))


@pytest.mark.parametrize("record", ["garbage", ["SPY"], dict(version=V, error="boom", SPY=CURRENT, QQQ=CURRENT),
                                    dict(version=1, SPY=dict(current=True), QQQ=dict(current=True)),
                                    dict(SPY=CURRENT, QQQ=CURRENT)])
def test_any_benchmark_record_that_cannot_be_read_is_a_shortfall(record):
    world = World()
    world.day(recorded(dict(HOURLY_1200=dict(benchmarks=record))))
    code, lines = world.audit()
    assert code == 7 and shortfalls(lines).startswith("HOURLY_1200: benchmark record unreadable")
    assert "collected at 7 of 8 regular-hours checkpoints" in session_line(lines)


def test_an_unreadable_record_before_the_open_stays_exempt():
    world = World()
    world.day(recorded(dict(PREMARKET=dict(benchmarks=dict(version=V, error="evidence unreadable")))))
    code, lines = world.audit()
    assert code == 0 and "9 of 9 checkpoints complete" in session_line(lines)


def test_a_partial_record_never_hides_a_recorded_absence():
    """Review B2: SPY recorded empty, QQQ missing. Each symbol is judged; neither makes the record unknown."""
    world = World()
    world.day(recorded(dict(HOURLY_1200=dict(benchmarks=dict(version=V, SPY=NOTHING)))))
    code, lines = world.audit()
    assert code == 7
    assert shortfalls(lines) == (f"HOURLY_1200: {NO_SPY_REASON}, "
                                 "no valid QQQ print collected at the checkpoint (not recorded)")
    line = session_line(lines)
    assert "8 of 9 checkpoints complete" in line and "collected at 7 of 8 regular-hours checkpoints" in line
    assert "QQQ not valid (not recorded)" in next(t for t in lines if t.startswith("  HOURLY_1200:"))


def test_a_required_symbol_missing_from_a_present_record_is_a_shortfall():
    world = World()
    world.day(recorded(dict(HOURLY_1500=dict(benchmarks=dict(version=V, SPY=CURRENT)))))
    code, lines = world.audit()
    assert code == 7
    assert shortfalls(lines) == "HOURLY_1500: no valid QQQ print collected at the checkpoint (not recorded)"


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
                                 f"HOURLY_1400: {NO_SPY_REASON}")
    line = session_line(lines)
    for part in ("5 of 9 checkpoints complete", "pages: 8 of 9", "analyses: 1 of 2", "runs: 9 of 9",
                 "at 6 of 7 regular-hours checkpoints", "delivery: 1 recorded failure"):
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
    assert code == 0 and session_line(lines).startswith(f"SESSION / {DAY} / NOT AUDITED: receipt payloads not read")
    assert lines[0] == (f"NOT AUDITED / {DAY} / session completeness not audited: receipt payloads not read, so pages, "
                        "analyses, runs and benchmarks were not checked (wakes only); this exit 0 is not a pass")


def test_an_explicit_date_before_its_close_is_not_audited_and_says_so():
    code, lines = audit.audit(datetime(2026, 11, 24, 20, 0, tzinfo=timezone.utc), FakeGitHub([], fail=True),
                              "owner/repo", session_date=DAY, gh_bytes=Payloads({}))
    assert code == 0 and lines == [f"NOT AUDITED / {DAY} / not auditable before 2026-11-24T22:01:00+00:00: nothing "
                                   "was checked; this exit 0 is not a pass"]


# --- the receipt records the benchmark prints ------------------------------------------------------------------------

def write_run(tmp_path, observations, session="2026-11-24", checkpoint="HOURLY_1100"):
    folder = tmp_path / "runs" / session / f"live-{checkpoint.lower()}-160100-abcd1234"
    folder.mkdir(parents=True)
    (folder / "metadata.json").write_text(json.dumps(dict(validation="PASS", published=True, kind="refresh")))
    if observations is not None:
        (folder / "evidence.json").write_text(json.dumps(dict(observations=observations)))
    return folder


def row(symbol, status, frequency="intraday", value=0.25):
    return dict(id=f"{symbol}-{frequency}", topic=symbol, frequency=frequency, status=status, value=value,
                observed_at="2026-11-24T16:00:59Z", retrieved_at="2026-11-24T16:01:02Z")


def test_benchmark_prints_records_the_facts_the_audit_judges(tmp_path):
    folder = write_run(tmp_path, [row("SPY", "AVAILABLE"), row("QQQ", "STALE"), row("SPY", "AVAILABLE", "daily")])
    record = receipts.benchmark_prints(folder)
    assert record["version"] == V == 2
    assert record["SPY"] == dict(status="AVAILABLE", value=0.25, observed_at="2026-11-24T16:00:59Z",
                                 received_at="2026-11-24T16:01:02Z")
    assert record["QQQ"]["status"] == "STALE" and "current" not in record["QQQ"]
    assert receipts.benchmark_prints(write_run(tmp_path, [], checkpoint="OPEN_1M"))["SPY"] == NOTHING
    assert receipts.benchmark_prints(write_run(tmp_path, None, checkpoint="CLOSE_1M")) == dict(
        version=V, error="evidence unreadable")
    assert receipts.benchmark_prints(None) is None


@pytest.mark.parametrize("value", [None, float("nan"), float("inf"), True, "1.0"])
def test_benchmark_prints_never_records_a_value_that_is_not_a_finite_number(tmp_path, value):
    record = receipts.benchmark_prints(write_run(tmp_path, [row("SPY", "AVAILABLE", value=value)]))
    assert record["SPY"]["value"] is None


def test_build_receipt_declares_the_record_version_on_every_receipt(tmp_path):
    now = datetime(2026, 11, 24, 16, 2, tzinfo=timezone.utc)
    env = dict(RECEIPT_CHECKPOINT="HOURLY_1100", GITHUB_RUN_ID="1", GITHUB_RUN_ATTEMPT="1")
    bare = receipts.build_receipt(env, tmp_path, now)
    assert "benchmarks" not in bare and bare[receipts.BENCHMARK_DECLARATION] == V
    write_run(tmp_path, [row("SPY", "AVAILABLE"), row("QQQ", "AVAILABLE")])
    built = receipts.build_receipt(env, tmp_path, now)
    assert built["benchmarks"]["SPY"]["value"] == 0.25 and built[receipts.BENCHMARK_DECLARATION] == V
    assert built["schema_version"] == receipts.RECEIPT_SCHEMA == "market-brief.receipt.v2"


# --- MI-FOUNDATION-02-R1: Astra's DB-02 probes, each failing before this change ---------------------------------------

def test_available_rows_with_null_values_and_no_clocks_are_not_prints(tmp_path):
    """Astra: AVAILABLE observations with null values and no clocks yielded 9 of 9 through `benchmark_prints`."""
    hollow = [dict(id=f"{s}-intraday", frequency="intraday", status="AVAILABLE", value=None) for s in ("SPY", "QQQ")]
    record = receipts.benchmark_prints(write_run(tmp_path, hollow))
    world = World()
    world.day(recorded({c: dict(benchmarks=record) for c in audit.CHECKPOINTS}))
    code, lines = world.audit()
    assert code == 7
    line = session_line(lines)
    assert line.startswith(f"SESSION / {DAY} / 1 of 9 checkpoints complete")
    assert "valid current SPY and QQQ collected at 0 of 8 regular-hours checkpoints" in line
    assert ("OPEN_1M: no valid SPY print collected at the checkpoint (no finite value, no source time, no receipt "
            "time)") in shortfalls(lines)


@pytest.mark.parametrize(("entry", "problem"), [
    (valid(status="BACKGROUND"), "status BACKGROUND"),
    (valid(status="STALE"), "status STALE"),
    (valid(value=float("nan")), "no finite value"),
    (valid(value=True), "no finite value"),
    (valid(value="0.4"), "no finite value"),
    (dict(valid(), observed_at=None), "no source time"),
    (dict(valid(), received_at="yesterday"), "no receipt time"),
    (dict(valid(), observed_at="2026-11-24T16:00:01"), "no source time"),  # no zone: not a time
    (valid(received=f"{DAY}T16:00:00Z"), "source time after receipt time"),
    (valid(at="2026-11-23T20:59:00Z"), "source time not on the session date"),
    (valid(at=f"{DAY}T14:29:59Z"), "source time outside the regular session"),
    (valid(at=f"{DAY}T21:00:30Z"), "source time outside the regular session"),
])
def test_each_fact_of_a_print_is_checked(entry, problem):
    world = World()
    world.day(recorded(dict(HOURLY_1100=dict(benchmarks=dict(version=V, SPY=entry, QQQ=CURRENT)))))
    code, lines = world.audit()
    assert code == 7 and shortfalls(lines) == f"HOURLY_1100: no valid SPY print collected at the checkpoint ({problem})"


def test_a_receipt_time_after_the_receipt_was_written_is_not_a_print():
    world = World()
    world.day(recorded(dict(HOURLY_1100=dict(receipt_at=f"{DAY}T16:00:00+00:00"))))
    code, lines = world.audit()
    assert code == 7 and "receipt time after the receipt was written" in shortfalls(lines)


@pytest.mark.parametrize("status", ["AVAILABLE", "DELAYED", "PROVISIONAL"])
def test_live_delayed_and_near_close_provisional_prints_count(status):
    world = World()
    world.day(recorded(dict(CLOSE_1M=dict(benchmarks=dict(version=V, SPY=valid(f"{DAY}T20:59:58Z", status),
                                                          QQQ=valid(f"{DAY}T21:00:00Z", status))))))
    code, lines = world.audit()
    assert code == 0 and "9 of 9 checkpoints complete" in session_line(lines)


@pytest.mark.parametrize("change", [dict(benchmarks=None), dict(benchmarks="drop")])
def test_a_declaring_receipt_with_a_null_or_missing_record_is_a_shortfall(change):
    """Astra: a null benchmark record on one regular checkpoint yielded 8 of 9, exit 0."""
    world = World()
    world.day(recorded(dict(HOURLY_1200=change)))
    if change["benchmarks"] == "drop":
        run_id = next(a["workflow_run"]["id"] for a in world.artifacts if "HOURLY_1200" in a["name"])
        value = dict(payload("HOURLY_1200", run_id, **DECLARED), session_date=DAY)
        assert "benchmarks" not in value
        world.archives[run_id] = zipped(value)
    code, lines = world.audit()
    assert code == 7 and headline(lines, "LEGACY SESSION") is None
    assert "8 of 9 checkpoints complete" in session_line(lines)
    assert shortfalls(lines) == f"HOURLY_1200: benchmark record missing (required from record version {V} on)"


def test_a_session_mixing_declaring_receipts_with_missing_records_fails():
    """Prospective from the first declaring receipt: older-format receipts beside it are not legacy."""
    world = World()
    world.day(dict(HOURLY_1500=BENCH))
    code, lines = world.audit()
    assert code == 7 and headline(lines, "LEGACY SESSION") is None
    assert "valid current SPY and QQQ collected at 1 of 8 regular-hours checkpoints" in session_line(lines)
    assert "UNKNOWN" not in session_line(lines)
    assert shortfalls(lines).count("benchmark record missing") == 7


def test_a_declaration_in_the_previous_session_makes_the_record_required_today():
    world = World()
    world.previous(premarket=DECLARED, opening=DECLARED)
    world.day()
    code, lines = world.audit()
    assert code == 7 and headline(lines, "LEGACY SESSION") is None
    assert shortfalls(lines).count("benchmark record missing") == 8


@pytest.mark.parametrize(("value", "declares"), [(V, True), (V + 1, True), (1, False), (str(V), False),
                                                 (True, False), (None, False)])
def test_only_a_whole_version_number_declares(value, declares):
    assert audit.declares({receipts.BENCHMARK_DECLARATION: value}) is declares


def test_the_benchmark_fact_is_collection_never_display():
    """Evidence presence does not prove page display: the wording says collected, never shown or displayed."""
    world = World()
    world.day(recorded())
    _, lines = world.audit()
    text = " ".join(lines)
    assert "collected at the checkpoint, not proof that the page displayed them" in session_line(lines)
    for claim in ("shown on the page", "on a regular-hours page", "print on the page", "current print on"):
        assert claim not in text


def test_the_incomplete_session_code_is_distinct_and_ranks_last():
    codes = [1, 2, audit.SILENT_FAILURE, audit.SYNTHESIS_FAILURE, audit.SOURCE_FAILURE, audit.ARCHIVE_FAILURE,
             audit.INCOMPLETE_SESSION]
    assert len(set(codes)) == len(codes) and audit.INCOMPLETE_SESSION == 7
