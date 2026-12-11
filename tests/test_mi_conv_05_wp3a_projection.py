"""MI-CONVERGENCE-05 WP3a: the exact tabular projection is lossless as a property; re-admission and every route are
bound to the layout a request was actually sent under. Offline: no model call, no network."""

import copy
import json
import random
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_pipeline import fixture_packet, narrative

from market_brief import cli, experiments
from market_brief.context import (
    CONTEXT_LAYOUT,
    TABULAR_LAYOUT,
    analyst_context,
    edition_profile,
    lossless,
    project_context,
    tabular_rows,
    untabular_rows,
    wire_hygiene,
)
from market_brief.evidence import canonical, digest
from market_brief.synthesize import (
    NarrativeRejected,
    construct_prompt,
    recorded_projection,
    synthesize,
    synthesize_openrouter,
    wire_projection,
)

INPUTS = Path.home() / "mi-convergence-05/work/inputs"


@pytest.fixture
def analysis_flags(monkeypatch, tmp_path):
    def turn_on(**values):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps(dict(version="v1", flags={}, analysis=values)))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return turn_on


def row(i, **extra):
    return dict(id=f"R{i}", metric="m", value=i / 3, **extra)


# ---- tabular layout: adversarial cases, each either exactly lossless or reported canonical -------------------------

ADVERSARIAL = {
    "delimiters in text": [dict(id=f"x{i}", text=t)
                           for i, t in enumerate(['a,b', 'q"uote', "tab\there", "]],[[", "{}"])],
    "mixed-type column": [dict(id="a", v=1), dict(id="b", v="1"), dict(id="c", v=None), dict(id="d", v=[1, [2]])],
    "int float bool distinct": [dict(id="a", v=1), dict(id="b", v=1.0), dict(id="c", v=True), dict(id="d", v=0)],
    "nan-like strings": [dict(id=str(i), v=t) for i, t in enumerate(["NaN", "nan", "Infinity", "-inf", "null"])],
    "very long cell": [dict(id="a", v="x" * 200_000), dict(id="b", v="y"), dict(id="c", v="")],
    "duplicate ids": [dict(id="same", v=1), dict(id="same", v=1), dict(id="same", v=2)],
    "unicode": [dict(id="é", v="日本語"), dict(id="🙂", v=" "), dict(id="\u0000", v="퟿")],
    "nulls and empties": [dict(id="a", v=None, w=[], x={}), dict(id="b", v=None, w=[], x={}),
                          dict(id="c", v=None, w=[], x={})],
    "nested rows": [dict(id=i, inner=[dict(k=j, v=j * i) for j in range(4)]) for i in range(3)],
    "big and tiny numbers": [dict(id="a", v=1e300), dict(id="b", v=-0.0), dict(id="c", v=5e-324),
                             dict(id="d", v=2**70)],
    "missing keys stay a list": [dict(id="a", v=1), dict(id="b"), dict(id="c", v=3)],
    "different key order stays a list": [dict(a=1, b=2), dict(b=2, a=1), dict(a=1, b=2)],
    "two records only": [dict(id="a", v=1), dict(id="b", v=2)],
    "empty record list": [],
    "empty records": [{}, {}, {}],
    "numeric looking keys": [{"1": 1, "2": 2}, {"1": 3, "2": 4}, {"1": 5, "2": 6}],
}


@pytest.mark.parametrize("name", list(ADVERSARIAL))
def test_adversarial_values_survive_the_tabular_layout_exactly(name):
    context = {"rows_under_test": ADVERSARIAL[name], "other": {"deep": [ADVERSARIAL[name]]}}
    projected, applied = project_context(context, "tabular")
    if applied == "canonical":
        assert projected == context
        return
    layout = projected.pop("context_layout")
    assert layout == TABULAR_LAYOUT
    assert lossless(context, projected)
    # the way the wire carries it: serialized, parsed, decoded
    wire = json.loads(json.dumps(projected, sort_keys=True, ensure_ascii=False))
    assert canonical(untabular_rows(wire)) == canonical(context)
    assert json.dumps(untabular_rows(projected), ensure_ascii=False) == json.dumps(context, ensure_ascii=False)


@pytest.mark.parametrize("name, tabular", [("delimiters in text", True), ("mixed-type column", True),
                                           ("nested rows", True), ("missing keys stay a list", False),
                                           ("different key order stays a list", False),
                                           ("two records only", False), ("empty records", False)])
def test_which_lists_become_tables(name, tabular):
    projected = tabular_rows(ADVERSARIAL[name])
    assert (isinstance(projected, dict) and set(projected) == {"cols", "rows"}) is tabular


