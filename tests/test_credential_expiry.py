"""MI-CHRISTMAS-04: a credential that is about to end is found by the code that already uses it (docs/credentials.md).

GitHub answers every request made with an expiring token with the day it ends. The Cloudflare clock and the archive push
note that day, never the token; the daily audit speaks 14 days ahead and on every evening of the last week. Off until
`CREDENTIAL_WATCH` (the Worker) and `MB_ARCHIVE_WATCH` (the archive step) are "on": then, and only then, anything
changes. Every token and date here is invented; nothing leaves the machine."""

import importlib.util
import io
import json
import re
from pathlib import Path

import pytest
from test_cloudflare_liveness import ENV, TICK, run_202, utc, worker  # noqa: F401
from test_data_only_recovery import Payloads, day_with_payloads
from test_receipt_audit import EVENING, MON, REPO, FakeGitHub

from market_brief import audit, cli
from market_brief.receipts import archive_push

ROOT = Path(__file__).resolve().parents[1]
AUDIT_CRON = "30 23 * * MON-FRI"
ON = dict(ENV, CREDENTIAL_WATCH="on")
AT = utc("2026-12-17T23:30:00+00:00")
READ = "actions/workflows/receipt-audit.yml"
SPEC = importlib.util.spec_from_file_location("archive_store_expiry", ROOT / "scripts/archive_store/archive_store.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)


def told(value, **fields):
    return dict(dict(method="GET", path=f"^{READ}$", json={},
                     headers={"github-authentication-token-expiration": value} if value else {}), **fields)


def sent(result):
    return [r["body"]["inputs"] for r in result.requests if r["path"] == f"{READ}/dispatches"]


# --- the clock ----------------------------------------------------------------------------------------------------

def test_the_clock_is_unchanged_until_it_is_switched_on(worker):  # noqa: F811
    result = worker.tick(AT, cron=AUDIT_CRON, overrides=[told("2026-12-20 12:00:00 UTC")])
    assert sent(result) == [dict(date="2026-12-17", trigger="punctual")] and len(result.requests) == 1
    assert 'CREDENTIAL_WATCH = "off"' in (ROOT / "cloudflare/wrangler.toml").read_text()


@pytest.mark.parametrize(("header", "note", "logged"), [
    ("2026-12-29 12:00:00 UTC", "2026-12-29", "2026-12-29"),
    ("2026-12-29 09:15:00 -0700", "2026-12-29", "2026-12-29"),
    ("2027-06-20 12:00:00 UTC", "later", "2027-06-20"),      # the day itself stays in the Worker's private log
    (None, "none", None),                                       # a token without an end, or GitHub did not say
    ("soon", "unread", None),
])
def test_the_audit_tick_carries_when_the_tokens_end_is_near(worker, header, note, logged):  # noqa: F811
    result = worker.tick(AT, cron=AUDIT_CRON, env=ON, overrides=[told(header)])
    assert result.error is None
    assert sent(result) == [dict(date="2026-12-17", trigger="punctual", dispatch_token_ends=note)]
    if note != "unread":
        assert {"credential": "GH_DISPATCH_TOKEN", "expires": logged} in [json.loads(line) for line in result.logs]
    assert ENV["GH_DISPATCH_TOKEN"] not in " ".join(result.logs) + str([r["body"] for r in result.requests])


@pytest.mark.parametrize("fault", [dict(status=500), dict(hang=True), dict(status=403)])
def test_an_unanswered_question_never_costs_the_audit(worker, fault):  # noqa: F811
    result = worker.tick(AT, cron=AUDIT_CRON, env=ON, overrides=[told(None, **fault)])
    assert result.error is None and sent(result)[-1]["dispatch_token_ends"] == "unread"


def test_a_workflow_that_does_not_know_the_note_is_still_dispatched(worker):  # noqa: F811
    refuse = dict(method="POST", path=f"^{READ}/dispatches$", status=422, times=1)
    result = worker.tick(AT, cron=AUDIT_CRON, env=ON, overrides=[told("2026-12-20 12:00:00 UTC"), refuse])
    assert result.error is None and sent(result)[-1] == dict(date="2026-12-17", trigger="punctual")


def test_a_wake_never_asks(worker):  # noqa: F811
    result = worker.tick(TICK, [run_202()], env=ON)
    assert not any("receipt-audit" in r["path"] for r in result.requests)


def test_the_workflow_hands_the_note_to_the_audit():
    text = (ROOT / ".github/workflows/receipt-audit.yml").read_text()
    # GitHub prints a step's inputs in this repository's public log. No input may sound as if a token belonged in it.
    assert "      dispatch_token_ends:\n" in text
    assert "AUDIT_DISPATCH_TOKEN_ENDS: ${{ inputs.dispatch_token_ends }}" in text
    asked = re.findall(r"^      (\w+):\n        description: (.*)$", text, re.M)
    assert [name for name, _ in asked] == ["date", "trigger", "dispatch_token_ends"]
    assert "a day, never a token" in dict(asked)["dispatch_token_ends"]


# --- the archive push -----------------------------------------------------------------------------------------------

class Answer(io.BytesIO):
    def __init__(self, header):
        super().__init__(b'{"private": true}')
        self.headers = {"github-authentication-token-expiration": header} if header else {}


@pytest.mark.parametrize(("header", "note"), [("2026-12-29 12:00:00 UTC", "2026-12-29"), (None, "none"),
                                              ("2027-06-20 12:00:00 UTC", "later"), ("soon", "unread")])
def test_the_private_check_notes_the_end_of_the_token_it_used(monkeypatch, header, note):
    from datetime import datetime, timezone

    class Opener:
        def open(self, request, timeout=None):
            return Answer(header)
    monkeypatch.setattr(tool.urllib.request, "build_opener", lambda *handlers: Opener())
    noted = {}
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    assert tool.repository_is_private("owner/archive", "ghp_INVENTED", note=noted, now=now) is True
    assert noted == {"expires": note}


@pytest.mark.parametrize("switch", ["", "on"])
def test_the_push_records_it_only_when_switched_on(tmp_path, monkeypatch, switch):
    def check(repository, token, **more):
        if "note" in more:
            more["note"]["expires"] = "2026-12-29"
        return True
    monkeypatch.setattr(tool, "push", lambda *a, **k: dict(pushed=True))
    (tmp_path / "runs").mkdir()
    environment = dict(MB_ARCHIVE_REPO="owner/archive", MB_ARCHIVE_TOKEN="ghp_INVENTED", GITHUB_RUN_ID="7",
                       GITHUB_RUN_ATTEMPT="1", MB_ARCHIVE_WATCH=switch)
    result = tool.archive_run(tmp_path / "runs", tmp_path / "scratch", environment=environment, private_check=check)
    tool.write_result_record(tmp_path / "runs", result, environment)
    receipt = archive_push(dict(RECEIPT_ARCHIVE_PUSH="success", RECEIPT_ARCHIVE_PUSH_RESULT="archived",
                                GITHUB_RUN_ID="7", GITHUB_RUN_ATTEMPT="1"), tmp_path)
    assert result.get("token") == receipt.get("token") == ("2026-12-29" if switch else None)
    assert ("token" in receipt) is bool(switch)


# --- the audit ----------------------------------------------------------------------------------------------------

def judged(dispatch=None, archive=None):
    record = dict(step="success", result="archived", state="archived", **({"token": archive} if archive else {}))
    artifacts, archives = day_with_payloads(**({"HOURLY_1500": dict(archive_push=record)} if archive else {}))
    return audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives),
                       credentials=None if dispatch is None else {"GH_DISPATCH_TOKEN": dispatch})


