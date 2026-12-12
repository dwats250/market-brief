"""Flag `synopsis` (lane A1): the opening synopsis, 'What changed our read?' and the per-section reads are the analyst's
own `character`, `take`, `watch_updates` and section paragraphs, redistributed; no new schema field, no new paid call,
no new prompt text beyond in-place edits that are shorter than what they replace. Grounding is kept.

No model call anywhere. Recorded production analyses come from the MI-WEEKEND-01 replay archive and are never
committed; the tests that read them skip when the archive is absent (set MB_WP2B_ARCHIVE)."""

import json
import os
import re
from pathlib import Path

import pytest
from test_cadence import TUE, Day
from test_experiments import visible_text

from market_brief import editorial, experiments, semantic, synopsis
from market_brief.context import edition_profile
from market_brief.evidence import ROOT, evidence_catalog, model_packet
from market_brief.schedule import CHECKPOINTS, SYNTHESIS_CHECKPOINTS
from market_brief.synthesize import construct_prompt, factored_transport_schema, narrative_schema

ARCHIVE = Path(os.environ.get("MB_WP2B_ARCHIVE",
                              "/home/dustin/Research/market-intelligence/mi-weekend-01/wp1/replay/archive"))
SYSTEM_CEILING = 11_000          # the owner's D2 ceiling for the system prompt
WIRE_ENVELOPE = 5_295            # the largest wire schema Anthropic's compiler accepted (5,497 was rejected)
REQUEST_LIMIT = 64_000
ALL_FLAGS = experiments.FLAGS


def wire_bytes(checkpoint):
    return len(json.dumps(factored_transport_schema(narrative_schema(edition_profile(checkpoint))),
                          separators=(",", ":")))


# --- the budget: the two blockers WP2-B left ---------------------------------------------------------------

def test_the_flag_on_prompt_is_shorter_than_the_baseline_and_under_the_owners_ceiling(experiment_flags):
    base = (ROOT / "prompts/synthesis.md").read_text()
    assert synopsis.instructions(base) == base  # flag off: byte-identical
    experiment_flags(synopsis=True)
    edited = synopsis.instructions(base)
    assert edited != base and "opening\nsynopsis" in edited
    assert len(edited.encode()) < len(base.encode()) <= SYSTEM_CEILING
    assert len(edited.encode()) <= SYSTEM_CEILING


def test_every_patch_applies_exactly_once_and_a_drifted_prompt_fails_loudly(experiment_flags):
    experiment_flags(synopsis=True)
    for old, _ in synopsis.PATCHES:
        assert (ROOT / "prompts/synthesis.md").read_text().count(old) == 1
    with pytest.raises(ValueError, match="does not apply exactly once"):
        synopsis.instructions("a prompt that has since been rewritten")


@pytest.mark.parametrize("flags", [dict.fromkeys(ALL_FLAGS, True), *({name: True} for name in ALL_FLAGS)])
@pytest.mark.parametrize("checkpoint", SYNTHESIS_CHECKPOINTS)
def test_no_flag_changes_the_wire_schema_and_it_stays_inside_the_accepted_envelope(checkpoint, flags, experiment_flags):
    from market_brief.synthesize import NARRATIVE_SCHEMA
    baseline = wire_bytes(checkpoint)
    schema = json.dumps(narrative_schema(edition_profile(checkpoint)), sort_keys=True)
    experiment_flags(**flags)
    assert wire_bytes(checkpoint) == baseline <= WIRE_ENVELOPE  # the schema the provider already accepts, unchanged
    assert json.dumps(narrative_schema(edition_profile(checkpoint)), sort_keys=True) == schema
    assert "synopsis" not in NARRATIVE_SCHEMA["properties"] and "read_changes" not in NARRATIVE_SCHEMA["properties"]


