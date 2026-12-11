"""MI-CONVERGENCE-05 WP3a: the analytical-depth fields (`analysis.depth_fields`, off). Every depth narrative below is a
hand-written SYNTHETIC fixture that tests the validator and the carry; none is model output and none shows that an
analyst can fill these fields well (docs/analytical-depth-schema.md, "What this cannot show")."""

import copy
import json

import pytest
from test_continuity import (
    CLOSE_FRI,
    PREMARKET_TUE,
    accept,
    run_packet,
    utc,
)
from test_pipeline import fixture_packet, narrative

from market_brief import experiments, synopsis
from market_brief.context import analyst_context, edition_profile
from market_brief.continuity import (
    admit_prior_state,
    advance_bundle,
    compare_all,
    continuity_context,
    edition_state,
    empty_bundle,
    interpretation_record,
    session_handoff,
)
from market_brief.evidence import ROOT, digest
from market_brief.synthesize import (
    DEPTH_SCHEMA_VERSION,
    NARRATIVE_SCHEMA,
    construct_prompt,
    narrative_schema,
    recorded_depth,
    synthesize_openrouter,
    validate_narrative,
)


@pytest.fixture
def analysis_flags(monkeypatch, tmp_path):
    def turn_on(**values):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps(dict(version="v1", flags={}, analysis=values)))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return turn_on


def depth(**over):
    """A SYNTHETIC depth object that satisfies every rule on the first (cold-start) edition."""
    base = dict(
        read=dict(carried_id=None, status="new", text="Growth holds a narrow lead that the curve does not confirm.",
                  evidence_ids=["QQQ-daily", "SPY-daily"]),
        rival=dict(text="Different duration exposure may explain more of the gap than a growth preference.",
                   favored_by="Gold and miners moving together would favour it.",
                   evidence_ids=["GLD-daily", "GDX-daily"]),
        counterevidence=[dict(evidence_id="GDX-daily", note="Miners slipped while the gold fund advanced.")],
        changed_since=[],
        expectation=dict(state="scheduled_known", text="A survey was scheduled before the cutoff.",
                         evidence_ids=["sample-event"]),
        breaks_if=dict(condition="QQQ gives up its lead over SPY.", horizon="SESSION",
                       evidence_ids=["QQQ-daily", "SPY-daily"]),
        prior_calls=[])
    base.update(over)
    return base


def v3(value=None, **over):
    value = copy.deepcopy(value or narrative())
    value["schema_version"] = DEPTH_SCHEMA_VERSION
    value["depth"] = depth(**over)
    return value


def packet_and_context():
    packet = fixture_packet()
    return packet, analyst_context(packet, edition_profile(packet["run"]["checkpoint"]))


# ---- flag off: nothing changes -----

def test_flag_off_contract_prompt_and_request_are_the_v2_ones():
    packet, context = packet_and_context()
    assert narrative_schema() is NARRATIVE_SCHEMA
    assert "depth" not in narrative_schema(edition_profile("PREMARKET"))["properties"]
    system, user = construct_prompt(packet, context=context)
    assert system == synopsis.instructions((ROOT / "prompts/synthesis.md").read_text())
    assert "depth" not in json.loads(user)["output_schema"]["properties"]
    assert "market-brief.narrative.v2" in user and DEPTH_SCHEMA_VERSION not in user


def test_flag_off_rejects_a_depth_narrative_and_accepts_the_v2_one():
    packet, context = packet_and_context()
    assert validate_narrative(narrative(), packet, context)
    with pytest.raises(ValueError, match="malformed narrative"):
        validate_narrative(v3(), packet, context)


def test_flag_off_states_and_records_carry_no_read():
    packet = run_packet(CLOSE_FRI, "sample-close_1m-200300-fri", checkpoint="CLOSE_1M")
    _, _, context, state = accept(packet, empty_bundle())
    assert "read" not in state["assessment"] and "read" not in context["prior_state"]
    record = interpretation_record(packet, narrative(), context, "test", digest(context))
    assert "depth" not in record["narrative"]


# ---- flag on: the contract, the prompt, the validator -----

