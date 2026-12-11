"""MI-CONVERGENCE-03 WP1: durable private archive store (prepared, not activated).

The scheduled push, its coverage rule, failure visibility, retention sweep and credential handling are pinned in
test_archive_push.py (MI-ARCHIVE-PRODUCTION-01)."""

import importlib.util
import io
import json
import shutil
import subprocess
import zipfile

import pytest
from test_cadence import TUE, Day

from market_brief.evidence import ROOT

SPEC = importlib.util.spec_from_file_location("archive_store", ROOT / "scripts/archive_store/archive_store.py")
store_tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(store_tool)

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="git is required")


def artifact(tmp_path, name, members):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for member, value in members.items():
            archive.writestr(member, json.dumps(value))
    path = tmp_path / name
    path.write_bytes(buffer.getvalue())
    return path


@pytest.fixture
def artifacts(tmp_path):
    folder = tmp_path / "zips"
    folder.mkdir()
    run = "2026-12-09/live-premarket-140225-b800e9e3"
    artifact(folder, "2026-12-09_market-brief-run-PREMARKET-48318984096_16292207475.zip", {
        f"{run}/metadata.json": {"run_id": "live-premarket-140225-b800e9e3", "checkpoint": "PREMARKET"},
        f"{run}/evidence.json": {"run": {"session": {"date": "2026-12-09"}}}})
    artifact(folder, "2026-12-09_market-brief-continuity_16334691905.zip", {"bundle.json": {
        "updated_by_run": "live-close_1m-210232-97af19ec",
        "latest": {"origin": {"session_date": "2026-12-09", "checkpoint": "CLOSE_1M"}}}})
    artifact(folder, "2026-12-09_market-brief-receipt-2026-12-09-PREMARKET-48318984096_16294061321.zip",
             {"2026-12-09-PREMARKET-48318984096.json": {}})
    artifact(folder, "2026-12-09_market-brief-attempt-2026-12-09-PREMARKET_16292522638.zip",
             {"2026-12-09-PREMARKET.json": {"run_id": "live-premarket-140225-b800e9e3"}})
    return folder


def git(*args):
    subprocess.run(["git", *args], check=True, capture_output=True)


def test_ingest_classifies_and_verifies(tmp_path, artifacts):
    store = tmp_path / "store"
    zipped = sorted(artifacts.glob("*.zip"))
    manifest = tmp_path / "MANIFEST.jsonl"
    manifest.write_text("".join(json.dumps(dict(file=p.name, digest="sha256:" + store_tool.sha256_file(p))) + "\n"
                                for p in zipped))
    result = store_tool.ingest_artifacts(store, "b1", "test", [artifacts], [manifest])
    assert result == dict(files=4, rows_added=4, digest_checked=4, digest_mismatches=[])
    rows = {r["kind"]: r for _, _, r in store_tool.rows(store)}
    assert rows["run"]["session"] == "2026-12-09" and rows["run"]["checkpoint"] == "PREMARKET"
    assert rows["run"]["run_id"] == "48318984096" and rows["run"]["brief_run"] == "live-premarket-140225-b800e9e3"
    assert rows["continuity"]["checkpoint"] == "CLOSE_1M" and rows["continuity"]["session"] == "2026-12-09"
    assert rows["attempt"]["brief_run"] == "live-premarket-140225-b800e9e3"
    assert rows["receipt"]["session"] == "2026-12-09"
    # Idempotent: a second ingest of the same bytes adds nothing.
    assert store_tool.ingest_artifacts(store, "b2", "test", [artifacts])["rows_added"] == 0
    assert store_tool.verify(store)["ok"]


def test_a_github_digest_mismatch_is_reported(tmp_path, artifacts):
    manifest = tmp_path / "MANIFEST.jsonl"
    name = sorted(artifacts.glob("*.zip"))[0].name
    manifest.write_text(json.dumps(dict(file=name, digest="sha256:" + "0" * 64)) + "\n")
    result = store_tool.ingest_artifacts(tmp_path / "store", "b1", "test", [artifacts], [manifest])
    assert result["digest_mismatches"] == [name]


