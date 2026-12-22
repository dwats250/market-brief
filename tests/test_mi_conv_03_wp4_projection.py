"""MI-CONVERGENCE-03 WP4: the compact wire layout of the analyst context, dark behind `context_projection`."""

import copy
import json

import pytest
from test_pipeline import fixture_packet, narrative

from market_brief import experiments
from market_brief.context import (
    CONTEXT_LAYOUT,
    TABULAR_LAYOUT,
    analyst_context,
    edition_profile,
    project_context,
    tabular_rows,
    untabular_rows,
    wire_hygiene,
)
from market_brief.synthesize import (
    compact_json,
    construct_prompt,
    factored_transport_schema,
    narrative_schema,
    synthesize_openrouter,
    wire_projection,
)


@pytest.fixture
def analysis_flags(monkeypatch, tmp_path):
    """Turn WP4 analysis flags on for one test; the presentation flags stay off."""
    def turn_on(**values):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps(dict(version="v1", flags={}, analysis=values)))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return turn_on


def context():
    packet = fixture_packet()
    return packet, analyst_context(packet, edition_profile(packet["run"]["checkpoint"]))


def test_the_flags_ship_off_but_for_the_payout_context_and_the_raised_limit():
    committed = json.loads(experiments.CONFIG.read_text())["analysis"]
    # Every listed flag is a known one and false, but for the payout context (DB-01) and the raised input limit
    # (MI-CHRISTMAS-02). A known flag the file does not list yet reads as off (the lead adds the entries of
    # MI-CONVERGENCE-05 WP3a at integration), so the file may list a subset of the known flags.
    assert set(committed) <= set(experiments.ANALYSIS_FLAGS)
    assert [name for name, on in committed.items() if on is not False] == [
        "distribution_context", "raised_input_limit"]
    assert {"context_projection", "usage_record"} <= set(committed)
    assert [name for name in experiments.ANALYSIS_FLAGS if experiments.analysis_enabled(name)] == [
        "distribution_context", "raised_input_limit"]
    assert not experiments.analysis_enabled("context_projection")
    assert not experiments.analysis_enabled("usage_record")
    with pytest.raises(KeyError):
        experiments.analysis_enabled("unknown")


def test_an_analysis_flag_is_on_only_when_exactly_true(analysis_flags):
    analysis_flags(context_projection="true", usage_record=True)
    assert experiments.analysis_enabled("context_projection") is False
    assert experiments.analysis_enabled("usage_record") is True
    assert experiments.active() == []


def test_flag_off_request_is_the_canonical_serialization_byte_for_byte():
    packet, ctx = context()
    _, user = construct_prompt(packet, context=ctx)
    schema = factored_transport_schema(narrative_schema(ctx.get("edition")))
    assert user == compact_json(dict(ctx, output_schema=schema))
    assert construct_prompt(packet, context=ctx, projection="canonical") == construct_prompt(packet, context=ctx)


def test_flag_on_sends_the_exact_tabular_layout_and_never_changes_the_saved_context(analysis_flags):
    packet, ctx = context()
    saved = copy.deepcopy(ctx)
    _, off = construct_prompt(packet, context=ctx)
    analysis_flags(context_projection=True)
    report = {}
    _, on = construct_prompt(packet, context=ctx, report=report)
    assert ctx == saved
    assert report == {"context_projection": "tabular"}
    assert len(on.encode()) < len(off.encode())
    sent = json.loads(on)
    assert sent.pop("context_layout") == TABULAR_LAYOUT
    assert sent.pop("output_schema") == json.loads(off)["output_schema"]
    assert untabular_rows(sent) == json.loads(json.dumps(ctx))  # exact: no number or clock is rounded


def test_compact_is_an_explicit_opt_in_never_what_the_flag_selects(analysis_flags):
    packet, ctx = context()
    analysis_flags(context_projection=True)
    assert wire_projection() == "tabular"
    report = {}
    _, compact = construct_prompt(packet, context=ctx, projection="compact", report=report)
    assert report == {"context_projection": "compact"}
    sent = json.loads(compact)
    assert sent.pop("context_layout") == CONTEXT_LAYOUT
    sent.pop("output_schema")
    assert untabular_rows(sent) == json.loads(json.dumps(wire_hygiene(ctx)))


