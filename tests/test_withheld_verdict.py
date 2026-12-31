"""A verdict on something carried that fails its evidence check no longer costs the whole paid analysis
(`carried-verdict.v1`), nor does one paragraph of a section (`section-paragraph.v1`), and a daily row is admitted for an
expired watch only where it does not contradict the verdict that cites it (`horizon-daily-row.v2`). MI-FOUNDATION-03.

Eight of twelve refused premarket analyses failed on one such record. The tests pin that a withheld verdict is never an
accepted one, that the page names the question, that the watch stays open for one more analysis and no longer, and what
stays fatal. The values are invented."""

import copy
import json

import pytest
import test_cadence
from test_cadence import TUE, Day
from test_carry_past_premarket import OPENING, PREMARKET, close_with_a_watch, context
from test_comparison_alias import CARRIED, incident_update, paid_response
from test_continuity import carried_setup
from test_first_analysis import FRI
from test_horizon_daily_row import DAY, PRINT, row, watch
from test_optional_record_containment import bad_relationship, bad_watch, opening, plain

from market_brief import continuity, experiments, synthesize
from market_brief.continuity import VERDICT_WITHHELD, edition_state, interpretation_record
from market_brief.render import PLAIN_REASONS, render
from market_brief.synthesize import (
    CARRIED_VERDICT,
    COMPARISON_ALIAS,
    HORIZON_DAILY_ROW,
    HORIZON_DAILY_ROW_CHECKED,
    MAX_WITHHELD,
    OPTIONAL_RECORD,
    SECTION_PARAGRAPH,
    admit_narrative,
    as_returned,
    refuse_contradicted,
    synthesize_openrouter,
    validate_narrative,
)

RELATIONSHIP = "rel-sample-premarket-124500-tue-1"
SECOND = "watch-sample-premarket-124500-tue-2"
ALL = {COMPARISON_ALIAS, OPTIONAL_RECORD, CARRIED_VERDICT, SECTION_PARAGRAPH}


@pytest.fixture
def setup():
    packet, built, _ = carried_setup()
    return packet, built


def admit(value, setup, rules):
    return admit_narrative(copy.deepcopy(value), *setup, None, rules)


def bad_verdict(carried=CARRIED, **changed):
    return dict(incident_update(["SPY-intraday", "invented-id"]), carried_id=carried, **changed)


def with_paragraph(**changed):
    value = opening()
    value["sections"]["events"] = [dict({"class": "INTERPRETATION", "text": "Core prices rose {{SPY-daily}}.",
                                         "evidence_ids": ["QQQ-daily"], "uncertainty": "", "alternative": ""},
                                        **changed)]
    return value


# --- what is withheld -------------------------------------------------------------------------------------------------

def test_a_failing_verdict_is_withheld_alone_and_only_while_its_rule_is_listed(setup, capsys):
    value = opening(watch_updates=[bad_verdict()])
    for rules in (set(), {COMPARISON_ALIAS, OPTIONAL_RECORD, SECTION_PARAGRAPH}):
        with pytest.raises(ValueError, match="unsupplied evidence reference"):
            admit(value, setup, rules)
    accepted, repairs = admit(value, setup, ALL)
    assert accepted == opening(watch_updates=[])
    (repair,) = repairs
    assert (repair["rule"], repair["path"], repair["record"]) == (CARRIED_VERDICT, "watch_updates[0]", bad_verdict())
    assert "invented-id" in repair["reason"]
    assert as_returned(accepted, repairs) == value
    assert "invented-id" not in capsys.readouterr().out


def test_a_carried_relationships_verdict_is_withheld_the_same_way(setup):
    value = opening(relationships=[bad_relationship(carried_id=RELATIONSHIP, assessment="weakened", reason="r",
                                                    statement="It fell apart.")])
    accepted, (repair,) = admit(value, setup, ALL)
    assert accepted["relationships"] == [] and repair["rule"] == CARRIED_VERDICT
    assert as_returned(accepted, [repair]) == value


def test_a_verdict_on_a_record_that_was_never_handed_over_is_fatal(setup):
    """The page could not say which question lost its verdict."""
    for value in (opening(watch_updates=[bad_verdict("watch-invented")]),
                  opening(watch_updates=[bad_verdict(["not", "an", "id"])]),
                  opening(relationships=[bad_relationship(carried_id="rel-invented", assessment="weakened")])):
        with pytest.raises((ValueError, TypeError)):
            admit(value, setup, ALL)


