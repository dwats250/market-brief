"""The switched edits of the analyst's instructions together (`wording`; MI-CHRISTMAS-04, all switches off): every
combination applies, stays under the owner's ceiling, is on record with the attempt and is rebuilt from that record."""

import itertools
import json

import pytest
from test_comparison_alias import opening, paid_response
from test_continuity import carried_setup

from market_brief import causes, experiments, measurable, synthesize, validator_wording, wording
from market_brief.evidence import ROOT, digest
from market_brief.synthesize import construct_prompt, projection_record, recorded_wording, synthesize_openrouter

BASE = (ROOT / "prompts/synthesis.md").read_text()
EVERY = [frozenset(parts) for size in range(len(wording.PARTS) + 1)
         for parts in itertools.combinations(wording.PARTS, size)
         if "untestable_clause" not in parts or "validator_wording" in parts]
ALL = frozenset(wording.PARTS)


def switch(monkeypatch, *names, rules=()):
    monkeypatch.setattr(experiments, "analysis_enabled", lambda name, path=None: name in names)
    monkeypatch.setattr(experiments, "enabled", lambda name: name in names)
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: set(rules))


def everything(monkeypatch):
    switch(monkeypatch, "synopsis", "measurable_watches", "validator_wording", "cause_discipline",
           rules=["untestable-relationship.v1"])


def test_nothing_is_switched_on_as_committed_and_nothing_changes():
    assert wording.asked(synthesize.enabled_repairs()) == frozenset() and wording.compose(BASE, frozenset()) == BASE


@pytest.mark.parametrize("parts", EVERY, ids=lambda parts: "+".join(sorted(parts)) or "none")
def test_every_combination_applies_and_stays_under_the_owners_ceiling(parts):
    text = wording.compose(BASE, parts)
    assert len(text.encode()) <= wording.CEILING == 11_000
    flat = " ".join(text.split())
    for part, said in (("synopsis", "print together as the opening synopsis"),
                       ("measurable_watches", "Price alone settles both tests at the horizon"),
                       ("validator_wording", "at least one not SMALL; a 50DMA test, its `sma50` row"),
                       ("validator_wording", "copied exactly; never cite a source ID"),
                       ("untestable_clause", "a carried one without rows stays `unresolved`"),
                       ("cause_discipline", "CAUSES. No supplied row measures positions")):
        assert (said in flat) == (part in parts), said


def test_room_is_made_only_where_a_combination_needs_it_and_only_from_what_is_said_twice():
    for old, new in wording.ROOM:
        assert BASE.count(old) == 1 and len(new) < len(old)
    for part in set(wording.PARTS) - {"untestable_clause"}:
        alone = wording.compose(BASE, {part})
        assert all(old in alone for old, _ in wording.ROOM[:-1]), part  # three of the parts take the last one along
    full = wording.compose(BASE, ALL)
    for kept in ("no caveat\nclause", "ONE HOME. Each idea once", "write no unit", "the previous\nbusiness day",
                 "no buy, sell, entry", "The caller renders every exact OBSERVED row"):
        assert kept in full, kept


def test_a_combination_that_cannot_be_made_is_refused_never_sent_in_part(monkeypatch, capsys):
    with pytest.raises(ValueError, match="does not apply exactly once"):
        wording.compose(BASE.replace("Never claim complete news", "Never claim all news"), {"cause_discipline"})
    with pytest.raises(ValueError, match="11,000"):
        wording.compose(BASE + "x" * 400, ALL)
    with pytest.raises(ValueError, match="unknown"):
        wording.compose(BASE, {"depth"})
    with pytest.raises(ValueError, match="validator_wording"):
        wording.compose(BASE, {"untestable_clause"})
    # An edition is not lost for it: the prompt goes out as committed, and the record says that nothing was used.
    everything(monkeypatch)
    monkeypatch.setattr(wording, "CEILING", 10_000)
    packet, context, _ = carried_setup()
    report = {}
    assert construct_prompt(packet, context=context, report=report)[0] == BASE
    assert not set(report) & set(wording.RECORDS.values())
    assert "none of the switched wording is used" in capsys.readouterr().out


@pytest.mark.parametrize("parts", EVERY, ids=lambda parts: "+".join(sorted(parts)) or "none")
def test_the_attempt_says_which_wording_was_used_and_a_later_switch_does_not_matter(parts, monkeypatch):
    names = [part for part in parts if part != "untestable_clause"]
    switch(monkeypatch, *names, rules=["untestable-relationship.v1"] if "untestable_clause" in parts else [])
    packet, context, _ = carried_setup()
    calls = []
    _, model = synthesize_openrouter(packet, api_key="k", requester=paid_response(opening(), calls), context=context)
    sent = calls[0]["messages"][0]["content"]
    assert sent == wording.compose(BASE, parts)
    assert {key for key in wording.RECORDS.values() if key in model} == {wording.RECORDS[part] for part in parts}
    assert recorded_wording(model) == parts
    for later in ((), ("synopsis", "measurable_watches", "validator_wording", "cause_discipline")):
        switch(monkeypatch, *later)
        assert construct_prompt(packet, context=context, wording_parts=recorded_wording(model))[0] == sent


@pytest.mark.parametrize("later", [(), ("synopsis", "measurable_watches")], ids=["all off", "others on"])
def test_readmission_rebuilds_the_request_from_the_attempt_and_never_from_todays_switches(later, tmp_path, monkeypatch):
    from test_mi_conv_05_wp3a_projection import admission_case, readmit
    everything(monkeypatch)
    case = admission_case(tmp_path, monkeypatch, "canonical")
    exc, _, context, metadata, folder = case
    (folder / "analyst_context.json").write_text(json.dumps(context))
    metadata["context_hash"] = digest(context)
    switch(monkeypatch, *later)
    result, reason = readmit(case)
    assert result is None and "does not match" in reason  # a record that does not say it is not guessed at
    exc.attempt.update(wording.record(ALL))
    result, reason = readmit(case)
    assert reason is None and result["prompt_hash"] == exc.attempt["prompt_hash"]
    exc.attempt["synopsis_wording"] = "yes"
    assert "unknown synopsis_wording" in readmit(case)[1]


def test_an_older_attempt_was_sent_without_and_an_unreadable_record_is_refused():
    assert recorded_wording({}) == frozenset() and projection_record({}) == {}
    assert projection_record(dict(synopsis_wording=True, cause_discipline=True)) == dict(
        synopsis_wording=True, cause_discipline=True)
    for broken in (dict(synopsis_wording="yes"), dict(measurable_watches=1), dict(cause_discipline=None)):
        with pytest.raises(ValueError, match="unknown"):
            recorded_wording(broken)


def test_the_full_diagnostic_request_carries_none_of_the_new_wording(monkeypatch):
    everything(monkeypatch)
    packet, _, _ = carried_setup()
    assert construct_prompt(packet, full=True)[0] == wording.compose(BASE, {"synopsis"})


def test_the_parts_are_the_lanes_own_edits():
    for part, patches in (("measurable_watches", measurable.PATCHES), ("validator_wording", validator_wording.PATCHES),
                          ("cause_discipline", causes.PATCHES)):
        text = wording.compose(BASE, {part})
        assert all(new in text for _, new in patches), part
