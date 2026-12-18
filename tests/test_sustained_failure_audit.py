"""MI-BRIEF-HARDENING-03 WP2 and WP3: the receipt audit judges the analyst and the page, not only the wake.

A provider outage now publishes an evidence-only page and exits green (HARDENING-02), so a green run can no longer be
read as a working analyst. From the receipts alone, with no new store or service, the audit:

- fails (exit 4) after two consecutive analyst opportunities (PREMARKET and OPEN_30M, counted across the session
  boundary) that did not yield an accepted analysis, or at once for a receipt carrying an operational alarm; hourly
  refreshes are not opportunities; one accepted analysis clears it; a missing receipt neither counts nor resets;
- fails (exit 5) a run that concluded success yet left no page it can vouch for, naming the checkpoint and run id,
  apart from a close recorded without a page by design and a page superseded by a newer one;
- reads past a late duplicate dispatch (a SKIP) to the run that did the work;
- counts a page as published when the run is red only because of its own final alarm step.
"""

from datetime import datetime, timezone

import pytest
from test_data_only_recovery import Payloads, payload, zipped
from test_receipt_audit import ALL, CREATED, FakeGitHub, run_details, woke

from market_brief import audit

PREV, DAY = "2026-11-23", "2026-11-24"  # Monday, Tuesday: regular sessions
NOW = datetime(2026, 11, 24, 23, 30, tzinfo=timezone.utc)
REPO = "owner/repo"
OUT = dict(outcome="published_data_only", page="published_data_only", synthesis=dict(status="rejected", calls=1))
DEGRADED = dict(outcome="published_degraded", page="published", synthesis=dict(status="rejected_degraded", calls=1))
ALARM = dict(kind="credit_exhausted", title="analyst credit exhausted", fails_run=True,
             action="Add credit to the OpenRouter account.")


UNKNOWN = dict(outcome="pipeline_crashed", page="not_published", deployed=False, synthesis=dict(status="not_run"))


class World:
    """Receipts for the audited session (healthy unless changed) and, optionally, the session before."""

    def __init__(self):
        self.artifacts, self.archives, self.runs, self.next = [], {}, {}, 5000

    def add(self, session, checkpoint, change=None, conclusion="success", minutes=1):
        run_id, self.next = self.next, self.next + 1
        artifact = woke(session, checkpoint, run_id, minutes)
        artifact["id"] = run_id
        value = dict(payload(checkpoint, run_id, **(change or {})), session_date=session)
        self.artifacts.append(artifact)
        self.archives[run_id] = zipped(value)
        self.runs[run_id] = run_details(run_id, conclusion=conclusion)
        return run_id

    def day(self, changes=None, skip=(), conclusions=None):
        changes, conclusions = changes or {}, conclusions or {}
        for checkpoint in ALL:
            if checkpoint not in skip:
                self.add(DAY, checkpoint, changes.get(checkpoint), conclusions.get(checkpoint, "success"))

    def previous(self, premarket=None, opening=None, skip=()):
        for checkpoint, change in (("PREMARKET", premarket), ("OPEN_30M", opening)):
            if checkpoint not in skip:
                self.add(PREV, checkpoint, change)

    def audit(self):
        for run_id in self.runs:
            assert CREATED[run_id]
        return audit.audit(NOW, FakeGitHub(self.artifacts, self.runs), REPO, gh_bytes=Payloads(self.archives))


def headline(lines, name):
    return next((text for text in lines if text.startswith(name)), None)


# --- HC-06: two consecutive failed analyst opportunities ----------------------------------------------------------

def test_a_healthy_session_has_no_synthesis_finding():
    world = World()
    world.day()
    code, lines = world.audit()
    assert code == 0 and headline(lines, "SYNTHESIS FAILURE") is None
    assert any("the latest analyst opportunity was accepted" in text for text in lines)


def test_one_failed_opportunity_is_a_watch_not_a_failure():
    world = World()
    world.day(dict(OPEN_30M=OUT))
    code, lines = world.audit()
    # Not a sustained synthesis failure; the session is still incomplete (DB-02: a page is not an accepted analysis).
    assert code == audit.INCOMPLETE_SESSION and headline(lines, "SYNTHESIS FAILURE") is None
    assert any(text.startswith("SYNTHESIS /") and "watch" in text for text in lines)


def test_premarket_and_opening_both_failed_in_one_session_fail_the_audit():
    world = World()
    world.day(dict(PREMARKET=OUT, OPEN_30M=DEGRADED))
    code, lines = world.audit()
    assert code == 4
    failure = headline(lines, "SYNTHESIS FAILURE")
    assert failure and "2 consecutive analyst opportunities" in failure
    assert f"{DAY} PREMARKET" in failure and f"{DAY} OPEN_30M" in failure


