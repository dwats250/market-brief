"""INC-MB-01: a refused Alpaca credential is named, with its fix, the moment the probe sees it.

2026-12-04: Alpaca answered HTTP 401 from 14:01Z. Every refresh failed with "Market Brief could not run (SourceError);
check input schema/access", and the one synthesis checkpoint published a page that said "no print" and ended green, so
GitHub's failure email never named a cause (or was never sent). The probe now prints one `ALARM /` line and a GitHub
annotation that name the two secrets and the non-spending way to prove the fix, and exits 3; the workflow runs it
before every production checkpoint, never blocks the checkpoint on it, and ends the run red afterwards.
"""

import os
import re
import subprocess
from pathlib import Path

import pytest

from market_brief import cli
from market_brief.collect import SourceError

WORKFLOW = (Path(__file__).resolve().parents[1] / ".github/workflows/schedule.yml").read_text()
SECRET = "pk-live-0123456789abcdef"


@pytest.mark.parametrize("message", ["Alpaca HTTP 401", "Alpaca HTTP 403"])
def test_a_refused_credential_is_an_alarm_naming_both_secrets_and_the_free_check(message):
    alarm = cli.alpaca_refusal(SourceError(message))
    assert alarm["kind"] == "alpaca_authentication"
    for needle in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY", "HOURLY_1400", "experiment", message[-3:]):
        assert needle in alarm["action"]
    assert "retrying will not help" in alarm["action"]


@pytest.mark.parametrize("message", ["Alpaca HTTP 429", "Alpaca HTTP 500", "Alpaca HTTP 503",
                                     "collection deadline exceeded", "Alpaca credentials are not configured",
                                     "HTTP 401"])
def test_a_transient_or_unrelated_failure_is_not_an_alarm(message):
    assert cli.alpaca_refusal(SourceError(message)) is None