def test_tabular_layout_is_exactly_lossless():
    _, ctx = context()
    projected, applied = project_context(ctx, "tabular")
    assert applied == "tabular"
    projected.pop("context_layout")
    assert untabular_rows(projected) == ctx
    assert "cols" in json.dumps(projected)


def test_tables_need_three_records_with_one_key_set():
    rows = [{"a": 1, "b": 2}, {"a": 4, "b": 3}, {"a": 5, "b": 6}]
    assert tabular_rows(rows) == {"cols": ["a", "b"], "rows": [[1, 2], [4, 3], [5, 6]]}
    # MI-CONVERGENCE-05 WP3a: one key set in one order, so decoding restores each record's key order too
    reordered = [{"a": 1, "b": 2}, {"b": 3, "a": 4}, {"a": 5, "b": 6}]
    assert tabular_rows(reordered) == reordered
    assert tabular_rows(rows[:2]) == rows[:2]
    mixed = [*rows, {"a": 1}]
    assert tabular_rows(mixed) == mixed
    assert untabular_rows(tabular_rows(rows)) == rows


def test_hygiene_bounds_numbers_and_clocks_and_touches_nothing_else():
    value = {"v": 0.123456789, "i": 7, "w": 2.00001, "t": "2026-12-01T14:02:08.670621+00:00",
             "z": "2026-12-01T20:59:59.943542196Z", "id": "SPY-intraday", "b": True, "n": None, "d": "2026-11-30"}
    assert wire_hygiene(value) == {"v": 0.1235, "i": 7, "w": 2, "t": "2026-12-01T14:02:08+00:00",
                                   "z": "2026-12-01T20:59:59Z", "id": "SPY-intraday", "b": True, "n": None,
                                   "d": "2026-11-30"}


def test_a_record_that_already_looks_like_a_table_falls_back_to_canonical():
    ctx = {"weird": {"cols": ["a"], "rows": [[1]]}, "x": [{"a": 1}, {"a": 2}, {"a": 3}]}
    projected, applied = project_context(ctx, "compact")
    assert applied == "canonical" and projected == ctx


def test_unknown_projection_is_a_configuration_fault():
    with pytest.raises(ValueError):
        project_context({}, "zip")


def _requester(seen):
    def requester(payload, api_key):
        seen.append(payload)
        return {"id": "r1", "model": "anthropic/claude-opus-5.5", "provider": "Anthropic",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(narrative())}}],
                "usage": {"prompt_tokens": 8000, "completion_tokens": 2000, "total_tokens": 10000, "cost": 0.072,
                          "prompt_tokens_details": {"cached_tokens": 0, "cache_write_tokens": 0}}}
    return requester


def test_flag_off_attempt_record_has_no_new_keys():
    packet, ctx = context()
    seen = []
    _, meta = synthesize_openrouter(packet, api_key="k", requester=_requester(seen), context=ctx)
    assert "context_projection" not in meta and "usage_record" not in meta
    assert seen[0]["messages"][1]["content"] == construct_prompt(packet, context=ctx)[1]


def test_flag_on_records_the_layout_and_the_usage_record(analysis_flags):
    analysis_flags(context_projection=True, usage_record=True)
    packet, ctx = context()
    seen = []
    _, meta = synthesize_openrouter(packet, api_key="k", requester=_requester(seen), context=ctx)
    assert meta["context_projection"] == "tabular"
    assert "context_layout" in json.loads(seen[0]["messages"][1]["content"])
    record = meta["usage_record"]
    assert record["schema"] == "mi-inference-usage/1"
    assert record["prompt_tokens"] == 8000 and record["cost_usd"] == 0.072 and record["cost_basis"] == "billed"
    assert record["request_bytes"]["user"] == len(seen[0]["messages"][1]["content"].encode())
    assert record["request_bytes"]["system"] == len(seen[0]["messages"][0]["content"].encode())
    assert record["cost_estimate_usd"] == pytest.approx(0.072)
    assert record["checkpoint"] == packet["run"]["checkpoint"]
