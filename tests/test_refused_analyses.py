"""Paid analyses refused for a name written almost right, or by a rule that refused a sound answer (MI-CHRISTMAS-04).

Each rule acts only when listed in `analyst.repairs`. None is: the owner holds them (December 23, 2026).
2026-11-09: one evidence id with its parts in another order.
2026-11-25: an attention trigger called by the name of its one row. 2026-12-04: with no prices supplied, a carried
relationship left unresolved. The tests pin what each rule may touch, and that everything else stays refused. A fourth
rule was withdrawn. The values are invented."""

import copy

import pytest
from test_comparison_alias import opening, paid_response
from test_continuity import carried_setup, digest

from market_brief import synthesize
from market_brief.continuity import (
    UNTESTABLE_RELATIONSHIP,
    admit_prior_state,
    edition_state,
    interpretation_record,
    withheld_records,
)
from market_brief.render import render
from market_brief.synthesize import (
    ATTENTION_ROW_NAME,
    COMPARISON_ALIAS,
    EVIDENCE_ID_ORDER,
    NarrativeRejected,
    admit_narrative,
    as_returned,
    enabled_repairs,
    repair_citations,
    synthesize_openrouter,
)

NEW = {EVIDENCE_ID_ORDER, ATTENTION_ROW_NAME, UNTESTABLE_RELATIONSHIP}
SPREAD = "treasury-10y-change"
SWAPPED = "treasury-change-10y"


@pytest.fixture
def setup():
    packet, context, _ = carried_setup()
    return packet, context


def admit(value, setup, rules):
    packet, context = setup
    repaired, repairs = repair_citations(copy.deepcopy(value), context, rules)
    accepted, rests_on = admit_narrative(repaired, packet, context, None, rules)
    return accepted, repairs + rests_on


def with_macro(refs, text="Rates frame the tape."):
    value = opening()
    value["sections"]["macro"] = [{"class": "INTERPRETATION", "text": text, "evidence_ids": list(refs),
                                   "uncertainty": "", "alternative": ""}]
    return value


def test_none_of_the_rules_is_listed():
    """The owner holds the two corrections as well as the rule that accepts an unchecked sentence."""
    assert not enabled_repairs() & NEW


def test_the_rules_leave_no_trace_on_an_analysis_that_needs_none(setup):
    assert admit(opening(), setup, NEW) == (opening(), [])


# --- evidence-id-order.v1 ---------------------------------------------------------------------------------------------

def test_a_reordered_id_is_corrected_and_the_words_are_not_touched(setup):
    value = with_macro([SWAPPED, "SPY-daily"])
    with pytest.raises(ValueError, match=f"unsupplied evidence reference: {SWAPPED}"):
        admit(value, setup, set())
    accepted, repairs = admit(value, setup, {EVIDENCE_ID_ORDER})
    assert accepted == with_macro([SPREAD, "SPY-daily"])
    assert repairs == [{"path": "sections.macro[0].evidence_ids", "aliases": {SWAPPED: [SPREAD]},
                        "from": [SWAPPED, "SPY-daily"], "to": [SPREAD, "SPY-daily"], "rule": EVIDENCE_ID_ORDER}]
    assert as_returned(accepted, repairs) == value


@pytest.mark.parametrize("value", [
    with_macro(["treasury-10y-shift"]),                                # a part that is not the row's
    with_macro(["treasury-change"]),                                   # a part missing
    with_macro([SWAPPED, SPREAD]),                                     # the row it means is already cited
    with_macro([SWAPPED, "treasury-10y-shift"]),                       # another id stays unknown
    with_macro([SWAPPED], "The 10Y moved {{" + SWAPPED + "}}."),       # the words name it too
    with_macro(["SPY-daily"], "The 10Y moved {{" + SPREAD + "}}."),    # quoted and not listed: 2026-12-10
])
def test_any_other_wrong_name_is_still_refused(value, setup):
    with pytest.raises(ValueError):
        admit(value, setup, NEW)