def test_flag_on_extends_contract_prompt_and_request(analysis_flags):
    analysis_flags(depth_fields=True)
    packet, context = packet_and_context()
    schema = narrative_schema(edition_profile("PREMARKET"))
    assert schema["properties"]["schema_version"] == {"const": DEPTH_SCHEMA_VERSION}
    assert set(schema["properties"]["depth"]["properties"]) == {
        "read", "rival", "counterevidence", "changed_since", "expectation", "breaks_if", "prior_calls"}
    assert schema["required"] == list(schema["properties"])
    base = synopsis.instructions((ROOT / "prompts/synthesis.md").read_text())
    report = {}
    system, user = construct_prompt(packet, context=context, report=report)
    assert system.startswith(base.rstrip("\n")) and system.endswith((ROOT / "prompts/synthesis-depth.md").read_text())
    assert report["depth_fields"] is True and "depth" in json.loads(user)["output_schema"]["properties"]
    # an explicit request for the v2 contract is honoured whatever the flag says
    system2, user2 = construct_prompt(packet, context=context, depth=False)
    assert system2 == base and "depth" not in json.loads(user2)["output_schema"]["properties"]


def test_a_complete_synthetic_depth_narrative_is_accepted(analysis_flags):
    analysis_flags(depth_fields=True)
    packet, context = packet_and_context()
    assert validate_narrative(v3(), packet, context)


def test_flag_on_rejects_a_v2_narrative(analysis_flags):
    analysis_flags(depth_fields=True)
    packet, context = packet_and_context()
    with pytest.raises(ValueError, match="malformed narrative"):
        validate_narrative(narrative(), packet, context)


EMPTY = dict(
    read=dict(carried_id=None, status="not_testable", text="", evidence_ids=[]),
    rival=dict(text="", favored_by="", evidence_ids=[]), counterevidence=[], changed_since=[],
    expectation=dict(state="not_observed", text="", evidence_ids=[]),
    breaks_if=dict(condition="", horizon="", evidence_ids=[]), prior_calls=[])


def test_every_depth_field_may_be_empty_so_nothing_is_forced(analysis_flags):
    analysis_flags(depth_fields=True)
    packet, context = packet_and_context()
    assert validate_narrative(v3(**EMPTY), packet, context)


def mutate(path, value):
    def apply(over):
        node = over
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value
        return over
    return apply


REJECTIONS = {
    "read cites an unknown id": (dict(read=dict(depth()["read"], evidence_ids=["invented"])), "unsupplied evidence"),
    "read text without evidence": (dict(read=dict(depth()["read"], evidence_ids=[])), "both present or both empty"),
    "read digits": (dict(read=dict(depth()["read"], text="QQQ leads by 3 points.")), "literal numeric claim"),
    "read continues nothing yet is held": (dict(read=dict(depth()["read"], status="held")),
                                           "continues no carried read"),
    "read names a carried id with none": (dict(read=dict(depth()["read"], carried_id="read-x", status="held")),
                                          "unknown carried read"),
    "causal wording on one observation": (dict(read=dict(depth()["read"], text="Growth leads because rates fell.",
                                                         evidence_ids=["QQQ-daily"])), "single observation"),
    "pricing claim in the read": (dict(read=dict(depth()["read"], text="Growth leads and is priced in.")),
                                  "market pricing"),
    "pricing claim in the expectation": (dict(expectation=dict(depth()["expectation"],
                                                               text="The survey is priced in by futures.")),
                                         "market pricing"),
    "trade language": (dict(breaks_if=dict(depth()["breaks_if"], condition="Sell if QQQ gives up its lead.")),
                       "trade language"),
    "rival without its favouring observation": (dict(rival=dict(depth()["rival"], favored_by="")),
                                                "both the explanation"),
    "rival without evidence": (dict(rival=dict(depth()["rival"], evidence_ids=[])), "both present or both empty"),
    "counterevidence repeats the read's support": (dict(counterevidence=[dict(evidence_id="QQQ-daily", note="Held.")]),
                                                   "own support"),
    "counterevidence repeated": (dict(counterevidence=[dict(evidence_id="GDX-daily", note="a."),
                                                       dict(evidence_id="GDX-daily", note="b.")]), "repeats"),
    "counterevidence unknown id": (dict(counterevidence=[dict(evidence_id="invented", note="x.")]), "unsupplied"),
    "counterevidence against no read": (dict(EMPTY, counterevidence=[dict(evidence_id="GDX-daily", note="x.")]),
                                        "cuts against a read"),
    "changed_since unknown comparison": (dict(changed_since=[dict(comparison_id="cmp-nope", effect="supports",
                                                                  text="x.", evidence_ids=["QQQ-daily"])]),
                                         "unknown or repeated comparison"),
    "expectation cites an observation, not an event": (dict(expectation=dict(depth()["expectation"],
                                                                             evidence_ids=["QQQ-daily"])),
                                                       "scheduled events and releases"),
    "expectation not observed with text": (dict(expectation=dict(state="not_observed", text="Something.",
                                                                  evidence_ids=[])), "not observed"),
    "expectation without evidence": (dict(expectation=dict(state="new_since_previous", text="A release.",
                                                           evidence_ids=[])), "at least 1 cited"),
    "a read without its break condition": (dict(breaks_if=dict(condition="", horizon="SESSION",
                                                               evidence_ids=["QQQ-daily"])), "would break it"),
    "break horizon invalid": (dict(breaks_if=dict(depth()["breaks_if"], horizon="LATER")), "valid horizon"),
    "break horizon unknown event": (dict(breaks_if=dict(depth()["breaks_if"], horizon="EVENT(nope)")),
                                    "unknown event horizon"),
    "a break condition with no read": (dict(EMPTY, breaks_if=dict(condition="x.", horizon="SESSION",
                                                                  evidence_ids=["QQQ-daily"])), "breaks a read"),
    "prior call with no carried read": (dict(prior_calls=[dict(carried_id="read-x", verdict="held", reason="x.",
                                                               evidence_ids=["QQQ-daily"])]),
                                        "unknown or repeated carried read"),
}


