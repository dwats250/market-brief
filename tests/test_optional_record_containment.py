"""One faulty optional record no longer costs the whole paid analysis (rule `optional-record.v1`).

On 2026-12-21 the PREMARKET analysis was discarded because one watch of three cited only SMALL observations. With the
rule on, that one record is withheld and the unchanged validator runs in full on the rest. These tests pin what must
stay fatal: the core, any verdict on an earlier call, a second fault, and prose that may point at what is gone."""

import copy
import json
from datetime import datetime, timezone

import pytest
import test_cadence
from test_cadence import TUE, Day
from test_comparison_alias import ALIAS, incident_update, paid_response
from test_comparison_alias import opening as fixture_opening
from test_continuity import carried_setup
from test_sustained_failure_audit import World

from market_brief import synthesize
from market_brief.continuity import admit_interpretation, interpretation_record, withheld_records
from market_brief.receipts import build_receipt
from market_brief.render import render
from market_brief.synthesize import (
    COMPARISON_ALIAS,
    OPTIONAL_RECORD,
    NarrativeRejected,
    admit_narrative,
    as_returned,
    synthesize_openrouter,
    validate_narrative,
)

ON = {COMPARISON_ALIAS, OPTIONAL_RECORD}
UNKNOWN = "attention-SLV-spread20"
MARK = "Whether the withheld question ever reaches a reader or a later session"


def plain(value):
    """The fixture without the words that may point at a record: they alone keep a rejection (tested below)."""
    first, second = value["summary"][0], value["summary"][-1]
    first["text"] = first["text"].replace("an opening watch", "the session")
    second["text"] = second["text"].replace("Those relationships leave", "They leave")
    assert not any(p.search(r["text"]) for r in value["summary"] for p in synthesize.POINTERS.values())
    return value


def opening(**records):
    return plain(fixture_opening(**records))


@pytest.fixture
def setup():
    packet, context, _ = carried_setup()
    return packet, context


def bad_watch(**changes):
    # A literal number: the validator's plainest confined fault, whatever the fixture's magnitudes are.
    return dict({"class": "WATCH", "condition": MARK, "confirmation": "SPY holds 7000.", "contradiction": "SPY slips.",
                 "horizon": "SESSION", "evidence_ids": ["SPY-intraday"]}, **changes)


def bad_relationship(**changes):
    return dict(dict(carried_id=None, instruments=["NOT-SUPPLIED"], statement=MARK, assessment="new", reason="",
                     evidence_ids=["SPY-daily"]), **changes)


def with_fault(key, record, index=0):
    value = opening()
    value[key].insert(index, record)
    return value


def admit(value, setup, rules=ON):
    return admit_narrative(copy.deepcopy(value), *setup, None, rules)


FAULTS = {
    "watch": ("watches", bad_watch(), "literal numeric claim"),
    "attention": ("attention", dict(id=UNKNOWN, why="Silver lags."), f"unknown attention trigger: {UNKNOWN}"),
    "relationship": ("relationships", bad_relationship(), "instrument outside the supplied evidence"),
}


@pytest.mark.parametrize("kind", list(FAULTS))
def test_one_faulty_optional_record_is_withheld_and_the_rest_is_untouched(kind, setup, capsys):
    key, record, why = FAULTS[kind]
    value = with_fault(key, record)
    accepted, withheld = admit(value, setup)
    assert accepted == opening()  # exactly the analyst's response without that record, not a word changed
    (repair,), = (withheld,)
    assert repair["rule"] == OPTIONAL_RECORD and repair["path"] == f"{key}[0]" and repair["record"] == record
    assert why in repair["reason"]
    assert as_returned(accepted, withheld) == value
    assert f"Record withheld ({OPTIONAL_RECORD}): {key}[0]" in capsys.readouterr().out


@pytest.mark.parametrize("kind", list(FAULTS))
def test_with_the_rule_off_the_same_response_is_rejected_with_the_same_words(kind, setup):
    key, record, why = FAULTS[kind]
    value = with_fault(key, record)
    with pytest.raises(ValueError) as strict:
        validate_narrative(copy.deepcopy(value), *setup)
    with pytest.raises(ValueError) as off:
        admit(value, setup, rules={COMPARISON_ALIAS})
    assert str(off.value) == str(strict.value) and why in str(off.value)


