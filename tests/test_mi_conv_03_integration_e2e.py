"""MI-CONVERGENCE-03 integration: a v2 run archive written by the real run path (WP1) is read by the generated
edition ledger (WP2), which admits the carried refresh from the archive's own interpretation_record.json."""

import json
import zipfile
from datetime import datetime

import pytest
from test_cadence import TUE, Day
from test_mi_conv_03_wp1_run_archive import proxies

from market_brief import amon_ledger, amon_replay, run_archive


@pytest.fixture
def day(monkeypatch, tmp_path):
    return Day(monkeypatch, tmp_path / "root")


def production_zip(folder, out, checkpoint, number):
    """Zip a run folder the way the workflow uploads it: `<session>/<run_id>/<member>`."""
    path = out / f"{TUE}_market-brief-run-{checkpoint}-{number}_{number}.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for member in sorted(folder.iterdir()):
            if member.is_file():
                archive.write(member, f"{TUE}/{folder.name}/{member.name}")
    return path


@pytest.mark.private_tree
def test_a_v2_archive_from_the_run_path_lets_the_ledger_admit_the_carried_refresh(day, monkeypatch, tmp_path):
    monkeypatch.setattr(amon_ledger, "DESK_FLAGS", amon_ledger.DESK_FLAGS)
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:31:10+00:00"))
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M") == 0
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    origin_folder, refresh_folder = day.folder("PREMARKET"), day.folder("OPEN_1M")
    for folder in (origin_folder, refresh_folder):
        assert run_archive.read(folder)[0] == run_archive.ARCHIVE_SCHEMA
    production_zip(origin_folder, inputs, "PREMARKET", 1)
    production_zip(refresh_folder, inputs, "OPEN_1M", 2)
    stored = json.loads((origin_folder / run_archive.INTERPRETATION_FILE).read_text())

    out = tmp_path / "ledger"
    out.mkdir()
    rows = {r["file"]: r for r in amon_ledger.generate(inputs, out / "editions.jsonl", out / "records.json")}
    origin = rows[f"{TUE}_market-brief-run-PREMARKET-1_1.zip"]
    refresh = rows[f"{TUE}_market-brief-run-OPEN_1M-2_2.zip"]
    assert origin["admitted"] and origin["edition"] == amon_ledger.ANALYSIS, origin
    assert refresh["admitted"] and refresh["edition"] == amon_ledger.CARRIED, refresh
    assert refresh["carried_from"] == origin["run_id"]
    assert amon_ledger.RECORD_MEMBER in refresh["interpretation_from"]
    records = json.loads((out / "records.json").read_text())["records"]
    assert stored["content_hash"] in records and records[stored["content_hash"]] == stored

    site = out / "site"
    built = amon_replay.build(inputs, site, out / "editions.jsonl", None, release=True, records=records)
    assert len(built) == 2