def test_numbers_keep_their_exact_type_and_text():
    context = {"v": ADVERSARIAL["int float bool distinct"], "big": ADVERSARIAL["big and tiny numbers"]}
    projected, applied = project_context(context, "tabular")
    assert applied == "tabular"
    projected.pop("context_layout")
    back = untabular_rows(json.loads(json.dumps(projected)))
    assert json.dumps(back) == json.dumps(context)
    assert [type(r["v"]) for r in back["v"]] == [int, float, bool, int]


@pytest.mark.parametrize("hostile", [
    {"cols": ["a"], "rows": [[1]]},
    {"cols": [], "rows": []},
    {"cols": ["a", "a"], "rows": [[1, 2]]},
    {"cols": ["a"], "rows": [1, 2]},
    {"cols": ["a"], "rows": [[1, 2]]},
    {"cols": [1], "rows": [[1]]},
    {"cols": "a", "rows": "b"},
    {"cols": ["a"], "rows": [[{"cols": ["b"], "rows": [[2]]}]]},
])
def test_a_context_that_already_looks_like_a_table_is_exact_or_canonical_and_never_raises(hostile):
    for context in ({"x": hostile}, {"x": [dict(a=hostile), dict(a=hostile), dict(a=hostile)]}):
        for mode in ("tabular", "compact"):
            projected, applied = project_context(context, mode)
            if applied == "canonical":
                assert projected == context
            else:
                projected.pop("context_layout")
                assert lossless(context, projected)


def test_a_well_formed_native_table_is_sent_canonical():
    for context in ({"x": {"cols": ["a"], "rows": [[1]]}},
                    {"x": [dict(a={"cols": ["b"], "rows": [[2]]}) for _ in range(3)]}):
        assert project_context(context, "tabular") == (context, "canonical")


def test_a_context_using_the_layout_key_is_sent_canonical():
    context = {"context_layout": "mine", "x": [row(i) for i in range(4)]}
    assert project_context(context, "tabular") == (context, "canonical")


def test_exactness_is_type_and_order_strict():
    assert not lossless({"v": 1}, {"v": 1.0}) and not lossless({"v": 1}, {"v": True})
    assert not lossless({"a": 1, "b": 2}, {"b": 2, "a": 1})
    assert not lossless({"v": float("nan")}, {"v": float("nan")})
    assert lossless({"a": [row(0), row(1), row(2)]}, tabular_rows({"a": [row(0), row(1), row(2)]}))


def random_json(rng, depth=0):
    kind = rng.random()
    if depth > 3 or kind < 0.35:
        return rng.choice([None, True, False, 0, 1, -7, 2**53, 0.1, 1.0, -2.5e-9, 1e22, "", "a,b", "é\n", "cols",
                           "rows", "NaN", "2026-12-01T10:00:00.123456+00:00", "x" * 50])
    if kind < 0.6:
        return [random_json(rng, depth + 1) for _ in range(rng.randint(0, 5))]
    if kind < 0.8:
        keys = rng.sample(["id", "metric", "value", "cols", "rows", "k1", "k2", "k3", "context_layout"],
                          rng.randint(0, 4))
        return {key: random_json(rng, depth + 1) for key in keys}
    keys = rng.sample(["id", "metric", "value", "unit", "note"], rng.randint(1, 4))
    return [{key: random_json(rng, depth + 1) if rng.random() < 0.3 else rng.choice([1, 2.5, "s", None, [1]])
             for key in keys} for _ in range(rng.randint(2, 6))]


def test_property_the_projection_is_exact_or_reports_canonical_over_thousands_of_random_contexts():
    rng = random.Random(20261210)
    tabled = canonical_fallbacks = 0
    for _ in range(3000):
        context = {f"k{i}": random_json(rng) for i in range(rng.randint(1, 5))}
        for mode in ("tabular", "compact"):
            projected, applied = project_context(context, mode)
            target = context if mode == "tabular" else wire_hygiene(context)
            if applied == "canonical":
                assert projected == context
                canonical_fallbacks += 1
                continue
            tabled += 1
            projected.pop("context_layout")
            assert json.dumps(untabular_rows(projected), ensure_ascii=False) == json.dumps(target, ensure_ascii=False)
            assert canonical(untabular_rows(json.loads(json.dumps(projected)))) == canonical(target)
    assert tabled > 500  # the generator does exercise the table path, not only the fallback
    assert canonical_fallbacks > 0  # and the hostile shapes (a record that already looks like a table)