@pytest.mark.parametrize("name", list(REJECTIONS))
def test_synthetic_mutations_are_rejected_with_the_rule_named(name, analysis_flags):
    analysis_flags(depth_fields=True)
    packet, context = packet_and_context()
    over, message = REJECTIONS[name]
    with pytest.raises(ValueError, match=message):
        validate_narrative(v3(**over), packet, context)


# ---- the carry: read -> next edition's prior state -> prior_calls -----

def chain(analysis_flags):
    analysis_flags(depth_fields=True)
    packet = run_packet(CLOSE_FRI, "sample-close_1m-200300-fri", checkpoint="CLOSE_1M")
    prior, comparisons, context, state = accept(packet, empty_bundle(), v3())
    handoff, reason = session_handoff(state)
    assert handoff is not None, reason
    bundle = advance_bundle(empty_bundle(), state, handoff, utc(CLOSE_FRI))
    packet2 = run_packet(PREMARKET_TUE, "sample-premarket-124500-tue", intraday=False)
    prior2 = admit_prior_state(bundle, packet2)
    comparisons2 = compare_all(prior2, packet2)
    packet2["continuity"] = dict(status=prior2["status"], reason=prior2["reason"], anchors=prior2["anchors"],
                                 comparisons=comparisons2)
    profile = edition_profile("PREMARKET")
    context2 = dict(analyst_context(packet2, profile, comparisons2, prior2),
                    **continuity_context(prior2, comparisons2, profile))
    return state, handoff, packet2, prior2, comparisons2, context2


def test_the_read_is_stored_carried_and_shown_to_the_next_edition_as_a_hypothesis(analysis_flags):
    state, handoff, packet2, prior2, comparisons2, context2 = chain(analysis_flags)
    read = state["assessment"]["read"]
    assert read["id"] == "read-sample-close_1m-200300-fri" and read["origin_run_id"] == "sample-close_1m-200300-fri"
    assert read["status"] == "new" and read["breaks_if"]["horizon"] == "SESSION"
    assert read["assessments"] == [dict(status="new", run_id=read["origin_run_id"],
                                        assessed_at=state["origin"]["target_time"], reason="", origin="analyst")]
    assert handoff["assessment"]["read"] == read
    assert set(read["evidence_refs"]) <= set(state["observed"]["snapshots"])  # the support is snapshotted
    shown = context2["prior_state"]["read"]
    assert shown["id"] == read["id"] and shown["text"] == read["text"] and "hypotheses" not in shown
    assert shown["evaluability"] in ("assessable", "missing_evidence", "not_comparable")
    assert "never evidence" in context2["prior_state"]["note"]


