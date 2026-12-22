"""MI-CHRISTMAS-02, flag `carry_past_premarket` (off): the opening analysis reviews the previous session's watches when
no premarket analysis was accepted, on the terms the premarket had."""

import copy
import json

import pytest
from test_cadence import TUE, Day
from test_first_analysis import FRI, OPENING, published

from market_brief import experiments
from market_brief.continuity import (
    CARRY_PAST_PREMARKET,
    admit_prior_state,
    compare_all,
    evaluability,
    none_accepted_today,
)
from market_brief.evidence import digest
from market_brief.synthesize import validate_narrative

PREMARKET = f"{TUE}T13:01:00+00:00"
CLOSE = f"{TUE}T20:03:00+00:00"


@pytest.fixture
def day(monkeypatch, tmp_path):
    return Day(monkeypatch, tmp_path)


@pytest.fixture
def carry(monkeypatch):
    real = experiments.analysis_enabled
    monkeypatch.setattr(experiments, "analysis_enabled",
                        lambda name, path=None: name == CARRY_PAST_PREMARKET or real(name, path))


def session_watch(live):
    """Friday's premarket sets a test for Friday's close, on a print, so that its horizon print decides it."""
    live["watches"][0].update(horizon="SESSION", evidence_ids=["SPY-intraday"])


def close_with_a_watch(day):
    """Friday's 15:59 prints stand for the horizon (16:00) of a watch written that morning."""
    assert day.run(f"{FRI}T13:01:00+00:00", "PREMARKET", last_history_date="2026-09-03", mutate=session_watch) == 0
    assert day.run(f"{FRI}T20:03:00+00:00", "CLOSE_1M", last_history_date="2026-09-03",
                   print_at=f"{FRI}T19:59:00+00:00") == 0


def context(day, checkpoint="OPEN_30M"):
    return json.loads((day.folder(checkpoint) / "analyst_context.json").read_text())


def test_the_flag_is_off_in_the_committed_configuration():
    assert experiments.analysis_enabled(CARRY_PAST_PREMARKET) is False


def test_off_the_opening_analysis_starts_cold_as_before(day):
    close_with_a_watch(day)
    assert day.run(OPENING, "OPEN_30M") == 0
    assert context(day)["prior_state"]["status"] == "cold_start"


def test_the_opening_analysis_gets_what_the_rejected_premarket_was_given(day, carry):
    close_with_a_watch(day)
    day.run(PREMARKET, "PREMARKET", fail_synthesis=True)
    given = context(day, "PREMARKET")["prior_state"]
    published(day, TUE, analysis=False)
    assert day.run(OPENING, "OPEN_30M") == 0
    late = context(day)["prior_state"]
    for key in ("anchors", "watches", "relationships", "closing_character"):
        assert late[key] == given[key]
    decided = [watch for watch in late["watches"] if watch.get("horizon_refs")]
    assert decided and decided[0]["evaluability"] == "assessable"
    prints = {row["ref"]: row for row in late["snapshots"]}
    assert all(prints[ref]["observed_at"].startswith(f"{FRI}T19:59") for ref in decided[0]["horizon_refs"])
    assert late["limitation"].startswith("there is no premarket read")
    assert "vs the previous close" in day.page("OPEN_30M")


def verdict(watch, refs):
    def mutate(live):
        live["watch_updates"] = [dict(carried_id=watch, assessment="weakened", reason="The test failed.",
                                      evidence_ids=refs)]
    return mutate


def test_a_verdict_rests_on_the_horizon_print_and_this_mornings_print_is_refused(day, carry):
    close_with_a_watch(day)
    watch = day.bundle()["close"]["assessment"]["watches"][0]["id"]
    assert day.run(OPENING, "OPEN_30M") == 0
    value, evidence = day.narratives["OPEN_30M"], json.loads((day.folder("OPEN_30M") / "evidence.json").read_text())
    verdict(watch, ["previous_close:SPY-intraday"])(value)
    validate_narrative(value, evidence, context(day))
    verdict(watch, ["SPY-intraday"])(value)
    with pytest.raises(ValueError, match="must cite only its horizon prints"):
        validate_narrative(value, evidence, context(day))