def test_an_order_that_fits_two_rows_is_never_guessed(setup):
    context = copy.deepcopy(setup[1])
    rows = next(g["rows"] for g in context["catalog"] if any(r["id"] == SPREAD for r in g["rows"]))
    rows.append(dict(next(r for r in rows if r["id"] == SPREAD), id="10y-treasury-change"))
    value = with_macro([SWAPPED])
    assert repair_citations(value, context, NEW) == (value, [])


@pytest.mark.parametrize("wrong, near", [("treasury-5s-30y-change", "treasury-30y-change-5s"),
                                         ("nyfed-effr-sofr", "nyfed-sofr-effr")])
def test_an_id_with_two_measured_parts_is_never_reordered(setup, wrong, near):
    """The curve between two maturities, or one rate less another, is not the same row in another order."""
    context = copy.deepcopy(setup[1])
    rows = next(g["rows"] for g in context["catalog"] if any(r["id"] == SPREAD for r in g["rows"]))
    rows.append(dict(next(r for r in rows if r["id"] == SPREAD), id=near))
    value = with_macro([wrong])
    assert repair_citations(value, context, NEW) == (value, [])


def test_what_a_watch_a_verdict_or_a_change_cites_is_never_repaired(setup):
    for key in ("watches", "watch_updates", "relationships", "changes"):
        value = opening()
        for record in value[key]:
            record["evidence_ids"] = [SWAPPED]
        assert repair_citations(value, setup[1], NEW) == (value, []), key


def test_malformed_output_is_left_for_the_validator(setup):
    for value in (None, [], {}, {"banner": 1}, dict(opening(), sections=None), dict(opening(), attention=[{}]),
                  dict(opening(), summary=[{}])):
        assert repair_citations(value, setup[1], NEW) == (value, [])


# --- attention-row-name.v1 --------------------------------------------------------------------------------------------

def triggers(setup, *listed):
    """The fixture with these supplied attention triggers, given as `(id, the rows it rests on)`."""
    packet, context = copy.deepcopy(setup)
    packet["attention"] = [dict(id=ident, symbol="SPY", reason="r", evidence_ids=list(rows), horizon="daily",
                                date="2026-09-08") for ident, rows in listed]
    context["attention"] = copy.deepcopy(packet["attention"])
    context["evidence_hash"] = digest(packet)
    return packet, context


def choosing(*names):
    return opening(attention=[dict(id=name, why="It lags its benchmark.") for name in names])


ONE = ("attention-SPY-spread", ["SPY-daily"])


def test_a_trigger_called_by_its_one_row_is_given_its_own_name(setup):
    dark, value = triggers(setup, ONE), choosing("attention-SPY-daily")
    with pytest.raises(ValueError, match="unknown attention trigger: attention-SPY-daily"):
        admit(value, dark, set())
    accepted, repairs = admit(value, dark, {ATTENTION_ROW_NAME})
    assert accepted == choosing("attention-SPY-spread") and as_returned(accepted, repairs) == value
    assert repairs == [{"path": "attention[0].id", "aliases": {"attention-SPY-daily": ["attention-SPY-spread"]},
                        "from": "attention-SPY-daily", "to": "attention-SPY-spread", "rule": ATTENTION_ROW_NAME}]


@pytest.mark.parametrize(("listed", "names"), [
    ([("attention-SPY-cross", ["SPY-daily", "QQQ-daily"])], ["attention-SPY-daily"]),   # it rests on two rows
    ([ONE, ("attention-SPY-other", ["SPY-daily"])], ["attention-SPY-daily"]),           # two triggers, one row
    ([ONE], ["attention-QQQ-daily"]),                                                   # a row no trigger rests on
    ([ONE], ["SPY-daily"]),                                                             # the row, not the trigger
    ([ONE], ["attention-SPY-daily", "attention-SPY-spread"]),                           # chosen twice
    ([ONE], ["attention-SPY-daily", "attention-SPY-daily"]),
])
def test_a_trigger_that_is_not_plainly_meant_is_still_refused(setup, listed, names):
    with pytest.raises(ValueError, match="attention trigger|malformed"):
        admit(choosing(*names), triggers(setup, *listed), NEW)