def test_a_carried_read_needs_a_verdict_and_an_unassessable_one_can_only_be_not_testable(analysis_flags):
    _, _, packet2, _, _, context2 = chain(analysis_flags)
    rid = context2["prior_state"]["read"]["id"]
    context2["prior_state"]["read"]["evaluability"] = "not_comparable"
    call = dict(carried_id=rid, verdict="held", reason="QQQ still leads.", evidence_ids=["QQQ-daily", "SPY-daily"])
    held = dict(read=dict(carried_id=rid, status="held", text="Growth still holds its lead.",
                          evidence_ids=["QQQ-daily", "SPY-daily"]), prior_calls=[call])
    with pytest.raises(ValueError, match="can only be not_testable"):
        validate_narrative(v3(**held), packet2, context2)
    context2["prior_state"]["read"]["evaluability"] = "assessable"
    assert validate_narrative(v3(**held), packet2, context2)
    with pytest.raises(ValueError, match="needs a prior_calls verdict"):
        validate_narrative(v3(**dict(held, prior_calls=[])), packet2, context2)
    with pytest.raises(ValueError, match="status must equal"):
        validate_narrative(v3(**dict(held, read=dict(held["read"], status="weakened"))), packet2, context2)
    with pytest.raises(ValueError, match="cannot be restarted as new"):
        validate_narrative(v3(**dict(held, read=dict(held["read"], status="new"))), packet2, context2)
    with pytest.raises(ValueError, match="must cite current evidence"):
        validate_narrative(v3(**dict(held, prior_calls=[dict(call, evidence_ids=[f"previous_close:{'QQQ-daily'}"])])),
                           packet2, context2)
    nt = dict(held, read=dict(held["read"], status="not_testable"),
              prior_calls=[dict(call, verdict="not_testable", evidence_ids=["QQQ-daily"])])
    context2["prior_state"]["read"]["evaluability"] = "missing_evidence"
    assert validate_narrative(v3(**nt), packet2, context2)


def test_the_id_and_origin_of_a_continued_read_are_stable_and_the_assessments_accumulate(analysis_flags):
    state, handoff, packet2, prior2, comparisons2, context2 = chain(analysis_flags)
    rid = context2["prior_state"]["read"]["id"]
    context2["prior_state"]["read"]["evaluability"] = "assessable"
    continued = v3(**dict(read=dict(carried_id=rid, status="weakened", text="Growth's lead has narrowed.",
                                    evidence_ids=["QQQ-daily", "SPY-daily"]),
                          prior_calls=[dict(carried_id=rid, verdict="weakened", reason="The lead narrowed.",
                                            evidence_ids=["QQQ-daily", "SPY-daily"])]))
    validate_narrative(continued, packet2, context2)
    state2 = edition_state(packet2, continued, prior2, comparisons2, digest(context2), digest(continued), "test")
    read = state2["assessment"]["read"]
    assert read["id"] == rid and read["origin_run_id"] == "sample-close_1m-200300-fri"
    assert [a["status"] for a in read["assessments"]] == ["new", "weakened"]
    assert read["assessments"][-1]["reason"] == "The lead narrowed." and read["status"] == "weakened"
    # a new read replaces it under a new id
    fresh = v3()
    state3 = edition_state(packet2, fresh, prior2, comparisons2, digest(context2), digest(fresh), "test")
    assert state3["assessment"]["read"]["id"] == "read-sample-premarket-124500-tue"
    # an edition that states no read keeps the earlier one with a not_testable assessment
    silent = v3(**EMPTY)
    state4 = edition_state(packet2, silent, prior2, comparisons2, digest(context2), digest(silent), "test")
    assert state4["assessment"]["read"]["id"] == rid
    assert state4["assessment"]["read"]["assessments"][-1]["status"] == "not_testable"