def test_the_request_is_the_same_size_with_every_flag_on_except_for_the_shorter_system_prompt(experiment_flags):
    from test_pipeline import fixture_packet

    from market_brief.context import analyst_context
    packet = fixture_packet()
    sizes = {}
    for label, flags in (("off", {}), ("on", dict.fromkeys(ALL_FLAGS, True))):
        experiment_flags(**flags)
        packet = fixture_packet()
        context = analyst_context(packet, edition_profile("PREMARKET"))
        system, user = construct_prompt(packet, context=context)
        sizes[label] = (len(system.encode()), len(user.encode()))
    assert sizes["on"][1] == sizes["off"][1]             # the user message (context + schema copy) is unchanged
    assert sizes["on"][0] < sizes["off"][0] <= SYSTEM_CEILING


@pytest.mark.skipif(not ARCHIVE.is_dir(), reason=f"no archive at {ARCHIVE}")
def test_the_largest_archived_requests_keep_their_headroom_with_every_flag_on(experiment_flags):
    runs = []
    for folder in ARCHIVE.glob("*/live-*"):
        meta = folder / "metadata.json"
        if (folder / "analyst_context.json").is_file() and meta.is_file():
            m = json.loads(meta.read_text())
            size = (m.get("synthesis") or {}).get("input_bytes") or (m.get("model") or {}).get("input_bytes") or 0
            runs.append((size, folder))
    assert runs
    for size, folder in sorted(runs, key=lambda r: -r[0])[:5]:
        packet = json.loads((folder / "evidence.json").read_text())
        context = json.loads((folder / "analyst_context.json").read_text())
        measured = {}
        for label, flags in (("off", {}), ("on", dict.fromkeys(ALL_FLAGS, True))):
            experiment_flags(**flags)
            system, user = construct_prompt(packet, context=context)
            measured[label] = (len(system.encode()), len(user.encode()))
        assert measured["on"][1] == measured["off"][1] <= REQUEST_LIMIT
        assert measured["on"][0] <= measured["off"][0] <= SYSTEM_CEILING


# --- the synopsis: composed from character and take, grounded, soft ---------------------------------------------------

def row(topic, value, magnitude="NOTABLE"):
    ident = f"{topic}-intraday"
    return ident, dict(id=ident, topic=topic, metric="intraday return", value=value, unit="%", magnitude=magnitude,
                       frequency="intraday", status="AVAILABLE", source_id="alpaca-iex")


VALUES = dict([row("SPY", -0.5), row("QQQ", -0.6), row("XLE", 0.8)])


def tools(values=VALUES):
    def expand(text):
        return re.sub(r"\{\{([^}]+)\}\}", lambda m: f"{values[m[1]]['value']:+.1f}%", text)
    return dict(values=values, expand=expand, frozen=lambda ids: list(ids))


def record(text, *ids):
    return dict(text=text, evidence_ids=list(ids))


def test_character_then_take_make_one_synopsis_and_the_take_leaves_the_read():
    narrative = dict(character=record("The S&P 500 slipped {{SPY-intraday}} and the Nasdaq-100 fell {{QQQ-intraday}}.",
                                      "SPY-intraday", "QQQ-intraday"),
                     take=record("Energy holding {{XLE-intraday}} would show the dip is rotation.", "XLE-intraday"))
    view = editorial.synopsis_view(narrative, tools())
    assert [p["name"] for p in view["parts"]] == ["character", "take"] and view["take_included"] is True
    assert view["words"] <= synopsis.WORD_LIMIT and view["omitted"] == []
    assert view["parts"][0]["text"] == "The S&P 500 slipped -0.5% and the Nasdaq-100 fell -0.6%."
    assert view["parts"][1]["markers"] == ["XLE-intraday"]