def test_the_run_crosses_the_session_boundary():
    """Yesterday's opening failed and so did this morning's premarket: two in a row, one session each."""
    world = World()
    world.previous(opening=OUT)
    world.day(dict(PREMARKET=OUT, OPEN_30M=UNKNOWN), conclusions=dict(OPEN_30M="failure"))
    code, lines = world.audit()
    assert code == 4 and f"{PREV} OPEN_30M" in headline(lines, "SYNTHESIS FAILURE")


def test_a_failure_yesterday_alone_does_not_fail_a_recovered_today():
    world = World()
    world.previous(premarket=OUT, opening=OUT)
    world.day()
    code, lines = world.audit()
    assert code == 0 and headline(lines, "SYNTHESIS FAILURE") is None
    assert any("recovered from an earlier failure" in text for text in lines)


def test_hourly_refreshes_are_not_opportunities_and_never_reset_the_run():
    world = World()
    world.day(dict(PREMARKET=OUT, OPEN_30M=OUT, HOURLY_1100=dict(outcome="published"), HOURLY_1200={}))
    code, lines = world.audit()
    assert code == 4 and "2 consecutive" in headline(lines, "SYNTHESIS FAILURE")


def test_a_missing_receipt_neither_counts_nor_resets_the_run():
    world = World()
    world.previous(opening=OUT)
    world.day(dict(PREMARKET=OUT), skip=("OPEN_30M",))
    code, lines = world.audit()
    assert code == 1, "the missed wake keeps its own code"
    assert any("SYNTHESIS FAILURE" in text or "FAILING" in text for text in lines)
    # And the same two failures with the unknown one between them still fail, rather than being reset by it.
    world = World()
    world.previous(premarket=OUT, opening=UNKNOWN)
    world.day(dict(PREMARKET=OUT, OPEN_30M=UNKNOWN), conclusions=dict(OPEN_30M="failure"))
    code, lines = world.audit()
    assert code == 4


def test_an_unreadable_previous_session_is_unknown_never_an_error():
    world = World()
    world.day(dict(PREMARKET=OUT))  # no previous receipts at all
    code, lines = world.audit()
    assert code == audit.INCOMPLETE_SESSION and headline(lines, "SYNTHESIS FAILURE") is None


def test_a_refused_stale_price_collection_is_not_an_analyst_failure():
    stale = dict(outcome="refused_stale_data", page="not_published", synthesis=dict(status="rejected"))
    world = World()
    world.day(dict(PREMARKET=stale, OPEN_30M=stale), conclusions=dict(PREMARKET="failure", OPEN_30M="failure"))
    code, lines = world.audit()
    assert headline(lines, "SYNTHESIS FAILURE") is None


@pytest.mark.parametrize("kind", ["credit_exhausted", "authentication", "configuration"])
def test_an_alarm_fails_the_audit_at_once_with_its_action(kind):
    world = World()
    world.day(dict(OPEN_30M=dict(OUT, alarm=dict(ALARM, kind=kind))), conclusions=dict(OPEN_30M="failure"))
    code, lines = world.audit()
    assert code == 4
    failure = headline(lines, "SYNTHESIS FAILURE")
    assert kind in failure and "Add credit to the OpenRouter account." in failure and "OPEN_30M run" in failure


def test_an_alarm_is_cleared_by_a_later_accepted_analysis():
    world = World()
    world.day(dict(PREMARKET=dict(OUT, alarm=ALARM)), conclusions=dict(PREMARKET="failure"))
    code, lines = world.audit()
    # The opening was accepted after the premarket alarm: recovered, so no synthesis failure. The premarket analysis
    # was still not accepted, so the session is incomplete (DB-02).
    assert code == audit.INCOMPLETE_SESSION and headline(lines, "SYNTHESIS FAILURE") is None
    world = World()
    world.day(dict(OPEN_30M=dict(OUT, alarm=ALARM)), conclusions=dict(OPEN_30M="failure"))
    assert world.audit()[0] == 4, "the alarm is the latest word"


def test_duplicate_dispatch_does_not_hide_the_failed_analyst():
    """A late duplicate wake of PREMARKET resolves SKIP; its receipt must not stand in for the run that failed."""
    world = World()
    world.day(dict(OPEN_30M=OUT))
    skip = dict(outcome="skipped", page="not_published", synthesis=dict(status="not_run"), deployed=False)
    # The duplicate is listed first (newest first), as GitHub lists it.
    late = world.add(DAY, "PREMARKET", skip, minutes=3)
    world.artifacts.insert(0, world.artifacts.pop())
    world.archives[late] = zipped(dict(payload("PREMARKET", late, **skip), session_date=DAY))
    world.runs[late] = run_details(late)
    ids = [a["workflow_run"]["id"] for a in world.artifacts if "PREMARKET" in a["name"]]
    assert ids[0] == late and len(ids) == 2
    code, lines = world.audit()
    assert code == audit.INCOMPLETE_SESSION  # the opening was rejected (DB-02); nothing else fails
    premarket = next(text for text in lines if text.startswith("  PREMARKET:"))
    assert f"run {ids[1]}" in premarket and "page published" in premarket, "the run that did the work stands"