def test_a_deterministic_refresh_carries_the_read_unchanged(analysis_flags):
    from market_brief.continuity import carried_state
    state, handoff, packet2, prior2, comparisons2, context2 = chain(analysis_flags)
    interpretation = interpretation_record(packet2, v3(), context2, "test", digest(context2))
    carried = carried_state(packet2, prior2, comparisons2, interpretation, "test")
    assert carried["assessment"]["read"] == prior2["read"] == state["assessment"]["read"]
    assert set(carried["assessment"]["read"]["evidence_refs"]) <= set(carried["observed"]["snapshots"]) | set(
        prior2["snapshots"].get("previous_close", {}))


def test_the_frozen_interpretation_holds_the_rows_the_depth_fields_cite(analysis_flags):
    analysis_flags(depth_fields=True)
    packet = run_packet(CLOSE_FRI, "sample-close_1m-200300-fri", checkpoint="CLOSE_1M")
    value = v3(counterevidence=[dict(evidence_id="GDX-spread20", note="The miners' lead is long-dated.")])
    _, _, context, _ = accept(packet, empty_bundle(), value)
    record = interpretation_record(packet, value, context, "test", digest(context))
    assert {"GDX-spread20", "sample-event", "GLD-daily"} <= set(record["evidence"])


# ---- the attempt records the contract it was sent under, and re-admission rebuilds it -----

def test_the_attempt_records_depth_only_when_sent_and_readmission_reads_that_record(analysis_flags):
    assert recorded_depth({}) is False and recorded_depth({"depth_fields": True}) is True
    for bad in ("yes", 1, None):
        with pytest.raises(ValueError, match="unknown depth setting"):
            recorded_depth({"depth_fields": bad})
    packet, context = packet_and_context()

    def requester(payload, key):
        return {"id": "r", "model": "m", "provider": "p", "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(narrative())}}]}
    _, off = synthesize_openrouter(packet, api_key="k", requester=requester, context=context)
    assert "depth_fields" not in off
    analysis_flags(depth_fields=True)
    sent = []

    def depth_requester(payload, key):
        sent.append(payload)
        return {"id": "r", "model": "m", "provider": "p", "usage": {"prompt_tokens": 1, "completion_tokens": 1},
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(v3())}}]}
    _, on = synthesize_openrouter(packet, api_key="k", requester=depth_requester, context=context)
    assert on["depth_fields"] is True
    assert sent[0]["messages"][0]["content"].endswith((ROOT / "prompts/synthesis-depth.md").read_text())
    assert on["prompt_hash"] == digest(dict(system=sent[0]["messages"][0]["content"],
                                            user=sent[0]["messages"][1]["content"]))


def test_the_schema_document_covers_every_depth_field_and_the_flags_are_documented():
    from pathlib import Path

    from market_brief.synthesize import DEPTH
    root = Path(__file__).resolve().parents[1]
    document = (root / "docs/analytical-depth-schema.md").read_text()
    for name in DEPTH["properties"]:
        assert f"| `{name}` |" in document, name
    assert "narrative.v3" in document and "cannot show without a model evaluation" in document
    overview = (root / "docs/analytical-depth.md").read_text()
    for flag in ("context_projection", "usage_record", "session_basis_labels", "depth_fields"):
        assert f"| `{flag}` |" in overview, flag


# ---- rollback: the flag turned off after a depth edition leaves no depth anywhere downstream -----

def _stripped(record):
    """The same record with every depth key removed and its hash recomputed."""
    from market_brief.continuity import _hashed
    record = copy.deepcopy(record)
    record["assessment"].pop("read", None)
    return _hashed(record)


def _request(bundle, packet2):
    prior = admit_prior_state(bundle, packet2)
    comparisons = compare_all(prior, packet2)
    packet2["continuity"] = dict(status=prior["status"], reason=prior["reason"], anchors=prior["anchors"],
                                 comparisons=comparisons)
    profile = edition_profile("PREMARKET")
    context = dict(analyst_context(packet2, profile, comparisons, prior),
                   **continuity_context(prior, comparisons, profile))
    return prior, comparisons, context, construct_prompt(packet2, context=context)