def test_one_section_paragraph_is_withheld_alone_and_only_while_its_rule_is_listed(setup):
    value = with_paragraph()
    with pytest.raises(ValueError, match="placeholder not grounded"):
        admit(value, setup, ALL - {SECTION_PARAGRAPH})
    accepted, repairs = admit(value, setup, ALL)
    assert accepted["sections"]["events"] == [] and [r["path"] for r in repairs] == ["sections.events[0]"]
    assert as_returned(accepted, repairs) == value


# --- the ceiling ------------------------------------------------------------------------------------------------------

def test_two_records_may_go_when_one_is_a_verdict_and_each_keeps_its_own_reason(setup):
    value = opening(watch_updates=[bad_verdict()])
    value["watches"].insert(0, bad_watch())
    accepted, repairs = admit(value, setup, ALL)
    assert accepted == opening(watch_updates=[])
    reasons = {r["path"]: r["reason"] for r in repairs}
    assert set(reasons) == {"watches[0]", "watch_updates[0]"} and len(repairs) == MAX_WITHHELD
    assert "literal numeric claim" in reasons["watches[0]"]
    assert "unsupplied evidence reference" in reasons["watch_updates[0]"]
    assert as_returned(accepted, repairs) == value


def test_two_verdicts_are_put_back_where_they_stood(setup):
    value = opening(watch_updates=[bad_verdict(), bad_verdict(SECOND)])
    accepted, repairs = admit(value, setup, ALL)
    assert accepted["watch_updates"] == [] and len(repairs) == 2
    assert as_returned(accepted, repairs) == value


def fatal():
    three = opening(watch_updates=[bad_verdict(), bad_verdict(SECOND)])
    three["watches"].insert(0, bad_watch())
    two_others = with_paragraph()
    two_others["watches"].insert(0, bad_watch())
    core = opening(watch_updates=[bad_verdict()])
    core["summary"][0]["evidence_ids"] = ["invented-id"]
    said = opening(watch_updates=[bad_verdict()])
    said["take"]["text"] = "The earlier watch failed."
    change = opening(changes=[dict(comparison_id="cmp-invented", text="Turned.", evidence_ids=["SPY-intraday"])])
    return {"three faulty records": three, "two that are not verdicts": two_others, "a fault in the summary": core,
            "prose that speaks of the watch": said, "an interpreted change": change}


@pytest.mark.parametrize("case", list(fatal()))
def test_beyond_the_ceiling_the_analysis_is_refused_with_the_validators_own_words(case, setup):
    value = fatal()[case]
    with pytest.raises(ValueError) as strict:
        validate_narrative(copy.deepcopy(value), *setup)
    with pytest.raises(ValueError) as refused:
        admit(value, setup, ALL)
    assert str(refused.value) == str(strict.value)


def test_a_sound_analysis_is_untouched(setup):
    value = opening(watch_updates=[incident_update(["SPY-intraday"])])
    assert admit(value, setup, ALL) == (value, [])


# --- horizon-daily-row.v2 ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("assessment, average, refused", [
    ("weakened", 0.6, True), ("reversed", 0.6, True), ("strengthened", 0.6, False),   # closed above: the test was met
    ("weakened", -0.9, False), ("reversed", -0.9, False), ("strengthened", -0.9, True)])  # closed below: it was not
def test_a_verdict_the_cited_row_contradicts_is_refused(assessment, average, refused):
    carried = watch()
    rows = {"XLY-dma50": row("XLY-dma50", DAY, average)}
    handed = dict(carried, evaluability="assessable", horizon_refs=[PRINT], values={})
    built = dict(prior_state=dict(watches=[handed], snapshots=[dict(ref=PRINT, topic="XLY", value=average)]))
    packet = dict(run=dict(target_time="2026-12-22T14:02:00+00:00", session=dict(
        date="2026-12-22", previous_session=DAY)), history=[], derived=[
        dict(id="XLY-daily", topic="XLY", status="AVAILABLE", observed_at=DAY, value=average),
        dict(rows["XLY-dma50"], status="AVAILABLE")])
    narrative = dict(watch_updates=[dict(carried_id="w", assessment=assessment, reason="r",
                                         evidence_ids=[PRINT, "XLY-dma50"])])
    if refused:
        with pytest.raises(ValueError, match=r"contradicts the daily row it cites at watch_updates\[0\]"):
            refuse_contradicted(narrative, packet, built, rows)
    else:
        refuse_contradicted(narrative, packet, built, rows)
    # A verdict that rests on the print alone is judged exactly as before the rule.
    narrative["watch_updates"][0]["evidence_ids"] = [PRINT]
    refuse_contradicted(narrative, packet, built, rows)