def test_a_take_that_would_pass_the_word_limit_stays_in_the_read():
    long_take = "Energy holding {{XLE-intraday}} " + "and staying firm " * 12 + "would show the dip is rotation."
    narrative = dict(character=record("The S&P 500 slipped {{SPY-intraday}}.", "SPY-intraday"),
                     take=record(long_take, "XLE-intraday"))
    view = editorial.synopsis_view(narrative, tools())
    assert [p["name"] for p in view["parts"]] == ["character"] and view["take_included"] is False
    assert "does not fit 45 words" in view["omitted"][0]["problem"]


def test_a_character_over_the_word_limit_is_left_out_and_the_page_keeps_the_baseline_dek():
    sentence = "The S&P 500 slipped {{SPY-intraday}} " + "and kept on drifting lower " * 9 + "through the session."
    assert len(sentence.split()) == 53
    narrative = dict(character=record(sentence, "SPY-intraday"),
                     take=record("Energy holding {{XLE-intraday}} would show rotation.", "XLE-intraday"))
    view = editorial.synopsis_view(narrative, tools())
    assert view["parts"] == [] and view["take_included"] is False and view["words"] == 0
    assert view["omitted"][0]["record"] == "character" and "does not fit 45 words" in view["omitted"][0]["problem"]


def test_a_character_the_semantic_check_refuses_leaves_the_page_as_the_baseline_prints_it():
    said = "The Nasdaq-100 fell harder than the S&P 500, {{QQQ-intraday}} against {{SPY-intraday}}."
    wrong = dict(character=record(said, "QQQ-intraday", "SPY-intraday"),
                 take=record("Energy holding {{XLE-intraday}} would show rotation.", "XLE-intraday"))
    # QQQ -0.6 against SPY -0.5 ranks as stated; flip the values: numerically real, semantically wrong
    flipped = dict(VALUES, **dict([row("QQQ", -0.4), row("SPY", -1.1)]))
    view = editorial.synopsis_view(wrong, tools(flipped))
    assert view["parts"] == [] and view["take_included"] is False
    assert view["omitted"][0]["record"] == "character" and "do not rank that way" in view["omitted"][0]["problem"]


def test_a_failing_take_is_left_out_but_a_sound_character_still_opens():
    narrative = dict(character=record("The S&P 500 slipped {{SPY-intraday}}.", "SPY-intraday"),
                     take=record("Energy fell {{XLE-intraday}}.", "XLE-intraday"))  # XLE is up: the word is wrong
    view = editorial.synopsis_view(narrative, tools())
    assert [p["name"] for p in view["parts"]] == ["character"] and view["omitted"][0]["record"] == "take"


def test_an_empty_take_and_a_missing_narrative_produce_nothing_extra():
    view = editorial.synopsis_view(dict(character=record("The S&P 500 slipped {{SPY-intraday}}.", "SPY-intraday"),
                                        take=dict(text="", evidence_ids=[])), tools())
    assert [p["name"] for p in view["parts"]] == ["character"] and view["omitted"] == []
    assert editorial.synopsis_view(None, tools()) is None and editorial.synopsis_view({}, tools()) is None


def carried(ident, hypothesis, assessment="", lifecycle="active", expired=False):
    return dict(id=ident, hypothesis=hypothesis, assessment=assessment, lifecycle=lifecycle, expired=expired, refs=[])


def test_what_changed_our_read_uses_the_judged_verdict_then_computed_states_in_the_watchs_own_words():
    rows = editorial.read_changes_view([
        carried("w-open", "Open question"),
        carried("w-lapsed", "Lapsed question", lifecycle="expired", expired=True),
        carried("w-judged", "Judged question", assessment="weakened", lifecycle="expired", expired=True),
        carried("w-held", "Held question", assessment="strengthened")])
    assert [(r["question"], r["state"]) for r in rows] == [("Held question", "strengthened"),
                                                           ("Judged question", "weakened")]
    rows = editorial.read_changes_view([carried("w-open", "Open question"),
                                        carried("w-lapsed", "Lapsed question", lifecycle="expired", expired=True)])
    assert [(r["question"], r["state"]) for r in rows] == [("Open question", "pending"),
                                                           ("Lapsed question", "unresolved")]
    assert editorial.read_changes_view([]) is None and editorial.read_changes_view(None) is None


