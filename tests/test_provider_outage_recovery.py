"""MI-BRIEF-HARDENING-02 WP3: an analyst provider failure after the request was sent.

Reproduced defect (on the frozen candidate): a scheduled PREMARKET or OPEN_30M whose paid request failed at the
provider (HTTP 5xx, HTTP 402 with the allowance spent, a connection cut, an unusable response) with NO accepted
analysis of the session published nothing at all, although the run held current-session prints. Only a validator
rejection qualified for the evidence-only page. The page needs no analysis and no further request, so the same gates
that admit a rejection now admit a failure after the request, and nothing else:

- the request must be on record with its identity (a failure before any request was sent has none: it stays closed);
- the evidence and the context must be byte-identical to what the request was built from;
- the current-session gate still applies (usable coverage, same session, a timestamped print at or before the cutoff);
- no provider call is made or repeated; continuity is not advanced; the failure stays on record as FAILED.

Where an interpretation of the session was already accepted (OPEN_30M after PREMARKET) the existing degraded refresh
under that interpretation still applies, unchanged.
"""

import html

import pytest
import test_cadence
from test_cadence import TUE, Day
from test_data_only_recovery import LEAKS, assert_no_leak, assert_nothing_accepted, bundle_bytes

from market_brief.evidence import digest
from market_brief.render import DATA_ONLY_HEADING
from market_brief.synthesize import ProviderFailure, construct_prompt


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    return Day(monkeypatch, tmp_path)


OUTAGES = {
    "http-503": "OpenRouter transport failure; no automatic paid retry; cause=OpenRouter transient HTTP 503",
    "http-402": ('OpenRouter HTTP 402; diagnostic={"error":{"message":"Insufficient credits"},'
                 '"http_status":402}'),
    "http-500": "OpenRouter transient HTTP 500",
    "connection-cut": "OpenRouter transport failure; no automatic paid retry; cause=OpenRouter network or response "
                      "failure",
    "no-content": "OpenRouter returned no structured synthesis; diagnostic={}",
    "malformed": "OpenRouter returned malformed structured synthesis",
}


# The class the provider exchange assigns each outage (HARDENING-03); the real classification is exercised through the
# real OpenRouter path in test_failure_classification.
KINDS = {OUTAGES["http-503"]: "transient", OUTAGES["http-402"]: "credit", OUTAGES["http-500"]: "transient",
         OUTAGES["connection-cut"]: "transient", OUTAGES["no-content"]: "unusable", OUTAGES["malformed"]: "unusable"}


def failing(day, message, *, request_sent=True, identity=True):
    """The wire's contract at the paid boundary with no provider: record the attempt, then fail as the provider did."""
    def wire(packet, full=False, context=None, on_request=None, **kwargs):
        system, user = construct_prompt(packet, full=full, context=context)
        attempt = dict(route="openrouter", attempts=1)
        if identity:
            attempt.update(prompt_hash=digest(dict(system=system, user=user)), evidence_hash=digest(packet))
        if on_request:
            on_request(dict(attempt))
        day.calls.append(packet["run"]["checkpoint"])
        exc = ProviderFailure(message, KINDS.get(message))
        if request_sent:
            exc.attempt = attempt
        raise exc
    day.monkeypatch.setattr(test_cadence, "wire_synthesize", wire)