def test_push_clone_verify_restore_and_tamper(tmp_path, artifacts):
    store = tmp_path / "store"
    store_tool.ingest_artifacts(store, "b1", "test", [artifacts])
    remote = tmp_path / "archive.git"
    git("init", "--quiet", "--bare", "--initial-branch=main", str(remote))
    pushed = store_tool.push(store, str(remote), tmp_path / "work", "Archive")
    assert pushed["pushed"] and pushed["objects_copied"] == 4
    assert not store_tool.push(store, str(remote), tmp_path / "work2", "Archive")["pushed"]
    clone = tmp_path / "clone"
    git("clone", "--quiet", str(remote), str(clone))
    assert store_tool.verify(clone)["ok"]
    restored = tmp_path / "restored"
    assert store_tool.restore(clone, restored) == dict(ok=True, restored=4, problems=[])
    for original in artifacts.glob("*.zip"):
        assert (restored / "artifacts" / original.name).read_bytes() == original.read_bytes()
    # A flipped byte and a missing object are both detected, by verify and by restore.
    objects = sorted((clone / "objects").glob("*/*"))
    data = bytearray(objects[0].read_bytes())
    data[len(data) // 2] ^= 1
    objects[0].write_bytes(bytes(data))
    objects[1].unlink()
    report = store_tool.verify(clone)
    assert not report["ok"] and len(report["problems"]) == 2
    again = store_tool.restore(clone, tmp_path / "restored-2")
    assert not again["ok"] and again["restored"] == 2
    # A tampered store is never pushed.
    target = tmp_path / "target.git"
    git("init", "--quiet", "--bare", "--initial-branch=main", str(target))
    with pytest.raises(SystemExit, match="refusing to push"):
        store_tool.push(clone, str(target), tmp_path / "work3", "Archive")


def test_a_path_recorded_with_two_contents_fails_verify(tmp_path, artifacts):
    store = tmp_path / "store"
    store_tool.ingest_artifacts(store, "b1", "test", [artifacts])
    row = next(r for _, _, r in store_tool.rows(store))
    other = store_tool.put(store, b"other bytes")
    (store / "manifests" / "b2.jsonl").write_text(json.dumps(dict(row, sha256=other, size=11)) + "\n")
    report = store_tool.verify(store)
    assert not report["ok"] and "two different contents" in report["problems"][0]


def test_ingest_run_pushes_only_an_eligible_run(tmp_path, monkeypatch):
    day = Day(monkeypatch, tmp_path / "root")
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False, fail_synthesis=True) != 0
    runs = tmp_path / "root" / "runs"
    skipped = store_tool.ingest_run(tmp_path / "s1", "r1", runs, require_eligible=True)
    assert skipped["eligible"] is False
    assert all(r["kind"] == "attempt-record" for _, _, r in store_tool.rows(tmp_path / "s1"))
    shutil.rmtree(runs)
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    result = store_tool.ingest_run(tmp_path / "s2", "r2", runs, runs / "continuity/bundle.json", "123",
                                   require_eligible=True)
    assert result["prefix"] == f"runs/{TUE}/PREMARKET/123" and result["eligible"] is True
    paths = {r["path"] for _, _, r in store_tool.rows(tmp_path / "s2")}
    folder = day.folder("PREMARKET").name
    # Whatever the run folder holds is taken as it is: a v1 archive today, a v2 archive once that change lands.
    for member in sorted(p.name for p in day.folder("PREMARKET").iterdir() if p.is_file()):
        assert f"runs/{TUE}/PREMARKET/123/runs/{TUE}/{folder}/{member}" in paths
    assert {"metadata.json", "evidence.json"} <= {p.name for p in day.folder("PREMARKET").iterdir()}
    assert f"runs/{TUE}/PREMARKET/123/continuity/bundle.json" in paths
    assert store_tool.verify(tmp_path / "s2")["ok"]
