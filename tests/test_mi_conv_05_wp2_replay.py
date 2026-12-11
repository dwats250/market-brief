"""MI-CONVERGENCE-05 WP2: the OPEN_30M replay tool, on synthetic inputs (skips when the Lab worktree is absent)."""
import importlib.util
import json
import zipfile
from pathlib import Path

import pytest

from market_brief.evidence import ROOT

LAB = Path.home() / "Projects/mi-conv-05-wp2-lab"
pytestmark = pytest.mark.skipif(not (LAB / "lab/digest.py").exists(), reason="the Lab worktree is not present")
VECTORS = json.loads((ROOT / "conformance/mi-participation-digest-2/vectors.json").read_text(encoding="utf-8"))
RECORDS = {c["name"]: c["record"] for c in VECTORS["produce"]}


def tool():
    spec = importlib.util.spec_from_file_location("replay_open30", ROOT / "tools/participation/replay_open30.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def archive(directory, session, target):
    evidence = {"run": {"run_id": "live-open_30m-test", "checkpoint": "OPEN_30M", "target_time": target,
                        "session": {"date": session}}}
    with zipfile.ZipFile(directory / f"{session}_market-brief-run-OPEN_30M-1-2.zip", "w") as bundle:
        bundle.writestr(f"{session}/live-open_30m-test/evidence.json", json.dumps(evidence))


def build(tmp_path, target="2026-12-08T15:01:00+00:00"):
    data, archives, records, out = (tmp_path / n for n in ("data", "archives", "records", "out"))
    for d in (data / "2026-12-08" / "archive", archives, records / "2026-12-08"):
        d.mkdir(parents=True)
    (data / "2026-12-08" / "OPEN30.json").write_text(RECORDS["OPEN30 collected 16 minutes late (bars at 10:15)"])
    (data / "2026-12-08" / "archive" / "OPEN30_20261208T150100Z.json").write_text(
        RECORDS["OPEN30, GitHub Lab collection block"])
    (records / "2026-12-08" / "OPEN30.json").write_text(RECORDS["OPEN30, no collection block (laptop fallback shape)"])
    archive(archives, "2026-12-08", target)
    return data, archives, records, out


def run(tmp_path, **kw):
    data, archives, records, out = build(tmp_path, **kw)
    code = tool().main(["--lab-repo", str(LAB), "--lab-data", str(data), "--archives", str(archives),
                        "--lab-records", str(records), "--out", str(out)])
    return code, out


def test_each_variant_is_gated_honestly_and_nothing_is_loosened(tmp_path):
    code, out = run(tmp_path)
    assert code == 0
    report = json.loads((out / "open30-replay.json").read_text())
    by = {r["variant"]: r for r in report["rows"]}
    late = by["github-lab:main"]
    assert late["produced"] and not late["admitted"] and late["reasons"] == ["E_AS_OF_AFTER_CHECKPOINT"]
    assert late["newest_minus_target_min"] == 14.0
    assert "timed after" in late["refusal"]
    assert by["github-lab:archive:1"]["admitted"] and by["laptop-fallback"]["admitted"]
    assert by["laptop-fallback"]["producer_origin"] == "unrecorded"
    assert by["github-lab:archive:1"]["producer_origin"] == "github-lab"
    assert report["summary"]["github-lab:main"] == dict(variants=1, produced=1, admitted=0, sessions=1,
                                                        sessions_admitted=0)
    assert report["summary"]["laptop-fallback"]["sessions_admitted"] == 1
    assert report["selected"]["2026-12-08"]["variant"] == "github-lab:archive:1"
    assert by["laptop-fallback"]["verdict"]["SPX"]["key"] == "mixed"
    assert "| 2026-12-08 | github-lab:main |" in (out / "open30-replay.md").read_text()


def test_the_selected_digest_is_written_for_the_preview_and_is_canonical(tmp_path):
    _, out = run(tmp_path)
    digest = json.loads((out / "digests/2026-12-08-OPEN30.json").read_bytes())
    assert digest["schema"] == "mi-participation-digest/2" and digest["session_date"] == "2026-12-08"
    assert digest["source"]["origin"] == "github-lab"


def test_the_same_records_gated_at_a_later_edition(tmp_path):
    code, out = run(tmp_path, target="2026-12-08T15:30:00+00:00")   # 10:30 ET
    report = json.loads((out / "open30-replay.json").read_text())
    by = {r["variant"]: r for r in report["rows"]}
    assert code == 0
    assert by["github-lab:main"]["admitted"]   # its 10:15 bars are 15 minutes old: inside the frozen 20
    assert by["github-lab:archive:1"]["reasons"] == ["E_AS_OF_STALE"] == by["laptop-fallback"]["reasons"]
    assert report["selected"]["2026-12-08"]["variant"] == "github-lab:main"


def test_missing_inputs_are_reported_not_invented(tmp_path):
    assert tool().main(["--lab-repo", str(tmp_path / "none"), "--archives", str(tmp_path)]) == 2
