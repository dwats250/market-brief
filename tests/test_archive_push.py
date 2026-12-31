"""MI-ARCHIVE-PRODUCTION-01: the scheduled private-archive push, hardened and still off.

Four gaps closed before the push may be switched on (it stays off unless `vars.MB_ARCHIVE_PUSH == 'true'`):

1. coverage: every production run that published a page or was accepted, a data-only page after a rejected
   synthesis included; experiments and commissioning runs never;
2. failure visibility: a failed or timed-out push never fails the run, and is recorded in the run's receipt and
   judged by the daily receipt audit (exit 6);
3. retention: the receipt and paid-attempt artifacts a run cannot push itself are swept by the next run's push;
4. credentials: the token reaches git only through the environment, never a URL, argv or a config file.
"""

import base64
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import threading
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from test_cadence import TUE, day  # noqa: F401  (fixture)
from test_data_only_recovery import Payloads, day_with_payloads, rejecting
from test_receipt_audit import EVENING, MON, REPO, FakeGitHub
from test_receipts import env as receipt_env

from market_brief import audit
from market_brief.evidence import ROOT
from market_brief.receipts import archive_push, build_receipt

SPEC = importlib.util.spec_from_file_location("archive_store_push", ROOT / "scripts/archive_store/archive_store.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)

REAL_GIT = shutil.which("git")
pytestmark = pytest.mark.skipif(REAL_GIT is None, reason="git is required")
TOKEN = "ghp_FAKEarchiveTOKEN0123456789abcdef"
BASIC = base64.b64encode(f"x-access-token:{TOKEN}".encode()).decode()
SOURCE = "owner/brief"


def git(*args, cwd=None):
    return subprocess.run([REAL_GIT, *args], check=True, capture_output=True, text=True, cwd=cwd).stdout


def bare(path):
    git("init", "--quiet", "--bare", "--initial-branch=main", str(path))
    git("config", "uploadpack.allowFilter", "true", cwd=path)
    git("config", "http.receivepack", "true", cwd=path)
    return path


def seeded(path):
    """A bare archive that already holds a store, as step 5 of the activation checklist leaves it."""
    seed = small_store(path.parent / f"{path.name}-seed", "seed")
    tool.push(seed, str(bare(path)), path.parent / "seed-work", "Seed")
    return path


def full_clone(remote, target):
    git("clone", "--quiet", str(remote), str(target))
    return target


def run_folder(runs, session=TUE, checkpoint="PREMARKET", attempt=True, **metadata):
    folder = runs / session / f"live-{checkpoint.lower()}-130000-abcd1234"
    folder.mkdir(parents=True)
    value = dict(dict(mode="LIVE", checkpoint=checkpoint, run_id=folder.name, experiment=False, commissioning=False,
                      continuity=dict(advanced=False)), **metadata)
    (folder / "metadata.json").write_text(json.dumps(value))
    (folder / "evidence.json").write_text(json.dumps(dict(run=dict(session=dict(date=session)))))
    (folder / "brief.html").write_text(f"<h1>{checkpoint}</h1>")
    if attempt:
        (runs / "attempts").mkdir(exist_ok=True)
        (runs / "attempts" / f"{session}-{checkpoint}.json").write_text(json.dumps(dict(run_id=folder.name)))
    return folder


def kinds(store):
    found = {}
    for _, _, row in tool.rows(store):
        found.setdefault(row["kind"], []).append(row["path"])
    return found


# --- 1. coverage --------------------------------------------------------------------------------------------------

ACCEPTED = dict(validation="PASS", published=True, continuity=dict(advanced=True))
DATA_ONLY_REJECTED = dict(validation="FAILED", published=True, publication="DATA_ONLY")
DATA_ONLY_REFRESH = dict(validation="NOT_APPLICABLE", published=True, publication="DATA_ONLY")
CLOSE_WITHOUT_PAGE = dict(validation="PASS", published=False, continuity=dict(advanced=True))
REJECTED = dict(validation="FAILED")


@pytest.mark.parametrize(("metadata", "expected"), [
    (ACCEPTED, True),
    (DATA_ONLY_REJECTED, True),      # B-10: the page was published although the synthesis was rejected
    (DATA_ONLY_REFRESH, True),
    (CLOSE_WITHOUT_PAGE, True),      # accepted: it advanced continuity
    (dict(validation="DEGRADED", published=True), True),
    (REJECTED, False),               # published nothing, accepted nothing
    (dict(validation="PASS", published=False), False),
    (dict(ACCEPTED, experiment=True), False),
    (dict(ACCEPTED, commissioning=True), False),
    (dict(ACCEPTED, mode="SAMPLE"), False),
    (dict(validation="FAILED", published="yes"), False),  # only a true flag is a published page
])
def test_the_coverage_rule_is_every_production_run_that_published_a_page_or_was_accepted(metadata, expected):
    assert tool.eligible(dict(dict(mode="LIVE"), **metadata)) is expected


def test_eligibility_never_raises_on_odd_metadata():
    for value in (None, [], "x", {}, dict(mode="LIVE", continuity="advanced")):
        assert tool.eligible(value) is False


def test_a_published_data_only_page_after_a_rejected_synthesis_is_archived_with_its_bundle(tmp_path):
    runs = tmp_path / "runs"
    folder = run_folder(runs, **DATA_ONLY_REJECTED)
    (folder / "narrative.rejected.json").write_text("{}")
    (runs / "continuity").mkdir()
    (runs / "continuity" / "bundle.json").write_text(json.dumps(dict(updated_by_run="earlier")))
    result = tool.ingest_run(tmp_path / "store", "b", runs, runs / "continuity/bundle.json", "77", "1",
                             require_eligible=True)
    assert result["eligible"] is True and result["prefix"] == f"runs/{TUE}/PREMARKET/77"
    found = kinds(tmp_path / "store")
    assert {Path(p).name for p in found["run-file"]} == {"metadata.json", "evidence.json", "brief.html",
                                                         "narrative.rejected.json"}
    assert found["continuity-bundle"] == [f"runs/{TUE}/PREMARKET/77/continuity/bundle.json"]
    assert found["attempt-record"] == [f"runs/{TUE}/PREMARKET/77/runs/attempts/{TUE}-PREMARKET.json"]


def test_a_real_data_only_run_is_eligible_and_a_real_rejection_is_not(day, tmp_path):  # noqa: F811
    """The Brief's own pipeline, not a synthetic folder: a rejected PREMARKET publishes observations only."""
    rejecting(day)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    metadata = day.metadata("PREMARKET")
    assert metadata["validation"] == "FAILED" and metadata["published"] is True
    result = tool.ingest_run(tmp_path / "store", "b", day.root / "runs", day.root / "runs/continuity/bundle.json",
                             "88", require_eligible=True)
    assert result["eligible"] is True
    paths = {row["path"] for _, _, row in tool.rows(tmp_path / "store")}
    name = day.folder("PREMARKET").name
    assert f"runs/{TUE}/PREMARKET/88/runs/{TUE}/{name}/narrative.rejected.json" in paths
    assert f"runs/{TUE}/PREMARKET/88/runs/attempts/{TUE}-PREMARKET.json" in paths
    assert not any(path.endswith("continuity/bundle.json") for path in paths)  # none existed: nothing invented


def test_a_v1_and_a_v2_run_archive_are_both_taken_as_they_are(tmp_path):
    """The push does not depend on the archive-v2 change: whatever members the run folder holds are stored."""
    for schema, members in (("v1", ()), ("v2", ("interpretation_record.json", "glance.json"))):
        runs = tmp_path / schema / "runs"
        extra = dict(archive_schema="mb-run-archive/2", archive_members=sorted(members)) if members else {}
        folder = run_folder(runs, attempt=False, **dict(ACCEPTED, **extra))
        for member in members:
            (folder / member).write_text(json.dumps(dict(member=member)))
        store = tmp_path / schema / "store"
        assert tool.ingest_run(store, "b", runs, None, "77", require_eligible=True)["eligible"] is True
        assert {Path(p).name for p in kinds(store)["run-file"]} == {"metadata.json", "evidence.json", "brief.html",
                                                                    *members}
        restored = tmp_path / schema / "restored"
        assert tool.restore(store, restored)["ok"]
        for path in folder.iterdir():
            relative = path.relative_to(runs)
            assert (restored / "runs" / TUE / "PREMARKET" / "77" / "runs" / relative).read_bytes() == \
                path.read_bytes()


@pytest.mark.parametrize("metadata", [REJECTED, dict(ACCEPTED, experiment=True), dict(ACCEPTED, commissioning=True)])
def test_an_ineligible_run_contributes_only_its_paid_attempt_record(tmp_path, metadata):
    runs = tmp_path / "runs"
    run_folder(runs, **metadata)
    (runs / "continuity").mkdir()
    (runs / "continuity" / "bundle.json").write_text("{}")
    result = tool.ingest_run(tmp_path / "store", "b", runs, runs / "continuity/bundle.json", "77",
                             require_eligible=True)
    assert result["eligible"] is False
    assert list(kinds(tmp_path / "store")) == ["attempt-record"]


def test_a_rerun_of_the_same_workflow_run_never_records_one_path_with_two_contents(tmp_path):
    store = tmp_path / "store"
    for attempt, text in (("1", "first"), ("2", "second")):
        runs = tmp_path / f"runs{attempt}"
        folder = run_folder(runs, **ACCEPTED)
        (folder / "brief.html").write_text(text)
        tool.ingest_run(store, f"run-77-{attempt}", runs, None, "77", attempt, require_eligible=True)
    prefixes = {row["path"].split("/runs/", 1)[0] for _, _, row in tool.rows(store)}
    assert prefixes == {f"runs/{TUE}/PREMARKET/77", f"runs/{TUE}/PREMARKET/77.2"}
    assert tool.verify(store)["ok"]


# --- 2. failure visibility ----------------------------------------------------------------------------------------

def at(iso):
    return datetime.fromisoformat(iso).astimezone(timezone.utc)


def test_with_the_archive_off_the_receipt_is_exactly_what_it_was(day):  # noqa: F811
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    now = at(f"{TUE}T13:03:10+00:00")
    before = build_receipt(receipt_env("PREMARKET"), day.root, now)
    assert "archive_push" not in before
    for skipped in ("skipped", "", "  ", "unknown"):
        environment = dict(receipt_env("PREMARKET"), RECEIPT_ARCHIVE_PUSH=skipped, RECEIPT_ARCHIVE_PUSH_RESULT="")
        after = build_receipt(environment, day.root, now)
        assert json.dumps(after, sort_keys=True) == json.dumps(before, sort_keys=True)


@pytest.mark.parametrize(("step", "result", "state"), [
    ("success", "archived", "archived"),
    ("success", "not_eligible", "not_eligible"),
    ("failure", "failed", "failed"),
    ("failure", "sweep_incomplete", "sweep_incomplete"),
    ("failure", "", "failed"),            # killed by the step timeout: it reported nothing
    ("cancelled", "", "failed"),
    ("success", "", "failed"),            # a success that reported nothing is not a proof of anything
    ("failure", "archived", "failed"),    # the step's own outcome wins over a stale output
    ("success", "<script>", "failed"),
])
def test_the_receipt_records_the_push_as_a_distinct_non_fatal_condition(day, step, result, state):  # noqa: F811
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    now = at(f"{TUE}T13:03:10+00:00")
    before = build_receipt(receipt_env("PREMARKET"), day.root, now)
    environment = dict(receipt_env("PREMARKET"), RECEIPT_ARCHIVE_PUSH=step, RECEIPT_ARCHIVE_PUSH_RESULT=result)
    after = build_receipt(environment, day.root, now)
    assert after["archive_push"]["state"] == state and after["archive_push"]["step"] == step
    # Accounting only: the outcome class, the steps, publication and delivery are untouched by the archive.
    assert {k: v for k, v in after.items() if k != "archive_push"} == before
    assert "archive_push" not in after["steps"] and after["outcome"] == "published"


def test_no_archive_record_without_a_step_outcome():
    assert archive_push({}) is None and archive_push(dict(RECEIPT_ARCHIVE_PUSH_RESULT="archived")) is None


def archive_record(state):
    return dict(archive_push=dict(step="success" if state in ("archived", "not_eligible") else "failure",
                                  result=state, state=state))


def test_the_audit_report_is_unchanged_while_no_receipt_carries_an_archive_record():
    artifacts, archives = day_with_payloads()
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == 0 and not any("ARCHIVE" in text for text in lines)
    assert audit.archive_verdict(MON, list(audit.CHECKPOINTS), {}) == ([], None)


def test_a_failed_push_turns_the_daily_audit_red_with_its_own_exit_code_and_headline():
    changes = {checkpoint: archive_record("archived") for checkpoint in audit.CHECKPOINTS}
    changes["OPEN_1M"] = archive_record("not_eligible")
    artifacts, archives = day_with_payloads(**changes)
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == 0
    assert f"ARCHIVE / {MON} / 8 of 9 recorded pushes archived their run · 1 not eligible (no page, not accepted)" \
        in lines
    changes["HOURLY_1300"] = archive_record("failed")
    changes["CLOSE_1M"] = archive_record("sweep_incomplete")
    artifacts, archives = day_with_payloads(**changes)
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == audit.ARCHIVE_FAILURE == 6
    # A push that never reached the archive and one whose own run is archived (only the sweep of earlier receipts is
    # incomplete) are named apart: the second must not read as a missing run folder.
    assert lines[0] == (f"ARCHIVE FAILURE / {MON} / 1 checkpoint not in the private archive: HOURLY_1300; 1 checkpoint "
                        "archived its own run but not every earlier receipt or attempt record (sweep incomplete): "
                        "CLOSE_1M")
    verdict = next(text for text in lines if text.startswith("ARCHIVE / "))
    assert "FAILED: HOURLY_1300 (failed), CLOSE_1M (sweep incomplete)" in verdict
    assert "reconcile the private archive from the 30-day artifacts" in verdict
    # Receipts from before the benchmark record add a LEGACY SESSION line (MI-FOUNDATION-02-R1), never a failure.
    assert lines[1].startswith(f"LEGACY SESSION / {MON} /")
    assert lines[2].startswith(f"AUDIT / {MON} / all 9 checkpoints left a receipt")  # the wake verdict is untouched


def test_a_missed_wake_and_a_failing_source_keep_their_own_exit_codes_over_an_archive_failure():
    changes = {checkpoint: archive_record("failed") for checkpoint in audit.CHECKPOINTS}
    artifacts, archives = day_with_payloads(**changes)
    missing = [a for a in artifacts if "-PREMARKET-" not in a["name"]]
    code, lines = audit.audit(EVENING, FakeGitHub(missing), REPO, gh_bytes=Payloads(archives))
    assert code == 1 and lines[0].startswith("MISSED / ") and any(t.startswith("ARCHIVE / ") for t in lines)
    down = dict(status="UNAVAILABLE", reason="HTTP 404", observed_through="2026-12-01")
    for change in changes.values():
        change["sources"] = dict(treasury=down)
    artifacts, archives = day_with_payloads(**changes)
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == audit.SOURCE_FAILURE
    assert lines[0].startswith("SOURCE FAILURE / ") and lines[1].startswith("ARCHIVE FAILURE / ")


def test_a_failed_push_is_reported_and_never_raises(tmp_path, monkeypatch, capsys):
    """The simulated failure: the remote does not exist. The step's command exits 1 (the workflow step is
    continue-on-error), names the failure as an ALARM line and a warning annotation, and reports `failed`."""
    runs = tmp_path / "runs"
    run_folder(runs, **ACCEPTED)
    output = tmp_path / "github-output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("GITHUB_RUN_ID", "77")
    code = tool.main(["archive-run", "--runs", str(runs), "--scratch", str(tmp_path / "scratch"),
                      "--remote", str(tmp_path / "no-such-remote.git")])
    printed = capsys.readouterr().out
    assert code == 1 and output.read_text() == "result=failed\n"
    assert "ALARM / archive-push / git clone failed (128)." in printed
    assert "::warning title=Market Brief archive push failed::" in printed and "::error" not in printed
    assert json.loads(printed[printed.index("{"):])["state"] == "failed"
    assert not (tmp_path / "scratch").exists()


@pytest.mark.parametrize(("environment", "message"), [
    (dict(), "not configured"),
    (dict(MB_ARCHIVE_REPO="owner/archive"), "not configured"),
    (dict(MB_ARCHIVE_REPO="not a repository", MB_ARCHIVE_TOKEN=TOKEN), "must be OWNER/NAME"),
    (dict(MB_ARCHIVE_REPO="Owner/Brief", MB_ARCHIVE_TOKEN=TOKEN, GITHUB_REPOSITORY="owner/brief"),
     "the Brief repository itself"),
    (dict(MB_ARCHIVE_REPO="owner/archive", MB_ARCHIVE_TOKEN=TOKEN), "expired or been revoked"),
])
def test_a_switched_on_push_that_is_misconfigured_fails_visibly_before_any_git_command(tmp_path, monkeypatch,
                                                                                     environment, message):
    monkeypatch.setattr(tool, "git", lambda *a, **k: pytest.fail("git must not run"))
    result = tool.archive_run(tmp_path / "runs", tmp_path / "scratch", environment=environment,
                              private_check=lambda repository, token: False)
    assert result["state"] == "failed" and message in result["error"] and TOKEN not in json.dumps(result)


# --- 3. retention: the sweep --------------------------------------------------------------------------------------

def artifact_zip(member, value):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(member, json.dumps(value))
    return buffer.getvalue()


class Actions:
    """A fake of the two read-only GitHub calls the sweep makes."""

    def __init__(self):
        self.entries, self.blobs, self.requests = [], {}, []
        self.after_page = None   # called with the page number after each listing page is read (a listing that moves)

    def add(self, identity, name, value=None, run=500, branch="main", owner=1, head=1, expired=False, digest=None,
            created="2026-12-09T14:05:00Z"):
        data = artifact_zip(f"{name}.json", value if value is not None else dict(run_id=f"live-{identity}"))
        self.blobs[identity] = data
        self.entries.append(dict(
            id=identity, name=name, expired=expired, created_at=created, size_in_bytes=len(data),
            digest=digest or "sha256:" + hashlib.sha256(data).hexdigest(),
            workflow_run=dict(id=run, head_branch=branch, repository_id=owner, head_repository_id=head)))
        return data

    def json(self, request):
        self.requests.append(request[0])
        one = re.search(r"/artifacts/(\d+)$", request[0])
        if one:                                   # one artifact by its id (MI-ULTRAREVIEW-02-R1)
            for entry in self.entries:
                if entry["id"] == int(one[1]):
                    return dict(entry)
            raise SystemExit("GitHub API request failed")
        page = int(re.search(r"page=(\d+)$", request[0])[1])
        newest_first = sorted(self.entries, key=lambda entry: -entry["id"])
        listing = dict(total_count=len(self.entries), artifacts=newest_first[(page - 1) * 100:page * 100])
        if self.after_page is not None:
            self.after_page(page)
        return listing

    def bytes(self, request):
        self.requests.append(request[0])
        identity = int(request[0].split("/artifacts/", 1)[1].split("/", 1)[0])
        if identity not in self.blobs:
            raise SystemExit("GitHub API request failed")
        return self.blobs[identity]


def sweep(store, actions, known=(), **kwargs):
    return tool.sweep_artifacts(store, "sweep", SOURCE, known, actions.json, actions.bytes, **kwargs)


def content_rows(store):
    """The store's rows other than the sweep's own bookkeeping (MI-ULTRAREVIEW-02-R1: the coverage watermark and the
    pending records), which tests pin apart."""
    return [row for _, _, row in tool.rows(store) if row["kind"] not in (tool.COVERAGE_KIND, tool.PENDING_KIND)]


def test_the_sweep_adds_earlier_runs_receipts_and_attempt_records_digest_checked(tmp_path):
    actions = Actions()
    receipt = actions.add(11, "market-brief-receipt-2026-12-09-PREMARKET-500", dict(outcome="published"))
    attempt = actions.add(12, "market-brief-attempt-2026-12-09-PREMARKET")
    actions.add(13, "github-pages")
    actions.add(14, "github-pages")
    actions.add(15, "market-brief-receipt-2026-12-09-OPEN_1M-501", expired=True)
    actions.add(16, "market-brief-receipt-2026-12-09-OPEN_1M-502", branch="feature")
    actions.add(17, "market-brief-receipt-2026-12-09-OPEN_1M-503", head=2)   # a fork's run
    actions.add(18, "market-brief-receipt-2026-12-09-OPEN_1M-504")           # already in the archive
    actions.add(19, "something-else")
    store = tmp_path / "store"
    result = sweep(store, actions, known={"18"})
    # MI-ULTRAREVIEW-02-R1: the first push records the archive's coverage baseline at the newest artifact listed. The
    # expired receipt predates the archive (the sweep never owed it), so it is not reported.
    assert result == dict(listed=9, candidates=2, ingested=2, deferred=0, digest_mismatches=[], download_errors=0,
                          unresolved=0, quarantined=[], newly_quarantined=[], unverified=[], pages=1,
                          watermark=None, covered_through=19, coverage_gap=False, listing_whole=True, pending=0,
                          expired=[], pending_unreachable=[], oversize=[])
    rows = {row["kind"]: row for _, _, row in tool.rows(store)}
    assert rows["receipt"]["path"] == "artifacts/2026-12-09_market-brief-receipt-2026-12-09-PREMARKET-500_11.zip"
    assert rows["receipt"]["run_id"] == "500" and rows["receipt"]["origin"] == "workflow-sweep"
    assert rows["receipt"]["github_digest"] == rows["receipt"]["sha256"] == hashlib.sha256(receipt).hexdigest()
    assert rows["attempt"]["path"] == "artifacts/2026-12-09_market-brief-attempt-2026-12-09-PREMARKET_12.zip"
    assert rows["attempt"]["run_id"] == "500" and rows["attempt"]["artifact_id"] == "12"
    assert tool.object_path(store, rows["attempt"]["sha256"]).read_bytes() == attempt
    assert tool.verify(store)["ok"]
    # Only the two wanted artifacts were downloaded, and a second sweep downloads nothing.
    assert sum("/zip" in request for request in actions.requests) == 2
    assert sweep(store, actions, known={"18"})["candidates"] == 0


def test_the_sweep_takes_the_run_and_continuity_artifacts_of_a_run_the_archive_does_not_hold(tmp_path):
    """MI-CHRISTMAS-02: a run whose push failed, or that was not eligible, is recovered by the next push."""
    remote, actions = seeded(tmp_path / "remote.git"), Actions()

    def push_run(number, *, published=True, remote_url=remote):
        runs = tmp_path / f"runs-{number}" / "runs"
        run_folder(runs, published=published, continuity=dict(advanced=published))
        (runs / "continuity").mkdir()
        (runs / "continuity" / "bundle.json").write_text(json.dumps(dict(updated_by_run=f"live-{number}")))
        # The run artifact is uploaded before the push step runs, as in the workflow.
        actions.add(number * 10, f"market-brief-run-PREMARKET-{number}", run=number)
        actions.add(number * 10 + 1, "market-brief-continuity", run=number)
        bundle = runs / "continuity" / "bundle.json"
        return tool.archive_run(runs, tmp_path / "scratch", bundle, str(remote_url), SOURCE,
                                dict(GITHUB_RUN_ID=str(number), GITHUB_RUN_ATTEMPT="1"),
                                gh_json=actions.json, gh_bytes=actions.bytes)

    first = push_run(600)
    assert first["state"] == "archived" and first["sweep"]["ingested"] == 0      # its own files are never taken twice
    assert push_run(601, remote_url=tmp_path / "gone.git")["state"] == "failed"
    third = push_run(602)
    assert third["state"] == "archived" and third["sweep"]["ingested"] == 2      # run 601, both artifacts
    rejected = push_run(603, published=False)
    assert rejected["state"] == "not_eligible" and rejected["sweep"]["ingested"] == 2   # its evidence is kept
    assert push_run(604)["sweep"]["ingested"] == 0
    clone = full_clone(remote, tmp_path / "clone")
    taken = {(row["kind"], row["run_id"]) for _, _, row in tool.rows(clone) if row["path"].startswith("artifacts/")}
    assert taken == {("run", "601"), ("continuity", "601"), ("run", "603"), ("continuity", "603")}
    listing = tmp_path / "github.jsonl"
    listing.write_text("".join(json.dumps(entry) + "\n" for entry in actions.entries))
    report = tool.compare(clone, [listing])
    assert report["ok"] and (report["listed"], report["held"], report["held_as_run_files"]) == (10, 4, 6)


def rerun_store(tmp_path, *attempts):
    """A store holding run 205's own files of the given attempts, as the workflow pushes them."""
    store = tmp_path / ("store-" + "-".join(map(str, attempts)))
    for attempt in attempts:
        runs = tmp_path / f"attempt-{attempt}" / "runs"
        if not runs.exists():
            run_folder(runs, attempt=False, note=attempt, **ACCEPTED)
        tool.ingest_run(store, f"run-205-{attempt}", runs, None, "205", str(attempt), require_eligible=True)
    return store


def test_compare_never_lets_one_attempts_files_answer_for_another_attempts_artifact(tmp_path):
    """MI-CHRISTMAS-02 review 1: attempt 1 archived, attempt 2's push failed; compare said complete."""
    actions, listing = Actions(), tmp_path / "github.jsonl"
    actions.add(2050, "market-brief-run-PREMARKET-205", run=205)
    second = actions.add(2060, "market-brief-run-PREMARKET-205", run=205)

    def report(store, *skip):
        listing.write_text("".join(json.dumps(e) + "\n" for e in actions.entries if e["id"] not in skip))
        return tool.compare(store, [listing, listing])                           # listed twice is still one artifact

    first_only = report(rerun_store(tmp_path, 1))
    assert not first_only["ok"] and first_only["held_as_run_files"] == 0
    assert ["2050" in p or "2060" in p for p in first_only["problems"]] == [True, True]
    assert "attempt 1 of run 205 only" in first_only["problems"][0]
    assert not report(rerun_store(tmp_path, 2))["ok"]                            # attempt 1's evidence is the lost one
    assert report(rerun_store(tmp_path, 1, 2))["ok"]
    assert report(rerun_store(tmp_path, 1), 2060)["ok"]                          # no re-run: one artifact, one attempt

    def hold(store, identity, data):
        folder = tmp_path / f"zips-{identity}"
        folder.mkdir(exist_ok=True)
        path = folder / f"2026-12-09_market-brief-run-PREMARKET-205_{identity}.zip"
        path.write_bytes(data)
        tool.ingest_artifacts(store, "reconcile", "laptop", [path])
        return store

    held_first = hold(rerun_store(tmp_path, 1), 2050, actions.blobs[2050])       # attempt 1 held twice, 2 not at all
    assert "2060" in report(held_first)["problems"][0]
    assert report(hold(held_first, 2060, second))["ok"]


def test_status_names_a_rerun_whose_own_files_are_not_in_the_archive(tmp_path):
    store, zips = rerun_store(tmp_path, 1), tmp_path / "zips"
    zips.mkdir()
    for attempt in (1, 2):
        (zips / f"2026-12-09_market-brief-receipt-{TUE}-PREMARKET-205_{2050 + attempt}.zip").write_bytes(artifact_zip(
            "r.json", dict(outcome="published", published=True, session_date=TUE, checkpoint="PREMARKET",
                           run_id="205", run_attempt=str(attempt))))
    tool.ingest_artifacts(store, "receipts", "test", [zips])
    state = tool.status(store)
    assert not state["ok"] and state["receipts_checked"] == 2
    assert [(e["run_id"], e["run_attempt"]) for e in state["published_or_accepted_without_run"]] == [("205", "2")]
    runs = tmp_path / "attempt-2" / "runs"
    run_folder(runs, attempt=False, **ACCEPTED)
    tool.ingest_run(store, "run-205-2", runs, None, "205", "2", require_eligible=True)
    assert tool.status(store)["ok"]


def test_the_workflow_step_refuses_an_archive_that_was_emptied_or_never_seeded(tmp_path, monkeypatch, capsys):
    """MI-CHRISTMAS-02 review 3: with `main` deleted the next push started a new archive and said `archived`."""
    remote, runs = seeded(tmp_path / "archive.git"), tmp_path / "runs"
    run_folder(runs, **ACCEPTED)
    monkeypatch.setenv("GITHUB_RUN_ID", "600")
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    step = ["archive-run", "--runs", str(runs), "--scratch", str(tmp_path / "scratch"), "--remote", f"file://{remote}"]
    assert tool.main(step) == 0
    git("update-ref", "-d", "refs/heads/main", cwd=remote)
    capsys.readouterr()
    assert tool.main(step) == 1
    printed = capsys.readouterr().out
    assert "ALARM / archive-push / refusing to push: the archive repository has no commit" in printed
    assert git("for-each-ref", cwd=remote) == ""                                 # nothing was started in its place
    # Seeding stays possible, through the command that is for it.
    assert tool.push(small_store(tmp_path / "again"), str(remote), tmp_path / "w", "Seed")["pushed"]


def test_the_weekly_second_copy_refuses_a_rewritten_a_restarted_and_a_deleted_history(tmp_path):
    guide = (ROOT / "docs/run-archive-v2.md").read_text()
    command = "git -C archive-second.git fetch origin main:main"
    assert command in guide and "at least once a week" in guide
    remote = seeded(tmp_path / "remote.git")
    second = tmp_path / "archive-second.git"
    git("clone", "--quiet", "--bare", str(remote), str(second))
    tool.push(small_store(tmp_path / "s1", "one"), str(remote), tmp_path / "w", "one")
    fetch = ["-C", str(second), *command.split()[3:]]
    git(*fetch)
    kept = git("rev-parse", "main", cwd=second)
    assert kept == git("rev-parse", "main", cwd=remote)

    def refused():
        assert subprocess.run([REAL_GIT, *fetch], capture_output=True).returncode != 0
        assert git("rev-parse", "main", cwd=second) == kept

    git("update-ref", "refs/heads/main", "main~1", cwd=remote)                   # dropped, then built on
    tool.push(small_store(tmp_path / "s2", "two"), str(remote), tmp_path / "w", "two")
    refused()
    git("update-ref", "-d", "refs/heads/main", cwd=remote)
    refused()
    tool.push(small_store(tmp_path / "s3", "three"), str(remote), tmp_path / "w", "new")
    refused()


def test_an_artifact_over_the_size_limit_is_named_by_the_sweep(tmp_path, monkeypatch, capsys):
    actions = Actions()
    actions.add(80, "market-brief-run-PREMARKET-800", run=800)
    actions.add(81, "market-brief-run-OPEN_1M-801", run=801, expired=True)
    actions.add(82, "github-pages", run=802)
    actions.add(83, "market-brief-receipt-2026-12-09-PREMARKET-800", run=800)
    for entry in actions.entries[:3]:
        entry["size_in_bytes"] = 5_000_001
    name = "2026-12-09_market-brief-run-PREMARKET-800_80.zip"
    result = sweep(tmp_path / "store", actions)
    assert result["oversize"] == [name]
    assert (result["ingested"], result["unresolved"]) == (1, 0)
    assert sweep(tmp_path / "store", actions)["oversize"] == [name]              # named for as long as it is listed
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    tool.announce_sweep(result)
    printed = capsys.readouterr().out
    assert "NOTICE / archive-push / the sweep skipped 1 artifact over its size limit (" + name in printed
    assert "::warning title=Market Brief archive sweep skipped an oversize artifact::" in printed
    monkeypatch.delenv("GITHUB_ACTIONS")
    tool.announce_sweep(sweep(tmp_path / "other", Actions()))
    assert capsys.readouterr().out == ""


def test_a_pending_run_artifact_stays_owed_after_a_rerun_pushed_the_runs_own_files(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    actions.add(70, "market-brief-run-PREMARKET-700", run=700)
    kept = actions.blobs.pop(70)
    assert sweep(store, actions)["pending"] == 1
    row = dict(path="runs/x", kind="run-file", run_id="700", size=1, sha256=tool.put(store, b"x"))
    tool.add_rows(store, "rerun", [row])
    actions.blobs[70] = kept
    result = sweep(store, actions)
    assert (result["ingested"], result["pending"], result["unresolved"]) == (1, 0, 0)


def test_compare_names_what_an_outside_inventory_lists_and_the_archive_lacks(tmp_path):
    store = small_store(tmp_path / "store")
    row = tool.rows(store)[0][2]
    inventory = tmp_path / "inventory.jsonl"

    def report(*entries):
        inventory.write_text("".join(json.dumps(entry) + "\n" for entry in entries))
        return tool.compare(store, [inventory])

    good = dict(path=row["path"], sha256=row["sha256"])
    assert report(good)["ok"] and report(good)["held"] == 1
    assert not report()["ok"]                                                    # an empty inventory proves nothing
    assert "not in the archive" in report(good, dict(path="missing", sha256="0" * 64))["problems"][0]
    assert "other bytes" in report(dict(good, sha256="0" * 64))["problems"][0]
    absent = dict(id=9, name="market-brief-receipt-2026-12-09-PREMARKET-9", digest="sha256:0", workflow_run=dict(id=9))
    assert "artifact 9" in report(absent)["problems"][0]
    assert report(good, dict(absent, name="github-pages"))["ignored"] == 1
    tool.object_path(store, row["sha256"]).unlink()
    assert "not in the archive" in report(good)["problems"][0]


def test_verify_history_catches_a_row_deleted_together_with_its_object(tmp_path, capsys):
    remote = bare(tmp_path / "remote.git")
    store = small_store(tmp_path / "store")
    tool.push(store, str(remote), tmp_path / "work", "one")
    clone = full_clone(remote, tmp_path / "clone")
    assert tool.main(["verify", "--history", "--store", str(clone)]) == 0
    shard, _, row = tool.rows(clone)[0]
    git("rm", "-q", f"objects/{row['sha256'][:2]}/{row['sha256']}", f"manifests/{shard}", cwd=clone)
    git("-c", "user.name=x", "-c", "user.email=x@invalid", "commit", "-qm", "gone", cwd=clone)
    (clone / "manifests").mkdir(exist_ok=True)
    assert tool.verify(clone)["ok"]                                              # nothing left to notice
    capsys.readouterr()
    assert tool.main(["verify", "--history", "--store", str(clone)]) == 1
    assert "rewrote or deleted" in capsys.readouterr().out
    assert tool.main(["verify", "--history", "--store", str(store)]) == 1        # not a clone: says so


def test_the_sweep_stores_the_same_path_the_laptop_capture_uses(tmp_path):
    """A receipt already seeded from a laptop capture and the same artifact swept by the workflow are one row."""
    actions = Actions()
    data = actions.add(11, "market-brief-receipt-2026-12-09-PREMARKET-500")
    seeded = tmp_path / "zips"
    seeded.mkdir()
    (seeded / "2026-12-09_market-brief-receipt-2026-12-09-PREMARKET-500_11.zip").write_bytes(data)
    store = tmp_path / "store"
    tool.ingest_artifacts(store, "seed", "laptop", [seeded])
    assert sweep(store, actions)["candidates"] == 0   # known by its artifact id from the store's own rows
    assert len(content_rows(store)) == 1


def test_a_digest_mismatch_or_a_failed_download_is_reported_and_nothing_of_it_is_stored(tmp_path):
    actions = Actions()
    actions.add(11, "market-brief-receipt-2026-12-09-PREMARKET-500", digest="sha256:" + "0" * 64)
    actions.add(12, "market-brief-attempt-2026-12-09-PREMARKET")
    del actions.blobs[12]
    actions.add(13, "market-brief-receipt-2026-12-09-OPEN_1M-501")
    actions.blobs[14] = b"not a zip"
    actions.entries.append(dict(id=14, name="market-brief-receipt-2026-12-09-OPEN_30M-502", expired=False,
                                created_at="2026-12-09T15:00:00Z", size_in_bytes=9, digest=None,
                                workflow_run=dict(id=502, head_branch="main", repository_id=1, head_repository_id=1)))
    result = sweep(tmp_path / "store", actions)
    assert result["ingested"] == 1 and result["download_errors"] == 2
    assert result["digest_mismatches"] == ["2026-12-09_market-brief-receipt-2026-12-09-PREMARKET-500_11.zip"]
    # Nothing of the failed artifacts is stored. A content failure (digest mismatch, not a zip) is recorded as a small
    # note of its own; a failed download is not evidence about the artifact and leaves no row (retried next push).
    kinds_ = sorted(row["kind"] for row in content_rows(tmp_path / "store"))
    assert kinds_ == ["receipt", "sweep-attempt", "sweep-attempt"]
    # MI-ULTRAREVIEW-02-R1: the three still being retried are recorded pending, so no later listing has to find them.
    store_rows = [row for _, _, row in tool.rows(tmp_path / "store")]
    assert tool.sweep_pending(store_rows, SOURCE).keys() == {"11", "12", "14"}
    assert result["unresolved"] == 3 and result["quarantined"] == []


def test_the_sweep_is_bounded_oldest_first_and_defers_the_rest(tmp_path):
    actions = Actions()
    for identity in range(1, 8):
        actions.add(identity, f"market-brief-receipt-2026-12-09-PREMARKET-{500 + identity}")
    result = sweep(tmp_path / "store", actions, limit=3)
    assert result["ingested"] == 3 and result["deferred"] == 4
    assert sorted(int(row["artifact_id"]) for row in content_rows(tmp_path / "store")) == [1, 2, 3]
    assert tool.sweep_pending([row for _, _, row in tool.rows(tmp_path / "store")], SOURCE).keys() == {
        "4", "5", "6", "7"}, "the deferred four are recorded pending"
    ticks = iter(range(0, 1000, 40))
    timed = sweep(tmp_path / "timed", actions, budget=75.0, clock=lambda: next(ticks))
    assert timed["ingested"] == 1 and timed["deferred"] == 6    # the time budget stops it, not an error


def test_a_malformed_listing_is_an_error(tmp_path):
    with pytest.raises(SystemExit, match="listing malformed"):
        tool.sweep_artifacts(tmp_path / "store", "b", SOURCE, (), lambda request: [], lambda request: b"")
    with pytest.raises(SystemExit, match="OWNER/NAME"):
        tool.sweep_artifacts(tmp_path / "store", "b", "../../etc", (), lambda request: {}, lambda request: b"")


def test_one_push_carries_the_run_its_bundle_and_the_earlier_accounting_and_restores_byte_for_byte(tmp_path):
    remote = seeded(tmp_path / "archive.git")
    url = f"file://{remote}"
    actions = Actions()
    environment = dict(GITHUB_RUN_ID="600", GITHUB_RUN_ATTEMPT="1", CHECKPOINT="PREMARKET")

    def archive(runs, run_id):
        return tool.archive_run(runs, tmp_path / "scratch", runs / "continuity/bundle.json", url, SOURCE,
                                dict(environment, GITHUB_RUN_ID=run_id), gh_json=actions.json,
                                gh_bytes=actions.bytes)

    first = tmp_path / "first" / "runs"
    run_folder(first, **ACCEPTED)
    (first / "continuity").mkdir()
    (first / "continuity" / "bundle.json").write_text(json.dumps(dict(updated_by_run="one")))
    result = archive(first, "600")
    assert result["state"] == "archived" and result["push"]["pushed"] and result["sweep"]["ingested"] == 0
    # The first run's receipt and attempt record exist only after its push; the second run's push sweeps them.
    receipt = actions.add(21, f"market-brief-receipt-{TUE}-PREMARKET-600", dict(outcome="published", published=True),
                          run=600)
    attempt = actions.add(22, f"market-brief-attempt-{TUE}-PREMARKET", run=600)
    second = tmp_path / "second" / "runs"
    run_folder(second, checkpoint="OPEN_1M", attempt=False, **REJECTED)   # a rejected run: nothing of its own
    result = archive(second, "601")
    assert result["state"] == "not_eligible" and result["run"]["files"] == 0
    assert result["sweep"]["ingested"] == 2 and result["push"]["pushed"] and "error" not in result
    assert not (tmp_path / "scratch").exists()   # the store and the clone are removed from runner temp

    clone = full_clone(remote, tmp_path / "clone")
    report = tool.verify(clone)
    assert report["ok"] and report["unreferenced_objects"] == 0
    restored = tmp_path / "restored"
    assert tool.restore(clone, restored)["ok"]
    prefix = restored / "runs" / TUE / "PREMARKET" / "600"
    for path in sorted(p for p in first.rglob("*") if p.is_file() and "continuity" not in p.parts):
        assert (prefix / "runs" / path.relative_to(first)).read_bytes() == path.read_bytes()
    assert (prefix / "continuity" / "bundle.json").read_bytes() == (first / "continuity/bundle.json").read_bytes()
    assert (restored / "artifacts" / f"2026-12-09_market-brief-receipt-{TUE}-PREMARKET-600_21.zip").read_bytes() \
        == receipt
    assert (restored / "artifacts" / f"2026-12-09_market-brief-attempt-{TUE}-PREMARKET_22.zip").read_bytes() \
        == attempt
    assert not list(restored.glob(f"runs/{TUE}/OPEN_1M/*"))
    # The operator's check, from the archive alone: the last published run is archived.
    state = tool.status(clone)
    assert state["ok"] and state["last_archived_run"]["run_id"] == "600"
    assert state["last_published_run"]["run_id"] == "600" and state["published_or_accepted_without_run"] == []


def test_a_sweep_that_cannot_list_still_pushes_the_run_and_is_reported(tmp_path):
    remote = seeded(tmp_path / "archive.git")
    runs = tmp_path / "runs"
    run_folder(runs, **ACCEPTED)

    def broken(request):
        raise SystemExit("GitHub API request failed")

    result = tool.archive_run(runs, tmp_path / "scratch", None, f"file://{remote}", SOURCE,
                              dict(GITHUB_RUN_ID="600"), gh_json=broken, gh_bytes=broken)
    assert result["state"] == "sweep_incomplete" and result["push"]["pushed"]
    assert tool.status(full_clone(remote, tmp_path / "clone"))["last_archived_run"]["run_id"] == "600"


def test_status_names_a_published_run_whose_folder_is_not_in_the_archive(tmp_path):
    zips = tmp_path / "zips"
    zips.mkdir()
    for run, outcome, extra in ((700, "published", {}), (701, "synthesis_rejected", {}),
                                (702, "published_data_only", {}), (703, "recorded_without_page",
                                                                   dict(continuity="advanced"))):
        (zips / f"2026-12-09_market-brief-receipt-2026-12-09-PREMARKET-{run}_{run}0.zip").write_bytes(
            artifact_zip("r.json", dict(dict(outcome=outcome, session_date="2026-12-09", checkpoint="PREMARKET",
                                             published=outcome.startswith("published")), **extra)))
    (zips / "2026-12-09_market-brief-run-PREMARKET-700_7001.zip").write_bytes(artifact_zip("x/metadata.json", {}))
    store = tmp_path / "store"
    tool.ingest_artifacts(store, "b", "test", [zips])
    state = tool.status(store)
    assert state["ok"] is False and state["last_archived_run"]["run_id"] == "700"
    assert state["last_published_run"]["run_id"] == "702" and state["receipts_checked"] == 4
    assert [entry["run_id"] for entry in state["published_or_accepted_without_run"]] == ["702", "703"]
    assert tool.main(["status", "--store", str(store)]) == 1


# --- 4. credentials -----------------------------------------------------------------------------------------------

@pytest.fixture
def recorded(tmp_path, monkeypatch):
    """A `git` first on PATH that records every argv and its whole environment, then runs the real git."""
    folder = tmp_path / "bin"
    folder.mkdir()
    log = tmp_path / "git-record"
    log.mkdir()
    wrapper = folder / "git"
    wrapper.write_text(f"""#!/bin/sh
n=$(ls "{log}" | wc -l)
printf '%s\\n' "$@" > "{log}/$n.argv"
env > "{log}/$n.env"
exec "{REAL_GIT}" "$@"
""")
    wrapper.chmod(0o755)
    monkeypatch.setenv("PATH", f"{folder}{os.pathsep}{os.environ['PATH']}")
    # Secrets of the Brief job that the archive's git must never inherit.
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-SECRET-not-for-git")
    monkeypatch.setenv("GH_TOKEN", "ghs_READ-TOKEN-not-for-git")
    monkeypatch.setenv("MB_ARCHIVE_TOKEN", TOKEN)
    return log


class GitHTTP(BaseHTTPRequestHandler):
    """git's own smart-HTTP backend behind Basic authentication: the shape of a private GitHub repository."""

    def serve(self):
        if (self.headers.get("User-Agent") or "").startswith("git/"):  # a program on the machine may probe open ports
            self.server.seen.append(self.headers.get("Authorization"))
        if self.headers.get("Authorization") != f"basic {BASIC}":
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="archive"')
            self.end_headers()
            return
        path, _, query = self.path.partition("?")
        length = int(self.headers.get("Content-Length") or 0)
        environment = dict(
            PATH=os.environ["PATH"], GIT_PROJECT_ROOT=str(self.server.root), GIT_HTTP_EXPORT_ALL="1",
            REQUEST_METHOD=self.command, PATH_INFO=path, QUERY_STRING=query, REMOTE_USER="archive",
            CONTENT_TYPE=self.headers.get("Content-Type") or "", CONTENT_LENGTH=str(length),
            HTTP_CONTENT_ENCODING=self.headers.get("Content-Encoding") or "",
            GIT_PROTOCOL=self.headers.get("Git-Protocol") or "")
        done = subprocess.run([REAL_GIT, "http-backend"], input=self.rfile.read(length), capture_output=True,
                              env=environment, check=False)
        head, _, body = done.stdout.partition(b"\r\n\r\n")
        headers = dict(line.split(": ", 1) for line in head.decode().split("\r\n") if ": " in line)
        self.send_response(int(headers.pop("Status", "200").split()[0]))
        for key, value in headers.items():
            self.send_header(key, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = do_POST = serve

    def log_message(self, *args):
        pass


@pytest.fixture
def private_remote(tmp_path):
    root = tmp_path / "served"
    root.mkdir()
    bare(root / "archive.git")
    server = ThreadingHTTPServer(("127.0.0.1", 0), GitHTTP)
    server.root, server.seen = root, []
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{server.server_address[1]}/archive.git"
    # Another program on the machine may look at the new port first, as one did on 2026-12-22: not the archive's doing.
    with pytest.raises(HTTPError, match="401"):
        urlopen(Request(url, headers={"User-Agent": "a port scanner"}), timeout=30)
    yield server, url, root / "archive.git"
    server.shutdown()
    thread.join(timeout=5)


def small_store(path, text="evidence"):
    tool.init(path)
    digest = tool.put(path, text.encode())
    tool.add_rows(path, f"b-{text}", [dict(path=f"runs/{text}", kind="run-file", size=len(text), sha256=digest)])
    return path


def test_the_token_authenticates_clone_and_push_without_ever_entering_argv_a_url_or_a_config_file(
        tmp_path, recorded, private_remote, monkeypatch, capsys):
    server, url, served = private_remote
    snapshots = []
    copy_new = tool.copy_new

    def snapshotting(store, clone, present=()):
        # Every file git wrote into the clone's administrative directory, read while the clone still exists.
        for path in sorted((Path(clone) / ".git").rglob("*")):
            if path.is_file():
                snapshots.append((path.relative_to(clone).as_posix(), path.read_bytes()))
        return copy_new(store, clone, present)

    monkeypatch.setattr(tool, "copy_new", snapshotting)
    workdir = tmp_path / "work" / "clone"
    for text in ("one", "two"):   # an empty remote, then one that already holds an archive
        code = tool.main(["push", "--store", str(small_store(tmp_path / text, text)), "--remote", url,
                          "--workdir", str(workdir), "--token-env", "MB_ARCHIVE_TOKEN"])
        assert code == 0
    printed = capsys.readouterr()
    assert json.loads(printed.out.split("\n{", 1)[0])["pushed"] is True

    # It authenticated: the server refuses anything but this token, and holds both pushes.
    assert server.seen and set(server.seen) == {f"basic {BASIC}"}
    clone = full_clone(served, tmp_path / "check")
    assert tool.verify(clone)["ok"] and len(tool.rows(clone)) == 2

    # Never in argv, never in a URL.
    argvs = [path.read_text() for path in sorted(recorded.glob("*.argv"))]
    assert len(argvs) >= 10 and any(argv.startswith("clone\n") for argv in argvs)
    for argv in argvs:
        assert TOKEN not in argv and BASIC not in argv and "x-access-token" not in argv and "@" not in argv
    # In git's environment only as the extraheader value, scoped to the remote's origin; no other secret at all.
    origin = url.rsplit("/", 1)[0]
    for path in sorted(recorded.glob("*.env")):
        environment = dict(line.split("=", 1) for line in path.read_text().splitlines() if "=" in line)
        holders = [key for key, value in environment.items() if TOKEN in value or BASIC in value]
        assert len(holders) == 1 and holders[0].startswith("GIT_CONFIG_VALUE_")
        index = holders[0].rsplit("_", 1)[1]
        assert environment[f"GIT_CONFIG_KEY_{index}"] == f"http.{origin}/.extraheader"
        assert environment[holders[0]] == f"AUTHORIZATION: basic {BASIC}"
        assert "OPENROUTER_API_KEY" not in environment and "GH_TOKEN" not in environment
        assert "MB_ARCHIVE_TOKEN" not in environment
        assert environment["GIT_CONFIG_GLOBAL"] == os.devnull and environment["GIT_TERMINAL_PROMPT"] == "0"
    # Never in a config file (or any other file) of the clone, which is gone afterwards.
    assert any(name == ".git/config" for name, _ in snapshots)
    for name, data in snapshots:
        assert TOKEN.encode() not in data and BASIC.encode() not in data, name
        if name == ".git/config":
            assert b"extraheader" not in data and b"credential" not in data and b"@" not in data
    assert not workdir.exists()
    # Never in the tool's output.
    assert TOKEN not in printed.out + printed.err and BASIC not in printed.out + printed.err
    # The clone is shallow, blob-less and sparse, so its cost does not grow with the archive.
    cloned = next(argv for argv in argvs if argv.startswith("clone\n")).splitlines()
    assert {"--depth=1", "--filter=blob:none", "--sparse", "--no-tags"} <= set(cloned)
    assert not any("--force" in argv or argv.splitlines()[0] == "push" and "+" in argv for argv in argvs)


def test_a_refused_token_fails_without_echoing_it_and_leaves_nothing_behind(tmp_path, recorded, private_remote,
                                                                           monkeypatch, capsys):
    server, url, served = private_remote
    monkeypatch.setenv("MB_ARCHIVE_TOKEN", "ghp_WRONGtoken")
    workdir = tmp_path / "work" / "clone"
    with pytest.raises(SystemExit) as refused:
        tool.main(["push", "--store", str(small_store(tmp_path / "s")), "--remote", url, "--workdir", str(workdir),
                   "--token-env", "MB_ARCHIVE_TOKEN"])
    wrong = base64.b64encode(b"x-access-token:ghp_WRONGtoken").decode()
    printed = capsys.readouterr()
    for text in (str(refused.value), printed.out, printed.err):
        assert "ghp_WRONGtoken" not in text and wrong not in text and "127.0.0.1" not in text
    assert str(refused.value) == "git clone failed (128)"
    assert not workdir.exists() and server.seen == [f"basic {wrong}"]
    assert git("rev-list", "--all", "--count", cwd=served).strip() == "0"


@pytest.mark.parametrize(("remote", "message"), [
    ("https://x-access-token:secret@github.com/owner/archive.git", "must not carry credentials"),
    ("https://user@github.com/owner/archive.git", "must not carry credentials"),
    ("http://example.invalid/owner/archive.git", "only sent over https"),
    ("/tmp/local/archive.git", "only sent to an http(s) remote"),
])
def test_a_token_is_never_put_where_it_could_leak(remote, message):
    with pytest.raises(SystemExit, match=re.escape(message)):
        tool.git_env(remote, TOKEN)


def test_a_url_with_credentials_is_refused_even_without_a_token(tmp_path, monkeypatch):
    monkeypatch.setattr(tool, "git", lambda *a, **k: pytest.fail("git must not run"))
    with pytest.raises(SystemExit, match="must not carry credentials"):
        tool.push(small_store(tmp_path / "s"), "https://token@github.com/owner/archive.git", tmp_path / "w", "m")


def test_scrub_removes_both_forms_of_the_token():
    assert tool.scrub(f"a {TOKEN} b {BASIC} c", TOKEN) == "a *** b *** c"


@pytest.mark.parametrize(("answer", "expected"), [
    (b'{"private": true}', True), (b'{"private": false}', False), (b'{"private": "true"}', False),
    (b'{}', False), (b'[]', False), (b'not json', False), (OSError("no route"), False),
])
def test_the_private_check_fails_closed_and_sends_the_token_only_to_the_api(monkeypatch, answer, expected):
    """No network: the opener is replaced. Anything but GitHub saying `private: true` is not private."""
    asked = []

    class Opener:
        def open(self, request, timeout=None):
            asked.append((request.full_url, dict(request.header_items())))
            if isinstance(answer, Exception):
                raise answer
            return io.BytesIO(answer)

    monkeypatch.setattr(tool.urllib.request, "build_opener", lambda *handlers: Opener())
    assert tool.repository_is_private("owner/archive", TOKEN) is expected
    assert asked == [("https://api.github.com/repos/owner/archive",
                      {"Authorization": f"Bearer {TOKEN}", "Accept": "application/vnd.github+json",
                       "User-agent": "market-brief-archive"})]


# --- push mechanics: never forced, replayed on a moved tip, append-only, verified ---------------------------------

def test_a_push_that_loses_the_race_is_replayed_on_the_new_tip_never_forced(tmp_path, recorded, monkeypatch):
    remote = bare(tmp_path / "archive.git")
    url = f"file://{remote}"
    assert tool.push(small_store(tmp_path / "s0", "zero"), url, tmp_path / "w", "zero")["pushed"]
    real, raced = tool.git, []

    def racing(*args, **kwargs):
        if args[0] == "push" and not raced:
            raced.append(True)
            monkeypatch.setattr(tool, "git", real)
            assert tool.push(small_store(tmp_path / "s1", "other"), url, tmp_path / "w-other", "other")["pushed"]
            monkeypatch.setattr(tool, "git", racing)
        return real(*args, **kwargs)

    monkeypatch.setattr(tool, "git", racing)
    result = tool.push(small_store(tmp_path / "s2", "mine"), url, tmp_path / "w", "mine", backoff=0)
    assert result["pushed"] and result["push_attempts"] == 2
    clone = full_clone(remote, tmp_path / "clone")
    assert tool.verify(clone)["ok"] and {r["path"] for _, _, r in tool.rows(clone)} == {
        "runs/zero", "runs/other", "runs/mine"}
    assert git("log", "--format=%s", cwd=clone).split() == ["mine", "other", "zero"]
    argvs = [path.read_text().splitlines() for path in sorted(recorded.glob("*.argv"))]
    assert ["rebase", "--quiet", "--onto", "origin/main", "HEAD~1"] in argvs
    assert not any(any(arg.startswith(("--force", "-f", "+")) for arg in argv) for argv in argvs if argv[0] == "push")


def test_a_commit_that_would_rewrite_or_delete_an_archived_file_is_refused(tmp_path, monkeypatch):
    remote = bare(tmp_path / "archive.git")
    url = f"file://{remote}"
    assert tool.push(small_store(tmp_path / "s0", "zero"), url, tmp_path / "w", "zero")["pushed"]
    before = git("rev-parse", "main", cwd=remote)
    copy_new = tool.copy_new

    def vandal(store, clone, present=()):
        copied = copy_new(store, clone, present)
        (Path(clone) / "ARCHIVE-STORE.json").write_text('{"format": "mb-archive-store/1"}\n\n')
        return copied

    monkeypatch.setattr(tool, "copy_new", vandal)
    with pytest.raises(SystemExit, match="would delete or rewrite an archived file"):
        tool.push(small_store(tmp_path / "s1", "one"), url, tmp_path / "w", "one")
    assert git("rev-parse", "main", cwd=remote) == before


def test_a_remote_that_is_not_an_archive_store_is_never_written_to(tmp_path):
    remote = bare(tmp_path / "other.git")
    work = tmp_path / "seed"
    git("clone", "--quiet", str(remote), str(work))
    (work / "README.md").write_text("some other repository\n")
    git("add", "README.md", cwd=work)
    git("-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "--quiet", "-m", "seed", cwd=work)
    git("push", "--quiet", "origin", "HEAD:refs/heads/main", cwd=work)
    before = git("rev-parse", "main", cwd=remote)
    with pytest.raises(SystemExit, match="not an archive store"):
        tool.push(small_store(tmp_path / "s"), f"file://{remote}", tmp_path / "w", "m")
    assert git("rev-parse", "main", cwd=remote) == before


def test_the_sparse_push_leaves_every_earlier_object_in_place(tmp_path):
    remote = bare(tmp_path / "archive.git")
    url = f"file://{remote}"
    for number in range(4):
        result = tool.push(small_store(tmp_path / f"s{number}", f"n{number}"), url, tmp_path / "w", f"n{number}")
        assert result["pushed"] and result["objects_copied"] == 1
        assert result["verify"].get("objects_not_reread", 0) == number   # earlier bytes are not downloaded again
    assert tool.push(small_store(tmp_path / "s3"), url, tmp_path / "w", "again")["pushed"] is True
    clone = full_clone(remote, tmp_path / "clone")
    report = tool.verify(clone)
    assert report["ok"] and report["objects"] == 5 and report["rows"] == 5
    assert set(git("log", "--format=", "--name-status", cwd=clone).split()[::2]) == {"A"}


# --- the workflow -------------------------------------------------------------------------------------------------

def brief_steps():
    """(name, text) of each step of the brief job, by the workflow's own two-space layout (no YAML dependency)."""
    text = (ROOT / ".github/workflows/schedule.yml").read_text()
    job = text.split("\n  brief:\n", 1)[1].split("\n  cloudflare-smoke:\n", 1)[0]
    chunks = job.split("\n      - ")[1:]
    return [(chunk.split("\n", 1)[0].removeprefix("name: ").strip(), chunk) for chunk in chunks]


PUSH = "Push this run to the private archive repository"


def test_the_workflow_push_is_off_by_default_never_gates_the_run_and_keeps_the_pinned_last_steps():
    steps = brief_steps()
    names = [name for name, _ in steps]
    index = names.index(PUSH)
    step = steps[index][1]
    condition = next(line for line in step.splitlines() if line.strip().startswith("if:"))
    assert condition.strip().startswith("if: always() && vars.MB_ARCHIVE_PUSH == 'true' && ")
    assert "inputs.experiment != true" in condition and "inputs.commissioning != true" in condition
    assert "steps.checkpoint.outputs.run == 'true'" in condition
    # Coverage is the tool's rule, from the run's metadata: no step outcome narrows it (B-10).
    assert "steps.continuity" not in condition and "success()" not in condition
    assert "continue-on-error: true" in step and "timeout-minutes: 3" in step and "id: archive_push" in step
    # After every page, continuity and run-archive step; the attempt record and the receipt stay last, in order,
    # followed only by the operational alarm, which reads the receipt (MI-BRIEF-HARDENING-03, on this line).
    for earlier in ("Upload accepted continuity bundle", "Retry Pages deployment once",
                    "End the run red for a refused price credential",
                    "Archive this run's evidence, context, narrative, and metadata"):
        assert names.index(earlier) < index
    assert names[index + 1:] == ["Name this run's paid synthesis attempt",
                                 "Upload the paid synthesis attempt record",
                                 "Write this checkpoint's receipt", "Upload the checkpoint receipt",
                                 "Raise this checkpoint's operational alarm"]
    # Nothing else in the workflow mentions the archive switch or its secret.
    text = (ROOT / ".github/workflows/schedule.yml").read_text()
    # comment + condition, and the public copy's warning when the archive is off
    assert text.count("MB_ARCHIVE_PUSH") == 3 and text.count("secrets.MB_ARCHIVE_TOKEN") == 1


def test_the_workflow_never_puts_the_token_in_a_url_or_an_argument():
    step = dict(brief_steps())[PUSH]
    script = step.split("        run: |\n", 1)[1]
    assert "TOKEN" not in script and "x-access-token" not in step and "@github.com" not in step
    assert "MB_ARCHIVE_TOKEN: ${{ secrets.MB_ARCHIVE_TOKEN }}" in step
    assert "secrets." not in script and "${{" not in script
    assert 'archive-run --runs runs --bundle runs/continuity/bundle.json' in script
    assert '--scratch "$RUNNER_TEMP/mb-archive" --source-repository "$GITHUB_REPOSITORY"' in script


def test_the_push_outcome_reaches_the_receipt_step():
    receipt = dict(brief_steps())["Write this checkpoint's receipt"]
    assert "RECEIPT_ARCHIVE_PUSH: ${{ steps.archive_push.outcome }}" in receipt
    assert "RECEIPT_ARCHIVE_PUSH_RESULT: ${{ steps.archive_push.outputs.result }}" in receipt


# DB-25 pinned what this workflow installs. Exactly those edits are undone before the comparison below, so the baseline
# stands and every other change to the workflow still fails it.
DB25_EDITS = {
    "python -m pip install -c constraints.txt -e .": "python -m pip install -e .",
    "actions/checkout@11d5960a326750d5838078e36cf38b85af677262 # v4.4.0":
        "actions/checkout@v4",
    "actions/setup-python@a26af69be951a213d495a4c3e4e4022e16d87065 # v5.6.0":
        "actions/setup-python@v5",
    "actions/upload-artifact@ea165f8d65b6e75b540449e92b4886f43607fa02 # v4.6.2":
        "actions/upload-artifact@v4",
    "actions/configure-pages@983d7736d9b0ae728b81ab479565c72886d7745b # v5.0.0":
        "actions/configure-pages@v5",
    "actions/upload-pages-artifact@7b1f4a764d45c48632c6b24a0339c27f5614fb0b # v4.0.0":
        "actions/upload-pages-artifact@v3",
    "actions/deploy-pages@d6db90164ac5ed86f2b6aed7e0febac5b3c0c03e # v4.0.5":
        "actions/deploy-pages@v4",
}


def without_db25_pins(text):
    for pinned, before in DB25_EDITS.items():
        text = text.replace(pinned, before)
    return text


def without_run_custody(text):
    """MB_RUN_CUSTODY unset: its step is skipped and the upload's path reads `runs/`. Taken out the same way here, so
    the baseline stands for that switch too."""
    start = text.index("      - name: Make the copy of this run that may be public\n")
    end = text.index("      - name: Archive this run's evidence, context, narrative, and metadata\n")
    path = "${{ vars.MB_RUN_CUSTODY == 'on' && format('{0}/public-run/', runner.temp) || 'runs/' }}"
    assert text.count(path) == 1
    return (text[:start] + text[end:]).replace(path, "runs/")


def test_with_the_archive_off_nothing_but_the_gated_step_and_two_receipt_inputs_was_added():
    """Against the workflow this change started from: removing the gated step and the two receipt inputs gives it
    back line for line, so a run with MB_ARCHIVE_PUSH unset executes exactly the steps it executed before."""
    text = without_run_custody(without_db25_pins((ROOT / ".github/workflows/schedule.yml").read_text()))
    start = text.index(f"      - name: {PUSH}\n")
    end = text.index("      - name: Name this run's paid synthesis attempt\n")
    without = text[:start] + text[end:]
    inputs = [line for line in without.splitlines() if "ARCHIVE_PUSH" in line or "(the archive is off)" in line]
    assert len(inputs) == 3
    without = "\n".join(line for line in without.splitlines() if line not in inputs) + "\n"
    assert hashlib.sha256(without.encode()).hexdigest() == BASELINE_WORKFLOW_SHA256


# The workflow this line carried before the archive step was merged in (the design-standard source, `aee01a8`): it
# already holds the consolidation's operational alarm step. On Brief main `ee01b64`, where the archive candidate was
# written, the same property held against e66741bb8cc207981bbb2d5881923f851988590037026c024063af44b4309337.
BASELINE_WORKFLOW_SHA256 = "06d47be90c927b452675ec7dc6986529eddc87908784c2ec4322a9090a59a0c2"
