"""AH-AUTOPUBLICATION-01: the archive-v2 dependency, carried forward from MI-CONVERGENCE-03 `d3b7309`.

The run-archive writer belongs to MI-ARCHIVE-PRODUCTION-01 (MI-CONVERGENCE-03 WP1 is its reference candidate) and is
not part of this candidate. This end-to-end test, which runs the real offline run path and lets the ledger admit the
carried refresh from the archive's own `interpretation_record.json`, therefore skips until `market_brief.run_archive`
and the WP1 helpers exist on the landing tree. The same contract is exercised without the writer by the synthetic v2
archives in `test_ah_autopublication_01.py`.
"""

import json
import zipfile
from datetime import datetime

import pytest

run_archive = pytest.importorskip("market_brief.run_archive", reason="archive v2 is MI-ARCHIVE-PRODUCTION-01")
helpers = pytest.importorskip("test_mi_conv_03_wp1_run_archive", reason="WP1 test helpers are not on this tree")
from test_cadence import TUE, Day  # noqa: E402

from market_brief import amon_ledger, amon_replay  # noqa: E402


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
    helpers.proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    helpers.proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:31:10+00:00"))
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
    assert refresh["provenance"]["record_basis"] == "archive_v2" and refresh["provenance"]["reconstruction"] == []
    assert origin["interpretation_hash"] == stored["content_hash"] == refresh["interpretation_hash"]
    records = amon_ledger.load_records(out / "editions.jsonl", out / "records.json")
    assert records[stored["content_hash"]] == stored
    built = amon_replay.build(inputs, out / "site", out / "editions.jsonl", None, release=True, records=records)
    assert len(built) == 2
