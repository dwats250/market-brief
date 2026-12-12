"""MI-CONVERGENCE-03 WP2: the edition ledger, strict historical admission, and data-only ledger editions.

Synthetic run archives are built from the repository's own fixtures and run everywhere. The retained 2026-11-25
production archives (both syntheses rejected, no page published) are read from `local/retained/` (gitignored) and
those tests skip without them. No network, no model.
"""

import json
import zipfile
from pathlib import Path

import pytest
from test_market_state import OPEN_CLOCK, OPEN_NOW, OPENING, hourly, prints
from test_pipeline import narrative

from market_brief import amon_ledger, amon_replay
from market_brief.continuity import interpretation_record
from market_brief.evidence import digest

ROOT = Path(__file__).resolve().parents[1]
REPLAYS = ROOT / "experiments" / "amon-hen" / "replays.json"
RETAINED = ROOT / "local" / "retained"
OPEN_RUN, HOUR_RUN = "live-open_30m-150130-aaaaaaaa", "live-hourly_1500-200030-bbbbbbbb"
CONTEXT = {"note": "fixture analyst context"}


# --- synthetic archives ------------------------------------------------------------------------------------------

def live(packet, run_id):
    packet["run"].update(mode="LIVE", run_id=run_id)
    return packet


def opening():
    return live(prints(OPEN_NOW, "OPEN_30M", OPENING, OPEN_CLOCK), OPEN_RUN)


def stored_record(app_version="0.0.9-that-day"):
    """The record production stored that day: computed by older code, so today's recomputation differs."""
    return interpretation_record(opening(), narrative(), CONTEXT, app_version, digest(CONTEXT))


def write_archive(path, packet, meta, members=None, page=True):
    run = packet["run"]
    folder = f"{run['session']['date']}/{run['run_id']}"
    meta = dict(dict(mode="LIVE", experiment=False, commissioning=False, app_version="0.1.0", run_id=run["run_id"],
                     checkpoint=run["checkpoint"], target_time=run["target_time"],
                     scheduled_checkpoint_at=run["session"]["scheduled_checkpoint_at"],
                     evidence_hash=digest(packet)), **meta)
    body = {"evidence.json": json.dumps(packet)}
    if page:
        html = f"<html><body>original page {run['run_id']}</body></html>"
        body["brief.html"] = html
        meta.setdefault("html_hash", digest(html))
    for name, value in (members or {}).items():
        body[name] = value if isinstance(value, str) else json.dumps(value)
    body["metadata.json"] = json.dumps(meta)
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in body.items():
            archive.writestr(f"{folder}/{name}", data)
    return path


def opening_archive(folder, v2_record=None):
    packet = opening()
    members = {"narrative.json": narrative(), "analyst_context.json": CONTEXT}
    meta = dict(published=True, validation="PASS", narrative_hash=digest(narrative()), context_hash=digest(CONTEXT))
    if v2_record is not None:
        members[amon_ledger.RECORD_MEMBER] = v2_record
        meta["archive_schema"] = amon_ledger.ARCHIVE_V2
    return write_archive(folder / "2026-11-16_market-brief-run-OPEN_30M-1_1.zip", packet, meta, members)


def hourly_archive(folder, record):
    packet = live(hourly(), HOUR_RUN)
    origin = record["origin"]
    meta = dict(published=True, validation="PASS", interpretation=dict(
        run_id=origin["run_id"], checkpoint=origin["checkpoint"], target_time=origin["target_time"],
        content_hash=record["content_hash"]))
    return write_archive(folder / "2026-11-16_market-brief-run-HOURLY_1500-2_2.zip", packet, meta)


def failed_hourly_archive(folder):
    """A refresh that published nothing: no interpretation of its session was admitted (the 2026-11-25 shape)."""
    packet = live(hourly(), HOUR_RUN)
    meta = dict(published=None, validation="FAILED", publication=None, interpretation=None,
                error="no accepted interpretation for this session: absent")
    return write_archive(folder / "2026-11-16_market-brief-run-HOURLY_1500-3_3.zip", packet, meta, page=False)


def bundle(folder, record):
    path = folder / "2026-11-16_market-brief-continuity_9.zip"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("bundle.json", json.dumps({"latest": {"interpretation": record}}))
    return path