# --- the page: each flag alone and all on, one paid call, no unmapped numbers ------------------------------

CHARACTER = "The S&P 500 slipped {{SPY-intraday}} and the Nasdaq-100 fell {{QQQ-intraday}}."
TAKE = "Industrials holding {{XLI-intraday}} would show the dip is rotation, not risk-off."


def set_opening(live):
    live["character"] = dict(text=CHARACTER, evidence_ids=["SPY-intraday", "QQQ-intraday"])
    live["take"] = dict(text=TAKE, class_="INTERPRETATION", evidence_ids=["XLI-intraday"])
    live["take"]["class"] = live["take"].pop("class_")


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    return Day(monkeypatch, tmp_path)


def region(page, css):
    start = page.index(f'<div class="{css}"')
    return page[start:page.index("</div>", start)]


NUMBER = re.compile(r"[+−-]?\d[\d,]*(?:\.\d+)?%?")


def unmapped_numbers(page):
    """Numbers in the analyst-authored opening blocks that no ledger row of the page displays: a model-typed figure
    would be one. Quoted values arrive through placeholders, so each appears in the evidence ledger too."""
    ledger = visible_text(page[page.index('id="evidence-ledger"'):])
    blocks = [region(page, name) for name in ("synopsis", "read") if f'<div class="{name}"' in page]
    text = visible_text(" ".join(blocks))
    text = text.replace("S&P 500", "").replace("Nasdaq-100", "")  # index names, as the prompt allows
    return [n for n in NUMBER.findall(text) if n.lstrip("+−-") not in ledger]


FLAG_SETS = [pytest.param({}, id="none"), *(pytest.param({name: True}, id=name) for name in ALL_FLAGS),
             pytest.param(dict.fromkeys(ALL_FLAGS, True), id="all")]


@pytest.mark.parametrize("flags", FLAG_SETS)
def test_every_flag_alone_and_all_together_render_a_complete_page_without_unmapped_numbers(
        day, experiment_flags, flags):
    experiment_flags(**flags)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", mutate=set_opening) == 0
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", mutate=set_opening) == 0
    for checkpoint in ("PREMARKET", "OPEN_1M", "OPEN_30M"):
        page = day.page(checkpoint)
        assert page.rstrip().endswith("</html>") and "<h1>" in page and "Macro" in page
        assert unmapped_numbers(page) == [], checkpoint
        assert ('class="synopsis"' in page) == bool(flags.get("synopsis")), (checkpoint, flags)
        assert ("session-handoff" in page) == bool(flags.get("session_handoff_line"))
        assert flags.get("continuity_line") or "continuity-line" not in page
    active = [name for name in ALL_FLAGS if flags.get(name)]
    assert sorted(day.metadata("PREMARKET").get("experiments", [])) == sorted(active)


def test_the_synopsis_sits_under_the_headline_replaces_the_dek_and_moves_the_take_into_itself(day, experiment_flags):
    experiment_flags(synopsis=True)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", mutate=set_opening) == 0
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    for checkpoint in ("PREMARKET", "OPEN_1M"):          # a refresh carries the frozen analysis, no model call
        page = day.page(checkpoint)
        block = region(page, "synopsis")
        words = visible_text(re.sub(r"<details.*?</details>", "", block + "</div>", flags=re.S)).split()
        assert 0 < len(words) <= synopsis.WORD_LIMIT, words
        assert "slipped" in block and "Industrials holding" in block
        assert page.index("<h1>") < page.index('class="synopsis"') < page.index('class="read"')
        assert 'class="dek"' not in page and "The take:" not in page


def test_with_the_flag_off_the_dek_and_the_take_stay_where_they_were(day):
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", mutate=set_opening) == 0
    page = day.page("PREMARKET")
    assert 'class="dek"' in page and "The take:" in page and 'class="synopsis"' not in page
    assert "What changed our read" not in page


