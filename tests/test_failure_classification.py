"""MI-BRIEF-HARDENING-03 WP1: an explicit classification of an analyst failure after the paid request was sent.

HARDENING-02 admitted any failure after the request except two message strings (a denylist). That let an HTTP 400 or
404 (a request-shape fault or a retired endpoint) publish a quiet evidence-only page, and let a refused credential at
OPEN_30M degrade silently to the refresh when PREMARKET had been accepted. Admission is now an allowlist keyed on the
class the provider exchange assigns where the failure arose, and every class that needs an operator names its action:

- transient (408, 429, 5xx, a cut or refused connection, a timeout): evidence-only page, no alarm;
- unusable (a response with no choice, no structured content, a refusal, a spent output budget): evidence-only page;
- credit (HTTP 402): evidence-only page and an operational alarm, because every later opportunity will fail too;
- authentication (401, 403), configuration (any other 4xx, a retired model endpoint) and anything unclassified: red.

The tests drive the real OpenRouter code with only the HTTP layer faked, so the classification is the production one.
"""

import http.client
import io
import json
from urllib.error import HTTPError, URLError

import pytest
from test_cadence import TUE, Day
from test_data_only_recovery import assert_no_leak, assert_nothing_accepted

from market_brief import synthesize as module


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-not-real")
    return Day(monkeypatch, tmp_path)


def http_error(status, message="provider said no"):
    body = json.dumps({"error": {"code": status, "message": message}}).encode()

    def refuse(request, timeout):
        refuse.requests.append(request)
        raise HTTPError(request.full_url, status, "error", {}, io.BytesIO(body))
    refuse.requests = []
    return refuse


def raising(exc):
    def refuse(request, timeout):
        refuse.requests.append(request)
        raise exc
    refuse.requests = []
    return refuse


def ok_with(payload):
    class Reply:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def read(self, limit=-1):
            return json.dumps(payload).encode()

    def serve(request, timeout):
        serve.requests.append(request)
        return Reply()
    serve.requests = []
    return serve


TRANSIENT = {
    "408": http_error(408), "429": http_error(429), "500": http_error(500), "502": http_error(502),
    "503": http_error(503), "504": http_error(504),
    "connection-refused": raising(URLError("refused")), "timeout": raising(TimeoutError("timed out")),
    "cut-mid-read": raising(http.client.IncompleteRead(b"partial")),
}
UNUSABLE = {
    "no-choice": {"id": "x", "choices": []},
    "no-content": {"id": "x", "choices": [{"finish_reason": "stop", "message": {"content": ""}}]},
    "not-json": {"id": "x", "choices": [{"finish_reason": "stop", "message": {"content": "not json at all"}}]},
    "refusal": {"id": "x", "choices": [{"finish_reason": "stop", "message": {"refusal": "no", "content": None}}]},
    "budget-spent": {"id": "x", "choices": [{"finish_reason": "length", "message": {"content": "{"}}]},
    "error-body": {"error": {"message": "upstream"}},
}
CLOSED = {
    "400-request-shape": 400, "401": 401, "403": 403, "404-endpoint-gone": 404, "405": 405, "413": 413, "422": 422,
    "501-unlisted-5xx": 501,
}


def evidence_only(day, checkpoint="PREMARKET", at="T13:01:00+00:00"):
    assert day.run(f"{TUE}{at}", checkpoint, command="schedule", wire=True) == 0
    assert day.published == [checkpoint]
    metadata = day.metadata(checkpoint)
    assert metadata["publication"] == "DATA_ONLY" and metadata["validation"] == "FAILED"
    assert metadata["data_only"]["basis"] == "synthesis_unavailable"
    assert_nothing_accepted(day, checkpoint)
    return metadata