@pytest.fixture
def flag_on(tmp_path, monkeypatch):
    flags = tmp_path / "flags.json"
    flags.write_text(json.dumps({"flags": {amon_ledger.FLAG: True}}))
    monkeypatch.setattr(amon_ledger, "DESK_FLAGS", flags)
    return flags


@pytest.fixture(autouse=True)
def restore_config(monkeypatch):
    monkeypatch.setattr(amon_ledger, "DESK_FLAGS", amon_ledger.DESK_FLAGS)


def ledger(folder, out=None):
    out = out or folder.parent / f"{folder.name}-ledger"
    out.mkdir(exist_ok=True)
    rows = amon_ledger.generate(folder, out / "editions.jsonl", out / "records.json")
    return rows, out


def by_file(rows):
    return {r["file"]: r for r in rows}


def build(folder, out):
    records = json.loads((out / "records.json").read_text())["records"]
    site = out / "site"
    return site, amon_replay.build(folder, site, out / "editions.jsonl", None, release=True, records=records)


# --- defaults and the hand-list rollback -------------------------------------------------------------------------

@pytest.mark.private_tree
def test_flag_is_known_and_off_by_default():
    desk = ROOT / "experiments" / "amon-hen" / "desk-flags.json"
    assert amon_ledger.DESK_FLAGS == desk
    assert json.loads(desk.read_text())["flags"] == {amon_ledger.FLAG: False}
    assert amon_ledger.enabled() is False
    assert amon_ledger.FLAG not in json.loads((ROOT / "config" / "experiments.json").read_text())["flags"]


@pytest.mark.parametrize("body", ['{"flags": {"data_only_editions": "true"}}', '{"flags": []}', "not json", None])
def test_a_desk_flag_not_exactly_true_reads_off(tmp_path, body):
    path = tmp_path / "flags.json"
    if body is not None:
        path.write_text(body)
    assert amon_ledger.enabled(path=path) is False


@pytest.mark.private_tree
def test_hand_list_is_read_unchanged():
    assert amon_ledger.manifest_entries(REPLAYS) == json.loads(REPLAYS.read_text())


