"""MI-CONVERGENCE-05 WP1: the archive sweep gives up on one bad older artifact, and says when it took one unchecked.

Before: one undownloadable older receipt made every push report `sweep_incomplete` until it left the 300-artifact
window, so the audit went red on every checkpoint for ten sessions and its headline read as a missing run. Now an
artifact that fails QUARANTINE_AFTER times is recorded in the archive itself (append-only manifest rows, so the count
survives the scratch store every push starts from), skipped by every later push, and reported as quarantined, named,
and apart from a failed push. An artifact GitHub lists without a digest is still accepted, but its row says so and it
is counted and named. Offline: the existing fake GitHub objects and local bare repositories.
"""

import json
from pathlib import Path

import pytest
from test_archive_push import (
    ACCEPTED,
    REAL_GIT,
    SOURCE,
    TUE,
    Actions,
    content_rows,
    full_clone,
    run_folder,
    seeded,
    sweep,
    tool,
)
from test_data_only_recovery import Payloads, day_with_payloads
from test_receipt_audit import EVENING, MON, REPO, FakeGitHub

from market_brief import audit
from market_brief.receipts import PUSH_RESULT_FILE, PUSH_RESULT_SCHEMA, archive_push, push_sweep

pytestmark = pytest.mark.skipif(REAL_GIT is None, reason="git is required")

BAD = f"market-brief-receipt-{TUE}-PREMARKET-500"
BAD_FILE = f"2026-12-09_{BAD}_11.zip"


def bad_actions():
    """One good receipt and one whose bytes never match the digest GitHub lists (a content failure, the only kind that
    can be quarantined)."""
    actions = Actions()
    actions.add(10, f"market-brief-receipt-{TUE}-PREMARKET-499")
    actions.add(11, BAD, digest="sha256:" + "0" * 64)
    return actions


def outage_actions(count=3):
    """Valid receipts whose zip download fails: the listing works, the download endpoint does not."""
    actions = Actions()
    for number in range(count):
        actions.add(30 + number, f"market-brief-receipt-{TUE}-HOURLY_{1100 + number * 100}-{700 + number}")
    saved = dict(actions.blobs)
    actions.blobs.clear()
    actions.saved = saved
    return actions


# --- the sweep on its own --------------------------------------------------------------------------------------------

def test_a_failing_artifact_is_retried_then_quarantined_and_never_downloaded_again(tmp_path):
    actions, store = bad_actions(), tmp_path / "store"
    assert tool.QUARANTINE_AFTER == 3
    for attempt in (1, 2):
        result = sweep(store, actions)
        assert result["unresolved"] == 1 and result["quarantined"] == [] and result["digest_mismatches"] == [BAD_FILE]
    third = sweep(store, actions)
    assert third["quarantined"] == third["newly_quarantined"] == [BAD_FILE] and third["unresolved"] == 0
    asked = [r for r in actions.requests if r.endswith("/11/zip")]
    assert len(asked) == 3
    again = sweep(store, actions)
    assert again["quarantined"] == [BAD_FILE] and again["newly_quarantined"] == [] and again["unresolved"] == 0
    assert again["digest_mismatches"] == [] and again["candidates"] == 0
    assert len([r for r in actions.requests if r.endswith("/11/zip")]) == 3, "no fourth download"
    kinds = sorted(row["kind"] for row in content_rows(store))
    assert kinds == ["receipt", "sweep-attempt", "sweep-attempt", "sweep-attempt", "sweep-quarantine"]
    assert tool.verify(store)["ok"]


def test_the_quarantine_record_names_the_artifact_and_stores_nothing_of_its_bytes(tmp_path):
    actions, store = bad_actions(), tmp_path / "store"
    for _ in range(3):
        sweep(store, actions)
    rows = {row["kind"]: row for _, _, row in tool.rows(store) if row["kind"] == "sweep-quarantine"}
    row = rows["sweep-quarantine"]
    assert row["path"] == "sweep/11/QUARANTINED.json" and row["swept_artifact"] == "11"
    record = json.loads(tool.object_path(store, row["sha256"]).read_text())
    assert record == dict(schema="mb-sweep-quarantine/1", artifact_id="11", artifact=BAD, file=BAD_FILE,
                          after_attempts=3)
    # A quarantine row never makes the artifact "known": a manual capture of it later still lands in the archive.
    assert all(r.get("artifact_id") != "11" for _, _, r in tool.rows(store))


