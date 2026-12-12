"""MI-CONVERGENCE-03 WP4: day sheet, usage accounting and the evaluation harness, all offline."""

import argparse
import hashlib
import importlib.util
import json
import zipfile

import pytest
from test_pipeline import fixture_packet, narrative

from market_brief import day_sheet, usage
from market_brief.context import analyst_context, edition_profile
from market_brief.evidence import ROOT


def load_harness():
    spec = importlib.util.spec_from_file_location("mi_eval_harness", ROOT / "tools/eval/harness.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_archive(directory, session, checkpoint, run_id, members, number=1):
    path = directory / f"{session}_market-brief-run-{checkpoint}-{number}_{number + 100}.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name, value in members.items():
            archive.writestr(f"{session}/{run_id}/{name}", json.dumps(value, indent=2))
        archive.writestr("latest-success.json", "{}")
    return path


def receipt_archive(directory, session, checkpoint, synthesis, outcome="published", number=1):
    path = directory / f"{session}_market-brief-receipt-{session}-{checkpoint}-{number}_{number + 7}.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(f"{session}-{checkpoint}-{number}.json", json.dumps(dict(
            checkpoint=checkpoint, session_date=session, outcome=outcome, metadata_run=f"run-{number}",
            synthesis=synthesis)))
    return path


# Usage accounting
def test_usage_aggregate_sums_billed_calls_and_skips_refresh_checkpoints(tmp_path):
    receipt_archive(tmp_path, "2026-12-01", "PREMARKET", dict(calls=1, prompt_tokens=30000, completion_tokens=2000,
                                                              cost=0.16, model="anthropic/claude-opus-5.5",
                                                              status="accepted"), number=1)
    receipt_archive(tmp_path, "2026-12-01", "OPEN_30M", dict(calls=1, prompt_tokens=None, completion_tokens=None,
                                                             cost=None, model="anthropic/claude-opus-5.5",
                                                             status="rejected"), outcome="synthesis_rejected", number=2)
    receipt_archive(tmp_path, "2026-12-02", "PREMARKET", dict(calls=1, prompt_tokens=31000, completion_tokens=2100,
                                                              cost=0.187, model="anthropic/claude-opus-5.5",
                                                              status="rejected"),
                    outcome="synthesis_rejected", number=3)
    receipt_archive(tmp_path, "2026-12-02", "HOURLY_1100", dict(calls=0), number=4)
    records = usage.read_receipts(tmp_path)
    assert [(r["session_date"], r["checkpoint"]) for r in records] == [
        ("2026-12-01", "OPEN_30M"), ("2026-12-01", "PREMARKET"), ("2026-12-02", "PREMARKET")]
    total = usage.aggregate(records)
    assert total["records"] == 3 and total["sessions"] == 2 and total["calls_with_usage"] == 2
    assert total["cost_usd"] == pytest.approx(0.347) and total["paid_but_rejected"] == dict(calls=1, cost_usd=0.187)
    assert total["cost_estimate_usd"] == pytest.approx((61000 * 4 + 4100 * 20) / 1e6, abs=1e-3)
    assert usage.aggregate(usage.read_receipts(tmp_path, through="2026-12-01"))["calls_with_usage"] == 1


def test_usage_cli_bytes_are_deterministic(tmp_path, capsys):
    receipt_archive(tmp_path, "2026-12-01", "PREMARKET", dict(calls=1, prompt_tokens=30000, completion_tokens=2000,
                                                              cost=0.16, model="m", status="accepted"))
    assert usage.main([str(tmp_path)]) == 0
    first = capsys.readouterr().out
    assert usage.main([str(tmp_path)]) == 0
    assert capsys.readouterr().out == first
    assert json.loads(first)["cost_usd"] == 0.16


def test_usage_record_without_a_price_gives_no_estimate():
    record = usage.usage_record(dict(resolved_model="unlisted/model", attempts=1, input_bytes=10,
                                     usage=dict(prompt_tokens=5, completion_tokens=1)))
    assert record["cost_estimate_usd"] is None and record["cost_basis"] == "unavailable"


