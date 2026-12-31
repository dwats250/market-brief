"""MI-FOUNDATION-02-R1, prepared and not active: the punctual receipt-audit trigger.

GitHub's schedule started the 23:30 UTC audit 3h53m to 17h24m late. The existing Cloudflare clock now also dispatches
`receipt-audit.yml` at 23:30 UTC naming the exchange date (`trigger: punctual`); GitHub's schedule stays as a later
backstop. Both run with `--once`: a double-fired tick or the backstop does not audit a session again once an earlier
punctual run shows it reached a verdict, and audits it otherwise. The Worker runs under Node against a scripted GitHub
(see test_cloudflare_liveness); nothing leaves the machine.
"""

from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_cloudflare_liveness import ENV, TICK, run_202, utc, worker  # noqa: F401 - the Node fixture
from test_receipt_audit import EVENING, MON, REPO, FakeGitHub, full_day

from market_brief import audit, cli
from market_brief.schedule import scheduled_checkpoint

ROOT = Path(__file__).resolve().parents[1]
AUDIT_CRON = "30 23 * * MON-FRI"
WORKFLOW = (ROOT / ".github/workflows/receipt-audit.yml").read_text()


# --- the Worker: one dispatch naming the exchange date, and nothing else ---------------------------------------------

@pytest.mark.parametrize(("at", "date"), [("2026-12-17T23:30:00+00:00", "2026-12-17"),   # EST: 18:30 ET
                                          ("2026-07-06T23:30:00+00:00", "2026-07-06"),   # EDT: 19:30 ET
                                          ("2026-11-27T23:30:00+00:00", "2026-11-27")])  # early close
def test_the_audit_tick_dispatches_one_audit_for_the_exchange_date(worker, at, date):  # noqa: F811
    result = worker.tick(utc(at), [run_202()], cron=AUDIT_CRON)
    assert result.error is None
    audits = [r for r in result.requests if r["path"] == "actions/workflows/receipt-audit.yml/dispatches"]
    assert len(result.requests) == len(audits) == 1, "no liveness read, no wake"
    assert audits[0]["method"] == "POST" and audits[0]["body"] == dict(ref="main",
                                                                       inputs=dict(date=date, trigger="punctual"))
    assert {"audit": "dispatched", "date": date, "scheduled": at.replace("+00:00", ".000Z")} in [
        __import__("json").loads(line) for line in result.logs]


def test_a_wake_tick_is_unchanged(worker):  # noqa: F811
    result = worker.tick(TICK, [run_202()])
    assert not any("receipt-audit" in r["path"] for r in result.requests)
    assert result.dispatches == [{"ref": "main", "inputs": {"cloudflare_wakeup": "true"}}]


def test_a_refused_audit_dispatch_fails_the_tick_loudly(worker):  # noqa: F811
    result = worker.tick(utc("2026-12-17T23:30:00+00:00"), cron=AUDIT_CRON, audit_dispatch_status=422)
    assert result.error == "GitHub audit dispatch failed with HTTP 422"
    assert any("github_audit_dispatch_rejected" in line and "2026-12-17" in line for line in result.logs)


def test_the_token_never_reaches_the_audit_log_or_body(worker):  # noqa: F811
    result = worker.tick(utc("2026-12-17T23:30:00+00:00"), cron=AUDIT_CRON)
    assert ENV["GH_DISPATCH_TOKEN"] not in " ".join(result.logs) + str([r["body"] for r in result.requests])


def test_twenty_three_thirty_is_never_a_checkpoint_wake():
    from datetime import datetime, timezone
    for day in ("2026-01-12", "2026-07-06", "2026-11-27"):
        assert scheduled_checkpoint(datetime.fromisoformat(f"{day}T23:30:00").replace(tzinfo=timezone.utc)) is None


# --- the workflow: named for the date, once per session, backstop after the punctual dispatch -----------------------

def test_the_workflow_names_a_punctual_run_for_its_date_and_audits_once():
    assert "format('Receipt audit {0} (punctual)', inputs.date)" in WORKFLOW
    assert audit.PUNCTUAL_TITLE == "Receipt audit {} (punctual)"
    job = WORKFLOW.split("jobs:", 1)[1]
    assert 'if [ "$AUDIT_TRIGGER" = "punctual" ] || [ "$GITHUB_EVENT_NAME" = "schedule" ]; then' in job
    assert '--date "$AUDIT_DATE" $once' in job and "receipt-audit $once" in job
    assert "a punctual audit must name its exchange date" in job
    assert "trigger:" in WORKFLOW.split("jobs:", 1)[0]


# --- one audit per session ---------------------------------------------------------------------------------------

