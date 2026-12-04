"""INC-MB-01: a refused Alpaca credential is named, with its fix, the moment the probe sees it.

2026-12-04: Alpaca answered HTTP 401 from 14:01Z. Every refresh failed with "Market Brief could not run (SourceError);
check input schema/access", and the one synthesis checkpoint published a page that said "no print" and ended green, so
GitHub's failure email never named a cause (or was never sent). The probe now prints one `ALARM /` line and a GitHub
annotation that name the two secrets and the non-spending way to prove the fix, and exits 3; the workflow runs it
before every production checkpoint, never blocks the checkpoint on it, and ends the run red afterwards.
"""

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
    assert "python -m market_brief alpaca-probe" in check and "-eq 3" in check  # only a refusal is an alarm
    assert "exit 1" not in check and 'refused=true" >> "$GITHUB_OUTPUT"' in check
    assert "inputs.experiment != true" in check and "inputs.commissioning != true" in check
    assert "github.event_name != 'workflow_dispatch' || inputs.cloudflare_wakeup == true" in check
    for later in ("Collect, synthesize, validate, and render manually",
                  "Collect, synthesize, validate, and render from Cloudflare wake-up",
                  "Collect, synthesize, validate, and render on GitHub schedule"):
        assert WORKFLOW.index(check) < WORKFLOW.index(f"      - name: {later}\n")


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