# Day sheet
def session_archives(tmp_path):
    value = narrative()
    state = {"assessment": {"watches": [{"id": "watch-run-pre-1", "origin_run_id": "run-pre", "checkpoint": "PREMARKET",
                                         "hypothesis": "h", "confirmation": "c", "contradiction": "x",
                                         "horizon": {"declared": "SESSION"}, "evidence_refs": ["SPY-intraday"],
                                         "lifecycle": "active", "evaluability": "assessable",
                                         "assessments": [{"status": "new", "run_id": "run-pre"}]}]}}
    run_archive(tmp_path, "2026-12-01", "PREMARKET", "run-pre", {
        "metadata.json": dict(checkpoint="PREMARKET", run_id="run-pre", kind="synthesis", published=True,
                              target_time="2026-12-01T14:00:00+00:00", synthesis=dict(calls=1)),
        "narrative.json": value, "edition_state.json": state}, number=1)
    later = json.loads(json.dumps(state))
    later["assessment"]["watches"][0]["lifecycle"] = "expired"
    evidence = fixture_packet()
    run_archive(tmp_path, "2026-12-01", "CLOSE_1M", "run-close", {
        "metadata.json": dict(checkpoint="CLOSE_1M", run_id="run-close", kind="close", published=True,
                              interpretation=dict(run_id="run-pre"), synthesis=dict(calls=0),
                              continuity=dict(data_status=dict(status="PROVISIONAL_NEAR_CLOSE"))),
        "edition_state.json": later, "evidence.json": evidence}, number=2)
    run_archive(tmp_path, "2026-12-02", "PREMARKET", "run-other", {
        "metadata.json": dict(checkpoint="PREMARKET", run_id="run-other")}, number=3)


def test_day_sheet_reads_calls_watches_editions_and_ledger(tmp_path):
    session_archives(tmp_path)
    runs = day_sheet.session_archives(tmp_path, "2026-12-01")
    pre = runs[0]
    ledger = {pre["file"]: dict(file=pre["file"], admitted=True, reason=None, carried_from=None, sha256=pre["sha256"])}
    sheet = day_sheet.build_day_sheet(runs, "2026-12-01", ledger)
    assert [e["checkpoint"] for e in sheet["editions"]] == ["PREMARKET", "CLOSE_1M"]
    assert sheet["editions"][0]["ledger"] == dict(admitted=True, reason=None, carried_from=None,
                                                  archive_sha256_matches=True)
    assert sheet["editions"][1]["ledger"] is None and sheet["editions"][1]["interpretation_run_id"] == "run-pre"
    assert sheet["calls"][0]["status"] == "accepted"
    assert sheet["calls"][0]["banner"]["title"] == narrative()["banner"]["title"]
    assert [w["id"] for w in sheet["watches"]] == ["watch-run-pre-1"]
    assert sheet["watches"][0]["lifecycle"] == "expired" and sheet["watches"][0]["as_of_checkpoint"] == "CLOSE_1M"
    assert "OPEN_30M" in sheet["missing_checkpoints"]
    assert sheet["close"]["data_status"]["status"] == "PROVISIONAL_NEAR_CLOSE"
    assert pre["sha256"] == hashlib.sha256(pre_path_bytes(tmp_path, pre["file"])).hexdigest()


def pre_path_bytes(directory, name):
    return (directory / name).read_bytes()


def test_day_sheet_bytes_are_deterministic_and_markdown_renders(tmp_path, capsys):
    session_archives(tmp_path)
    assert day_sheet.main([str(tmp_path), "--session", "2026-12-01"]) == 0
    first = capsys.readouterr().out
    assert day_sheet.main([str(tmp_path), "--session", "2026-12-01"]) == 0
    assert capsys.readouterr().out == first
    assert json.loads(first)["schema"] == "mi-day-sheet/1"
    out = tmp_path / "sheet.md"
    assert day_sheet.main([str(tmp_path), "--session", "2026-12-01", "--format", "md", "--out", str(out)]) == 0
    assert out.read_text().startswith("# Day sheet 2026-12-01")
    assert day_sheet.main([str(tmp_path), "--session", "2026-11-30"]) == 2


