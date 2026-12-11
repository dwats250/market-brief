"""MI-CONVERGENCE-05 WP3a: usage accounting (schema, validator, unrecorded processes, the stricter execute guard), the
depth arm of the evaluation plan, the day sheet's edition identity, and the session-basis wording of the analyst
context. Offline: no model call, no network."""

import argparse
import importlib.util
import json
import re
import zipfile
from pathlib import Path

import pytest
from test_continuity import OPEN_30M_TUE, PREMARKET_TUE, run_packet
from test_mi_conv_03_wp4_review_inputs import (
    receipt_archive,
    run_archive,
    session_archives,
    synthesis_archive,
)
from test_pipeline import narrative

from market_brief import day_sheet, editorial, experiments, usage
from market_brief.context import analyst_context, edition_profile
from market_brief.evidence import ROOT

INPUTS = Path.home() / "mi-convergence-05/work/inputs"


@pytest.fixture
def analysis_flags(monkeypatch, tmp_path):
    def turn_on(**values):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps(dict(version="v1", flags={}, analysis=values)))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return turn_on


def load_harness():
    spec = importlib.util.spec_from_file_location("mi_eval_harness_wp3a", ROOT / "tools/eval/harness.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# ---- the usage record: schema document, validator -----

MODEL = dict(resolved_model="anthropic/claude-opus-5.5", route="openrouter", attempts=1, input_bytes=40000,
             requested_at="2026-12-10T14:01:00+00:00", response_id="gen-1", finish_reason="stop",
             usage=dict(prompt_tokens=30000, completion_tokens=2000, cost=0.16,
                        prompt_tokens_details=dict(cached_tokens=0, cache_write_tokens=0)))


def good_record():
    return usage.usage_record(MODEL, session_date="2026-12-10", checkpoint="OPEN_30M", run_id="run-1",
                              system_bytes=11000)


def test_the_schema_document_names_every_field_and_the_version():
    document = (ROOT / "docs/inference-usage.md").read_text()
    assert usage.USAGE_SCHEMA in document
    for field in [*usage.USAGE_FIELDS, *usage.RECEIPT_FIELDS]:
        assert f"`{field}`" in document, field
    assert "market-review" in document and "unrecorded" in document


def test_real_records_conform_to_the_schema():
    assert usage.validate_record(good_record()) == []
    envelope = dict(usage=dict(input_tokens=10, cache_creation_input_tokens=0, cache_read_input_tokens=5,
                               output_tokens=7), total_cost_usd=0.01)
    record = usage.cli_usage_record(envelope, "sonnet", ["claude-test"], "2026-12-10", "PREMARKET", "run-2", 100, 200)
    assert usage.validate_record(record) == [] and record["prompt_tokens"] == 15 and record["model"] == "claude-test"
    estimated = usage.cli_usage_record({}, "sonnet", None, "2026-12-10", "PREMARKET", "run-2", 100, 200)
    assert usage.validate_record(estimated) == [] and estimated["usage_status"] == "estimated"
    assert estimated["prompt_tokens_estimate"] == 150
    unavailable = usage.cli_usage_record({}, "sonnet", None, "2026-12-10", "PREMARKET", "run-2")
    assert usage.validate_record(unavailable) == [] and unavailable["usage_status"] == "unavailable"
    assert "request size" in unavailable["usage_reason"]
    review = dict(good_record(), process="market-review")
    assert usage.validate_record(review) == []


@pytest.mark.parametrize("change, problem", [
    (dict(schema="mi-inference-usage/2"), "schema"),
    (dict(process=""), "process"),
    (dict(session_date="12/10/2026"), "session_date"),
    (dict(prompt_tokens=-1), "prompt_tokens"),
    (dict(prompt_tokens=1.5), "prompt_tokens"),
    (dict(prompt_tokens=True), "prompt_tokens"),
    (dict(cost_usd=float("nan")), "cost_usd"),
    (dict(cost_usd=-0.1), "cost_usd"),
    (dict(cost_basis="guess"), "cost_basis"),
    (dict(usage_status="measured", completion_tokens=None), "measured needs"),
    (dict(usage_status="estimated"), "estimated needs"),
    (dict(usage_status="unavailable"), "unavailable cannot carry"),
    (dict(cost_basis="billed", cost_usd=None), "billed needs"),
    (dict(cost_basis="estimate"), "estimate needs"),
    (dict(request_bytes=dict(system=1)), "request_bytes"),
    (dict(context_projection="zip"), "context_projection"),
    (dict(extra=1), "not a field"),
])
def test_the_validator_names_each_problem(change, problem):
    problems = usage.validate_record(dict(good_record(), **change))
    assert problems and any(problem in p for p in problems), problems


def test_the_validator_needs_every_field_and_an_object():
    record = good_record()
    del record["cost_basis"]
    assert usage.validate_record(record) == ["cost_basis: missing"]
    assert usage.validate_record([]) == ["record is not an object"]
    assert usage.validate_record(dict(good_record(), usage_status="estimated", prompt_tokens=None,
                                      completion_tokens=None, prompt_tokens_estimate=5, usage_reason=None)) == [
        "usage_status estimated must state usage_reason"]


def test_receipt_records_validate_and_say_how_their_tokens_are_known(tmp_path):
    receipt_archive(tmp_path, "2026-12-01", "PREMARKET", dict(calls=1, prompt_tokens=30000, completion_tokens=2000,
                                                              cost=0.16, model="m", status="accepted"), number=1)
    receipt_archive(tmp_path, "2026-12-01", "OPEN_30M", dict(calls=1, prompt_tokens=None, completion_tokens=None,
                                                             cost=None, model="m", status="rejected"),
                    outcome="synthesis_rejected", number=2)
    records = usage.read_receipts(tmp_path)
    assert [usage.validate_record(r) for r in records] == [[], []]
    assert [r["usage_status"] for r in records] == ["unavailable", "measured"]
    assert "receipt" in records[0]["usage_reason"]


# ---- B-19: a process with no records is unrecorded, not zero -----

def test_aggregate_reports_market_review_as_unrecorded_not_zero():
    total = usage.aggregate([good_record()])
    review = total["processes"]["market-review"]
    assert review["status"] == "unrecorded" and review["records"] == 0 and "not zero" in review["note"]
    assert "cost_usd" not in review
    assert total["processes"]["market-brief.synthesis"]["status"] == "recorded"
    assert usage.aggregate([])["processes"]["market-brief.synthesis"]["status"] == "unrecorded"


def test_aggregate_reports_market_review_once_it_writes_records():
    review = dict(good_record(), process="market-review", checkpoint=None, run_id="daily-2026-12-10")
    total = usage.aggregate([good_record(), review])
    assert total["processes"]["market-review"]["status"] == "recorded"
    assert total["processes"]["market-review"]["billed_calls"] == 1
    assert usage.aggregate([review], expected=())["processes"].keys() == {"market-review"}


def test_the_aggregate_bytes_are_deterministic_and_flag_record_problems(tmp_path, capsys):
    receipt_archive(tmp_path, "2026-12-01", "PREMARKET", dict(calls=1, prompt_tokens=30000, completion_tokens=2000,
                                                              cost=0.16, model="m", status="accepted"))
    assert usage.main([str(tmp_path)]) == 0
    first = capsys.readouterr().out
    assert usage.main([str(tmp_path)]) == 0
    assert capsys.readouterr().out == first and json.loads(first)["record_problems"] == {}


@pytest.mark.skipif(not INPUTS.is_dir(), reason="retained archives not present")
def test_the_retained_receipts_still_reproduce_the_recorded_totals():
    earlier = usage.aggregate(usage.read_receipts(INPUTS, through="2026-12-02"))
    assert (earlier["billed_calls"], earlier["cost_usd"], earlier["sessions"]) == (60, 9.887, 32)
    assert earlier["cost_estimate_usd"] == 9.887 and earlier["paid_but_rejected"] == dict(calls=5, cost_usd=0.844)
    later = usage.read_receipts(INPUTS, through="2026-12-10")
    assert all(usage.validate_record(r) == [] for r in later)
    total = usage.aggregate(later)
    assert total["billed_calls"] >= 72 and total["last_session"] == "2026-12-10"
    assert total["processes"]["market-review"]["status"] == "unrecorded"


# ---- B-17: the execute guard is the worst-case one -----

def args(**values):
    return argparse.Namespace(**{"execute": False, "budget_usd": None, **values})


def built(tmp_path):
    harness = load_harness()
    archives = tmp_path / "archives"
    archives.mkdir()
    synthesis_archive(archives)
    out = tmp_path / "out"
    harness.build(archives, out)
    return harness, out


def test_the_guard_compares_the_worst_case_not_the_expected_spend(tmp_path):
    harness, out = built(tmp_path)
    plan = json.loads((out / "manifest.json").read_text())["plan"]
    assert plan["expected_usd"] < plan["worst_case_usd"]
    budget = round((plan["expected_usd"] + plan["worst_case_usd"]) / 2, 3)  # above expected, below worst
    assert plan["expected_usd"] < budget < plan["worst_case_usd"]

    def requester(*_):
        raise AssertionError("no request may be sent")
    with pytest.raises(harness.Refused, match="worst-case spend"):
        harness.execute(out, args(execute=True, budget_usd=budget), environ={"OPENROUTER_API_KEY": "k"},
                        requester=requester)


def test_a_budget_that_covers_the_worst_case_sends_and_a_larger_plan_runs_in_parts(tmp_path):
    harness, out = built(tmp_path)
    plan = json.loads((out / "manifest.json").read_text())["plan"]
    sent = []

    def requester(payload, key):
        sent.append(payload)
        return {"usage": {"cost": 0.05}}
    spent = harness.execute(out, args(execute=True, budget_usd=plan["worst_case_usd"] + 0.01),
                            environ={"OPENROUTER_API_KEY": "k"}, requester=requester)
    assert len(sent) == 1 and spent == pytest.approx(0.05)
    assert (out / "outputs/responses.tabular.json").is_file()
    assert sent[0]["messages"][0]["content"] == (out / "system.txt").read_text()


def test_max_calls_selects_the_first_requests_and_the_message_says_how_many_fit(tmp_path):
    harness = load_harness()
    archives = tmp_path / "archives"
    archives.mkdir()
    for day in ("2026-12-01", "2026-12-02", "2026-12-03"):
        synthesis_archive(archives, day)
    out = tmp_path / "out"
    harness.build(archives, out)
    one = harness.arm_plan(json.loads("[" + ",".join((out / "pairs.jsonl").read_text().splitlines()) + "]"),
                           "tabular")["worst_case_per_call_usd"]
    sent = []

    def requester(payload, key):
        sent.append(payload)
        return {"usage": {"cost": 0.01}}
    with pytest.raises(harness.Refused, match=r"3 tabular calls exceeds the budget.*--max-calls 2"):
        harness.execute(out, args(execute=True, budget_usd=one * 2.5), environ={"OPENROUTER_API_KEY": "k"},
                        requester=requester)
    assert not sent
    harness.execute(out, args(execute=True, budget_usd=one * 2.5, max_calls=2), environ={"OPENROUTER_API_KEY": "k"},
                    requester=requester)
    assert len(sent) == 2
    with pytest.raises(harness.Refused, match="--max-calls"):
        harness.execute(out, args(execute=True, budget_usd=5, max_calls=0), environ={"OPENROUTER_API_KEY": "k"},
                        requester=requester)


# ---- the depth arm of the dry-run plan -----

def test_the_dry_run_plans_a_depth_arm_with_its_own_system_prompt_sizes_and_worst_case(tmp_path):
    harness, out = built(tmp_path)
    summary = json.loads((out / "summary.json").read_text())
    arms = summary["spend_plan"]["arms"]
    assert set(arms) == {"tabular", "depth", "projected"} and summary["spend_plan"]["default_arms"] == [
        "tabular", "depth"]
    assert arms["depth"]["worst_case_per_call_usd"] > arms["tabular"]["worst_case_per_call_usd"]
    assert arms["depth"]["headroom_bytes_min"] < arms["tabular"]["headroom_bytes_min"]
    assert summary["round_trip"]["depth_exact"] == summary["round_trip"]["of"] == 1
    assert summary["depth_added_bytes_over_tabular"]["median"] > 0 and summary["over_the_limit"]["depth"] == []
    system = (out / "system.txt").read_text()
    assert (out / "system.depth.txt").read_text().startswith(system.rstrip("\n"))
    assert (out / "system.depth.txt").read_text().endswith((ROOT / "prompts/synthesis-depth.md").read_text())
    depth_request = json.loads(next((out / "requests").glob("*.depth.json")).read_text())
    assert "depth" in depth_request["output_schema"]["properties"]
    manifest = json.loads((out / "manifest.json").read_text())["requests"]
    assert any(name.endswith(".depth.json") for name in manifest) and "system.depth.txt" in manifest


def test_executing_the_depth_arm_sends_the_depth_system_prompt_and_schema(tmp_path):
    harness, out = built(tmp_path)
    sent = []

    def requester(payload, key):
        sent.append(payload)
        return {"usage": {"cost": 0.01}}
    harness.execute(out, args(execute=True, budget_usd=10, arm="depth"), environ={"OPENROUTER_API_KEY": "k"},
                    requester=requester)
    assert sent[0]["messages"][0]["content"] == (out / "system.depth.txt").read_text()
    assert "depth" in sent[0]["response_format"]["json_schema"]["schema"]["properties"]
    assert (out / "outputs/responses.depth.json").is_file()
    with pytest.raises(harness.Refused, match="--arm"):
        harness.execute(out, args(execute=True, budget_usd=10, arm="current"),
                        environ={"OPENROUTER_API_KEY": "k"}, requester=requester)


def test_the_depth_arm_is_scored_against_the_depth_contract(tmp_path):
    harness = load_harness()
    from test_pipeline import fixture_packet
    packet = fixture_packet()
    context = analyst_context(packet, edition_profile(packet["run"]["checkpoint"]))
    assert harness.score(narrative(), packet, context, set())["accepted"] is True
    assert harness.score(narrative(), packet, context, set(), depth=True)["accepted"] is False


# ---- B-18: the day sheet names each edition -----

def test_the_day_sheet_adds_the_edition_id_route_and_ledger_checks(tmp_path):
    session_archives(tmp_path)
    runs = day_sheet.session_archives(tmp_path, "2026-12-01")
    pre = runs[0]
    ledger = {pre["file"]: dict(file=pre["file"], admitted=True, reason=None, carried_from=None,
                                sha256=pre["sha256"], edition="analysis", run_id="run-pre", session="2026-12-01",
                                checkpoint="PREMARKET", interpretation_hash="abc")}
    sheet = day_sheet.build_day_sheet(runs, "2026-12-01", ledger)
    first, close = sheet["editions"]
    assert (first["edition_id"], first["route"], first["edition_kind"]) == (
        "2026-12-01-premarket", "editions/2026-12-01-premarket/", "analysis")
    assert first["ledger_run_id_matches"] is True and first["ledger_interpretation_hash"] == "abc"
    assert first["archive"]["file"] == pre["file"] and first["archive"]["sha256"] == pre["sha256"]
    assert close["edition_id"] == "2026-12-01-close-1m" and close["route"] is None and close["edition_kind"] is None
    # the keys the earlier sheet had are all still there
    assert {"checkpoint", "run_id", "kind", "target_time", "published", "validation", "coverage", "synthesis",
            "interpretation_run_id", "archive", "ledger"} <= set(first)
    refused = dict(ledger[pre["file"]], admitted=False, run_id="other")
    sheet = day_sheet.build_day_sheet(runs, "2026-12-01", {pre["file"]: refused})
    assert sheet["editions"][0]["route"] is None and sheet["editions"][0]["ledger_run_id_matches"] is False
    assert "editions/2026-12-01-premarket/ (analysis)" in day_sheet.render_markdown(
        day_sheet.build_day_sheet(runs, "2026-12-01", ledger))


def test_the_version_2_ledger_header_line_is_skipped(tmp_path):
    session_archives(tmp_path)
    pre = day_sheet.session_archives(tmp_path, "2026-12-01")[0]
    path = tmp_path / "editions.jsonl"
    path.write_text(json.dumps(dict(schema="amon-edition-ledger/2", archives_offered=1)) + "\n"
                    + json.dumps(dict(file=pre["file"], sha256=pre["sha256"], admitted=True)) + "\n")
    assert list(day_sheet.read_ledger(path)) == [pre["file"]]
    first = day_sheet.dumps(day_sheet.build_day_sheet(day_sheet.session_archives(tmp_path, "2026-12-01"),
                                                      "2026-12-01", day_sheet.read_ledger(path)))
    again = day_sheet.dumps(day_sheet.build_day_sheet(day_sheet.session_archives(tmp_path, "2026-12-01"),
                                                      "2026-12-01", day_sheet.read_ledger(path)))
    assert first == again


@pytest.mark.skipif(not INPUTS.is_dir(), reason="retained archives not present")
def test_the_retained_day_sheet_is_deterministic_and_ledger_checked(tmp_path):
    from market_brief import amon_ledger
    ledger = tmp_path / "editions.jsonl"
    amon_ledger.generate(INPUTS, ledger, tmp_path / "records.json")
    runs = day_sheet.session_archives(INPUTS, "2026-12-10")
    rows = day_sheet.read_ledger(ledger)
    one = day_sheet.dumps(day_sheet.build_day_sheet(runs, "2026-12-10", rows))
    assert one == day_sheet.dumps(day_sheet.build_day_sheet(runs, "2026-12-10", rows))
    sheet = json.loads(one)
    assert len(sheet["editions"]) >= 9
    assert all(e["ledger_run_id_matches"] and e["ledger"]["archive_sha256_matches"] for e in sheet["editions"])
    assert all(re.fullmatch(r"2026-12-10-[a-z0-9-]+", e["edition_id"]) for e in sheet["editions"])


# ---- B-3: the analyst context names the session basis -----

def test_basis_word_names_the_stage_and_nothing_else():
    from test_session_relative_label import row
    assert editorial.basis_word(row("09:00:00")) == "premarket return"
    assert editorial.basis_word(row("15:00:00")) == "session return"
    assert editorial.basis_word(row("06:00:00")) == "overnight return"
    assert editorial.basis_word(row("20:30:00", "UNAVAILABLE")) == "after-hours return"
    for bad in (dict(frequency="daily"), dict(metric="daily return"), dict(observed_at="x"), dict(observed_at=None)):
        assert editorial.basis_word(dict(row("15:00:00"), **bad)) is None


def metrics(context, ident):
    return [r["metric"] for g in context["catalog"] for r in g["rows"] if r["id"] == ident]


def test_flag_off_the_context_is_unchanged_and_flag_on_a_regular_session_print_says_so(analysis_flags):
    packet = run_packet(OPEN_30M_TUE, "x", checkpoint="OPEN_30M")
    off = analyst_context(packet, edition_profile("OPEN_30M"))
    assert metrics(off, "SPY-intraday") == ["premarket return"]  # the mislabel B-3 describes, as it was
    analysis_flags(session_basis_labels=True)
    on = analyst_context(packet, edition_profile("OPEN_30M"))
    assert metrics(on, "SPY-intraday") == ["session return"]
    assert "session return" in on["baselines"] and "premarket return" not in on["baselines"]
    row_off = next(r for g in off["catalog"] for r in g["rows"] if r["id"] == "SPY-intraday")
    row_on = next(r for g in on["catalog"] for r in g["rows"] if r["id"] == "SPY-intraday")
    assert {k: v for k, v in row_off.items() if k != "metric"} == {k: v for k, v in row_on.items() if k != "metric"}
    # only the label differs: the rest of the context is the same
    strip = lambda c: dict(c, catalog=None, baselines=None)  # noqa: E731
    assert strip(off) == strip(on)


def test_a_true_premarket_print_stays_premarket_with_the_flag_on(analysis_flags):
    analysis_flags(session_basis_labels=True)
    packet = run_packet(PREMARKET_TUE, "x")
    assert metrics(analyst_context(packet, edition_profile("PREMARKET")), "SPY-intraday") == ["premarket return"]


def test_flag_off_reads_off_whatever_the_file_lists(analysis_flags):
    analysis_flags(session_basis_labels="true", depth_fields=1)
    assert not experiments.analysis_enabled("session_basis_labels")
    assert not experiments.analysis_enabled("depth_fields")
    assert zipfile and run_archive  # imported fixtures stay referenced


def test_the_validate_command_checks_a_usage_jsonl(tmp_path, capsys):
    path = tmp_path / "usage.jsonl"
    review = dict(good_record(), process="market-review", checkpoint=None)
    path.write_text(json.dumps(review) + "\n" + json.dumps(dict(review, prompt_tokens=-3)) + "\nnot json\n")
    assert usage.main(["--validate", str(path)]) == 1
    err = capsys.readouterr().err
    assert "line 2: prompt_tokens" in err and "line 3: not JSON" in err and "line 1:" not in err
    path.write_text(json.dumps(review) + "\n")
    assert usage.main(["--validate", str(path)]) == 0


def test_the_worst_case_prices_prompts_below_the_lowest_measured_bytes_per_token(tmp_path):
    """B-17 follow-up: 34 of 53 retained calls ran below 2.0 bytes per token (lowest 1.961), so a worst case at 2.0 was
    not an upper bound. The worst case now uses 1.9, and the expected spend keeps the median ratio."""
    harness = load_harness()
    assert harness.WORST_BYTES_PER_PROMPT_TOKEN < 1.961 < harness.BYTES_PER_PROMPT_TOKEN == 2.0
    user, system = 50000, 11000
    measured_worst = (user + system) / 1.961 * harness.USD_PER_PROMPT_TOKEN + (
        harness.MAX_OUTPUT_TOKENS * harness.USD_PER_COMPLETION_TOKEN)
    assert harness.worst_case_usd(user, system) >= measured_worst
    assert "1.9 per token" in harness.spend_plan([dict(
        item="x", system_bytes=system, depth_system_bytes=system, tabular_user_bytes=user, depth_user_bytes=user,
        projected_user_bytes=user)])["basis"]
