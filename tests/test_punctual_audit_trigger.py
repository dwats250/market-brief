"""MI-FOUNDATION-02-R1, prepared and not active: the punctual receipt-audit trigger.

GitHub's schedule started the 23:30 UTC audit 3h53m to 17h24m late. The existing Cloudflare clock now also dispatches
`receipt-audit.yml` at 23:30 UTC naming the exchange date (`trigger: punctual`); GitHub's schedule stays as a later
backstop. Both run with `--once`, so a double-fired tick or the backstop never audits a session twice. The Worker runs
under Node against a scripted GitHub (see test_cloudflare_liveness); nothing leaves the machine.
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

def run(run_id, date=MON, status="completed", conclusion="failure", title=None, path=audit.AUDIT_WORKFLOW_PATH):
    return dict(id=run_id, display_title=title or audit.PUNCTUAL_TITLE.format(date), path=path, status=status,
                conclusion=conclusion)


@pytest.mark.parametrize(("runs", "own", "expected"), [
    ([], 900, None),
    ([run(800)], 900, 800),                                       # the punctual run audited (red or green)
    ([run(800, conclusion="success"), run(850)], 900, 800),
    ([run(800, status="in_progress", conclusion=None)], 900, 800),  # still running: the backstop waits behind it
    ([run(800, conclusion="cancelled")], 900, None),               # never audited: audit now
    ([run(800, conclusion="skipped")], 900, None),
    ([run(950)], 900, None),                                       # a later run is not an earlier audit
    ([run(800, date="2026-11-20")], 900, None),                    # another session
    ([run(800, title="Receipt audit 2026-11-23 (manual)")], 900, None),  # a manual audit never stops the punctual one
    ([run(800, path=".github/workflows/schedule.yml")], 900, None),
    ([run(800)], None, 800),
    (["junk", dict(id="800", display_title=audit.PUNCTUAL_TITLE.format(MON), path=audit.AUDIT_WORKFLOW_PATH)],
     900, None),
])
def test_an_earlier_punctual_audit_of_the_session_is_found(runs, own, expected):
    assert audit.earlier_punctual(runs, MON, own) == expected


class Listing(FakeGitHub):
    """The receipt-audit run listing beside the artifact and run endpoints."""

    def __init__(self, runs, artifacts=(), broken=False):
        super().__init__(list(artifacts))
        self.audit_runs, self.broken, self.listed = runs, broken, []

    def __call__(self, request):
        if "workflows/receipt-audit.yml/runs" in request[0]:
            self.listed.append(request[0])
            if self.broken:
                raise ValueError("GitHub API request failed")
            return dict(workflow_runs=self.audit_runs)
        return super().__call__(request)


def cli_run(monkeypatch, github, date=None, once=True):
    monkeypatch.setattr(audit, "utc_now", lambda: EVENING)
    monkeypatch.setattr(cli, "_gh_json", lambda request, runner=None: github(request))
    monkeypatch.setattr(cli, "_gh_bytes", lambda request, runner=None: (_ for _ in ()).throw(ValueError("none")))
    monkeypatch.setenv("GITHUB_RUN_ID", "900")
    return cli.audit_receipts(SimpleNamespace(repository=REPO, date=date, branch="main", once=once))


@pytest.mark.parametrize("date", [MON, None])  # the punctual run names the date; the backstop derives it
def test_a_second_run_for_an_audited_session_does_nothing(monkeypatch, capsys, date):
    github = Listing([run(800)])
    assert cli_run(monkeypatch, github, date) == 0
    assert capsys.readouterr().out == (f"AUDIT ONCE / {MON} / already audited by punctual run 800; this run does not "
                                       "audit it again (one audit per session)\n")
    assert len(github.listed) == 1 and f"created=%3E%3D{MON}" in github.listed[0]


def test_the_first_run_audits(monkeypatch, capsys):
    github = Listing([], full_day(MON, [c for c in audit.CHECKPOINTS if c != "HOURLY_1300"]))
    assert cli_run(monkeypatch, github, MON) == 1
    assert capsys.readouterr().out.startswith(f"MISSED / {MON}")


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