@pytest.mark.parametrize("rules, asked", [({HORIZON_DAILY_ROW_CHECKED}, True), ({HORIZON_DAILY_ROW}, False),
                                          (set(), False)])
def test_only_the_second_version_asks_the_judge_and_both_admit_the_row(setup, monkeypatch, rules, asked):
    seen = []
    monkeypatch.setattr(synthesize, "refuse_contradicted", lambda *args: seen.append("asked"))
    monkeypatch.setattr(synthesize, "validate_state", lambda *args, dated=None: seen.append(bool(dated)))
    admit(opening(), setup, rules)
    assert seen == [bool(rules), *(["asked"] if asked else [])]


# --- continuity -------------------------------------------------------------------------------------------------------

def state_after(setup, value, repairs):
    packet, built = setup
    _, _, bundle = carried_setup()
    prior = continuity.admit_prior_state(bundle, packet)
    return edition_state(packet, value, prior, continuity.compare_all(prior, packet), "c", "n", "v", repairs=repairs)


def test_the_watch_stays_open_and_is_not_said_to_have_been_judged(setup):
    accepted, repairs = admit(opening(watch_updates=[bad_verdict()]), setup, ALL)
    state = state_after(setup, accepted, repairs)["assessment"]
    record = next(w for w in state["watches"] if w["id"] == CARRIED)
    assert record["assessments"][-1]["status"] == "unresolved"
    assert record["assessments"][-1]["origin"] == "deterministic"
    assert record[VERDICT_WITHHELD]["reason"] == "unknown, unavailable, or unsupplied evidence reference"
    assert CARRIED not in [w["id"] for w in state["retired"]]
    assert "invented-id" not in json.dumps(state)
    # Without a withheld verdict nothing of this is written.
    assert VERDICT_WITHHELD not in json.dumps(state_after(setup, accepted, []))


def test_a_relationship_whose_verdict_was_withheld_is_kept(setup):
    accepted, repairs = admit(opening(relationships=[bad_relationship(
        carried_id=RELATIONSHIP, assessment="weakened", reason="r")]), setup, ALL)
    assert [r["id"] for r in state_after(setup, accepted, repairs)["assessment"]["relationships"]] == [RELATIONSHIP]
    assert state_after(setup, accepted, [])["assessment"]["relationships"] == []


def test_a_verdict_withheld_twice_does_not_hold_the_watch_twice():
    now = continuity.timestamp(PREMARKET)
    record = dict(watch(), assessments=[])
    assert continuity.hold_open(record, "why", "run-1", now) and record[VERDICT_WITHHELD]["run_id"] == "run-1"
    assert not continuity.hold_open(record, "why", "run-2", now) and VERDICT_WITHHELD not in record
    assert [a["status"] for a in record["assessments"]] == ["unresolved", "unresolved"]


# --- the page, and a production day -----------------------------------------------------------------------------------

@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
def test_the_page_names_the_question_that_lost_its_verdict_and_repeats_nothing_of_it(setup, target):
    packet, built = setup
    words = "SPY collapsed at the open"
    accepted, repairs = admit(opening(watch_updates=[bad_verdict(reason=words)]), setup, ALL)
    record = interpretation_record(packet, accepted, built, repairs=repairs)
    assert record["withheld"] == [dict(path="watch_updates[0]", carried_id=CARRIED,
                                       reason="unknown, unavailable, or unsupplied evidence reference")]
    markdown, page = render(packet, accepted, built, interpretation=record, repairs=repairs, target=target)
    for text in (markdown, page):
        assert "is withheld: it cited evidence this analysis did not have. It stays open for the next analysis." in text
        assert "Verdict withheld: it cited evidence this analysis did not have." in text
        assert words not in text and "invented-id" not in text
    assert "One verdict on an earlier watch in this analysis was withheld" in page


def test_the_reason_does_not_deny_the_horizon_print_a_withheld_verdict_did_cite():
    """All five recorded verdicts refused for this (November 30, December 15, 22, 23 and 29, 2026) cited the print at
    the watch's horizon and one thing more. The same sentence stands for a verdict that cited no such print."""
    assert PLAIN_REASONS["a verdict on an expired watch must cite only its horizon prints"] \
        == "it did not rest only on the prices at the watch's own horizon"


@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
def test_the_page_says_that_a_paragraph_is_missing(setup, target):
    packet, built = setup
    accepted, repairs = admit(with_paragraph(), setup, ALL)
    record = interpretation_record(packet, accepted, built, repairs=repairs)
    markdown, page = render(packet, accepted, built, interpretation=record, repairs=repairs, target=target)
    for text in (markdown, page):
        assert "One events paragraph" in text and "Core prices rose" not in text


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: ALL)
    return Day(monkeypatch, tmp_path)