def run(run_id, date=MON, status="completed", conclusion="failure", title=None, path=audit.AUDIT_WORKFLOW_PATH,
        branch="main"):
    return dict(id=run_id, display_title=title or audit.PUNCTUAL_TITLE.format(date), path=path, status=status,
                conclusion=conclusion, head_branch=branch)


def step(name, conclusion, status="completed"):
    return dict(name=name, status=status, conclusion=conclusion)


AUDIT_STEP = "Audit today's checkpoint receipts"


def jobs(*steps, status="completed", conclusion=None):
    """A `GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs` answer for the one `audit` job."""
    return dict(total_count=1, jobs=[dict(id=1, name="audit", status=status, conclusion=conclusion,
                                          steps=[step("Set up job", "success"), *steps])])


SETUP_FAILURE = jobs(step("Install Market Brief", "failure"), step(AUDIT_STEP, "skipped"),
                     step(audit.VERDICT_STEP, "skipped"), conclusion="failure")
TIMED_OUT = jobs(step("Install Market Brief", "success"), step(AUDIT_STEP, "cancelled"),
                 step(audit.VERDICT_STEP, "skipped"), conclusion="failure")
QUEUED = dict(total_count=1, jobs=[dict(id=1, name="audit", status="queued", conclusion=None, steps=[])])
AUDIT_ERROR = jobs(step(AUDIT_STEP, "failure"), step(audit.VERDICT_STEP, "skipped"), conclusion="failure")  # exit 2
SHORTFALL = jobs(step(AUDIT_STEP, "failure"), step(audit.VERDICT_STEP, "success"), conclusion="failure")  # exit 1-7
PASSED = jobs(step(AUDIT_STEP, "success"), step(audit.VERDICT_STEP, "success"), conclusion="success")
RUNNING = jobs(step(AUDIT_STEP, None, status="in_progress"), step(audit.VERDICT_STEP, None, status="queued"),
               status="in_progress")


def answers(table):
    def jobs_of(run_id):
        answer = table.get(run_id, ValueError("GitHub API request failed"))
        if isinstance(answer, Exception):
            raise answer
        return answer
    return jobs_of


# The independent assurance finding: a matching earlier punctual run (ID 1, this run ID 2) that failed in setup, timed
# out or is still queued returned 1, so the backstop exited 0 as already audited a session nobody audited.
@pytest.mark.parametrize(("listed", "answer"), [
    (run(1, conclusion="failure"), SETUP_FAILURE),
    (run(1, conclusion="timed_out"), TIMED_OUT),
    (run(1, status="queued", conclusion=None), QUEUED),
])
def test_a_run_that_never_reached_a_verdict_does_not_suppress(listed, answer):
    assert audit.earlier_punctual([listed], MON, 2, answers({1: answer})) is None


def test_a_completed_audit_with_a_genuine_shortfall_suppresses_and_differs_from_setup_failure():
    listed = [run(1, conclusion="failure")]
    assert audit.earlier_punctual(listed, MON, 2, answers({1: SHORTFALL})) == 1
    assert audit.earlier_punctual(listed, MON, 2, answers({1: SETUP_FAILURE})) is None
    assert audit.earlier_punctual(listed, MON, 2, answers({1: AUDIT_ERROR})) is None


@pytest.mark.parametrize(("runs", "own", "table", "expected"), [
    ([], 900, {}, None),
    ([run(800)], 900, {800: SHORTFALL}, 800),                       # the punctual run audited (red or green)
    ([run(800, conclusion="success"), run(850)], 900, {800: PASSED, 850: PASSED}, 800),
    ([run(800), run(850)], 900, {800: SETUP_FAILURE, 850: SHORTFALL}, 850),  # the first never audited; the second did
    ([run(800, status="in_progress", conclusion=None)], 900, {800: RUNNING}, None),  # not yet a verdict: audit again
    ([run(800)], 900, {800: AUDIT_ERROR}, None),                    # exit 2: the audit could not verify
    ([run(800)], 900, {}, None),                                    # unreadable jobs: no evidence, audit again
    ([run(800)], 900, {800: {"jobs": "junk"}}, None),
    ([run(800)], 900, {800: dict(jobs=[dict(steps=[step(audit.VERDICT_STEP, "skipped")])])}, None),
    ([run(800, conclusion="cancelled")], 900, {800: SETUP_FAILURE}, None),
    ([run(950)], 900, {950: PASSED}, None),                         # a later run is not an earlier audit
    ([run(800, date="2026-11-20")], 900, {800: PASSED}, None),      # another session
    ([run(800, title="Receipt audit 2026-11-23 (manual)")], 900, {800: PASSED}, None),  # manual never stops punctual
    ([run(800, path=".github/workflows/schedule.yml")], 900, {800: PASSED}, None),
    ([run(800, branch="feature")], 900, {800: PASSED}, None),       # only the ref the scheduler dispatches counts
    ([run(800, branch=None)], 900, {800: PASSED}, None),
    ([run(800, branch="feature"), run(850)], 900, {800: PASSED, 850: SHORTFALL}, 850),
    ([run(800)], None, {800: PASSED}, 800),
    (["junk", dict(id="800", display_title=audit.PUNCTUAL_TITLE.format(MON), path=audit.AUDIT_WORKFLOW_PATH)],
     900, {800: PASSED}, None),
])
def test_an_earlier_punctual_audit_of_the_session_is_found(runs, own, table, expected):
    assert audit.earlier_punctual(runs, MON, own, answers(table)) == expected