def test_the_probe_exits_3_and_announces_a_refused_credential(monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")

    def refused(*args, **kwargs):
        raise SourceError("Alpaca HTTP 401")

    monkeypatch.setattr(cli, "alpaca_probe", refused)
    assert cli.main(["alpaca-probe"]) == 3
    out = capsys.readouterr().out
    assert out.startswith("ALARM / alpaca_authentication / Alpaca refused the credential (HTTP 401)")
    assert "::error title=Market Brief price credential refused::" in out


def test_the_log_line_alone_outside_actions(monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setattr(cli, "alpaca_probe", lambda *a, **k: (_ for _ in ()).throw(SourceError("Alpaca HTTP 401")))
    assert cli.main(["alpaca-probe"]) == 3
    assert "::error" not in capsys.readouterr().out


@pytest.mark.parametrize("message", ["Alpaca HTTP 500", "collection deadline exceeded"])
def test_any_other_probe_failure_keeps_its_generic_exit_2(monkeypatch, capsys, message):
    monkeypatch.setattr(cli, "alpaca_probe", lambda *a, **k: (_ for _ in ()).throw(SourceError(message)))
    assert cli.main(["alpaca-probe"]) == 2
    assert "ALARM" not in capsys.readouterr().out


def test_a_good_probe_is_unchanged(monkeypatch, capsys):
    monkeypatch.setattr(cli, "alpaca_probe", lambda *a, **k: dict(authenticated=True))
    assert cli.main(["alpaca-probe"]) == 0 and '"authenticated": true' in capsys.readouterr().out


def test_no_credential_value_can_reach_the_alarm(monkeypatch, capsys):
    monkeypatch.setenv("APCA_API_KEY_ID", SECRET)
    monkeypatch.setenv("APCA_API_SECRET_KEY", SECRET + "x")
    monkeypatch.setattr(cli, "alpaca_probe", lambda *a, **k: (_ for _ in ()).throw(SourceError("Alpaca HTTP 401")))
    cli.main(["alpaca-probe"])
    out = capsys.readouterr()
    assert SECRET not in out.out + out.err


# --- the workflow ----------------------------------------------------------------------------------------------

def step(name):
    start = WORKFLOW.index(f"      - name: {name}\n")
    ends = [i for i in (WORKFLOW.find("\n      - ", start + 1), WORKFLOW.find("\n  cloudflare-smoke:", start + 1))
            if i != -1]
    return WORKFLOW[start:min(ends) if ends else len(WORKFLOW)]


def test_the_credential_check_runs_before_collection_and_never_blocks_it():
    check = step("Alpaca credential check")
    assert "id: alpaca_auth" in check and "continue-on-error" not in check.replace("# ", "")  # never quiet, never fails
    assert "alpaca-probe" in check and "-eq 3" in check  # only a refusal is an alarm
    assert "exit 1" not in check and 'refused=true" >> "$GITHUB_OUTPUT"' in check
    assert "/dev/null" not in check  # the alarm and its annotation are on stdout: they must reach the log
    assert "inputs.experiment != true" in check and "inputs.commissioning != true" in check
    assert "github.event_name != 'workflow_dispatch' || inputs.cloudflare_wakeup == true" in check
    for later in ("Collect, synthesize, validate, and render manually",
                  "Collect, synthesize, validate, and render from Cloudflare wake-up",
                  "Collect, synthesize, validate, and render on GitHub schedule"):
        assert WORKFLOW.index(check) < WORKFLOW.index(f"      - name: {later}\n")


def run_check_step(tmp_path, probe, limit="1"):
    """Execute the credential check step's own shell script, as GitHub does (`bash -e`), with a fake `python` that
    behaves as `probe` says. Returns (exit status, stdout, GITHUB_OUTPUT text, seconds)."""
    import time
    script = re.search(r"\n        run: \|\n((?:          .*\n|\n)+)", step("Alpaca credential check") + "\n").group(1)
    script = "\n".join(line[10:] for line in script.splitlines()).replace(
        "timeout --kill-after=5 60", f"timeout --kill-after=1 {limit}")
    (tmp_path / "bin").mkdir()
    fake = tmp_path / "bin" / "python"
    fake.write_text("#!/bin/bash\n" + probe + "\n")
    fake.chmod(0o755)
    output = tmp_path / "out"
    output.write_text("")
    env = dict(os.environ, PATH=f"{tmp_path / 'bin'}:{os.environ['PATH']}", GITHUB_OUTPUT=str(output))
    began = time.monotonic()
    done = subprocess.run(["bash", "-e", "-c", script], env=env, capture_output=True, text=True, timeout=30)
    return done.returncode, done.stdout, output.read_text(), time.monotonic() - began


def test_the_step_logs_a_refusal_records_it_and_still_ends_green(tmp_path):
    status, out, recorded, _ = run_check_step(
        tmp_path, 'echo "ALARM / alpaca_authentication / replace the secrets"; echo "::error title=x::y"; exit 3')
    assert status == 0 and recorded == "refused=true\n"
    assert "ALARM / alpaca_authentication" in out and "::error title=x::y" in out


@pytest.mark.parametrize("probe", ["exit 0", "echo '{\"authenticated\": true}'; exit 0", "exit 1", "exit 2",
                                   "kill -9 $$"])
def test_any_other_probe_outcome_is_not_an_alarm_and_the_step_still_ends_green(tmp_path, probe):
    status, _, recorded, _ = run_check_step(tmp_path, probe)
    assert status == 0 and recorded == ""


def test_a_hung_probe_is_killed_and_the_step_still_ends_green(tmp_path):
    status, _, recorded, seconds = run_check_step(tmp_path, "sleep 600", limit="1")
    assert status == 0 and recorded == "" and seconds < 15


def test_the_run_ends_red_after_every_publication_step_and_before_the_always_accounting_steps():
    final = step("End the run red for a refused price credential")
    assert "if: always() && steps.alpaca_auth.outputs.refused == 'true'" in final and "exit 1" in final
    at = WORKFLOW.index(final)
    for earlier in ("Upload accepted continuity bundle", "Publish latest successful brief",
                    "Retry Pages deployment once"):
        assert WORKFLOW.index(f"      - name: {earlier}\n") < at
    for later in ("Archive this run's evidence, context, narrative, and metadata",
                  "Upload the paid synthesis attempt record", "Write this checkpoint's receipt",
                  "Upload the checkpoint receipt"):
        assert at < WORKFLOW.index(f"      - name: {later}\n")
    assert "steps.alpaca_auth" not in step("Write this checkpoint's receipt")  # the receipt's inputs are unchanged
