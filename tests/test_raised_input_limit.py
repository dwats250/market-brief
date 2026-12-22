"""`raised_input_limit` (analysis flag, on): an edition over its input budget is sent instead of refused."""

import json

import pytest
from test_pipeline import fixture_packet

from market_brief import experiments, synthesize
from market_brief.context import analyst_context, edition_profile, editions_config
from market_brief.evidence import ROOT


def switch(monkeypatch, value):
    real = experiments.analysis_enabled
    monkeypatch.setattr(experiments, "analysis_enabled",
                        lambda name, path=None: value if name == "raised_input_limit" else real(name, path))


def sized(size):
    """The fixture's request padded, inside one text field, to exactly `size` bytes."""
    packet = fixture_packet()
    context = analyst_context(packet, edition_profile("PREMARKET"))
    context["padding"] = ""
    base = len(synthesize.construct_prompt(packet, context=context)[1].encode())
    context["padding"] = "x" * (size - base)
    return packet, context


def test_is_on_as_committed_and_the_raised_limit_covers_only_the_two_analyst_editions():
    listed = json.loads((ROOT / "config/experiments.json").read_text())["analysis"]
    assert listed["raised_input_limit"] is True and experiments.analysis_enabled("raised_input_limit") is True
    profiles = editions_config()["profiles"]
    assert {name for name, profile in profiles.items() if "input_limit_raised_bytes" in profile} == {"rich", "opening"}
    for name in ("rich", "opening"):
        assert (profiles[name]["input_limit_bytes"], profiles[name]["input_limit_raised_bytes"]) == (64000, 80000)


def test_the_committed_switch_sends_up_to_the_raised_limit_and_no_further():
    """No stand-in here: the committed files decide."""
    for size in (64001, 80000):
        packet, context = sized(size)
        assert len(synthesize.construct_prompt(packet, context=context)[1].encode()) == size
    context["padding"] += "x"
    with pytest.raises(ValueError, match="exceeds the rich edition budget: 80001 bytes > 80000"):
        synthesize.construct_prompt(packet, context=context)


@pytest.mark.parametrize("on", [False, True])
def test_within_the_budget_the_request_is_the_same_bytes(monkeypatch, on):
    packet, context = sized(64000)
    expected = synthesize.construct_prompt(packet, context=context)
    switch(monkeypatch, on)
    assert synthesize.construct_prompt(packet, context=context) == expected


def test_over_the_budget_is_refused_off_and_sent_whole_on(monkeypatch):
    packet, context = sized(64001)
    switch(monkeypatch, False)
    with pytest.raises(ValueError, match="exceeds the rich edition budget: 64001 bytes > 64000"):
        synthesize.construct_prompt(packet, context=context)
    switch(monkeypatch, True)
    _, user = synthesize.construct_prompt(packet, context=context)
    sent = json.loads(user)
    sent.pop("output_schema")
    assert len(user.encode()) == 64001 and sent == json.loads(json.dumps(context))


def test_the_raised_limit_still_refuses(monkeypatch):
    packet, context = sized(80000)
    switch(monkeypatch, True)
    synthesize.construct_prompt(packet, context=context)
    context["padding"] += "x"
    with pytest.raises(ValueError, match="80001 bytes > 80000"):
        synthesize.construct_prompt(packet, context=context)


def test_a_profile_without_a_raised_limit_keeps_its_own(monkeypatch):
    packet, context = sized(64001)
    real = synthesize.edition_profile
    monkeypatch.setattr(synthesize, "edition_profile", lambda checkpoint: {
        k: v for k, v in real(checkpoint).items() if k != "input_limit_raised_bytes"})
    switch(monkeypatch, True)
    with pytest.raises(ValueError, match="64001 bytes > 64000"):
        synthesize.construct_prompt(packet, context=context)