def test_the_fixture_context_is_lossless_and_saves_bytes(analysis_flags):
    packet = fixture_packet()
    context = analyst_context(packet, edition_profile(packet["run"]["checkpoint"]))
    saved = copy.deepcopy(context)
    projected, applied = project_context(context, "tabular")
    assert applied == "tabular" and context == saved
    projected.pop("context_layout")
    assert lossless(context, projected)
    assert digest(untabular_rows(projected)) == digest(context)


@pytest.mark.skipif(not INPUTS.is_dir(), reason="retained archives not present")
def test_property_over_every_retained_request():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "projection_evidence", Path(__file__).resolve().parents[1] / "tools/eval/projection_evidence.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    evidence = module.build(INPUTS)
    assert evidence["requests"] >= 42
    assert evidence["lossless"]["exact"] == evidence["lossless"]["of"] == evidence["requests"]
    assert evidence["canonical_rebuild_matches_recorded"]["bytes"] == evidence["requests"]
    assert evidence["recorded_requests_with_a_projection"] == 0
    assert all(r["headroom_bytes"] > 0 for r in evidence["per_request"])


# ---- the flag selects the exact layout -------------------------------------------------------------------------------

def test_the_flag_selects_tabular_never_compact(analysis_flags):
    assert wire_projection() == "canonical"
    analysis_flags(context_projection=True)
    assert wire_projection() == "tabular"
    packet = fixture_packet()
    context = analyst_context(packet, edition_profile(packet["run"]["checkpoint"]))
    report = {}
    _, user = construct_prompt(packet, context=context, report=report)
    assert report["context_projection"] == "tabular"
    assert json.loads(user)["context_layout"] == TABULAR_LAYOUT != CONTEXT_LAYOUT
    assert "four decimals" not in user


# ---- B-15: re-admission is bound to the recorded layout --------------------------------------------------------------

def admission_case(tmp_path, monkeypatch, projection):
    """A saved request built under `projection`, its attempt record, and the folder `data_only_fallback` re-reads."""
    packet = fixture_packet()
    context = analyst_context(packet, edition_profile(packet["run"]["checkpoint"]))
    system, user = construct_prompt(packet, context=context, projection=projection)
    folder = tmp_path / "run"
    folder.mkdir()
    (folder / "evidence.json").write_text(json.dumps(packet))
    (folder / "analyst_context.json").write_text(json.dumps(context))
    metadata = dict(evidence_hash=digest(packet), context_hash=digest(context))
    attempt = dict(route="openrouter", attempts=1, evidence_hash=digest(packet),
                   prompt_hash=digest(dict(system=system, user=user)), response_id="r1")
    if projection != "canonical":
        attempt["context_projection"] = projection
    exc = NarrativeRejected("rejected: for the test", {"banner": {}})
    exc.attempt = attempt
    monkeypatch.setattr(cli, "current_session_gate", lambda *a: ([datetime(2026, 1, 1, tzinfo=timezone.utc)], None))
    context = dict(context, evidence_hash=digest(packet))
    return exc, packet, context, metadata, folder


def readmit(case):
    exc, packet, context, metadata, folder = case
    return cli.data_only_fallback(exc, packet, context, metadata, folder, True)


@pytest.mark.parametrize("recorded", ["canonical", "tabular", "compact"])
@pytest.mark.parametrize("flag_now", [False, True])
def test_readmission_rebuilds_with_the_recorded_layout_whatever_the_flag_says_today(
        recorded, flag_now, tmp_path, monkeypatch, analysis_flags):
    packet = fixture_packet()
    # the case is built first with the flag state of the original run; the admission then runs under today's flag
    case = admission_case(tmp_path, monkeypatch, recorded)
    exc, _, context, metadata, folder = case
    # the saved context carries the packet hash the validator compared; keep the on-disk copy identical
    (folder / "analyst_context.json").write_text(json.dumps(context))
    metadata["context_hash"] = digest(context)
    analysis_flags(context_projection=flag_now)
    result, reason = readmit(case)
    assert reason is None, reason
    assert result["prompt_hash"] == exc.attempt["prompt_hash"]
    assert packet["run"]["checkpoint"] == result["checkpoint"]


def test_readmission_refuses_a_request_whose_recorded_layout_is_not_the_one_hashed(tmp_path, monkeypatch):
    exc, packet, context, metadata, folder = admission_case(tmp_path, monkeypatch, "canonical")
    exc.attempt["context_projection"] = "tabular"  # the record says tabular; the hash is of the canonical request
    context_ = dict(context)
    (folder / "analyst_context.json").write_text(json.dumps(context_))
    metadata["context_hash"] = digest(context_)
    result, reason = cli.data_only_fallback(exc, packet, context_, metadata, folder, True)
    assert result is None and "does not match" in reason