def test_a_cross_on_the_same_row_does_not_stand_in_the_way_of_the_trigger_that_is_that_row(setup):
    """As the documentation says: only triggers resting on one row are looked up, so the name still fits one."""
    both = triggers(setup, ONE, ("attention-SPY-cross", ["SPY-daily", "QQQ-daily"]))
    accepted, _ = admit(choosing("attention-SPY-daily"), both, {ATTENTION_ROW_NAME})
    assert accepted == choosing("attention-SPY-spread")


def test_the_paid_path_makes_one_call_and_the_page_says_a_name_was_corrected(setup, monkeypatch):
    packet, context = triggers(setup, ONE)
    value, calls = choosing("attention-SPY-daily"), []
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: {COMPARISON_ALIAS, *NEW})
    accepted, model = synthesize_openrouter(packet, api_key="k", requester=paid_response(value, calls), context=context)
    assert len(calls) == 1 and [r["rule"] for r in model["repairs"]] == [ATTENTION_ROW_NAME]
    for surface in render(packet, accepted, context, repairs=model["repairs"]):
        assert "Evidence names corrected before the checks, no word of the analysis changed: " in surface
        assert "Citations rewritten from a comparison" not in surface
    assert withheld_records(model["repairs"]) == []
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: {COMPARISON_ALIAS})
    with pytest.raises(NarrativeRejected) as refused:
        synthesize_openrouter(packet, api_key="k", requester=paid_response(value, calls), context=context)
    assert refused.value.narrative == value


# --- untestable-relationship.v1 ---------------------------------------------------------------------------------------

def without_rows(setup):
    """The same session with no supplied row for the carried relationship's instruments (the feed was down)."""
    packet, context = setup[0], copy.deepcopy(setup[1])
    topics = context["prior_state"]["relationships"][0]["instruments"]
    for group in context["catalog"]:
        group["rows"] = [r for r in group["rows"] if not any(r["id"].startswith(f"{t}-") for t in topics)]
    return packet, context


def core_only(context, assessment, **changes):
    """An analysis on rates alone, with one verdict on the carried relationship."""
    record, value = context["prior_state"]["relationships"][0], opening()
    for part in (value["banner"], value["character"], *value["summary"]):
        part.update(evidence_ids=[SPREAD])
    value["take"].update(text="", evidence_ids=[])
    value["sections"] = {key: [] for key in value["sections"]}
    value["watches"] = [dict(value["watches"][0], evidence_ids=["treasury-10y"])]
    relationship = dict(carried_id=record["id"], instruments=list(record["instruments"]), assessment=assessment,
                        statement=record["statement"], reason="No current prints to test it.", evidence_ids=[SPREAD])
    value.update(relationships=[dict(relationship, **changes)], watch_updates=[], changes=[], attention=[])
    return value


def test_a_relationship_that_cannot_be_tested_may_be_left_unresolved(setup, capsys):
    dark = without_rows(setup)
    value = core_only(dark[1], "unresolved")
    with pytest.raises(ValueError, match="names an instrument outside the supplied evidence"):
        admit(value, dark, set())
    accepted, repairs = admit(value, dark, {UNTESTABLE_RELATIONSHIP})
    assert accepted == value == as_returned(accepted, repairs)
    assert [(r["rule"], r["path"]) for r in repairs] == [(UNTESTABLE_RELATIONSHIP, "relationships")]
    assert capsys.readouterr().out == "Accepted under untestable-relationship.v1\n"  # the log is public
    assert interpretation_record(dark[0], accepted, dark[1], repairs=repairs) == interpretation_record(
        dark[0], accepted, dark[1])