# --- HC-02: a successful run is not a published page ---------------------------------------------------------------

def test_a_run_that_succeeded_and_published_no_page_fails_naming_the_checkpoint_and_run():
    world = World()
    world.day(dict(HOURLY_1300=dict(outcome="push_failed", page="not_published", deployed=False)))
    code, lines = world.audit()
    assert code == 5
    failure = headline(lines, "PUBLICATION FAILURE")
    run_id = next(a["workflow_run"]["id"] for a in world.artifacts if "HOURLY_1300" in a["name"])
    assert f"HOURLY_1300 (run {run_id}: push_failed)" in failure


def test_a_close_recorded_without_a_page_by_design_is_not_a_failure():
    world = World()
    world.day(dict(CLOSE_1M=dict(outcome="recorded_without_page", page="not_published", deployed=False)))
    code, lines = world.audit()
    # Not a silent publication failure; still one page short of a complete session (DB-02).
    assert code == audit.INCOMPLETE_SESSION and headline(lines, "PUBLICATION FAILURE") is None


def test_a_page_superseded_by_a_newer_one_is_not_a_failure():
    world = World()
    world.day(dict(HOURLY_1400=dict(outcome="not_deployed", page="published", deployed=False)))
    code, lines = world.audit()
    # Not a silent publication failure; still one page short of a complete session (DB-02).
    assert code == audit.INCOMPLETE_SESSION and headline(lines, "PUBLICATION FAILURE") is None


def test_a_red_run_is_left_to_its_own_failure_email_not_the_silent_verdict():
    world = World()
    world.day(dict(HOURLY_1300=dict(outcome="push_failed", page="not_published", deployed=False)),
              conclusions=dict(HOURLY_1300="failure"))
    code, lines = world.audit()
    # The red run emails on its own; the session is 8 of 9 pages and no longer passes (DB-02, pre-mortem 12-14).
    assert code == audit.INCOMPLETE_SESSION and headline(lines, "PUBLICATION FAILURE") is None
    assert "FAILED OR UNVERIFIED" in next(text for text in lines if text.startswith("PUBLICATION /"))


def test_a_run_red_only_for_its_own_alarm_still_counts_its_page_as_published():
    steps = dict(publish="success", current="success", deploy="success")
    world = World()
    world.day(dict(PREMARKET=dict(OUT, alarm=ALARM, steps=steps)), conclusions=dict(PREMARKET="failure"))
    code, lines = world.audit()
    premarket = next(text for text in lines if text.startswith("  PREMARKET:"))
    assert "page published (data only" in premarket
    # The same red run with a failed push is not counted.
    world = World()
    bad = dict(steps, publish="failure")
    world.day(dict(PREMARKET=dict(OUT, alarm=ALARM, steps=bad)), conclusions=dict(PREMARKET="failure"))
    code, lines = world.audit()
    assert "not published" in next(text for text in lines if text.startswith("  PREMARKET:"))


def test_precedence_a_missed_wake_keeps_code_1_and_no_headline():
    world = World()
    world.day(dict(PREMARKET=OUT, OPEN_30M=OUT), skip=("HOURLY_1300",))
    code, lines = world.audit()
    assert code == 1 and headline(lines, "SYNTHESIS FAILURE") is None and lines[0].startswith("MISSED")


def test_unread_payloads_leave_the_synthesis_verdict_unverified():
    world = World()
    world.day()
    code, lines = audit.audit(NOW, FakeGitHub(world.artifacts, world.runs), REPO)
    assert any(text.startswith("SYNTHESIS /") and "UNVERIFIED" in text for text in lines)


def test_a_rejection_before_any_request_is_not_an_analyst_failure():
    """Coverage refused before the request: validation FAILED, zero calls. The collection failed, not the analyst."""
    refused = dict(outcome="synthesis_rejected", page="not_published", deployed=False,
                   synthesis=dict(status="rejected", calls=0))
    world = World()
    world.day(dict(PREMARKET=refused, OPEN_30M=refused), conclusions=dict(PREMARKET="failure", OPEN_30M="failure"))
    code, lines = world.audit()
    assert headline(lines, "SYNTHESIS FAILURE") is None


def test_an_unreadable_receipt_on_a_successful_run_fails_with_silent_failure():
    """A corrupt or unreadable receipt zip on a success-concluded run must not exit 0 (silent green)."""
    world = World()
    world.day()
    run_id = next(a["workflow_run"]["id"] for a in world.artifacts if "HOURLY_1300" in a["name"])
    world.archives[run_id] = b"corrupt-zip"
    code, lines = world.audit()
    assert code == audit.SILENT_FAILURE == 5
    failure = headline(lines, "PUBLICATION FAILURE")
    assert failure and f"HOURLY_1300 (run {run_id}: unreadable receipt)" in failure