@pytest.mark.parametrize("name", list(OUTAGES))
def test_a_provider_failure_after_the_request_with_no_analysis_publishes_observations_only(day, name):
    failing(day, OUTAGES[name])
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    assert day.calls == ["PREMARKET"], "exactly one request, never repeated"
    assert day.published == ["PREMARKET"]
    page = day.page("PREMARKET")
    assert 'class="notice"' not in page and page.count("<h1") == page.count('<h1 class="dek">') == 1
    assert f"<summary>Session details</summary><p>{html.escape(DATA_ONLY_HEADING)}</p>" in page
    assert "could not be completed, so this page carries no analysis" in page
    assert_no_leak(page, LEAKS)
    metadata = day.metadata("PREMARKET")
    assert metadata["validation"] == "FAILED" and metadata["publication"] == "DATA_ONLY"
    assert metadata["published"] is True and metadata["error"] == OUTAGES[name]
    assert metadata["data_only"]["basis"] == "synthesis_unavailable"
    assert metadata["synthesis"]["calls"] == 1 and metadata["continuity"]["advanced"] is False
    assert_nothing_accepted(day, "PREMARKET")
    assert not (day.folder("PREMARKET") / "narrative.rejected.json").exists()  # there was no response to keep
    assert bundle_bytes(day) is None


def test_the_failed_request_is_recorded_so_a_repeat_would_not_repay(day):
    failing(day, OUTAGES["http-503"])
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    assert (day.root / "runs" / "attempts" / f"{TUE}-PREMARKET.json").is_file()
    # A second dispatch of the same checkpoint is refused before any request, exactly as after a rejection.
    failing(day, OUTAGES["http-503"])
    day.run(f"{TUE}T13:20:00+00:00", "PREMARKET", command="schedule", wire=True)  # a SKIP, whatever its exit code
    assert day.calls == ["PREMARKET"] and day.published == ["PREMARKET"], "no second request, no second page"


def test_a_failure_before_any_request_was_sent_stays_closed(day):
    failing(day, "OpenRouter credentials are not configured", request_sent=False)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 2
    assert day.published == []


def test_a_failure_without_the_request_identity_stays_closed(day):
    failing(day, OUTAGES["http-503"], identity=False)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 2
    assert day.published == [] and "data_only" not in day.metadata("PREMARKET")


def test_a_failure_with_a_different_request_identity_stays_closed(day):
    def wire(packet, full=False, context=None, on_request=None, **kwargs):
        attempt = dict(route="openrouter", attempts=1, prompt_hash="0" * 64, evidence_hash=digest(packet))
        if on_request:
            on_request(dict(attempt))
        exc = ProviderFailure(OUTAGES["http-503"], "transient")
        exc.attempt = attempt
        raise exc
    day.monkeypatch.setattr(test_cadence, "wire_synthesize", wire)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 2
    assert day.published == []


@pytest.mark.parametrize("flags", [("--experiment",), ("--commissioning",)])
def test_experiment_and_commissioning_failures_stay_closed(day, flags):
    failing(day, OUTAGES["http-503"])
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True, flags=flags) != 0
    assert day.published == []


def test_an_unscheduled_run_stays_closed(day):
    failing(day, OUTAGES["http-503"])
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", wire=True) == 2
    assert day.published == []


def test_stale_prints_keep_the_page_withheld_even_with_the_provider_down(day):
    failing(day, OUTAGES["http-503"])
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True,
                   print_at=f"{TUE}T09:00:00+00:00") == 2
    assert day.published == []


def test_no_intraday_prints_keep_the_page_withheld_even_with_the_provider_down(day):
    failing(day, OUTAGES["http-503"])
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True, intraday=False) == 2
    assert day.published == []


def test_a_provider_failure_at_the_opening_after_an_accepted_premarket_degrades_to_the_refresh(day):
    """Unchanged behaviour: an accepted interpretation of the session exists, so the refresh carries it."""
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    failing(day, OUTAGES["http-503"])
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    metadata = day.metadata("OPEN_30M")
    assert metadata["validation"] == "DEGRADED" and metadata.get("publication") != "DATA_ONLY"
    assert "data_only" not in metadata


def test_a_refused_credential_stays_a_red_run(day):
    # A bare message carries no class, so it is red; the real 401 path is in test_failure_classification.
    failing(day, "OpenRouter authentication failed")
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 2
    assert day.published == [] and "data_only" not in day.metadata("PREMARKET")