@pytest.mark.parametrize("bad", ["zip", "", None, 3, ["tabular"], "TABULAR"])
def test_readmission_refuses_an_unknown_recorded_layout_with_a_readable_reason(bad, tmp_path, monkeypatch):
    exc, packet, context, metadata, folder = admission_case(tmp_path, monkeypatch, "canonical")
    exc.attempt["context_projection"] = bad
    result, reason = cli.data_only_fallback(exc, packet, context, metadata, folder, True)
    assert result is None and "unknown context layout" in reason and "cannot be rebuilt" in reason


def test_a_record_without_a_layout_is_canonical_by_definition():
    assert recorded_projection(dict(route="openrouter")) == "canonical"
    assert recorded_projection(dict(context_projection="tabular")) == "tabular"
    with pytest.raises(ValueError, match="not on file"):
        recorded_projection(None)


@pytest.mark.skipif(not INPUTS.is_dir(), reason="retained archives not present")
def test_every_retained_attempt_and_run_record_is_canonical_and_rebuilds_to_its_recorded_hash():
    import contextlib
    import io
    import zipfile
    seen = 0
    for path in sorted(INPUTS.glob("*_market-brief-attempt-*.zip")):
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                if name.endswith(".json"):
                    record = json.loads(archive.read(name))
                    seen += 1
                    assert "context_projection" not in json.dumps(record)
                    assert recorded_projection(record if isinstance(record, dict) else {}) == "canonical"
    assert seen > 0
    rebuilt = 0
    for path in sorted(INPUTS.glob("*_market-brief-run-*.zip")):
        if "-PREMARKET-" not in path.name and "-OPEN_30M-" not in path.name:
            continue
        with zipfile.ZipFile(path) as archive:
            files = {Path(n).name: archive.read(n) for n in archive.namelist() if len(Path(n).parts) == 3}
        if "analyst_context.json" not in files:
            continue
        model = json.loads(files["metadata.json"]).get("model") or {}
        if not model.get("prompt_hash"):
            continue
        assert recorded_projection(model) == "canonical"
        checkpoint = json.loads(files["metadata.json"])["checkpoint"]
        with contextlib.redirect_stdout(io.StringIO()):
            system, user = construct_prompt({"run": {"checkpoint": checkpoint}},
                                            context=json.loads(files["analyst_context.json"]),
                                            projection=recorded_projection(model))
        assert digest(dict(system=system, user=user)) == model["prompt_hash"], path.name
        rebuilt += 1
    assert rebuilt >= 42


# ---- B-16: every route records the layout it sent --------------------------------------------------------------------

def openrouter_response():
    return {"id": "r1", "model": "anthropic/claude-opus-5.5", "provider": "Anthropic",
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(narrative())}}],
            "usage": {"prompt_tokens": 8000, "completion_tokens": 2000, "cost": 0.072}}


def cli_runner(envelope_extra=None, seen=None):
    def runner(argv, **kwargs):
        if seen is not None:
            seen.append(kwargs["input"])
        envelope = {"structured_output": narrative(), "modelUsage": {"claude-test": {}}}
        envelope.update(envelope_extra or {})
        return SimpleNamespace(returncode=0, stdout=json.dumps(envelope))
    return runner