def answering(day, updates):
    """The analyst's route over a stand-in transport; `updates` gives each checkpoint's verdicts."""
    def wire(packet, full=False, context=None, on_request=None, **kwargs):
        checkpoint = packet["run"]["checkpoint"]
        value = plain(test_cadence.edition_response(test_cadence.edition_profile(checkpoint), context))
        value.update(mode="LIVE", watch_updates=updates[checkpoint])
        return synthesize_openrouter(packet, api_key="k", requester=paid_response(value, day.calls), context=context,
                                     on_request=on_request)
    day.monkeypatch.setattr(test_cadence, "wire_synthesize", wire)


def test_with_the_carry_switch_the_next_analysis_can_judge_the_watch_and_then_it_ends(day, monkeypatch):
    """Friday's watch is due at Friday's close. The premarket's verdict cites this morning's print and is withheld; the
    opening analysis is handed the watch with Friday's own closing print again, judges it, and it is carried no more."""
    real = experiments.analysis_enabled
    monkeypatch.setattr(experiments, "analysis_enabled",
                        lambda name, path=None: name == continuity.CARRY_PAST_PREMARKET or real(name, path))
    close_with_a_watch(day)
    watched = day.bundle()["close"]["assessment"]["watches"][0]["id"]
    judged = dict(carried_id=watched, assessment="weakened", reason="The test failed.")
    answering(day, {"PREMARKET": [dict(judged, evidence_ids=["SPY-intraday"])],
                    "OPEN_30M": [dict(judged, evidence_ids=["previous_close:SPY-intraday"])]})
    assert day.run(PREMARKET, "PREMARKET", wire=True) == 0
    metadata = day.metadata("PREMARKET")
    assert metadata["validation"] == "PASS" and [r["path"] for r in metadata["repairs"]] == ["watch_updates[0]"]
    assert "The test failed." not in day.page("PREMARKET") and "Verdict withheld" in day.page("PREMARKET")
    held = next(w for w in day.bundle()["premarket"]["assessment"]["watches"] if w["id"] == watched)
    assert held["lifecycle"] == "expired" and held[VERDICT_WITHHELD]

    assert day.run(OPENING, "OPEN_30M", wire=True) == 0
    given = context(day)["prior_state"]
    again = next(w for w in given["watches"] if w["id"] == watched)
    assert again["evaluability"] == "assessable" and again["horizon_refs"] == ["previous_close:SPY-intraday"]
    assert all(r["observed_at"].startswith(FRI) for r in given["snapshots"] if r["ref"].startswith("previous_close:"))
    assert not any("previous_close" in c["id"] for c in context(day)["comparisons"])
    assert VERDICT_WITHHELD not in json.dumps(given)
    assert day.metadata("OPEN_30M")["validation"] == "PASS" and "repairs" not in day.metadata("OPEN_30M")
    state = day.bundle()["latest"]["assessment"]
    assert watched not in [w["id"] for w in state["watches"]]
    assert [w["assessments"][-1]["status"] for w in state["retired"] if w["id"] == watched] == ["weakened"]


def test_without_the_switch_the_watch_is_carried_undecided_and_ends_unresolved(day):
    close_with_a_watch(day)
    watched = day.bundle()["close"]["assessment"]["watches"][0]["id"]
    answering(day, {"PREMARKET": [dict(carried_id=watched, assessment="weakened", reason="r",
                                       evidence_ids=["SPY-intraday"])], "OPEN_30M": []})
    assert day.run(PREMARKET, "PREMARKET", wire=True) == 0
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M") == 0  # a refresh carries it as it is
    assert watched in [w["id"] for w in day.bundle()["latest"]["assessment"]["watches"]]
    assert "Verdict withheld" in day.page("OPEN_1M")
    assert day.run(OPENING, "OPEN_30M", wire=True) == 0
    given = context(day)["prior_state"]
    assert next(w for w in given["watches"] if w["id"] == watched)["evaluability"] != "assessable"
    assert not any(r["ref"].startswith("previous_close:") for r in given["snapshots"])  # the request gains no evidence
    state = day.bundle()["latest"]["assessment"]
    assert watched not in [w["id"] for w in state["watches"]]
    assert [w["assessments"][-1]["status"] for w in state["retired"] if w["id"] == watched] == ["unresolved"]


def test_the_listed_rules_do_not_include_the_version_without_the_check():
    listed = json.loads((synthesize.ROOT / "config/editions.json").read_text())["analyst"]["repairs"]
    assert HORIZON_DAILY_ROW not in listed and "untestable-relationship.v1" not in listed