def test_a_retry_that_could_not_be_accounted_for_stays_a_red_run(day):
    def wire(packet, full=False, context=None, on_request=None, **kwargs):
        system, user = construct_prompt(packet, full=full, context=context)
        attempt = dict(route="openrouter", attempts=1, prompt_hash=digest(dict(system=system, user=user)),
                       evidence_hash=digest(packet), unavailable_retry=dict(outcome="not sent"))
        if on_request:
            on_request(dict(attempt, unavailable_retry=None))
        exc = ValueError("attempt record could not be written")
        exc.attempt = attempt
        raise exc
    day.monkeypatch.setattr(test_cadence, "wire_synthesize", wire)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 2
    assert day.published == []


@pytest.mark.parametrize(("status", "kept"), [(402, "Insufficient credits"), (503, "temporarily")])
def test_through_the_real_openrouter_path_the_attempt_identity_matches_the_gate(day, status, kept):
    """No stand-in for `synthesize`: the real OpenRouter code, its HTTP layer faked, must attach an identity that the
    gate recomputes exactly, make exactly one request, and publish the evidence-only page."""
    import io
    from urllib.error import HTTPError

    from market_brief import synthesize as module
    requests = []
    body = ('{"error":{"code":%d,"message":"%s"}}' % (status, kept)).encode()

    def refuse(request, timeout):
        requests.append(request)
        raise HTTPError(request.full_url, status, "error", {}, io.BytesIO(body))

    day.monkeypatch.setattr(module, "urlopen", refuse)
    day.monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-not-real")
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    assert len(requests) == 1 and day.published == ["PREMARKET"]
    metadata = day.metadata("PREMARKET")
    assert metadata["data_only"]["basis"] == "synthesis_unavailable" and metadata["validation"] == "FAILED"
    assert kept not in day.page("PREMARKET")


def test_a_run_killed_after_the_request_is_not_repaid_and_publishes_nothing_it_cannot_vouch_for(day):
    """Characterization (not a fix): a runner killed mid-request leaves the attempt record but no outcome. A second
    dispatch of the checkpoint makes no second paid request and fabricates nothing; the page waits for the next
    checkpoint, or for the owner's explicit repay dispatch. Recovery here would need a new gate for a fresh collection
    that has no request identity, so it is left as a recommendation (HARDENING-02 section on residual risks)."""
    def killed(packet, full=False, context=None, on_request=None, **kwargs):
        system, user = construct_prompt(packet, full=full, context=context)
        if on_request:
            on_request(dict(route="openrouter", attempts=1, evidence_hash=digest(packet),
                            prompt_hash=digest(dict(system=system, user=user))))
        day.calls.append(packet["run"]["checkpoint"])
        raise KeyboardInterrupt  # the runner went away
    day.monkeypatch.setattr(test_cadence, "wire_synthesize", killed)
    with pytest.raises(KeyboardInterrupt):
        day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True)
    assert (day.root / "runs" / "attempts" / f"{TUE}-PREMARKET.json").is_file() and day.published == []
    day.run(f"{TUE}T13:20:00+00:00", "PREMARKET", command="schedule", wire=True)
    assert day.calls == ["PREMARKET"] and day.published == [], "no second request, no unvouched page"


def test_the_receipt_of_an_outage_page_is_published_data_only_with_the_failure_kept(day):
    from datetime import datetime, timezone

    from test_data_only_recovery import env

    from market_brief.receipts import build_receipt
    failing(day, OUTAGES["http-503"])
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    receipt = build_receipt(env("PREMARKET"), day.root, datetime.fromisoformat(f"{TUE}T13:04:00+00:00")
                            .astimezone(timezone.utc))
    assert receipt["outcome"] == "published_data_only" and receipt["analysis_accepted"] is False
    assert receipt["validation"] == "FAILED" and receipt["publication"] == "DATA_ONLY"
    assert receipt["error"] == OUTAGES["http-503"] and receipt["data_only"] == "synthesis_unavailable"
    assert receipt["synthesis"]["calls"] == 1 and receipt["published"] is True
