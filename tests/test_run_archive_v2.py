"""Run archive v2 (interpretation_record.json, glance.json, archive_schema) on current main.

The first block drives the real CLI through a production day with no provider; the second compares the whole
file tree of a run with and without the archive step, so that anything a reader, a receipt or a scheduler consumes is
shown unchanged. Production archives are never committed: the retained-archive compatibility check reads them from
MB_ARCHIVE_ZIPS (a directory of downloaded run-archive zips) and is skipped without it."""

import json
import os
import re
import types
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from test_cadence import TUE, Day
from test_data_only_recovery import at, env, rejecting
from test_glance import snap

from market_brief import cli, glance, run_archive
from market_brief.continuity import admit_interpretation
from market_brief.receipts import build_receipt
from market_brief.render import render


@pytest.fixture
def day(monkeypatch, tmp_path):
    return Day(monkeypatch, tmp_path)


def proxies(monkeypatch, when):
    monkeypatch.setattr(glance.resolve, "__defaults__", (
        lambda codes: {c: snap(101.0 if c != "EWG" else 98.5, when=when) for c in codes},
        lambda: when + timedelta(seconds=12)))


def read(folder, name):
    return json.loads((folder / name).read_text())


def test_a_synthesis_archive_is_v2_and_its_record_passes_the_strict_gate(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    folder = day.folder("PREMARKET")
    meta = day.metadata("PREMARKET")
    assert meta["archive_schema"] == "mb-run-archive/2"
    assert meta["archive_members"] == ["glance.json", "interpretation_record.json"]
    record = read(folder, "interpretation_record.json")
    # Exactly the object production stores in the continuity bundle.
    assert record == day.bundle()["interpretation"]
    # A later refresh of the same session admits it under the unchanged strict check.
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:31:10+00:00"))
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M") == 0
    refresh = read(day.folder("OPEN_1M"), "evidence.json")
    admitted, reason = admit_interpretation({"interpretation": record}, refresh)
    assert reason == "" and admitted == record


def test_a_refresh_archive_carries_the_record_it_rendered(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:31:10+00:00"))
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M") == 0
    folder = day.folder("OPEN_1M")
    meta = day.metadata("OPEN_1M")
    record = read(folder, "interpretation_record.json")
    assert meta["archive_schema"] == run_archive.ARCHIVE_SCHEMA
    assert record["content_hash"] == meta["interpretation"]["content_hash"]
    admitted, reason = admit_interpretation({"interpretation": record}, read(folder, "evidence.json"))
    assert reason == "" and admitted == record


def test_glance_json_matches_the_rendered_glance(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T14:00:50+00:00"))
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M") == 0
    folder = day.folder("OPEN_30M")
    snapshot = read(folder, "glance.json")
    page = (folder / "brief.html").read_text()
    assert snapshot["schema"] == "mb-glance/1" and snapshot["status"] == "ok" and snapshot["shown"] is True
    assert snapshot["unit"] == "%" and snapshot["as_of"] == f"{TUE}T14:00:50Z"
    assert [o["code"] for o in snapshot["observations"]] == list(glance.CODES)
    assert all(o["unit"] == "%" and o["observed_at"] == snapshot["as_of"] for o in snapshot["observations"])
    # Every value on the page is the stored value, and the stored view re-renders the page byte for byte.
    for row in snapshot["observations"]:
        assert f"{row['code']} {glance.signed(row['change_pct'])}" in page
    assert snapshot["view"] == glance.view(snapshot["record"])
    packet = read(folder, "evidence.json")
    narrative = read(folder, "narrative.json")
    context = read(folder, "analyst_context.json")
    interpretation = read(folder, "interpretation_record.json")
    markdown, html = render(packet, narrative, context, interpretation=interpretation, glance=snapshot["view"],
                            repairs=day.metadata("OPEN_30M").get("repairs"))
    assert html == page
    # The glance stays out of evidence and context, as before.
    for name in ("evidence.json", "analyst_context.json"):
        assert "EWY" not in (folder / name).read_text()


def test_no_glance_is_recorded_truthfully(day, monkeypatch):
    monkeypatch.delenv("APCA_API_KEY_ID", raising=False)
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    snapshot = read(day.folder("PREMARKET"), "glance.json")
    assert snapshot["status"] == "not_collected" and snapshot["shown"] is False and snapshot["observations"] == []
    assert "Global equity proxies" not in day.page("PREMARKET")


def test_a_rejected_run_writes_no_interpretation_record(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False, fail_synthesis=True) != 0
    folder = day.folder("PREMARKET")
    meta = day.metadata("PREMARKET")
    assert meta["validation"] == "FAILED"
    assert meta["archive_members"] == ["glance.json"]
    assert not (folder / "interpretation_record.json").exists()
    assert run_archive.read(folder)[1] is None


def test_an_archive_failure_never_fails_the_run(day, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("disk full")
    monkeypatch.setattr(run_archive, "_write", broken)
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    meta = day.metadata("PREMARKET")
    assert "archive_schema" not in meta and meta["archive_error"] == "OSError: disk full"
    assert meta["validation"] == "PASS"
    assert run_archive.read(day.folder("PREMARKET")) == ("mb-run-archive/1", None, None)


def test_a_v1_archive_reads_as_v1(tmp_path):
    (tmp_path / "metadata.json").write_text(json.dumps({"validation": "PASS"}))
    assert run_archive.read(tmp_path) == ("mb-run-archive/1", None, None)


def test_a_half_written_archive_leaves_no_v2_member_behind(day, monkeypatch):
    real = run_archive._write

    def second_write_fails(path, value):
        if path.name == run_archive.GLANCE_FILE:
            raise OSError("disk full")
        real(path, value)
    monkeypatch.setattr(run_archive, "_write", second_write_fails)
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    folder = day.folder("PREMARKET")
    assert day.metadata("PREMARKET")["archive_error"] == "OSError: disk full"
    assert not (folder / run_archive.INTERPRETATION_FILE).exists() and not (folder / run_archive.GLANCE_FILE).exists()


# --- the current data-only path: marked and readable, no interpretation record --------------------------------


def test_data_only_runs_are_marked_and_readable_without_an_interpretation_record(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    rejecting(day)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    for checkpoint, validation in (("PREMARKET", "FAILED"), ("OPEN_1M", "NOT_APPLICABLE")):
        folder, meta = day.folder(checkpoint), day.metadata(checkpoint)
        assert meta["publication"] == "DATA_ONLY" and meta["validation"] == validation
        assert meta["archive_schema"] == "mb-run-archive/2" and meta["archive_members"] == ["glance.json"]
        assert not (folder / "interpretation_record.json").exists()
        schema, record, snapshot = run_archive.read(folder)
        assert schema == "mb-run-archive/2" and record is None and snapshot["schema"] == "mb-glance/1"
        assert snapshot["shown"] is ("proof glance" in (folder / "brief.html").read_text())


def test_a_degraded_refresh_carries_the_record_it_rendered(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", intraday=False) == 0
    rejecting(day)
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    folder, meta = day.folder("OPEN_30M"), day.metadata("OPEN_30M")
    assert meta["validation"] == "DEGRADED" and meta["archive_schema"] == "mb-run-archive/2"
    record = read(folder, "interpretation_record.json")
    assert record == day.bundle()["interpretation"] and record["origin"]["checkpoint"] == "PREMARKET"


# --- public output, receipts and attempts are byte-identical with and without the archive --------------------------


def deterministic(monkeypatch):
    """Run folders carry a random suffix and publishing a temp name; a counter makes whole trees comparable."""
    counter = iter(range(10 ** 6))
    monkeypatch.setattr(cli, "uuid", types.SimpleNamespace(uuid4=lambda: types.SimpleNamespace(
        hex=f"{next(counter):032x}")))
    real_update, real_publish, real_main = cli.update_latest, cli.publish_latest, cli.main

    def main(argv):  # Day.run stubs the publish files out; the comparison wants the real ones
        cli.update_latest, cli.publish_latest = real_update, real_publish
        return real_main(argv)
    monkeypatch.setattr(cli, "main", main)


def accepted_day(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", intraday=False) == 0
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    rejecting(day)
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    assert day.run(f"{TUE}T15:01:00+00:00", "HOURLY_1100", command="schedule") == 0
    return ["PREMARKET", "OPEN_1M", "OPEN_30M", "HOURLY_1100"]


def data_only_day(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    rejecting(day)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    return ["PREMARKET", "OPEN_1M"]


def failed_day(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", fail_synthesis=True) == 2
    return ["PREMARKET"]


V2_MEMBERS = {run_archive.INTERPRETATION_FILE, run_archive.GLANCE_FILE}


def tree(root, checkpoints):
    """Every file of the run root as bytes (metadata without the archive keys), plus each checkpoint's receipt."""
    files, added = {}, set()
    for path in sorted(Path(root).rglob("*")):
        if not path.is_file():
            continue
        rel, data = path.relative_to(root).as_posix(), path.read_bytes()
        if path.name in V2_MEMBERS and path.parent.parent.parent.name == "runs":
            added.add(rel)
            continue
        if path.name == "metadata.json":
            meta = json.loads(data)
            for key in ("archive_schema", "archive_members", "archive_error"):
                meta.pop(key, None)
            data = json.dumps(meta, indent=2).encode()
        files[rel] = data
    receipts = {cp: json.dumps(build_receipt(env(cp), root, at(f"{TUE}T23:00:00+00:00")), sort_keys=True)
                for cp in checkpoints}
    return files, added, receipts


@pytest.mark.parametrize("scenario", [accepted_day, data_only_day, failed_day])
def test_public_output_receipts_and_attempts_are_byte_identical_with_and_without_the_archive(scenario, tmp_path):
    results = {}
    for label in ("without", "with"):
        with pytest.MonkeyPatch.context() as mp:  # the autouse offline guards stay in force
            mp.delenv("GITHUB_REPOSITORY", raising=False)
            if label == "without":
                mp.setattr(run_archive, "complete", lambda folder, metadata, *args, **kwargs: metadata)
            deterministic(mp)
            results[label] = tree(tmp_path / label, scenario(Day(mp, tmp_path / label), mp))
    (plain, none, plain_receipts), (full, added, full_receipts) = results["without"], results["with"]
    assert not none and added  # the only difference is the new members
    assert full == plain and full_receipts == plain_receipts
    assert any(rel.endswith("brief.html") for rel in plain) or scenario is failed_day
    assert any(rel.startswith("publish/index.html") for rel in plain) or scenario is failed_day
    assert any(rel.startswith("runs/attempts/") for rel in plain) or scenario is not accepted_day
    # Every run folder gained exactly glance.json, and an interpretation record only when it was accepted.
    folders = {rel.rsplit("/", 1)[0] for rel in plain if rel.endswith("/metadata.json")}
    assert {f"{f}/glance.json" for f in folders} == {r for r in added if r.endswith("/glance.json")}
    assert all(r.endswith(("/glance.json", "/interpretation_record.json")) for r in added)
    if scenario is not accepted_day:
        assert not any(r.endswith("/interpretation_record.json") for r in added)


def test_the_run_artifact_upload_captures_the_new_members():
    """The archive step uploads `runs/` less the continuity bundle: the new files sit inside it."""
    workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/schedule.yml").read_text()
    block = re.search(r"name: market-brief-run-.*?path: \|\n(?P<paths>(?: {12}[^\n]+\n)+)", workflow, re.S)
    assert block, "the run archive upload step moved"
    paths = [line.strip() for line in block["paths"].splitlines()]
    # Nothing excludes a run folder's files. With MB_RUN_CUSTODY on it is their public copy (test_run_custody.py).
    assert paths == ["${{ vars.MB_RUN_CUSTODY == 'on' && format('{0}/public-run/', runner.temp) || 'runs/' }}",
                     "!runs/continuity/"]


# --- backward compatibility ----------------------------------------------------------------------------------


def test_a_v2_archive_reads_back_as_v2(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    schema, record, snapshot = run_archive.read(day.folder("PREMARKET"))
    assert schema == "mb-run-archive/2" and record == day.bundle()["interpretation"]
    assert snapshot["schema"] == "mb-glance/1" and snapshot["shown"] is True


RETAINED = os.environ.get("MB_ARCHIVE_ZIPS")


@pytest.mark.skipif(not RETAINED or not Path(RETAINED).is_dir(), reason="set MB_ARCHIVE_ZIPS to retained run zips")
def test_every_retained_v1_run_archive_reads_as_v1(tmp_path):
    zips = sorted(Path(RETAINED).glob("*_market-brief-run-*.zip"))
    assert zips
    folders = 0
    for index, archive in enumerate(zips):
        with zipfile.ZipFile(archive) as handle:
            for name in handle.namelist():
                parts = name.split("/")
                if len(parts) == 3 and parts[2] == "metadata.json":
                    target = tmp_path / str(index) / parts[0] / parts[1]
                    target.mkdir(parents=True)
                    (target / "metadata.json").write_bytes(handle.read(name))
                    assert run_archive.read(target) == ("mb-run-archive/1", None, None), name
                    folders += 1
    assert folders >= len(zips) - 5  # every archive holds one run folder; a handful are empty or attempt-only
    print(f"retained run archives read as v1: {folders} folders in {len(zips)} zips")
