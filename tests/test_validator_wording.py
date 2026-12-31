"""The analyst's instructions say what the validator asks (analysis flag `validator_wording`, off; MI-CHRISTMAS-04)."""

import json

import pytest
from test_comparison_alias import opening, paid_response
from test_continuity import carried_setup

from market_brief import experiments, synthesize, wording
from market_brief.evidence import ROOT
from market_brief.synthesize import construct_prompt, synthesize_openrouter

BASE = (ROOT / "prompts/synthesis.md").read_text()


@pytest.fixture
def switched_on(monkeypatch):
    asked = experiments.analysis_enabled
    monkeypatch.setattr(experiments, "analysis_enabled", lambda name, path=None: name == "validator_wording" or asked(
        name, path))


def test_the_flag_is_off_and_the_request_and_its_record_are_what_they_were():
    packet, context, _ = carried_setup()
    assert experiments.analysis_enabled("validator_wording") is False
    calls, report = [], {}
    assert construct_prompt(packet, context=context, report=report)[0] == BASE
    _, model = synthesize_openrouter(packet, api_key="k", requester=paid_response(opening(), calls), context=context)
    assert calls[0]["messages"][0]["content"] == BASE
    assert "validator_wording" not in report and "validator_wording" not in model


def test_with_the_flag_only_the_system_prompt_changes_and_the_record_says_so(switched_on):
    packet, context, _ = carried_setup()
    system, user = construct_prompt(packet, context=context)
    assert system == wording.compose(BASE, {"validator_wording"}) != BASE
    assert json.loads(user)["prior_state"] == context["prior_state"]
    _, model = synthesize_openrouter(packet, api_key="k", requester=paid_response(opening(), []), context=context)
    assert model["validator_wording"] is True


def test_an_untestable_relationship_is_offered_only_while_its_rule_is_listed(switched_on, monkeypatch):
    packet, context, _ = carried_setup()
    offered = "a carried one without rows stays `unresolved`"
    assert offered not in construct_prompt(packet, context=context)[0]
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: {"untestable-relationship.v1"})
    assert offered in construct_prompt(packet, context=context)[0]


def test_every_point_on_which_an_analysis_was_refused_is_said_where_it_applies():
    text = " ".join(wording.compose(BASE, {"validator_wording"}).split())
    for said in ("list that same ID in the record's evidence_ids", "four, quoted ones included",
                 "copied exactly; never cite a source ID", "(`attention-SLV-spread`, not the row's `SLV-spread20`)",
                 "at least one not SMALL; a 50DMA test, its `sma50` row",
                 "new relationships and new watches cite current",
                 "With `horizon_refs`, a verdict cites at least one and otherwise only `comparator_refs` or "
                 "`session_rows`", "an assessable watch without them needs a current ID", "(not 2s30s)"):
        assert said in text, said
