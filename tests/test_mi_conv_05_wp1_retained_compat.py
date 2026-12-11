"""MI-CONVERGENCE-05 WP1: every retained production run archive still reads, and the ledger answers for every run.

The retained archives are private (GitHub artifacts of the private run workflow, kept locally), so they are read from a
folder outside the repository and the checks skip cleanly without it. A synthetic archive set exercises the same code
paths everywhere (see the second half). Nothing is written outside pytest's temporary directories.

Recorded result over the 241 archives through the 2026-12-10 CLOSE (counts also in
~/mi-convergence-05/work/wp1/ledger-counts.json): 217 editions admitted (47 analysis, 166 carried, 4 data-only), 24
refused (3 experiments, 20 rejected without a page, 1 accepted close recorded without a page). The earlier recorded
result over 238 archives, 214 editions (47 analysis, 163 carried, 4 data-only) and 24 refused, is reproduced exactly
by the first 238 archives; the difference is the three 2026-12-10 checkpoints after HOURLY_1300 (HOURLY_1400,
HOURLY_1500, CLOSE_1M), all carried editions.
"""

import collections
import io
import json
import zipfile
from pathlib import Path

import pytest

from market_brief import amon_ledger, run_archive

INPUTS = Path.home() / "mi-convergence-05" / "work" / "inputs"
ARCHIVES = sorted(INPUTS.glob("*market-brief-run-*.zip")) if INPUTS.is_dir() else []
needs_archives = pytest.mark.skipif(not ARCHIVES, reason=f"retained run archives not present in {INPUTS}")

LAST_238 = "2026-12-10_market-brief-run-HOURLY_1300"
AFTER_238 = ("HOURLY_1400", "HOURLY_1500", "CLOSE_1M")


def metadata_of(path):
    with zipfile.ZipFile(path) as archive:
        name, = [n for n in archive.namelist() if n.endswith("/metadata.json") and n.count("/") == 2]
        return name, json.loads(archive.read(name))


@pytest.fixture(scope="module")
def ledger(tmp_path_factory):
    out = tmp_path_factory.mktemp("ledger")
    rows = amon_ledger.generate(INPUTS, out / "editions.jsonl", out / "records.json")
    return rows, amon_ledger.summary(rows), out


@needs_archives
def test_every_retained_archive_reads_as_v1_with_no_error(tmp_path):
    for index, path in enumerate(ARCHIVES):
        name, meta = metadata_of(path)
        folder = tmp_path / str(index)
        folder.mkdir()
        (folder / "metadata.json").write_text(json.dumps(meta))
        assert run_archive.read(folder) == ("mb-run-archive/1", None, None), path.name
        assert "archive_schema" not in meta and "archive_error" not in meta, path.name


@needs_archives
def test_the_ledger_answers_for_every_archive_without_raising(ledger):
    rows, summary, out = ledger
    assert len(rows) == len(ARCHIVES) == summary["archives_offered"]
    assert summary["admitted"] + summary["refused"] == len(rows)
    for row in rows:
        assert isinstance(row["reason"], str) and row["reason"], row["file"]       # admitted or refused, readable
        assert row["admitted"] in (True, False) and row["file"] and row["sha256"]
        if row["admitted"]:
            assert row["edition"] in ("analysis", "carried", "data_only") and row["provenance"], row["file"]
        else:
            assert row["edition"] is None or row["reason"], row["file"]
    # Every refusal falls in a class the summary names; none is an unexplained exception text of the reader itself.
    assert sum(summary["refusal_reasons"].values()) == summary["refused"]
    assert not any("KeyError" in reason for reason in summary["refusal_reasons"])
    header = json.loads((out / "editions.jsonl").read_text().splitlines()[0])
    assert header["schema"] == amon_ledger.LEDGER_SCHEMA and header["archives_offered"] == len(rows)