def test_the_audit_is_unchanged_without_a_note():
    artifacts, archives = day_with_payloads()
    plain = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert judged() == plain == judged(dispatch="") and not any("CREDENTIAL" in line for line in plain[1])


# MON is November 23, 2026; the session before it is Friday the 20th.
@pytest.mark.parametrize(("ends", "code"), [
    ("2026-12-08", 0),    # 15 days: a line, no alarm
    ("2026-12-07", 9),    # 14 days, 17 at the session before: the first word
    ("2026-12-04", 0),    # 11 days, 14 at the session before, which said it
    ("2026-11-30", 9), ("2026-11-24", 9), ("2026-11-23", 9), ("2026-11-20", 9),
])
def test_it_speaks_two_weeks_ahead_and_every_evening_of_the_last_week(ends, code):
    found, lines = judged(dispatch=ends)
    assert found == code, lines[0]
    said = [line for line in lines if line.startswith("CREDENTIAL EXPIRY / ")]
    assert len(said) == bool(code)
    assert any(line.startswith(f"CREDENTIALS / {MON} / GH_DISPATCH_TOKEN") for line in lines)
    if code:
        assert ends in said[0] and "every scheduled edition stops" in said[0]
        assert audit.reached_verdict(found, lines)


def test_the_archive_token_is_read_from_the_receipts_and_a_worse_verdict_keeps_its_code():
    code, lines = judged(archive="2026-11-28")
    assert code == 9 and any(line.startswith("CREDENTIAL EXPIRY / ")
                             and "MB_ARCHIVE_TOKEN ends 2026-11-28, in 5 days" in line for line in lines)
    record = dict(step="failure", result=None, state="failed", token="2026-11-28")
    artifacts, archives = day_with_payloads(HOURLY_1500=dict(archive_push=record))
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == audit.ARCHIVE_FAILURE and any(line.startswith("CREDENTIAL EXPIRY / ") for line in lines)


def test_a_missed_wake_does_not_hide_it():
    code, lines = audit.audit(EVENING, FakeGitHub([]), REPO, gh_bytes=Payloads({}),
                              credentials={"GH_DISPATCH_TOKEN": "2026-11-25"})
    assert code == 1 and any(line.startswith("CREDENTIAL EXPIRY / ") for line in lines)


@pytest.mark.parametrize("value", ["later", "none", "unread", "2026-13-45", "x" * 300, 7])
def test_anything_but_a_near_day_is_a_line_and_never_an_alarm(value):
    code, lines = judged(dispatch=value)
    assert code == 0 and max(map(len, lines)) < 2000


def test_the_command_passes_the_note_on_and_marks_the_run(monkeypatch, capsys):
    seen = {}

    def fake(*args, credentials=None, **kwargs):
        seen.update(credentials)
        return 9, [f"CREDENTIAL EXPIRY / {MON} / GH_DISPATCH_TOKEN ends 2026-11-28, in 5 days"]
    monkeypatch.setattr(cli.receipt_audit, "audit", fake)
    monkeypatch.setenv("AUDIT_DISPATCH_TOKEN_ENDS", "2026-11-28")
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    assert cli.main(["receipt-audit", "--repository", REPO, "--date", MON]) == 9
    assert seen == {"GH_DISPATCH_TOKEN": "2026-11-28"}
    # An annotation: the outside watch may read it where it may not read another repository's log.
    assert "::error title=Market Brief upkeep::CREDENTIAL EXPIRY / " in capsys.readouterr().out


def test_every_name_is_explained():
    guide = (ROOT / "docs/credentials.md").read_text()
    for name in ("GH_DISPATCH_TOKEN", "MB_ARCHIVE_TOKEN", "CLOUDFLARE_API_TOKEN", "OPENROUTER_API_KEY",
                 "APCA_API_KEY_ID"):
        assert name in guide