def test_what_changed_our_read_prints_the_carried_question_with_its_computed_state(day, experiment_flags):
    experiment_flags(synopsis=True)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", mutate=set_opening) == 0
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", mutate=set_opening) == 0
    page = day.page("OPEN_30M")
    assert "What changed our read?" in page
    assert 'class="watch state-' in region(page, "read-changes") + "</div>"


# --- deterministic updates stay frequent; the paid count is unchanged ----------------------------------------

DAY_CLOCKS = {"PREMARKET": "13:01", "OPEN_1M": "13:31", "OPEN_30M": "14:01", "HOURLY_1100": "15:01",
              "HOURLY_1200": "16:01", "HOURLY_1300": "17:01", "HOURLY_1400": "18:01", "HOURLY_1500": "19:01",
              "CLOSE_1M": "20:03"}


@pytest.mark.parametrize("flags", [pytest.param({}, id="baseline"), pytest.param(dict.fromkeys(ALL_FLAGS, True),
                                                                                  id="all-flags-on")])
def test_a_nine_checkpoint_day_makes_exactly_two_paid_calls_with_every_flag_on(day, experiment_flags, flags):
    experiment_flags(**flags)
    assert list(DAY_CLOCKS) == list(CHECKPOINTS)
    for checkpoint, clock in DAY_CLOCKS.items():
        last_print = f"{TUE}T19:59:58+00:00" if checkpoint == "CLOSE_1M" else None
        assert day.run(f"{TUE}T{clock}:00+00:00", checkpoint, command="schedule", mutate=set_opening,
                       print_at=last_print) == 0, checkpoint
    assert day.calls == ["PREMARKET", "OPEN_30M"]                    # the two paid synthesis checkpoints, nothing else
    assert len(day.published) == len(CHECKPOINTS)                    # every checkpoint still publishes its page
    for checkpoint in CHECKPOINTS:
        meta = day.metadata(checkpoint)
        assert meta["synthesis"]["calls"] == (1 if checkpoint in SYNTHESIS_CHECKPOINTS else 0), checkpoint