@needs_archives
def test_the_recorded_counts_are_reproduced_over_the_241_and_over_the_first_238(ledger, tmp_path):
    rows, summary, _ = ledger
    if len(ARCHIVES) != 241:
        pytest.skip("the recorded counts are for the 241 archives through the 2026-12-10 CLOSE")
    assert summary["admitted_by_edition"] == dict(analysis=47, carried=166, data_only=4)
    assert (summary["admitted"], summary["refused"]) == (217, 24)
    assert summary["refusal_reasons"] == {
        "run was an experiment": 3,
        "run was not an accepted publication (validation=FAILED, published=None)": 20,
        "run was not an accepted publication (validation=PASS, published=False)": 1}
    # The earlier 238: the same ledger with the three newest archives left out gives the earlier recorded result.
    older = tmp_path / "older"
    older.mkdir()
    for path in sorted(INPUTS.iterdir()):
        if not any(path.name.startswith(f"2026-12-10_market-brief-run-{c}") for c in AFTER_238):
            (older / path.name).symlink_to(path)
    previous = amon_ledger.summary(amon_ledger.generate(older, tmp_path / "e.jsonl", tmp_path / "r.json"))
    assert previous["archives_offered"] == 238
    assert (previous["admitted"], previous["refused"]) == (214, 24)
    assert previous["admitted_by_edition"] == dict(analysis=47, carried=163, data_only=4)
    # Every difference is one of the three later checkpoints, each a carried edition.
    added = [r for r in rows if r["file"].split("market-brief-run-")[1].split("-")[0] in AFTER_238
             and r["file"].startswith("2026-12-10")]
    assert len(added) == 3 and {(r["edition"], r["admitted"]) for r in added} == {("carried", True)}


@needs_archives
def test_no_retained_archive_is_v2_so_every_record_comes_from_a_continuity_bundle_or_the_run_itself(ledger):
    rows, summary, _ = ledger
    sources = collections.Counter(r["interpretation_from"].split(" ")[0] + " " + r["interpretation_from"].split(" ")[1]
                                  for r in rows if r["interpretation_from"])
    assert set(summary["admitted_by_interpretation_source"]) <= {"continuity bundle", "own run (recomputed)"}
    assert sum(sources.values()) == sum(summary["admitted_by_interpretation_source"].values())


# --- the same paths on synthetic archives: runs in CI --------------------------------------------------------------

def synthetic_archive(path, **meta):
    """A run archive that holds only what the ledger reads first. Not a valid edition: the gate must refuse it with a
    readable reason, never raise."""
    folder = f"2026-12-08/live-{meta.get('checkpoint', 'premarket').lower()}-130000-abcd1234"
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"{folder}/metadata.json", json.dumps(dict(dict(mode="LIVE", validation="FAILED"), **meta)))
    path.write_bytes(buffer.getvalue())


def test_synthetic_v1_archives_read_as_v1_and_the_ledger_refuses_each_with_a_reason(tmp_path):
    inputs = tmp_path / "in"
    inputs.mkdir()
    cases = {
        "2026-12-08_market-brief-run-PREMARKET-1_11.zip": dict(checkpoint="PREMARKET"),
        "2026-12-08_market-brief-run-OPEN_1M-2_12.zip": dict(checkpoint="OPEN_1M", validation="PASS", published=False),
        "2026-12-08_market-brief-run-OPEN_30M-3_13.zip": dict(checkpoint="OPEN_30M", experiment=True),
        "2026-12-08_market-brief-run-HOURLY_1100-4_14.zip": dict(checkpoint="HOURLY_1100", mode="SAMPLE"),
    }
    for name, meta in cases.items():
        synthetic_archive(inputs / name, **meta)
        folder = tmp_path / name
        folder.mkdir()
        (folder / "metadata.json").write_text(zipfile.ZipFile(inputs / name).read(
            zipfile.ZipFile(inputs / name).namelist()[0]).decode())
        assert run_archive.read(folder) == ("mb-run-archive/1", None, None)
    rows = amon_ledger.generate(inputs, tmp_path / "e.jsonl", tmp_path / "r.json")
    assert len(rows) == 4 and not any(r["admitted"] for r in rows)
    assert all(isinstance(r["reason"], str) and r["reason"] for r in rows)
    summary = amon_ledger.summary(rows)
    assert summary["archives_offered"] == 4 and sum(summary["refusal_reasons"].values()) == 4
    assert "run was an experiment" in summary["refusal_reasons"]


def test_an_unreadable_archive_stops_the_ledger_and_writes_nothing(tmp_path):
    """Documented, deliberate and fail-closed (docs/amon-autopublication.md section 8): `generate` raises on an archive
    that is not a readable zip and writes no ledger, so a corrupt archive can never be admitted or silently skipped.
    Pinned so a change is noticed. (`run_state` would record such an archive as a row; `stored_records` reads it first.)
    No retained archive is corrupt."""
    inputs = tmp_path / "in"
    inputs.mkdir()
    (inputs / "2026-12-08_market-brief-run-PREMARKET-1_11.zip").write_bytes(b"not a zip")
    with pytest.raises(zipfile.BadZipFile):
        amon_ledger.generate(inputs, tmp_path / "e.jsonl", tmp_path / "r.json")
    assert not (tmp_path / "e.jsonl").exists() and not (tmp_path / "r.json").exists()