def test_a_verdict_step_on_another_branch_never_suppresses_and_is_never_read():
    read = []

    def jobs_of(run_id):
        read.append(run_id)
        return PASSED
    assert audit.earlier_punctual([run(1, branch="mi-foundation-02/test")], MON, 2, jobs_of) is None
    assert read == []


@pytest.mark.parametrize(("code", "lines", "recorded"), [
    (7, ["INCOMPLETE SESSION / 2026-11-23 / below complete"], "verdict=7\n"),
    (1, ["MISSED / 2026-11-23 / 1 of 9 checkpoints left no receipt"], "verdict=1\n"),
    (2, ["AUDIT / 2026-11-23 / all 9 checkpoints left a receipt"], None),        # exit 2 is never a verdict
    (0, ["AUDIT ERROR / receipts could not be verified (ValueError)"], None),
    (1, ["AUDIT ERROR / receipts could not be verified (ValueError)"], None),
    (0, ["NOT AUDITED / 2026-11-23 / not auditable before 22:00"], None),
    (0, ["AUDIT / nothing to audit: before the first close"], None),
    (8, ["PAYOUT DATES END / 2026-12-31 / end Dec 31, 2026"], None),              # no session fails for the calendar
    (9, ["CREDENTIAL EXPIRY / 2026-12-22 / GH_DISPATCH_TOKEN ends 2026-12-29"], "verdict=9\n"),
    (10, ["AUDIT / 2026-11-23 / all 9 checkpoints left a receipt"], None),       # an unknown code
    ("7", ["INCOMPLETE SESSION / 2026-11-23 / below complete"], None),
    (True, ["AUDIT / 2026-11-23 / all 9 checkpoints left a receipt"], None),
    (0, [], None),
])
def test_record_verdict_writes_only_a_recognised_verdict(monkeypatch, tmp_path, code, lines, recorded):
    out = tmp_path / "out"
    monkeypatch.setenv("GITHUB_OUTPUT", str(out))
    cli.record_verdict(code, lines)
    assert (out.read_text() if out.exists() else None) == recorded


def test_the_workflow_marks_a_verdict_only_after_the_audit_command_reports_one():
    job = WORKFLOW.split("jobs:", 1)[1]
    assert f"- name: {AUDIT_STEP}\n        id: audit\n" in job
    marker = job.split(f"- name: {audit.VERDICT_STEP}\n", 1)[1]
    assert "if: ${{ !cancelled() && steps.audit.outputs.verdict != '' }}" in marker
    assert job.index(AUDIT_STEP) < job.index(audit.VERDICT_STEP)


class Listing(FakeGitHub):
    """The receipt-audit run listing and each run's jobs beside the artifact and run endpoints."""

    def __init__(self, runs, artifacts=(), broken=False, run_jobs=None):
        super().__init__(list(artifacts))
        self.audit_runs, self.broken, self.listed, self.run_jobs = runs, broken, [], run_jobs or {}

    def __call__(self, request):
        if "workflows/receipt-audit.yml/runs" in request[0]:
            self.listed.append(request[0])
            if self.broken:
                raise ValueError("GitHub API request failed")
            return dict(workflow_runs=self.audit_runs)
        if request[0].endswith("/jobs"):
            self.listed.append(request[0])
            run_id = int(request[0].split("/runs/", 1)[1].split("/", 1)[0])
            return answers(self.run_jobs)(run_id)
        return super().__call__(request)


def cli_run(monkeypatch, github, date=None, once=True, output=None):
    monkeypatch.setattr(audit, "utc_now", lambda: EVENING)
    monkeypatch.setattr(cli, "_gh_json", lambda request, runner=None: github(request))
    monkeypatch.setattr(cli, "_gh_bytes", lambda request, runner=None: (_ for _ in ()).throw(ValueError("none")))
    monkeypatch.setenv("GITHUB_RUN_ID", "900")
    if output is None:
        monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    else:
        monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    return cli.audit_receipts(SimpleNamespace(repository=REPO, date=date, branch="main", once=once))