def test_what_was_reviewed_at_the_opening_is_not_carried_to_the_next_session(day, carry):
    close_with_a_watch(day)
    watch = day.bundle()["close"]["assessment"]["watches"][0]["id"]
    assert day.run(OPENING, "OPEN_30M", mutate=verdict(watch, ["previous_close:SPY-intraday"])) == 0
    state = day.bundle()["latest"]["assessment"]
    assert watch not in [w["id"] for w in state["watches"]]
    assert [w["assessments"][-1]["status"] for w in state["retired"] if w["id"] == watch] == ["weakened"]
    # The record of the analysis holds the watch and its verdict, and the page prints it.
    record = day.bundle()["interpretation"]
    assert watch in [w["id"] for w in record["prior_state"]["watches"]]
    assert "The test failed." in day.page("OPEN_30M")
    assert day.run(CLOSE, "CLOSE_1M", print_at=f"{TUE}T19:59:00+00:00") == 0
    assert watch not in [w["id"] for w in day.bundle()["close"]["assessment"]["watches"]]
    memory = json.loads((day.folder("CLOSE_1M") / "session_memory.json").read_text())
    assert dict(id=watch, status="weakened", by="OPEN_30M") in memory["retained"]["judged"]


def test_an_accepted_premarket_is_never_followed_by_a_second_carry(day, carry):
    close_with_a_watch(day)
    assert day.run(PREMARKET, "PREMARKET") == 0
    assert day.run(OPENING, "OPEN_30M") == 0
    assert "previous_close" not in context(day)["prior_state"]["anchors"]


def test_a_stale_bundle_does_not_carry_past_a_page_that_holds_todays_analysis(day, carry):
    close_with_a_watch(day)
    published(day, TUE)  # an analysis of this session is out, though the restored bundle does not hold it
    assert day.run(OPENING, "OPEN_30M") == 0
    assert context(day)["prior_state"]["status"] == "cold_start"


def packet_and_bundle(day):
    close_with_a_watch(day)
    day.run(OPENING, "OPEN_30M", fail_synthesis=True)
    return json.loads((day.folder("OPEN_30M") / "evidence.json").read_text()), day.bundle()


def test_only_the_last_session_and_only_a_synthesis(day, carry):
    packet, bundle = packet_and_bundle(day)
    assert none_accepted_today(bundle, packet)
    assert admit_prior_state(bundle, packet, first=True)["status"] == "available"
    assert admit_prior_state(bundle, packet)["status"] == "cold_start"
    refresh = copy.deepcopy(packet)
    refresh["run"]["checkpoint"] = "HOURLY_1100"
    assert admit_prior_state(bundle, refresh, first=True)["status"] == "cold_start"
    older = copy.deepcopy(packet)
    older["run"]["session"]["previous_session"] = "2026-09-07"
    assert admit_prior_state(bundle, older, first=True)["status"] == "cold_start"


def test_a_horizon_that_ended_this_morning_is_never_judged_on_a_later_print(day, carry):
    packet, bundle = packet_and_bundle(day)
    close = copy.deepcopy(bundle["close"])
    # A release at 8:30 this morning: at 10:01 every print in hand is later than the horizon.
    close["assessment"]["watches"][0]["horizon"].update(
        declared="EVENT(cpi)", expires_at=f"{TUE}T12:30:00+00:00", expires_session=TUE)
    # An earlier print of today, so the comparison itself is a valid move.
    close["observed"]["snapshots"]["SPY-intraday"].update(observed_at=f"{TUE}T12:00:00+00:00", value=9.0)
    close["content_hash"] = digest({k: v for k, v in close.items() if k != "content_hash"})
    prior = admit_prior_state(dict(bundle, close=close), packet, first=True)
    comparisons = compare_all(prior, packet)
    watch = prior["watches"][0]
    assert watch["lifecycle"] == "expired" and "changed" in [
        c["status"] for c in comparisons if c["prior_ref"] == "previous_close:SPY-intraday"]
    assert evaluability(watch, prior, comparisons) == "not_comparable"
    assert evaluability(watch, dict(prior, past_premarket=False), comparisons) == "assessable"  # what the rule prevents