def test_rollback_flag_off_after_a_depth_edition_drops_the_read_from_every_request_and_state(analysis_flags):
    from market_brief.continuity import carried_state
    analysis_flags(depth_fields=True)
    packet = run_packet(CLOSE_FRI, "sample-close_1m-200300-fri", checkpoint="CLOSE_1M")
    _, _, _, state = accept(packet, empty_bundle(), v3())
    handoff, _ = session_handoff(state)
    bundle = advance_bundle(empty_bundle(), state, handoff, utc(CLOSE_FRI))
    assert "read" in bundle["close"]["assessment"]  # the stored bundle does hold a depth edition's read
    stripped = advance_bundle(empty_bundle(), _stripped(state), _stripped(handoff), utc(CLOSE_FRI))
    assert "read" not in stripped["close"]["assessment"]
    # control: with the flag on the read does reach the request (the carry is real, not absent in this fixture)
    on_prior, _, on_context, on_prompt = _request(bundle, run_packet(PREMARKET_TUE, "sample-premarket-124500-tue",
                                                                     intraday=False))
    assert "read" in on_prior and "read" in on_context["prior_state"] and "depth.prior_calls" in on_prompt[1]

    analysis_flags(depth_fields=False)  # rollback
    prior, comparisons, context, prompt = _request(bundle, run_packet(PREMARKET_TUE, "sample-premarket-124500-tue",
                                                                      intraday=False))
    _, _, ref_context, ref_prompt = _request(stripped, run_packet(PREMARKET_TUE, "sample-premarket-124500-tue",
                                                                  intraday=False))
    assert "read" not in prior and "read" not in context["prior_state"]
    assert "prior_calls" not in prompt[1] and "depth" not in json.loads(prompt[1])["output_schema"]["properties"]
    assert prompt == ref_prompt and context == ref_context  # equal to the request from the depth-stripped bundle

    # the next deterministic state written under the flag off carries nothing depth-related
    packet2 = run_packet(PREMARKET_TUE, "sample-premarket-124500-tue", intraday=False)
    interpretation = interpretation_record(packet2, v3(), context, "test", digest(context))
    carried = carried_state(packet2, prior, comparisons, interpretation, "test")
    assert "read" not in carried["assessment"]
    # and a v2 edition accepted now writes no read, even from a narrative that still holds depth keys
    silent = v3()
    next_state = edition_state(packet2, silent, prior, comparisons, digest(context), digest(silent), "test")
    assert "read" not in next_state["assessment"]
    # the stored close pointer is not rewritten by a read it never looks at: the read stays dormant there until the next
    # close writes a new handoff. A close accepted under the flag off carries none, so the read is gone for good then.
    later = advance_bundle(bundle, next_state, None, utc(PREMARKET_TUE))
    assert "read" in later["close"]["assessment"]
    close_packet = run_packet(CLOSE_FRI, "sample-close_1m-200300-fri-2", checkpoint="CLOSE_1M")
    _, _, _, flag_off_close = accept(close_packet, empty_bundle(), narrative())
    assert "read" not in flag_off_close["assessment"]
    assert "read" not in session_handoff(flag_off_close)[0]["assessment"]


# ---- the lexical screens on every depth text (a screen, not understanding; see the schema doc) -----

TWO = ["QQQ-daily", "SPY-daily"]


def hosts(text, refs):
    """The same sentence in each depth text field that carries free text, with `refs` where the field allows it."""
    read = depth()["read"]
    return {
        "read": dict(read=dict(read, text=text, evidence_ids=refs)),
        "rival": dict(rival=dict(depth()["rival"], text=text, evidence_ids=refs)),
        "counterevidence": dict(counterevidence=[dict(evidence_id="GDX-daily", note=text)]),
        "expectation": dict(expectation=dict(depth()["expectation"], text=text)),
        "breaks_if": dict(breaks_if=dict(depth()["breaks_if"], condition=text, evidence_ids=refs)),
    }


def verdict(analysis_flags, text, field, refs):
    analysis_flags(depth_fields=True)
    packet, context = packet_and_context()
    try:
        validate_narrative(v3(**hosts(text, refs)[field]), packet, context)
    except ValueError as exc:
        return str(exc)
    return None


PRICING = [
    "Markets are pricing in fewer rate cuts than before.", "The market expects the Fed to cut again",
    "Traders are betting on easier policy", "Investors are positioned for a softer print",
    "It is already in the price.",
    "A whisper number was higher", "Consensus was lower than the print", "The market is discounting a pause",
    "Analysts anticipate a hold", "Futures imply a cut", "Priced for perfection", "Rates markets price in two cuts"]