def paid_wire(day, build, calls):
    """The real OpenRouter path over a faked transport: `build(packet, context)` is the paid response body."""
    import test_cadence

    from market_brief.synthesize import synthesize_openrouter

    def wire(packet, full=False, context=None, on_request=None, **kwargs):
        day.calls.append(packet["run"]["checkpoint"])

        def requester(payload, api_key, timeout=180):
            calls.append(payload)
            return {"id": "gen-test", "provider": "Anthropic", "model": "anthropic/claude-opus-5.5",
                    "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.01},
                    "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(build(packet, context))}}]}
        return synthesize_openrouter(packet, api_key="k", requester=requester, context=context,
                                     on_request=on_request, full=full)
    day.monkeypatch.setattr(test_cadence, "wire_synthesize", wire)


def paid_request(day, experiment_flags, flags, mutate=set_opening):
    from test_contract import edition_response

    experiment_flags(**flags)
    calls = []

    def build(packet, context):
        value = edition_response(edition_profile(packet["run"]["checkpoint"]), context)
        value["mode"] = "LIVE"
        mutate(value)
        return value
    paid_wire(day, build, calls)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    return calls


def test_over_the_real_wire_one_request_carries_the_same_schema_with_every_flag_on(day, experiment_flags):
    off = paid_request(day, experiment_flags, {})
    on = paid_request(Day(day.monkeypatch, day.root / "on"), experiment_flags, dict.fromkeys(ALL_FLAGS, True))
    assert len(off) == len(on) == 1
    assert on[0]["response_format"] == off[0]["response_format"]       # the schema the provider already accepts
    on_user = on[0]["messages"][-1]["content"]
    assert len(on_user.encode()) == len(off[0]["messages"][-1]["content"].encode())
    on_system = on[0]["messages"][0]["content"]
    assert len(on_system.encode()) < len(off[0]["messages"][0]["content"].encode()) <= SYSTEM_CEILING


def test_a_failing_synopsis_sentence_leaves_the_analysis_published_after_one_paid_call(day, experiment_flags):
    def wrong(value):
        # numerically real, semantically wrong: QQQ (-0.61) fell harder than SPY (-0.53), and this says the opposite
        value["character"] = dict(text="The S&P 500 fell harder than the Nasdaq-100, {{SPY-intraday}} against "
                                       "{{QQQ-intraday}}.", evidence_ids=["SPY-intraday", "QQQ-intraday"])
    calls = paid_request(day, experiment_flags, dict(synopsis=True), mutate=wrong)
    assert len(calls) == 1 and day.published == ["PREMARKET"]
    page = day.page("PREMARKET")
    assert day.metadata("PREMARKET")["validation"] == "PASS"
    assert 'class="synopsis"' not in page and 'class="dek"' in page and "The take:" in page   # the baseline layout
    assert "character left out (" in visible_text(page) and "do not rank that way" in visible_text(page)


# --- grounding: the false-positive rate on real accepted prose, and the NVDA-drop rejection ----------------

def archived_opening_records():
    for folder in sorted(ARCHIVE.glob("*/live-*")) if ARCHIVE.is_dir() else []:
        if not all((folder / name).is_file() for name in ("narrative.json", "analyst_context.json", "evidence.json")):
            continue
        yield folder


@pytest.mark.skipif(not ARCHIVE.is_dir(), reason=f"no archive at {ARCHIVE}")
def test_the_semantic_check_flags_under_half_of_real_character_and_take_sentences_and_never_crashes():
    from market_brief.continuity import prior_values
    total = flagged = 0
    for folder in archived_opening_records():
        narrative = json.loads((folder / "narrative.json").read_text())
        context = json.loads((folder / "analyst_context.json").read_text())
        packet = json.loads((folder / "evidence.json").read_text())
        values = dict(evidence_catalog(model_packet(packet)), **prior_values(context))
        for name in ("character", "take"):
            rec = narrative.get(name) or {}
            if not (rec.get("text") or "").strip() or not [i for i in rec.get("evidence_ids", []) if i in values]:
                continue
            total += 1
            cited = [i for i in rec["evidence_ids"] if i in values]
            flagged += bool(synopsis.problems(dict(rec, evidence_ids=cited), values))
    # Measured 2026-12-05 on the 37 archived analyses: 29 of 74 (39%; character 18 of 37, take 11 of 37). A conservative
    # check on free prose, whose cost is a synopsis left out of the page, never an analysis lost.
    assert total >= 60 and flagged / total < 0.5, (flagged, total)


@pytest.mark.skipif(not ARCHIVE.is_dir(), reason=f"no archive at {ARCHIVE}")
def test_the_nvda_drop_rejection_is_still_a_rejection_with_every_flag_on(experiment_flags):
    """wp1 case 2: with NVDA dropped from the supplied evidence the strict validator rejects the recorded 12-01 OPEN_30M
    analysis. Nothing the flags add can rescue or hide that rejection (they add no field and no leniency)."""
    import copy

    from market_brief.synthesize import validate_narrative
    folder = ARCHIVE / "2026-12-01" / "live-open_30m-150158-91011825"
    if not (folder / "narrative.json").is_file():
        pytest.skip(f"archived run not present: {folder}")
    experiment_flags(**dict.fromkeys(ALL_FLAGS, True))
    packet = json.loads((folder / "evidence.json").read_text())
    context = json.loads((folder / "analyst_context.json").read_text())
    accepted = json.loads((folder / "narrative.json").read_text())
    assert validate_narrative(accepted, packet, context)
    dropped = copy.deepcopy(context)
    for group in dropped["catalog"]:
        group["rows"] = [r for r in group["rows"] if r["id"] != "NVDA-intraday"]
    dropped["catalog"] = [g for g in dropped["catalog"] if g["rows"]]
    with pytest.raises(ValueError, match="unknown, unavailable, or unsupplied evidence reference: NVDA-intraday"):
        validate_narrative(accepted, packet, dropped)


def test_the_semantic_vocabulary_is_the_one_the_synopsis_check_uses():
    assert synopsis.problems(record("Energy fell {{XLE-intraday}}.", "XLE-intraday"), VALUES)
    assert not synopsis.problems(record("Energy rose {{XLE-intraday}}.", "XLE-intraday"), VALUES)
    assert semantic.claim_violations("Energy rose.", ["XLE-intraday"], VALUES) == []


# --- all six flags together (A1 + A2 merged) -------------------------------------------------------------

def test_all_six_flags_together_render_without_unmapped_numbers_and_keep_the_paid_count_at_two(day, experiment_flags):
    assert set(ALL_FLAGS) >= {"source_health_gate", "session_handoff_line", "continuity_line",
                              "session_relative_label", "synopsis", "session_timeline"}  # MI-CONV-03 adds flags
    experiment_flags(**dict.fromkeys(ALL_FLAGS, True))
    for checkpoint, clock in DAY_CLOCKS.items():
        last_print = f"{TUE}T19:59:58+00:00" if checkpoint == "CLOSE_1M" else None
        assert day.run(f"{TUE}T{clock}:00+00:00", checkpoint, command="schedule", mutate=set_opening,
                       print_at=last_print) == 0, checkpoint
    assert day.calls == ["PREMARKET", "OPEN_30M"] and len(day.published) == len(CHECKPOINTS)
    for checkpoint in CHECKPOINTS:
        page = day.page(checkpoint)
        assert 'id="session-timeline"' in page and unmapped_numbers(page) == [], checkpoint
        assert sorted(day.metadata(checkpoint)["experiments"]) == sorted(ALL_FLAGS)
        # compact default: the timeline's detail is a closed drawer under one summary line
        timeline = page[page.index('id="session-timeline"'):]
        assert '<details class="drawer st-d"><summary class="st-sum">' in timeline
        assert 'class="drawer st-d" open' not in timeline


def test_with_the_timeline_flag_off_the_page_has_no_timeline(day, experiment_flags):
    experiment_flags(**{name: True for name in ALL_FLAGS if name != "session_timeline"})
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", mutate=set_opening) == 0
    assert "session-timeline" not in day.page("PREMARKET")


def test_the_timeline_summary_band_names_phase_boundary_and_clocks_and_never_says_the_night_session_trades(
        day, experiment_flags):
    experiment_flags(session_timeline=True)
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", mutate=set_opening) == 0
    page = day.page("OPEN_30M")
    start = page.index('<summary class="st-sum">')
    band = page[start:page.index("</summary>", start)]
    text = visible_text(band)
    assert text.startswith("Now ") and "(exchange)" in text
    stamp = r"\w{3} \w{3} \d+ \d\d:\d\d E[SD]T · \w{3} \d+ \d\d:\d\d UTC"          # ET and UTC, both named
    assert re.search(rf"(closes at|reopens as .* at|starts at) {stamp}", text), text
    assert "Next Brief" not in text and "Next checkpoint" not in text  # the masthead already carries Next
    assert "Night session:" in text and "configured, not confirmed" in text
    assert "ATS overnight:" in text and "not collected" in text
    assert "trading" not in text.lower()
    assert 'data-st="sum-ex-local"' in band and "sum-pub" not in band  # local time: script only
    # Wide screens open the drawer by script (no script, or a phone: closed); the page itself never ships it open.
    assert "(min-width:900px)" in page and "drawer.open = true" in page
    assert 'class="drawer st-d" open' not in page