def test_ledger_manifest_lists_only_admitted_rows(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    opening_archive(folder, v2_record=record)
    hourly_archive(folder, record)
    failed_hourly_archive(folder)
    rows, out = ledger(folder)
    entries = amon_ledger.manifest_entries(out / "editions.jsonl")
    assert sorted(e["file"] for e in entries) == sorted(r["file"] for r in rows if r["admitted"])
    header = json.loads((out / "editions.jsonl").read_text().splitlines()[0])
    assert header["schema"] == amon_ledger.LEDGER_SCHEMA and header["data_only_editions"] is False


# --- strict historical admission ---------------------------------------------------------------------------------

@pytest.mark.private_tree
def test_v2_archive_record_admits_the_carried_refresh(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    assert record["content_hash"] != interpretation_record(opening(), narrative(), CONTEXT, "0.1.0",
                                                           digest(CONTEXT))["content_hash"]
    opening_archive(folder, v2_record=record)
    hourly_archive(folder, record)
    rows, out = ledger(folder)
    row = by_file(rows)
    origin, refresh = row["2026-11-16_market-brief-run-OPEN_30M-1_1.zip"], row[
        "2026-11-16_market-brief-run-HOURLY_1500-2_2.zip"]
    assert origin["admitted"] and origin["edition"] == amon_ledger.ANALYSIS
    assert origin["interpretation_from"].startswith(amon_ledger.RECORD_MEMBER)
    assert refresh["admitted"] and refresh["edition"] == amon_ledger.CARRIED
    assert refresh["carried_from"] == OPEN_RUN and amon_ledger.RECORD_MEMBER in refresh["interpretation_from"]
    for key in ("session", "checkpoint", "sha256", "code_revision", "carried_from", "reason"):
        assert key in refresh
    site, built = build(folder, out)
    assert len(built) == 2 and (site / "editions" / "2026-11-16-hourly-1500" / "index.html").is_file()


def test_v1_archive_without_a_stored_record_refuses_the_refresh(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    opening_archive(folder)  # v1: no interpretation_record.json, no bundle
    hourly_archive(folder, record)
    row = by_file(ledger(folder)[0])["2026-11-16_market-brief-run-HOURLY_1500-2_2.zip"]
    assert not row["admitted"] and "no accepted interpretation for this session: absent" in row["reason"]


def test_continuity_bundle_record_admits_and_v2_record_takes_precedence(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    opening_archive(folder)
    hourly_archive(folder, record)
    bundle(folder, record)
    row = by_file(ledger(folder)[0])["2026-11-16_market-brief-run-HOURLY_1500-2_2.zip"]
    assert row["admitted"] and row["interpretation_from"].startswith("continuity bundle")

    both = tmp_path / "both"
    both.mkdir()
    opening_archive(both, v2_record=record)
    hourly_archive(both, record)
    bundle(both, stored_record("another-revision"))  # a conflicting bundle record for the same origin run
    records, sources, stats = amon_ledger.stored_records(
        [p for p in both.iterdir() if amon_ledger.RUN_ARCHIVE.match(p.name)],
        [p for p in both.iterdir() if amon_ledger.CONTINUITY_BUNDLE.match(p.name)])
    assert list(records) == [record["content_hash"]] and stats["bundle_records_superseded_by_archive"] == 1
    assert by_file(ledger(both)[0])["2026-11-16_market-brief-run-HOURLY_1500-2_2.zip"]["admitted"]


def test_a_tampered_v2_record_is_refused(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    tampered = json.loads(json.dumps(record))
    tampered["narrative"]["banner"]["title"] = "A different headline"
    opening_archive(folder, v2_record=tampered)
    hourly_archive(folder, record)
    with pytest.raises(ValueError, match="fails its own content hash"):
        amon_ledger.archive_record(folder / "2026-11-16_market-brief-run-OPEN_30M-1_1.zip")
    row = by_file(ledger(folder)[0])["2026-11-16_market-brief-run-HOURLY_1500-2_2.zip"]
    assert not row["admitted"]


def test_a_stored_record_of_another_run_is_never_rendered(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    other = interpretation_record(opening(), narrative(), CONTEXT, "0.0.9", digest(CONTEXT),
                                  origin=dict(evidence_hash="f" * 64))
    opening_archive(folder, v2_record=other)
    row = by_file(ledger(folder)[0])["2026-11-16_market-brief-run-OPEN_30M-1_1.zip"]
    assert not row["admitted"] and "does not match its run archive" in row["reason"]


def test_a_carried_refresh_without_its_origin_edition_is_refused(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    hourly_archive(folder, record)
    bundle(folder, record)  # the record verifies, but its origin run is not an admitted edition
    row = by_file(ledger(folder)[0])["2026-11-16_market-brief-run-HOURLY_1500-2_2.zip"]
    assert not row["admitted"] and "origin run is not an admitted edition" in row["reason"]


# --- gate ergonomics ---------------------------------------------------------------------------------------------

def test_a_failed_run_refuses_with_a_readable_reason(tmp_path):
    path = failed_hourly_archive(tmp_path)
    with pytest.raises(ValueError, match="no accepted reading surface"):
        amon_replay.inputs(path, "fixture")


def test_an_accepted_run_missing_its_page_names_the_member(tmp_path):
    packet = live(hourly(), HOUR_RUN)
    path = write_archive(tmp_path / "x.zip", packet, dict(published=True, validation="PASS", html_hash="0" * 64),
                         page=False)
    with pytest.raises(ValueError, match="archive has no brief.html"):
        amon_replay.inputs(path, "fixture")


# --- data-only ledger editions (D9) ------------------------------------------------------------------------------

def test_flag_off_a_failed_refresh_is_refused_and_cannot_be_built(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    path = failed_hourly_archive(folder)
    row = ledger(folder)[0][0]
    assert not row["admitted"] and row["edition"] is None
    with pytest.raises(ValueError, match="flag data_only_editions"):
        amon_ledger.edition_inputs(path, dict(source="x", edition=amon_ledger.DATA_ONLY_UNPUBLISHED))


@pytest.mark.private_tree
def test_flag_on_a_failed_refresh_becomes_a_truthful_data_only_edition(tmp_path, flag_on):
    folder = tmp_path / "in"
    folder.mkdir()
    failed_hourly_archive(folder)
    rows, out = ledger(folder)
    row = rows[0]
    assert row["admitted"] and row["edition"] == amon_ledger.DATA_ONLY_UNPUBLISHED
    assert "no interpretation of this session was admitted" in row["reason"]
    assert "no accepted reading surface" in row["refused_reason"]
    site, built = build(folder, out)
    assert built[0]["publication"] == "DATA_ONLY" and built[0]["original"] is None
    page = (site / "editions" / "2026-11-16-hourly-1500" / "index.html").read_text()
    assert "Analysis unavailable" in page and "No analysis of this session has been accepted" in page
    assert narrative()["banner"]["title"] not in page
    assert "analysis unavailable" in (site / "editions" / "index.html").read_text()
    private = site.parent / "site-private"
    assert not (private / "editions" / "2026-11-16-hourly-1500" / "legacy.html").exists()


def test_flag_on_no_data_only_edition_when_an_interpretation_was_admitted_earlier(tmp_path, flag_on):
    folder = tmp_path / "in"
    folder.mkdir()
    opening_archive(folder, v2_record=stored_record())
    failed_hourly_archive(folder)
    row = by_file(ledger(folder)[0])["2026-11-16_market-brief-run-HOURLY_1500-3_3.zip"]
    assert not row["admitted"] and "admitted earlier" in row["data_only_refusal"]


def test_flag_on_a_rejected_synthesis_is_not_a_data_only_edition(tmp_path, flag_on):
    packet = opening()
    path = write_archive(tmp_path / "2026-11-16_market-brief-run-OPEN_30M-4_4.zip", packet,
                         dict(published=None, validation="FAILED", error="no accepted interpretation for this "
                              "session: absent"), page=False)
    with pytest.raises(ValueError, match="not a deterministic refresh checkpoint"):
        amon_ledger.data_only_inputs(path, "fixture")


def test_the_ledger_is_byte_deterministic(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    opening_archive(folder, v2_record=record)
    hourly_archive(folder, record)
    failed_hourly_archive(folder)
    _, one = ledger(folder, tmp_path / "one")
    _, two = ledger(folder, tmp_path / "two")
    for name in ("editions.jsonl", "records.json"):
        assert (one / name).read_bytes() == (two / name).read_bytes()


# --- the retained 2026-11-25 session -----------------------------------------------------------------------------

def retained():
    files = sorted(RETAINED.glob("2026-11-25_market-brief-run-*.zip")) if RETAINED.is_dir() else []
    if len(files) != 8:
        pytest.skip("the retained 2026-11-25 run archives are not present (local/retained is gitignored)")
    return RETAINED


def test_nov_25_flag_off_publishes_nothing(tmp_path):
    rows, _ = ledger(retained(), tmp_path / "out")
    assert len(rows) == 8 and not any(r["admitted"] for r in rows)


def test_nov_25_flag_on_publishes_the_refreshes_data_only(tmp_path, flag_on):
    rows, out = ledger(retained(), tmp_path / "out")
    admitted = sorted(r["checkpoint"] for r in rows if r["admitted"])
    assert admitted == ["HOURLY_1200", "HOURLY_1300", "HOURLY_1400", "HOURLY_1500", "OPEN_1M"]
    assert all(r["edition"] == amon_ledger.DATA_ONLY_UNPUBLISHED for r in rows if r["admitted"])
    refused = {r["checkpoint"] for r in rows if not r["admitted"]}
    assert refused == {"PREMARKET", "OPEN_30M", "CLOSE_1M"}  # syntheses rejected; the close has its own path
    site, built = build(retained(), out)
    assert len(built) == 5
    rejected = []
    for name in ("PREMARKET", "OPEN_30M"):
        path, = RETAINED.glob(f"2026-11-25_market-brief-run-{name}-*.zip")
        with zipfile.ZipFile(path) as archive:
            member, = [n for n in archive.namelist() if n.endswith("narrative.rejected.json")]
            rejected.append(json.loads(archive.read(member))["banner"]["title"])
    for page in (site / "editions").glob("*/index.html"):
        text = page.read_text()
        if page.parent.name == "editions":
            continue
        assert "Analysis unavailable" in text
        assert not any(title in text for title in rejected)


def test_stored_records_keep_their_key_order(tmp_path):
    """The renderer lists a record's evidence in stored order; the records file must not reorder it."""
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    record = dict(reversed(list(record.items())))
    record["evidence"] = dict(reversed(list(record["evidence"].items())))
    opening_archive(folder)
    hourly_archive(folder, record)
    bundle(folder, record)
    _, out = ledger(folder)
    stored = json.loads((out / "records.json").read_text())["records"][record["content_hash"]]
    assert list(stored) == list(record) and list(stored["evidence"]) == list(record["evidence"])