@pytest.mark.parametrize("name", list(TRANSIENT))
def test_a_transient_failure_publishes_observations_only_with_no_alarm(day, monkeypatch, name):
    fake = TRANSIENT[name]
    fake.requests.clear()
    monkeypatch.setattr(module, "urlopen", fake)
    monkeypatch.setattr(module, "sleep", lambda seconds: None)
    metadata = evidence_only(day)
    assert len(fake.requests) <= 2, "never more than the one bounded retry"
    assert "alarm" not in metadata


@pytest.mark.parametrize("name", list(UNUSABLE))
def test_an_unusable_response_publishes_observations_only_with_no_alarm(day, monkeypatch, name):
    fake = ok_with(UNUSABLE[name])
    monkeypatch.setattr(module, "urlopen", fake)
    metadata = evidence_only(day)
    assert len(fake.requests) == 1
    assert "alarm" not in metadata


def test_exhausted_credit_publishes_observations_only_and_raises_an_actionable_alarm(day, monkeypatch, capsys):
    fake = http_error(402, "Insufficient credits")
    monkeypatch.setattr(module, "urlopen", fake)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    metadata = evidence_only(day)
    assert len(fake.requests) == 1
    alarm = metadata["alarm"]
    assert alarm["kind"] == "credit_exhausted" and alarm["fails_run"] is True
    assert "credit" in alarm["action"].lower() and "OpenRouter" in alarm["action"]
    assert_no_leak(day.page("PREMARKET"), ["Insufficient credits", "402"])
    out = capsys.readouterr().out
    assert "::error title=Market Brief analyst credit exhausted::" in out and "ALARM / credit_exhausted" in out


@pytest.mark.parametrize("name", list(CLOSED))
def test_a_permanent_fault_stays_red_with_no_page_and_names_its_action(day, monkeypatch, capsys, name):
    fake = http_error(CLOSED[name])
    monkeypatch.setattr(module, "urlopen", fake)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 2
    assert day.published == [] and "data_only" not in day.metadata("PREMARKET")
    assert len(fake.requests) == 1, "a permanent fault is never retried"
    out = capsys.readouterr()
    alarm = day.metadata("PREMARKET").get("alarm")
    assert ("::error title=Market Brief " in out.out) is (alarm is not None)
    if CLOSED[name] in (401, 403):
        assert alarm["kind"] == "authentication" and "OPENROUTER_API_KEY" in alarm["action"]
    elif 400 <= CLOSED[name] < 500:
        assert alarm["kind"] == "configuration"
    else:
        assert alarm is None, "an unclassified failure is red but names no guessed action"


def test_a_retired_model_endpoint_stays_red(day, monkeypatch):
    body = {"error": {"code": 404, "message": "No endpoints found for anthropic/claude"}}

    def gone(request, timeout):
        gone.requests.append(request)
        raise HTTPError(request.full_url, 404, "error", {}, io.BytesIO(json.dumps(body).encode()))
    gone.requests = []
    monkeypatch.setattr(module, "urlopen", gone)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 2
    assert day.published == []
    assert day.metadata("PREMARKET")["alarm"]["kind"] == "configuration"


@pytest.mark.parametrize("status", [401, 403, 400, 404])
def test_a_permanent_fault_at_the_opening_is_red_even_with_an_accepted_premarket(day, monkeypatch, status):
    """The HARDENING-02 bypass: a refused credential at OPEN_30M degraded to the refresh whenever PREMARKET held."""
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    fake = http_error(status)
    monkeypatch.setattr(module, "urlopen", fake)
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 2
    assert day.published == ["PREMARKET"], "the accepted premarket page stands; nothing replaces it"
    assert day.metadata("OPEN_30M").get("validation") != "DEGRADED"
    assert day.metadata("OPEN_30M")["alarm"]["kind"] in {"authentication", "configuration"}


@pytest.mark.parametrize("status", [503, 429])
def test_a_transient_fault_at_the_opening_still_degrades_to_the_refresh(day, monkeypatch, status):
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    monkeypatch.setattr(module, "urlopen", http_error(status))
    monkeypatch.setattr(module, "sleep", lambda seconds: None)
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    assert day.metadata("OPEN_30M")["validation"] == "DEGRADED"