def refused():
    fault = bad_watch()
    core = with_fault("watches", fault)
    core["summary"][0]["text"] = "SPY rose 5 percent."
    summary = opening()
    summary["summary"][0]["evidence_ids"] = ["invented-id"]
    verdict = opening(watch_updates=[incident_update(["SPY-intraday", "invented-id"])])
    change = opening(changes=[dict(comparison_id="cmp-invented", text="Turned.", evidence_ids=["SPY-intraday"])])
    sole = opening(watches=[fault])
    trigger = opening()["attention"][0]
    return {
        "a core fault": summary,
        "a verdict on an earlier watch": verdict,
        "an interpreted change": change,
        "a carried relationship": with_fault("relationships", bad_relationship(
            carried_id="rel-sample-premarket-124500-tue-1", assessment="weakened")),
        "a verdict disguised as a new relationship": with_fault("relationships", bad_relationship(
            assessment="reversed")),
        "two faulty records": with_fault("watches", fault, 1) | dict(attention=[dict(id=UNKNOWN, why="Silver lags.")]),
        "two faulty watches": opening(watches=[fault, opening()["watches"][0], bad_watch(condition="Another one.")]),
        "a faulty record and a core fault": core,
        "the only watch": sole,
        "a trigger selected twice": opening(attention=[trigger, dict(trigger, why="Said again.")]),
    }


@pytest.mark.parametrize("case", list(refused()))
def test_every_other_fault_is_still_fatal(case, setup):
    value = refused()[case]
    with pytest.raises(ValueError) as strict:
        validate_narrative(copy.deepcopy(value), *setup)
    with pytest.raises(ValueError) as excinfo:
        admit(value, setup)
    assert str(excinfo.value) == str(strict.value)


@pytest.mark.parametrize("text", [
    "The first watch is the whole read.", "The condition named below decides it.",
    "The first condition below, whether SPY holds its gain, decides the read.", "The first test settles it.",
    "Both new signals have to hold.", "The second one matters more.", "The item above comes first."])
def test_prose_that_may_point_at_the_withheld_watch_keeps_the_rejection(text, setup):
    value = with_fault("watches", bad_watch())
    value["take"]["text"] = text
    with pytest.raises(ValueError, match="literal numeric claim"):
        admit(value, setup)
    value["watches"].pop(0)
    assert validate_narrative(value, *setup)  # the pointer alone is what refused it


@pytest.mark.parametrize("reason, contained", [("This watch has not been decided.", True),
                                               ("Replaced by the new watch on the index.", False)])
def test_a_verdict_may_name_the_watch_it_judges_but_not_a_new_one(reason, contained, setup):
    value = with_fault("watches", bad_watch())
    value["watch_updates"] = [dict(incident_update(["SPY-intraday"]), reason=reason)]
    if contained:
        assert admit(value, setup)[0]["watch_updates"] == value["watch_updates"]  # every verdict stays
    else:
        with pytest.raises(ValueError, match="literal numeric claim"):
            admit(value, setup)


def test_a_rewritten_citation_and_a_withheld_record_rebuild_the_response_as_returned(setup, monkeypatch):
    packet, context = setup
    carried = dict(carried_id="rel-sample-premarket-124500-tue-1", instruments=["QQQ"], statement="Growth leads.",
                   assessment="strengthened", reason="It held.", evidence_ids=["SPY-intraday", ALIAS])
    value = opening(relationships=[bad_relationship(), carried])
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: ON)
    calls = []
    output, model = synthesize_openrouter(packet, api_key="k", requester=paid_response(value, calls), context=context)
    assert len(calls) == 1  # never a second request
    assert [r["path"] for r in model["repairs"]] == ["relationships[1].evidence_ids", "relationships[0]"]
    assert [r["carried_id"] for r in output["relationships"]] == [carried["carried_id"]]
    assert as_returned(output, model["repairs"]) == value


def test_malformed_responses_are_left_for_the_validator(setup):
    mixed = dict(opening(), watches=["none", *opening()["watches"]])
    for value in ([], "text", dict(opening(), watches="none"), mixed):
        with pytest.raises((ValueError, TypeError)) as strict:
            validate_narrative(copy.deepcopy(value), *setup)
        with pytest.raises((ValueError, TypeError)) as excinfo:
            admit(value, setup)
        assert str(excinfo.value) == str(strict.value)