def test_each_failure_class_counts_toward_the_same_quarantine(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    actions.add(21, f"market-brief-receipt-{TUE}-PREMARKET-501", digest="sha256:" + "0" * 64)   # digest mismatch
    actions.blobs[22] = b"not a zip"                                                              # not a zip
    actions.entries.append(dict(id=22, name=f"market-brief-receipt-{TUE}-PREMARKET-502", expired=False,
                                created_at="2026-12-09T15:00:00Z", size_in_bytes=9, digest=None,
                                workflow_run=dict(id=502, head_branch="main", repository_id=1, head_repository_id=1)))
    for _ in range(3):
        result = sweep(store, actions)
    assert sorted(result["newly_quarantined"]) == sorted(result["quarantined"]) and len(result["quarantined"]) == 2
    reasons = {json.loads(tool.object_path(store, r["sha256"]).read_text())["reason"]
               for _, _, r in tool.rows(store) if r["kind"] == "sweep-attempt"}
    assert reasons == {"digest_mismatch", "not_a_zip"}
    assert sweep(store, actions)["candidates"] == 0


def test_a_good_artifact_listed_beside_a_quarantined_one_is_still_swept(tmp_path):
    actions, store = bad_actions(), tmp_path / "store"
    for _ in range(3):
        sweep(store, actions)
    actions.add(12, f"market-brief-receipt-{TUE}-OPEN_1M-501")
    result = sweep(store, actions)
    assert result["ingested"] == 1 and result["quarantined"] == [BAD_FILE] and result["unresolved"] == 0


def test_a_recovered_artifact_is_taken_and_never_quarantined(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    data = actions.add(11, BAD)
    del actions.blobs[11]
    assert sweep(store, actions)["unresolved"] == 1
    actions.blobs[11] = data                                       # GitHub serves it on the second try
    result = sweep(store, actions)
    assert result["unresolved"] == 0 and result["quarantined"] == [] and result["ingested"] == 1
    assert "sweep-quarantine" not in {row["kind"] for _, _, row in tool.rows(store)}
    assert sweep(store, actions)["candidates"] == 0


def test_the_counts_come_from_the_archives_own_rows_not_from_the_local_scratch_store(tmp_path):
    """Each push starts from an empty scratch store: the history is the clone's manifests."""
    actions = bad_actions()
    history = []
    for attempt in range(1, 4):
        scratch = tmp_path / f"scratch{attempt}"
        result = tool.sweep_artifacts(scratch, f"run-{attempt}", SOURCE, (), actions.json, actions.bytes,
                                      history=list(history))
        history += [row for _, _, row in tool.rows(scratch)]
        assert result["unresolved"] == (1 if attempt < 3 else 0)
    assert tool.sweep_history(history) == ({"11": 3}, {"11"})


def test_two_pushes_that_both_quarantine_the_same_artifact_never_record_one_path_with_two_contents(tmp_path):
    actions = bad_actions()
    prior = []
    for _ in range(2):
        scratch = tmp_path / f"s{len(prior)}"
        tool.sweep_artifacts(scratch, f"b{len(prior)}", SOURCE, (), actions.json, actions.bytes, history=prior)
        prior += [row for _, _, row in tool.rows(scratch)]
    both = []
    for name in ("x", "y"):                      # two concurrent runs, each the third attempt on the same history
        scratch = tmp_path / name
        tool.sweep_artifacts(scratch, f"run-{name}", SOURCE, (), actions.json, actions.bytes, history=list(prior))
        both.append(scratch)
    merged = tmp_path / "merged"
    tool.init(merged)
    for scratch in both:
        tool.copy_new(scratch, merged)
    for scratch in both:
        for shard in (scratch / "manifests").glob("*.jsonl"):
            (merged / "manifests" / shard.name).write_text(shard.read_text())
    report = tool.verify(merged)
    assert report["ok"], report["problems"]


# --- no digest listed ------------------------------------------------------------------------------------------

def test_an_artifact_without_a_listed_digest_is_accepted_marked_and_counted(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    data = actions.add(31, f"market-brief-receipt-{TUE}-PREMARKET-510")
    actions.entries[-1]["digest"] = None
    actions.add(32, f"market-brief-receipt-{TUE}-OPEN_1M-511")
    result = sweep(store, actions)
    assert result["ingested"] == 2
    assert result["unverified"] == [f"2026-12-09_market-brief-receipt-{TUE}-PREMARKET-510_31.zip"]
    by_id = {row["artifact_id"]: row for _, _, row in tool.rows(store) if row.get("artifact_id")}
    assert by_id["31"]["digest_status"] == "unverified_none_listed" and by_id["31"]["github_digest"] is None
    assert by_id["32"]["digest_status"] == "verified" and by_id["32"]["github_digest"] == by_id["32"]["sha256"]
    assert tool.object_path(store, by_id["31"]["sha256"]).read_bytes() == data
    assert tool.verify(store)["ok"]


def test_a_listed_digest_is_always_checked_and_a_mismatch_is_never_accepted_as_unverified(tmp_path):
    actions = Actions()
    actions.add(41, f"market-brief-receipt-{TUE}-PREMARKET-520", digest="sha256:" + "f" * 64)
    result = sweep(tmp_path / "store", actions)
    assert result["ingested"] == 0 and result["unverified"] == [] and result["unresolved"] == 1


# --- through the workflow step: states, receipt, audit ---------------------------------------------------------------

def archive(tmp_path, actions, remote, run_id):
    runs = tmp_path / f"runs-{run_id}" / "runs"
    run_folder(runs, **ACCEPTED)
    environment = dict(GITHUB_RUN_ID=run_id, GITHUB_RUN_ATTEMPT="1", CHECKPOINT="PREMARKET")
    result = tool.archive_run(runs, tmp_path / "scratch", None, f"file://{remote}", SOURCE, environment,
                              gh_json=actions.json, gh_bytes=actions.bytes)
    return runs, environment, result


def test_a_quarantined_artifact_is_reported_apart_and_the_push_is_green_from_the_third_attempt(tmp_path):
    remote, actions = seeded(tmp_path / "archive.git"), bad_actions()
    states = []
    for run_id in ("600", "601", "602", "603"):
        runs, environment, result = archive(tmp_path, actions, remote, run_id)
        states.append((result["state"], result["sweep"]["unresolved"], result["sweep"]["quarantined"]))
    assert states == [("sweep_incomplete", 1, []), ("sweep_incomplete", 1, []), ("archived", 0, [BAD_FILE]),
                      ("archived", 0, [BAD_FILE])]
    clone = full_clone(remote, tmp_path / "clone")
    assert tool.verify(clone)["ok"]
    assert tool.sweep_history([r for _, _, r in tool.rows(clone)]) == ({"11": 3}, {"11"})
    assert tool.status(clone)["kinds"]["sweep-quarantine"] == 1
    assert tool.restore(clone, tmp_path / "restored")["ok"]


def test_the_step_prints_a_notice_and_leaves_the_result_file_for_the_receipt(tmp_path, monkeypatch, capsys):
    remote, actions = seeded(tmp_path / "archive.git"), bad_actions()
    for run_id in ("600", "601"):
        archive(tmp_path, actions, remote, run_id)
    monkeypatch.setattr(tool, "gh_api", lambda args, binary=False, timeout=60: (
        actions.bytes(args) if binary else actions.json(args)))
    monkeypatch.setenv("GITHUB_RUN_ID", "602")
    monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "1")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    runs = tmp_path / "runs-602" / "runs"
    run_folder(runs, **ACCEPTED)
    code = tool.main(["archive-run", "--runs", str(runs), "--scratch", str(tmp_path / "scratch"),
                      "--remote", f"file://{remote}", "--source-repository", SOURCE])
    printed = capsys.readouterr().out
    assert code == 0
    assert "NOTICE / archive-push / the sweep gave up on 1 earlier artifact after 3 failed attempts" in printed
    assert "::warning title=Market Brief archive sweep quarantined an artifact::" in printed
    assert "::error" not in printed and "ALARM / archive-push" not in printed
    record = json.loads((runs / PUSH_RESULT_FILE).read_text())
    assert record["schema"] == PUSH_RESULT_SCHEMA and record["run_id"] == "602" and record["quarantined"] == 1
    assert record["quarantined_artifacts"] == [BAD_FILE] and record["unverified"] == 0


def test_the_receipt_carries_the_sweep_only_for_its_own_run_and_only_when_there_is_something_to_say(tmp_path):
    runs = tmp_path / "runs"
    environment = dict(RECEIPT_ARCHIVE_PUSH="success", RECEIPT_ARCHIVE_PUSH_RESULT="archived", GITHUB_RUN_ID="602",
                       GITHUB_RUN_ATTEMPT="1")
    plain = dict(step="success", result="archived", state="archived")
    assert archive_push(environment, tmp_path) == plain          # no file: exactly the record there was
    runs.mkdir()

    def leave(**change):
        value = dict(schema=PUSH_RESULT_SCHEMA, run_id="602", run_attempt="1", quarantined=1, unverified=2,
                     quarantined_artifacts=[BAD_FILE])
        (runs / PUSH_RESULT_FILE).write_text(json.dumps(dict(value, **change)))
    leave()
    assert archive_push(environment, tmp_path) == dict(plain, sweep=dict(version=1, quarantined=1, unverified=2,
                                                                         quarantined_artifacts=[BAD_FILE]))
    for change in (dict(run_id="601"), dict(run_attempt="2"), dict(schema="other"), dict(quarantined=-1),
                   dict(quarantined="1"), dict(quarantined=True), dict(quarantined=0, unverified=0)):
        leave(**change)
        assert archive_push(environment, tmp_path) == plain, change
    (runs / PUSH_RESULT_FILE).write_text("{not json")
    assert push_sweep(environment, tmp_path) is None
    (runs / PUSH_RESULT_FILE).write_text("[]")
    assert push_sweep(environment, tmp_path) is None


SWEEP = dict(version=1, quarantined=1, unverified=2, quarantined_artifacts=[BAD_FILE])


def archived_with(sweep, state="archived"):
    return dict(archive_push=dict(step="success", result=state, state=state, sweep=sweep))


def test_the_audit_names_quarantined_and_unverified_artifacts_on_its_line_and_stays_green():
    artifacts, archives = day_with_payloads(**{cp: archived_with(SWEEP) for cp in audit.CHECKPOINTS})
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == 0 and not any(line.startswith("ARCHIVE FAILURE") for line in lines)
    line = next(text for text in lines if text.startswith("ARCHIVE / "))
    assert ("1 earlier artifact quarantined by the sweep after repeated failures or expiry (not a failed push; "
            f"reconcile by hand): {BAD_FILE}") in line
    assert "18 swept artifacts accepted without a digest check (GitHub listed none)" in line   # 9 checkpoints x 2


def test_the_quarantine_count_is_not_multiplied_by_the_number_of_receipts_that_repeat_it():
    artifacts, archives = day_with_payloads(**{cp: archived_with(dict(SWEEP, unverified=0))
                                               for cp in audit.CHECKPOINTS})
    _, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    line = next(text for text in lines if text.startswith("ARCHIVE / "))
    assert "1 earlier artifact quarantined" in line and "digest check" not in line


def test_a_sweep_that_is_still_incomplete_is_named_as_such_not_as_a_missing_run():
    artifacts, archives = day_with_payloads(HOURLY_1100=archived_with(None, "sweep_incomplete"))
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == audit.ARCHIVE_FAILURE
    assert lines[0] == (f"ARCHIVE FAILURE / {MON} / 1 checkpoint archived its own run but not every earlier receipt "
                        "or attempt record (sweep incomplete): HOURLY_1100")
    assert "not in the private archive" not in lines[0]


@pytest.mark.parametrize("sweep_value", [None, "x", [], dict(quarantined="1"), dict(quarantined=-3, unverified=True),
                                         dict(quarantined_artifacts="a"), dict(quarantined_artifacts=[1, None])])
def test_a_malformed_sweep_record_never_raises_and_adds_nothing_false(sweep_value):
    artifacts, archives = day_with_payloads(HOURLY_1100=archived_with(sweep_value))
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    line = next(text for text in lines if text.startswith("ARCHIVE / "))
    assert code == 0 and "digest check" not in line


def test_the_scheduled_workflow_needs_no_new_input_for_any_of_this():
    """The result file is read from `runs/` by the receipt step; the step's environment is unchanged."""
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/schedule.yml").read_text()
    assert PUSH_RESULT_FILE not in workflow and "archive_push.outputs.quarantined" not in workflow


# --- a failed download is not evidence about the artifact ------------------------------------------------------------

def test_failed_downloads_never_quarantine_write_no_rows_and_are_retried_on_every_push(tmp_path):
    actions, store = outage_actions(), tmp_path / "store"
    for push in range(1, 7):                         # twice the threshold and more
        result = sweep(store, actions)
        assert result["unresolved"] == 3 and result["candidates"] == 3, push
        assert result["quarantined"] == [] and result["newly_quarantined"] == [] and result["download_errors"] == 3
    assert content_rows(store) == [], "no attempt, no quarantine, nothing stored"
    # Only the sweep's bookkeeping (MI-ULTRAREVIEW-02-R1): the three it is still retrying, recorded pending once.
    pending = [row for _, _, row in tool.rows(store) if row["kind"] == tool.PENDING_KIND]
    assert sorted(row["swept_artifact"] for row in pending) == ["30", "31", "32"]
    assert len([r for r in actions.requests if r.endswith("/zip")]) == 18, "every push asked for all three"


def test_the_artifacts_are_taken_on_the_first_push_where_the_download_works(tmp_path):
    actions, store = outage_actions(), tmp_path / "store"
    for _ in range(5):
        assert sweep(store, actions)["unresolved"] == 3
    actions.blobs.update(actions.saved)
    result = sweep(store, actions)
    assert result["ingested"] == 3 and result["unresolved"] == 0 and result["quarantined"] == []
    assert sweep(store, actions)["candidates"] == 0 and tool.verify(store)["ok"]


def test_a_mixed_push_counts_only_the_content_failure(tmp_path):
    actions, store = bad_actions(), tmp_path / "store"
    actions.add(12, f"market-brief-receipt-{TUE}-OPEN_1M-501")
    del actions.blobs[12]                                        # a download failure beside a digest mismatch
    for attempt in (1, 2):
        result = sweep(store, actions)
        assert result["unresolved"] == 2 and result["quarantined"] == []
    third = sweep(store, actions)
    assert third["newly_quarantined"] == [BAD_FILE] and third["unresolved"] == 1   # only the download still fails
    notes = [row for _, _, row in tool.rows(store) if row["kind"] == "sweep-attempt"]
    assert {row["swept_artifact"] for row in notes} == {"11"} and len(notes) == 3
    assert {row["reason"] for row in notes} == {"digest_mismatch"}
    assert sweep(store, actions)["unresolved"] == 1                                # 12 is still retried


def test_attempt_rows_that_name_a_failed_download_do_not_count(tmp_path):
    """Rows an earlier tree wrote for a failed download carry `reason: download_failed` and are ignored; a row with no
    reason (written before the reason was kept in the row) cannot be told apart without its blob and still counts. No
    archive holds either: the push has never been enabled."""
    row = lambda kind, reason: dict(kind=kind, swept_artifact="11", **({} if reason is None else dict(reason=reason)))  # noqa: E731
    rows_ = [row("sweep-attempt", "download_failed")] * 5 + [row("sweep-attempt", "digest_mismatch"),
                                                             row("sweep-attempt", None)]
    assert tool.sweep_history(rows_) == ({"11": 2}, set())
    assert tool.sweep_history(rows_ + [row("sweep-quarantine", None)]) == ({"11": 2}, {"11"})


def test_through_the_step_an_outage_is_sweep_incomplete_on_every_push_then_clears(tmp_path):
    remote, actions = seeded(tmp_path / "archive.git"), outage_actions(6)
    for run_id in ("600", "601", "602", "603", "604"):
        _, _, result = archive(tmp_path, actions, remote, run_id)
        assert result["state"] == "sweep_incomplete" and result["sweep"]["unresolved"] == 6, run_id
        assert result["sweep"]["quarantined"] == []
    actions.blobs.update(actions.saved)
    _, _, result = archive(tmp_path, actions, remote, "605")
    assert result["state"] == "archived" and result["sweep"]["ingested"] == 6 and result["sweep"]["unresolved"] == 0
    clone = full_clone(remote, tmp_path / "clone")
    kinds = {row["kind"] for _, _, row in tool.rows(clone)}
    assert tool.verify(clone)["ok"] and "sweep-attempt" not in kinds and "sweep-quarantine" not in kinds


def test_the_audit_reports_an_outage_as_sweep_incomplete_with_exit_6():
    artifacts, archives = day_with_payloads(**{cp: archived_with(None, "sweep_incomplete")
                                               for cp in ("HOURLY_1100", "HOURLY_1200", "HOURLY_1300")})
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == audit.ARCHIVE_FAILURE
    assert lines[0].endswith("(sweep incomplete): HOURLY_1100, HOURLY_1200, HOURLY_1300")