# Evaluation harness
def synthesis_archive(directory, session="2026-09-08"):
    packet = fixture_packet()
    ctx = analyst_context(packet, edition_profile(packet["run"]["checkpoint"]))
    run_archive(directory, session, packet["run"]["checkpoint"], f"run-s-{session}", {
        "metadata.json": dict(checkpoint=packet["run"]["checkpoint"], run_id=f"run-s-{session}",
                              model=dict(input_bytes=12345)),
        "analyst_context.json": ctx, "evidence.json": packet, "narrative.json": narrative()})


def tree_digest(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(root.rglob("*")) if p.is_file()}


def test_harness_dry_run_is_deterministic_and_lossless(tmp_path):
    harness = load_harness()
    archives = tmp_path / "archives"
    archives.mkdir()
    synthesis_archive(archives)
    first = harness.build(archives, tmp_path / "a")
    harness.build(archives, tmp_path / "b")
    assert tree_digest(tmp_path / "a") == tree_digest(tmp_path / "b")
    assert first["requests"] == 1
    assert first["round_trip"] == dict(tabular_exact=1, depth_exact=1, projected_exact_after_hygiene=1, of=1)
    assert first["hygiene"]["other_values_changed"] == 0
    assert first["current_arm_recorded_outputs"]["accepted_now"] == 1
    assert first["spend_plan"]["calls"] == 1 and first["spend_plan"]["cap_usd"] == 10.0


def args(**values):
    return argparse.Namespace(**{"execute": False, "budget_usd": None, **values})


@pytest.mark.parametrize("given, message", [
    (dict(), "--execute"),
    (dict(execute=True), "--budget-usd"),
    (dict(execute=True, budget_usd=10.01), "at most 10"),
    (dict(execute=True, budget_usd=0), "greater than 0"),
    (dict(budget_usd=5), "--execute"),
])
def test_execute_refuses_without_every_guard(tmp_path, given, message):
    harness = load_harness()

    def requester(*_):
        raise AssertionError("no request may be sent")
    with pytest.raises(harness.Refused, match=message):
        harness.execute(tmp_path, args(**given), environ={"OPENROUTER_API_KEY": "k"}, requester=requester)


def test_execute_refuses_a_plan_over_budget_a_tampered_request_or_no_key(tmp_path):
    harness = load_harness()
    archives = tmp_path / "archives"
    archives.mkdir()
    synthesis_archive(archives)
    out = tmp_path / "out"
    harness.build(archives, out)

    def requester(*_):
        raise AssertionError("no request may be sent")
    with pytest.raises(harness.Refused, match="exceeds the budget"):
        harness.execute(out, args(execute=True, budget_usd=0.0001), environ={"OPENROUTER_API_KEY": "k"},
                        requester=requester)
    with pytest.raises(harness.Refused, match="OPENROUTER_API_KEY"):
        harness.execute(out, args(execute=True, budget_usd=10), environ={}, requester=requester)
    request = next((out / "requests").glob("*.tabular.json"))
    request.write_text(request.read_text() + " ")
    with pytest.raises(harness.Refused, match="no longer matches"):
        harness.execute(out, args(execute=True, budget_usd=10), environ={"OPENROUTER_API_KEY": "k"},
                        requester=requester)


def test_execute_cli_exits_nonzero_without_the_flag(tmp_path, capsys):
    harness = load_harness()
    assert harness.main(["execute", str(tmp_path), "--budget-usd", "5"]) == 3
    assert "refused" in capsys.readouterr().err


def test_blind_layout_hides_the_arm_deterministically():
    harness = load_harness()
    outputs = {"current": {"i1": narrative(), "i2": narrative()}, "projected": {"i1": narrative(), "i2": narrative()}}
    packet, key = harness.blind_layout(["i1", "i2"], outputs, "seed")
    again = harness.blind_layout(["i1", "i2"], outputs, "seed")
    assert (packet, key) == again
    assert all(set(entry) == {"item", "X", "Y"} for entry in packet)
    assert all({v["X"], v["Y"]} == {"current", "projected"} for v in key.values())