# --- a production day ------------------------------------------------------------------------------------------------


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    return Day(monkeypatch, tmp_path)


def answering(day, contexts, faulty=("PREMARKET",)):
    """The real analyst route over a stand-in transport whose PREMARKET answer holds one faulty watch, first."""
    returned = {}

    def wire(packet, full=False, context=None, on_request=None, **kwargs):
        checkpoint = packet["run"]["checkpoint"]
        contexts[checkpoint] = context
        value = test_cadence.edition_response(test_cadence.edition_profile(checkpoint), context)
        plain(value)["mode"] = "LIVE"
        if checkpoint in faulty:
            value["watches"].insert(0, bad_watch())
        returned[checkpoint] = copy.deepcopy(value)
        return synthesize_openrouter(packet, api_key="k", requester=paid_response(value, day.calls), context=context,
                                     on_request=on_request)
    day.monkeypatch.setattr(test_cadence, "wire_synthesize", wire)
    return returned


def receipt(day, checkpoint, now):
    steps = ("resolve", "restore", "pipeline", "continuity", "publish", "current", "deploy", "archive")
    environment = dict({f"RECEIPT_{step.upper()}": "success" for step in steps}, RECEIPT_CHECKPOINT=checkpoint)
    return build_receipt(environment, day.root, datetime.fromisoformat(now).astimezone(timezone.utc))


def test_a_contained_day_says_so_everywhere_and_carries_nothing_of_the_withheld_watch(day, monkeypatch, capsys):
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: ON)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    contexts = {}
    returned = answering(day, contexts)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    folder, metadata = day.folder("PREMARKET"), day.metadata("PREMARKET")
    printed = capsys.readouterr().out
    assert "WITHHELD / analyst record / watches[0]: " in printed
    assert "::warning title=Market Brief analysis published with one record withheld::watches[0]: " in printed
    assert metadata["validation"] == "PASS" and len(day.calls) == 1
    # The retained original and the metadata hold the record itself.
    assert json.loads((folder / "narrative.returned.json").read_text()) == returned["PREMARKET"]
    assert [r["record"]["condition"] for r in metadata["repairs"]] == [MARK]
    assert MARK not in (folder / "narrative.json").read_text() + (folder / "edition_state.json").read_text()
    # The page says what is missing and why, never the withheld words; so does every refresh that carries it.
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    for checkpoint in ("PREMARKET", "OPEN_1M"):
        for page in (day.page(checkpoint), (day.folder(checkpoint) / "brief.md").read_text()):
            assert "One watch in this analysis was withheld because it failed an evidence check (literal" in page
            assert "Withheld from the analyst's response: watches" in page.replace("&#39;", "'")
            assert MARK not in page
    # The receipt counts it, and the audit prints it.
    paid = receipt(day, "PREMARKET", f"{TUE}T13:05:00+00:00")["synthesis"]
    assert paid["status"] == "accepted" and paid["repairs"] == 1
    assert [w["path"] for w in paid["withheld"]] == ["watches[0]"] and MARK not in json.dumps(paid)
    # Nothing of the watch reaches continuity or the next analyst request.
    assert MARK not in json.dumps(day.bundle())
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    assert MARK not in json.dumps(contexts["OPEN_30M"])
    assert contexts["OPEN_30M"]["prior_state"]["watches"]  # the watches that stood are carried
    # An untouched analysis carries no note, and its record has no new key.
    assert "withheld" not in day.page("OPEN_30M") and "withheld" not in day.bundle()["interpretation"]
    assert "withheld" not in receipt(day, "OPEN_30M", f"{TUE}T14:05:00+00:00")["synthesis"]


def test_the_same_day_without_the_rule_is_rejected_as_before(day, monkeypatch):
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: {COMPARISON_ALIAS})
    contexts = {}
    returned = answering(day, contexts)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    metadata, folder = day.metadata("PREMARKET"), day.folder("PREMARKET")
    assert metadata["validation"] == "FAILED" and metadata["publication"] == "DATA_ONLY"
    assert json.loads((folder / "narrative.rejected.json").read_text()) == returned["PREMARKET"]
    assert "repairs" not in metadata and "withheld" not in day.page("PREMARKET")


