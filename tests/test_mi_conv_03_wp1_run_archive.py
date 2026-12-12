"""MI-CONVERGENCE-03 WP1: run archive v2 (interpretation_record.json, glance.json, archive_schema)."""

import json
from datetime import datetime, timedelta

import pytest
from test_cadence import TUE, Day
from test_glance import snap

from market_brief import glance, run_archive
from market_brief.continuity import admit_interpretation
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


def test_a_v1_archive_reads_as_v1(tmp_path):
    (tmp_path / "metadata.json").write_text(json.dumps({"validation": "PASS"}))
    assert run_archive.read(tmp_path) == ("mb-run-archive/1", None, None)