@pytest.fixture
def cli_route(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr("market_brief.synthesize.shutil.which", lambda _: "/usr/bin/claude")


def test_cli_route_flag_off_record_is_unchanged(cli_route):
    _, meta = synthesize(fixture_packet(), runner=cli_runner())
    assert set(meta) == {"route", "requested_model", "profile", "resolved_models", "repairs", "schema_hash",
                         "prompt_hash", "evidence_hash"}


def test_cli_route_records_the_layout_it_sent_and_a_usage_record(cli_route, analysis_flags):
    analysis_flags(context_projection=True, usage_record=True)
    seen, requests = [], []
    envelope = {"usage": {"input_tokens": 100, "cache_creation_input_tokens": 20, "cache_read_input_tokens": 300,
                          "output_tokens": 50}, "total_cost_usd": 0.0123}
    packet = fixture_packet()
    context = analyst_context(packet, edition_profile(packet["run"]["checkpoint"]))
    _, meta = synthesize(packet, runner=cli_runner(envelope, seen), context=context,
                         on_request=requests.append)
    assert meta["context_projection"] == "tabular" and requests[0]["context_projection"] == "tabular"
    assert json.loads(seen[0])["context_layout"] == TABULAR_LAYOUT
    record = meta["usage_record"]
    assert record["route"] == "claude-cli" and record["context_projection"] == "tabular"
    assert record["usage_status"] == "measured" and record["prompt_tokens"] == 420
    assert record["completion_tokens"] == 50 and record["cached_tokens"] == 300 and record["cache_write_tokens"] == 20
    assert record["cost_usd"] is None and record["cost_estimate_usd"] == 0.0123 and record["cost_basis"] == "estimate"
    assert record["request_bytes"]["user"] == len(seen[0].encode())


def test_cli_route_without_usage_is_explicitly_estimated_with_the_reason(cli_route, analysis_flags):
    analysis_flags(usage_record=True)
    _, meta = synthesize(fixture_packet(), runner=cli_runner())
    record = meta["usage_record"]
    assert "context_projection" not in meta and record["context_projection"] == "canonical"
    assert record["usage_status"] == "estimated" and "no token counts" in record["usage_reason"]
    assert record["prompt_tokens"] is None and record["prompt_tokens_estimate"] > 0
    assert record["cost_basis"] == "unavailable"


def test_cli_route_paid_rejection_keeps_the_layout_and_usage(cli_route, analysis_flags):
    analysis_flags(context_projection=True, usage_record=True)
    bad = narrative()
    bad["banner"] = dict(bad["banner"], evidence_ids=["no-such-id"])
    envelope = {"structured_output": bad}
    with pytest.raises(NarrativeRejected) as caught:
        synthesize(fixture_packet(), runner=cli_runner(envelope))
    assert caught.value.attempt["context_projection"] == "tabular"
    assert caught.value.attempt["usage_record"]["usage_status"] == "estimated"


def test_cli_route_flag_off_rejection_carries_no_attempt(cli_route):
    bad = narrative()
    bad["banner"] = dict(bad["banner"], evidence_ids=["no-such-id"])
    with pytest.raises(NarrativeRejected) as caught:
        synthesize(fixture_packet(), runner=cli_runner({"structured_output": bad}))
    assert not hasattr(caught.value, "attempt")


def test_both_routes_write_the_same_usage_fields(cli_route, analysis_flags, monkeypatch):
    from market_brief import usage
    analysis_flags(context_projection=True, usage_record=True)
    packet = fixture_packet()
    context = analyst_context(packet, edition_profile(packet["run"]["checkpoint"]))
    _, cli_meta = synthesize(packet, runner=cli_runner(), context=context)
    _, router_meta = synthesize_openrouter(packet, api_key="k", requester=lambda p, k: openrouter_response(),
                                           context=context)
    assert set(cli_meta["usage_record"]) == set(router_meta["usage_record"])
    assert usage.validate_record(cli_meta["usage_record"]) == []
    assert usage.validate_record(router_meta["usage_record"]) == []
    assert cli_meta["context_projection"] == router_meta["context_projection"] == "tabular"


# ---- the wide flag-off check cannot reach the network and is deterministic -----

WIRE = Path(__file__).resolve().parents[1] / "tools/eval/wire_identity.py"


def test_wire_identity_is_deterministic_stand_in_only_and_guards_the_network(tmp_path):
    import subprocess
    import sys

    archives = Path.home() / "mi-convergence-05/work/inputs"
    if not archives.is_dir():
        pytest.skip("retained archives not present")
    chosen = sorted(archives.glob("*_market-brief-run-OPEN_30M-*.zip"))[:2]
    for path in chosen:
        (tmp_path / "in").mkdir(exist_ok=True)
        (tmp_path / "in" / path.name).write_bytes(path.read_bytes())
    root = Path(__file__).resolve().parents[1]
    outs = []
    for name in ("a", "b"):
        target = tmp_path / f"{name}.json"
        done = subprocess.run([sys.executable, "-I", str(WIRE), str(root), str(tmp_path / "in"), str(target)],
                              capture_output=True, text=True, env={"PATH": "/usr/bin"}, timeout=300)
        assert done.returncode == 0, done.stderr
        outs.append(target.read_text())
    assert outs[0] == outs[1]
    records = json.loads(outs[0])
    assert records and all({"payload", "on_request", "context_rebuilt", "outcome"} <= set(r) for r in records.values())
    source = WIRE.read_text()
    assert "socket.socket.connect = _no_network" in source and "urllib.request.urlopen = _no_network" in source
    assert 'os.environ.pop("OPENROUTER_API_KEY"' in source and "only the stand-in requester" in source