def test_the_public_run_log_never_repeats_the_analysts_words(setup, capsys):
    quoted = "QQQ\n::error title=quoted::the analyst's words"
    value = with_fault("attention", dict(opening()["attention"][0], id=quoted))
    accepted, withheld = admit(value, setup)
    printed = capsys.readouterr().out
    assert quoted in withheld[0]["reason"]  # kept with the run
    assert printed == f"Record withheld ({OPTIONAL_RECORD}): {withheld[0]['path']}\n"


def test_a_rejection_that_is_not_contained_archives_the_response_as_returned(setup, monkeypatch):
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: ON)
    value = refused()["a faulty record and a core fault"]
    with pytest.raises(NarrativeRejected) as excinfo:
        synthesize_openrouter(setup[0], api_key="k", requester=paid_response(value, []), context=setup[1])
    assert excinfo.value.narrative == value and excinfo.value.attempt["repairs"] == []


def test_the_native_page_carries_the_note_and_a_carried_record_still_verifies(setup):
    packet, context = setup
    accepted, withheld = admit(with_fault("watches", bad_watch()), setup)
    record = interpretation_record(packet, accepted, context, repairs=withheld)
    assert set(record) - set(interpretation_record(packet, accepted, context)) == {"withheld"}
    assert set(record["withheld"][0]) == {"path", "reason"}
    markdown, page = render(packet, accepted, context, interpretation=record, repairs=withheld, target="amon_hen")
    assert "One watch in this analysis was withheld" in page and MARK not in page + markdown
    live = json.loads(json.dumps(packet))
    live["run"]["mode"] = "SAMPLE"
    assert admit_interpretation(dict(interpretation=dict(record, withheld=[])), live)[0] is None  # hash-protected


def test_what_the_analyst_wrote_never_comes_back_through_the_reason(setup):
    """Independent review, Dec 21: an invented attention id is free text, and the validator's message quotes it."""
    packet, context = setup
    claim = "SPY fell 20 percent today"
    accepted, withheld = admit(with_fault("attention", dict(id=claim, why="Silver lags.")), setup)
    assert claim in withheld[0]["reason"]  # the run's own record keeps it
    record = interpretation_record(packet, accepted, context, repairs=withheld)
    assert record["withheld"] == [dict(path="attention[0]", reason="unknown attention trigger")]
    for target in ("legacy", "amon_hen"):
        assert claim not in "".join(render(packet, accepted, context, interpretation=record, repairs=withheld,
                                           target=target))
    unlisted = [dict(path="watches[0]", reason=f"a new rule: {claim}", record={})]
    assert withheld_records(unlisted) == [dict(path="watches[0]", reason="a rule of the evidence contract")]


def test_the_audit_never_reads_a_contained_analysis_as_a_clean_pass():
    why = "SMALL observations cannot anchor a watch: QQQ-dma50, QQQ-intraday"
    accepted = dict(status="accepted", calls=1)
    lines = {}
    for name, synthesis in (("clean", accepted),
                            ("contained", dict(accepted, withheld=[dict(path="watches[0]", reason=why)]))):
        world = World()
        world.previous()
        world.day({"PREMARKET": dict(synthesis=synthesis)})
        lines[name] = world.audit()
    (clean_code, clean), (code, contained) = lines["clean"], lines["contained"]
    assert code == clean_code  # reported on the verdict line, not a failure
    verdict = next(line for line in contained if line.startswith("SYNTHESIS / "))
    assert verdict.endswith(f"; 1 accepted with one record withheld (PREMARKET: watches[0], {why})")
    assert any("PREMARKET: run" in line and f"accepted (one record withheld: watches[0], {why})" in line
               for line in contained)
    assert "withheld" not in " ".join(clean)
    # Two records withheld (`carried-verdict.v1`) are counted, never reported as one.
    world = World()
    world.previous()
    world.day({"PREMARKET": dict(synthesis=dict(accepted, withheld=[
        dict(path="watches[0]", reason=why), dict(path="watch_updates[1]", reason="r", carried_id="w")]))})
    said = " ".join(world.audit()[1])
    assert "1 accepted with records withheld (" in said and "accepted (2 records withheld: " in said