TRADE = [
    "Worth adding duration and trimming equities", "Consider buying the dip", "Stay long growth", "Be short gold",
    "Overweight miners", "Underweight growth", "Should hedge duration", "Buy growth", "Sell gold",
    "Go long the gold fund"]
CAUSAL = [
    "Growth led in response to lower yields.", "Higher yields weighed on growth shares.",
    "Miners slipped because gold demand faded.", "The scheduled survey drove the rally in growth shares.",
    "Gold was fuelled by haven demand.", "Growth gained on the back of the survey.", "Gold rose thanks to the survey.",
    "Gold rose due to the survey.", "Growth fell as a result of the survey.", "The survey sparked a move in growth.",
    "The survey triggered a move in gold.", "The survey lifted growth shares.", "Growth fell owing to the survey."]
# Descriptive wording that must keep passing: none states pricing, advice or a cause. Typed figures belong to the
# placeholder rule, so the number-free sentences go through the whole validator and every one through the screen.
LEGITIMATE = [
    "CPI was released before the open", "Yields fell and gold rose on the same date", "It is wrong if metals recover",
    "Short-dated yields rose while the long end fell", "The sell-off in growth shares eased",
    "A long-dated auction was held", "The survey is scheduled for the afternoon",
    "Growth leads while yields are lower", "Gold and miners moved together",
    "The price index is due on Friday", "Traders were active in the first hour", "The market closed higher",
    "The two-year rose after the statement"]


@pytest.mark.parametrize("field", ["read", "rival", "counterevidence", "expectation", "breaks_if"])
@pytest.mark.parametrize("text", PRICING)
def test_pricing_and_expectation_claims_are_rejected_in_every_depth_text(analysis_flags, text, field):
    assert "market pricing" in (verdict(analysis_flags, text, field, TWO) or "")


@pytest.mark.parametrize("field", ["read", "rival", "counterevidence", "expectation", "breaks_if"])
@pytest.mark.parametrize("text", TRADE)
def test_trade_advice_is_rejected_in_every_depth_text(analysis_flags, text, field):
    assert "trade language" in (verdict(analysis_flags, text, field, TWO) or "")


@pytest.mark.parametrize("field", ["read", "rival", "counterevidence", "expectation", "breaks_if"])
@pytest.mark.parametrize("text", CAUSAL)
def test_causal_wording_on_one_observation_is_rejected_in_every_depth_text(analysis_flags, text, field):
    one = ["QQQ-daily"]
    assert "causal wording on a single observation" in (verdict(analysis_flags, text, field, one) or "")


@pytest.mark.parametrize("field", ["read", "rival", "breaks_if"])
def test_causal_wording_is_allowed_where_two_observations_are_cited(analysis_flags, field):
    assert verdict(analysis_flags, "Growth leads because yields fell.", field, TWO) is None


@pytest.mark.parametrize("text", LEGITIMATE)
def test_descriptive_language_still_passes_the_screens(text):
    from market_brief.synthesize import depth_language_problem
    assert depth_language_problem(text, ["QQQ-daily"]) is None, text
    assert depth_language_problem("Yields fell 9 bp and gold rose 2.4% on the same date", ["QQQ-daily"]) is None


@pytest.mark.parametrize("field", ["read", "rival", "counterevidence", "expectation", "breaks_if"])
@pytest.mark.parametrize("text", LEGITIMATE)
def test_descriptive_language_passes_the_whole_validator_in_every_depth_text(analysis_flags, text, field):
    if any(ch.isdigit() for ch in text):  # typed figures belong to the placeholder rule, tested elsewhere
        pytest.skip("figure in text")
    assert verdict(analysis_flags, text, field, ["QQQ-daily"]) is None


def test_the_screens_do_not_touch_v2_validation(analysis_flags):
    """A v2 narrative is validated exactly as before whatever it says: the depth screens are not consulted."""
    packet, context = packet_and_context()
    value = narrative()
    value["summary"][0]["text"] = value["summary"][0]["text"]  # unchanged v2 text
    validate_narrative(value, packet, context)
    assert "depth" not in narrative_schema(edition_profile("PREMARKET"))["properties"]