def test_any_other_verdict_or_instrument_still_needs_its_rows(setup):
    dark = without_rows(setup)
    for refused in (*(core_only(dark[1], verdict) for verdict in ("strengthened", "weakened", "reversed")),
                    core_only(dark[1], "unresolved", instruments=["NOT-CARRIED"]),
                    core_only(dark[1], "new", carried_id=None)):
        with pytest.raises(ValueError, match="names an instrument outside the supplied evidence"):
            admit(refused, dark, NEW)


def test_the_rule_never_lets_one_carried_relationship_in_twice(setup):
    """Packaging takes each carried record once: the second would cost the page, not only the analysis."""
    dark = without_rows(setup)
    twice = core_only(dark[1], "unresolved")
    twice["relationships"] *= 2
    with pytest.raises(ValueError, match=r"repeated carried relationship at relationships\[1\]"):
        admit(twice, dark, NEW)


def test_a_carried_relationship_named_twice_is_refused_with_and_without_its_rows(setup):
    """It passed, and `edition_state` then died with a KeyError nothing catches: no page at all (review, 2026-12-23)."""
    dark = without_rows(setup)
    for case, verdict, rules in ((setup, "strengthened", set()), (dark, "unresolved", {UNTESTABLE_RELATIONSHIP})):
        value = core_only(case[1], verdict, evidence_ids=[SPREAD])
        admit(value, case, rules)
        value["relationships"] *= 2
        with pytest.raises(ValueError, match=r"repeated carried relationship at relationships\[1\]"):
            admit(value, case, rules)


def test_the_unchecked_sentence_is_shown_nowhere_and_does_not_replace_the_carried_statement(setup):
    packet, context = dark = without_rows(setup)
    untrue = core_only(context, "unresolved", statement="UNSHOWN STATEMENT.", reason="UNSHOWN REASON.")
    accepted, repairs = admit(untrue, dark, {UNTESTABLE_RELATIONSHIP})
    record = interpretation_record(packet, accepted, context, repairs=repairs)
    surfaces = [*render(packet, accepted, context, interpretation=record, repairs=repairs),
                render(packet, interpretation=record, target="amon_hen", repairs=repairs)[1]]
    assert not any("UNSHOWN" in surface for surface in surfaces)
    state = edition_state(packet, accepted, admit_prior_state(carried_setup()[2], packet), [], digest(context),
                          digest(accepted), "test")
    kept, = state["assessment"]["relationships"]
    assert kept["statement"] == context["prior_state"]["relationships"][0]["statement"]


# --- level-watch.v1, withdrawn ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("asked", ["SPY defends its 50DMA", "SPY's break above its 50DMA sticks", "SPY loses its 50DMA",
                                   "SPY holds its 50DMA", "SPY closes above its 50DMA"])
@pytest.mark.parametrize("away", [-0.1, 0.1])
def test_a_watch_on_small_rows_is_refused_whatever_it_asks_and_the_withdrawn_name_admits_nothing(setup, asked, away):
    """The rule read the prior close's distance, never the day's price, and passed "defends its 50DMA" of a fund below
    it (independent review, 2026-12-23). A name left in the list by mistake must not bring it back."""
    packet, context = copy.deepcopy(setup)
    row = dict(next(r for r in packet["derived"] if r["id"] == "SPY-daily"), id="SPY-dma50", value=away,
               metric="distance from 50DMA", magnitude="SMALL")
    packet["derived"] = [r for r in packet["derived"] if r["id"] != "SPY-dma50"] + [row]
    context["evidence_hash"] = digest(packet)
    group = next(g for g in context["catalog"] if g["topic"] == "SPY")
    group["rows"] = [r for r in group["rows"] if r["id"] != "SPY-dma50"] + [row]
    value = opening()
    value["watches"] = [dict(value["watches"][0], condition=f"Whether {asked}.", evidence_ids=["SPY-dma50"],
                             confirmation="SPY closes above its 50DMA.", contradiction="SPY closes below its 50DMA.")]
    with pytest.raises(ValueError, match="SMALL observations cannot anchor a watch: SPY-dma50"):
        admit(value, (packet, context), NEW | {"level-watch.v1"})