def test_exhausted_credit_at_the_opening_degrades_to_the_refresh_and_alarms(day, monkeypatch):
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    monkeypatch.setattr(module, "urlopen", http_error(402, "Insufficient credits"))
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    metadata = day.metadata("OPEN_30M")
    assert metadata["validation"] == "DEGRADED" and metadata["alarm"]["kind"] == "credit_exhausted"


def test_a_handwritten_failure_with_a_request_but_no_class_stays_red(day):
    """Admission needs the class the exchange assigned: a bare ValueError after the request is not an outage."""
    import test_cadence

    from market_brief.evidence import digest
    from market_brief.synthesize import construct_prompt

    def wire(packet, full=False, context=None, on_request=None, **kwargs):
        system, user = construct_prompt(packet, full=full, context=context)
        attempt = dict(route="openrouter", attempts=1, prompt_hash=digest(dict(system=system, user=user)),
                       evidence_hash=digest(packet))
        if on_request:
            on_request(dict(attempt))
        exc = ValueError("something nobody classified")
        exc.attempt = attempt
        raise exc
    day.monkeypatch.setattr(test_cadence, "wire_synthesize", wire)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 2
    assert day.published == []


def receipt_and_alarm(day, monkeypatch, checkpoint, at):
    from datetime import datetime

    from test_data_only_recovery import env

    from market_brief import cli
    from market_brief.receipts import build_receipt
    for key, value in env(checkpoint).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(cli, "RUN_ROOT", day.root)
    now = datetime.fromisoformat(f"{TUE}{at}")
    return build_receipt(env(checkpoint), day.root, now), cli.raise_alarm(now)


def test_the_credit_alarm_reaches_the_receipt_and_ends_the_run_red_after_the_page(day, monkeypatch, capsys):
    monkeypatch.setattr(module, "urlopen", http_error(402, "Insufficient credits"))
    evidence_only(day)
    receipt, code = receipt_and_alarm(day, monkeypatch, "PREMARKET", "T13:04:00+00:00")
    assert receipt["outcome"] == "published_data_only" and receipt["alarm"]["kind"] == "credit_exhausted"
    assert code == 1, "the workflow's last step fails the run, the page already published"
    assert "ALARM / credit_exhausted" in capsys.readouterr().out


def test_a_healthy_or_ordinary_outage_run_raises_no_alarm_at_the_last_step(day, monkeypatch):
    monkeypatch.setattr(module, "urlopen", http_error(503))
    monkeypatch.setattr(module, "sleep", lambda seconds: None)
    evidence_only(day)
    receipt, code = receipt_and_alarm(day, monkeypatch, "PREMARKET", "T13:04:00+00:00")
    assert receipt["alarm"] is None and code == 0


def test_the_alarm_step_is_a_noop_when_the_run_wrote_no_metadata(day, monkeypatch):
    receipt, code = receipt_and_alarm(day, monkeypatch, "PREMARKET", "T13:04:00+00:00")
    assert code == 0 and receipt["alarm"] is None


def test_the_budget_wording_never_degrades_a_classified_permanent_fault():
    from market_brief import cli
    from market_brief.synthesize import ProviderFailure
    exc = ProviderFailure("OpenRouter HTTP 400; the edition budget was exceeded", "configuration")
    exc.attempt = dict(attempts=1)
    assert cli.degradable(exc) is False
    assert cli.degradable(ValueError("bounded synthesis packet exceeds the edition budget")) is True


def test_the_alarm_step_never_fails_a_run_it_cannot_judge(monkeypatch, capsys):
    from market_brief import cli

    def broken(*args, **kwargs):
        raise OSError("receipt unreadable")
    monkeypatch.setattr(cli, "build_receipt", broken)
    assert cli.raise_alarm() == 0
    assert "could not be read" in capsys.readouterr().out