@pytest.mark.parametrize("date", [MON, None])  # the punctual run names the date; the backstop derives it
def test_a_second_run_for_an_audited_session_does_nothing(monkeypatch, capsys, tmp_path, date):
    github = Listing([run(800)], run_jobs={800: SHORTFALL})
    assert cli_run(monkeypatch, github, date, output=tmp_path / "out") == 0
    assert capsys.readouterr().out == (f"AUDIT ONCE / {MON} / already audited by punctual run 800; this run does not "
                                       "audit it again (one audit per session)\n")
    assert f"created=%3E%3D{MON}" in github.listed[0] and github.listed[1] == f"repos/{REPO}/actions/runs/800/jobs"
    assert not (tmp_path / "out").exists(), "a run that did not audit never claims a verdict"


@pytest.mark.parametrize("answer", [SETUP_FAILURE, TIMED_OUT, QUEUED])
def test_the_backstop_audits_a_session_whose_punctual_run_never_reached_a_verdict(monkeypatch, capsys, answer):
    github = Listing([run(800)], full_day(MON, [c for c in audit.CHECKPOINTS if c != "HOURLY_1300"]),
                     run_jobs={800: answer})
    assert cli_run(monkeypatch, github, None) == 1
    assert capsys.readouterr().out.startswith(f"MISSED / {MON}")


def test_the_first_run_audits_and_records_its_verdict(monkeypatch, capsys, tmp_path):
    github = Listing([], full_day(MON, [c for c in audit.CHECKPOINTS if c != "HOURLY_1300"]))
    assert cli_run(monkeypatch, github, MON, output=tmp_path / "out") == 1
    assert capsys.readouterr().out.startswith(f"MISSED / {MON}")
    assert (tmp_path / "out").read_text() == "verdict=1\n"


@pytest.mark.parametrize(("result", "recorded"), [
    ((7, ["INCOMPLETE SESSION / 2026-11-23 / below complete"]), "verdict=7\n"),  # a genuine shortfall ran the audit
    ((0, ["AUDIT / 2026-11-23 / all 9 checkpoints left a receipt"]), "verdict=0\n"),
    ((0, ["AUDIT / 2026-11-26 / not a trading session; no checkpoint expected"]), "verdict=0\n"),
    ((0, ["NOT AUDITED / 2026-11-23 / not auditable before 22:00: nothing was checked"]), None),
    ((0, ["AUDIT / nothing to audit: before the first close"]), None),
    (ValueError("GitHub API request failed"), None),                               # exit 2: no verdict
])
def test_only_a_reached_verdict_is_recorded(monkeypatch, capsys, tmp_path, result, recorded):
    def fake_audit(*args, **kwargs):
        if isinstance(result, Exception):
            raise result
        return result
    monkeypatch.setattr(audit, "audit", fake_audit)
    code = cli_run(monkeypatch, Listing([]), MON, output=tmp_path / "out")
    assert code == (2 if isinstance(result, Exception) else result[0])
    out = tmp_path / "out"
    assert (out.read_text() if out.exists() else None) == recorded


def test_an_unreadable_run_listing_still_audits(monkeypatch, capsys):
    github = Listing([], full_day(MON, [c for c in audit.CHECKPOINTS if c != "HOURLY_1300"]), broken=True)
    assert cli_run(monkeypatch, github, MON) == 1
    out = capsys.readouterr().out
    assert out.startswith(f"AUDIT ONCE / {MON} / earlier audit runs could not be read; auditing\nMISSED / {MON}")


def test_a_manual_audit_never_checks(monkeypatch):
    github = Listing([run(800)], full_day(MON, audit.CHECKPOINTS))
    cli_run(monkeypatch, github, MON, once=False)
    assert github.listed == []


def test_the_backstop_runs_after_the_punctual_dispatch_and_targets_the_same_session():
    """GitHub never starts a schedule early: at its 02:30 UTC slot or up to a day late, the session it audits is the
    one the 23:30 UTC dispatch named the evening before."""
    punctual = utc("2026-12-17T23:30:00+00:00")
    for late in (timedelta(0), timedelta(hours=4), timedelta(hours=17, minutes=24)):
        backstop = utc("2026-12-18T02:30:00+00:00") + late
        assert backstop > punctual and audit.audit_target(backstop)[0] == "2026-12-17"
    assert audit.audit_target(utc("2026-12-19T02:30:00+00:00") + timedelta(hours=17))[0] == "2026-12-18"  # Friday
