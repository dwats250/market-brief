"""AH-AUTOPUBLICATION-01: ledger-to-record binding, newest-refused fallback, reconstructed-edition provenance, the
deterministic publication handoff, the hand-list rollback and the shadow comparison.

Synthetic run archives come from the WP2 ledger tests and run everywhere. Tests that need the accepted launch inputs
(`local/inputs`, `local/letters`, gitignored) skip without them. No network, no model, nothing deployed.
"""

import hashlib
import importlib.util
import json
import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest
from test_amon_hen import INPUTS, LETTERS, REPLAYS
from test_market_state import hourly
from test_mi_conv_03_wp2_ledger import (
    CONTEXT,
    HOUR_RUN,
    OPEN_RUN,
    bundle,
    by_file,
    failed_hourly_archive,
    ledger,
    live,
    opening,
    opening_archive,
    stored_record,
    write_archive,
)
from test_pipeline import narrative

from market_brief import amon_ledger, amon_publish, amon_replay, experiments
from market_brief.continuity import interpretation_record
from market_brief.evidence import digest
from market_brief.render import render

ROOT = Path(__file__).resolve().parents[1]
ORIGIN, REFRESH = "2026-11-16_market-brief-run-OPEN_30M-1_1.zip", "2026-11-16_market-brief-run-HOURLY_1500-2_2.zip"
FAILED = "2026-11-16_market-brief-run-HOURLY_1500-3_3.zip"
ALL_ON = ROOT / "local" / "experiments-all-on.json"


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "experiments" / "amon-hen" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


shadow = load_script("shadow_compare")


@pytest.fixture(autouse=True)
def restore_flags(monkeypatch):
    monkeypatch.setattr(amon_ledger, "DESK_FLAGS", amon_ledger.DESK_FLAGS)


def recomputed():
    return interpretation_record(opening(), narrative(), CONTEXT, "0.1.0", digest(CONTEXT))


def hourly_v2(folder, record, members=None, name=REFRESH, meta=None):
    packet = live(hourly(), HOUR_RUN)
    origin = record["origin"]
    body = dict(published=True, validation="PASS", archive_schema=amon_ledger.ARCHIVE_V2, interpretation=dict(
        run_id=origin["run_id"], checkpoint=origin["checkpoint"], target_time=origin["target_time"],
        content_hash=record["content_hash"]))
    body.update(meta or {})
    return write_archive(folder / name, packet, body, members if members is not None
                         else {amon_ledger.RECORD_MEMBER: record})


def two_editions(tmp_path, v2=True):
    """An origin edition and its carried refresh, both admitted; the records file holds the stored record."""
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    opening_archive(folder, v2_record=record if v2 else None)
    if v2:
        hourly_v2(folder, record)
    else:
        bundle(folder, record)
        from test_mi_conv_03_wp2_ledger import hourly_archive
        hourly_archive(folder, record)
    rows, out = ledger(folder)
    return folder, out, rows, record


def desk(folder, out, name="site"):
    records = amon_ledger.load_records(out / "editions.jsonl", out / "records.json")
    site = out / name
    for target in (site, out / f"{name}-private"):
        shutil.rmtree(target, ignore_errors=True)
    built = amon_replay.build(folder, site, out / "editions.jsonl", None, release=True, records=records,
                              private=out / f"{name}-private")
    return site, out / f"{name}-private", built


GOOD = dict(release_scan_findings=0, links_checked=10, links_broken=0, rebuild_identical=True)


def handoff(folder, out, mode="shadow", checks=GOOD, flags=None, name="site"):
    site, private, _ = desk(folder, out, name)
    return amon_publish.build_handoff(out / "editions.jsonl", out / "records.json", site, private, mode=mode,
                                      code_revision="test", variant="release", checks=checks, flags=flags)


# --- ledger-to-record identity binding --------------------------------------------------------------------------

def test_a_row_pins_the_record_it_renders_by_content_hash_and_canonical_digest(tmp_path):
    _, out, rows, record = two_editions(tmp_path)
    for row in rows:
        assert row["admitted"] and row["interpretation_hash"] == record["content_hash"]
        assert row["record_sha256"] == amon_ledger.record_digest(record)
    header, _ = amon_ledger.read_ledger(out / "editions.jsonl")
    assert header["schema"] == amon_ledger.LEDGER_SCHEMA == "amon-edition-ledger/2"


def test_the_digest_does_not_depend_on_key_order():
    record = stored_record()
    shuffled = dict(reversed(list(record.items())))
    assert amon_ledger.record_digest(record) == amon_ledger.record_digest(shuffled)


def test_a_records_file_that_is_not_the_one_the_ledger_pins_refuses(tmp_path):
    folder, out, _, _ = two_editions(tmp_path)
    amon_ledger.load_records(out / "editions.jsonl", out / "records.json")
    body = json.loads((out / "records.json").read_text())
    body["sources"]["x"] = "edited afterward"
    (out / "records.json").write_text(json.dumps(body))
    with pytest.raises(ValueError, match="not the records file the ledger header pins"):
        amon_ledger.load_records(out / "editions.jsonl", out / "records.json")


def edit_row(out, file, **changes):
    lines = (out / "editions.jsonl").read_text().splitlines()
    rewritten = []
    for line in lines:
        doc = json.loads(line)
        if doc.get("file") == file:
            doc.update(changes)
        rewritten.append(json.dumps(doc, sort_keys=True))
    (out / "editions.jsonl").write_text("\n".join(rewritten) + "\n")


@pytest.mark.parametrize("field,value", [("interpretation_hash", "0" * 64), ("record_sha256", "0" * 64),
                                         ("checkpoint", "PREMARKET"), ("session", "2026-11-17"),
                                         ("observed", "2026-11-16T00:00:00+00:00"), ("edition", "analysis")])
def test_a_ledger_row_edited_after_admission_does_not_bind_the_edition_built_from_it(tmp_path, field, value):
    folder, out, _, _ = two_editions(tmp_path)
    edit_row(out, REFRESH, **{field: value})
    records = json.loads((out / "records.json").read_text())["records"]
    with pytest.raises(ValueError, match="does not bind the edition built from it"):
        amon_replay.build(folder, out / "site", out / "editions.jsonl", None, release=True, records=records)


def test_the_cli_pairs_a_ledger_with_its_records_file_only(tmp_path):
    folder, out, _, _ = two_editions(tmp_path)
    other = tmp_path / "other"
    other.mkdir()
    opening_archive(other, v2_record=stored_record("another-revision"))
    _, out2 = ledger(other, tmp_path / "other-out")
    with pytest.raises(ValueError, match="not the records file"):
        amon_ledger.load_records(out / "editions.jsonl", out2 / "records.json")


def test_a_v2_archive_without_the_record_its_contract_promises_is_refused(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    opening_archive(folder, v2_record=stored_record())
    rows = amon_ledger.admit([folder / ORIGIN])
    assert rows[0]["admitted"]
    with zipfile.ZipFile(folder / ORIGIN) as src, zipfile.ZipFile(folder / "bare.zip", "w") as dst:
        for info in src.infolist():
            if not info.filename.endswith(amon_ledger.RECORD_MEMBER):
                dst.writestr(info, src.read(info.filename))
    row = amon_ledger.admit([folder / "bare.zip"])[0]
    assert not row["admitted"] and f"v2 archive has no {amon_ledger.RECORD_MEMBER}" in row["reason"]


def test_a_v2_record_that_contradicts_its_own_metadata_is_refused_not_replaced_by_another_source(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    opening_archive(folder, v2_record=record)
    hourly_v2(folder, record, members={amon_ledger.RECORD_MEMBER: stored_record("another-revision")})
    bundle(folder, record)  # the right record is available elsewhere; the desk must not quietly use it
    row = by_file(ledger(folder)[0])[REFRESH]
    assert not row["admitted"] and "contradicts the interpretation this run's metadata names" in row["reason"]


def test_a_hand_list_entry_carries_no_binding_and_builds_as_before(tmp_path):
    folder, out, _, _ = two_editions(tmp_path, v2=False)
    entries = amon_ledger.manifest_entries(out / "editions.jsonl")
    assert all("bind" in e for e in entries)
    hand = [dict(file=e["file"], source=e["source"], sha256=e["sha256"]) for e in entries]
    (tmp_path / "hand.json").write_text(json.dumps(hand))
    records = json.loads((out / "records.json").read_text())["records"]
    built = amon_replay.build(folder, tmp_path / "hand-site", tmp_path / "hand.json", None, release=True,
                              records=records)
    assert len(built) == 2


# --- newest-refused-run fallback ----------------------------------------------------------------------------------

def test_when_the_newest_run_is_refused_the_desk_keeps_the_previous_edition_and_says_so(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    opening_archive(folder)
    failed_hourly_archive(folder)  # newer than the opening, and the Brief itself published nothing for it
    rows, out = ledger(folder)
    site, private, built = desk(folder, out)
    assert [b["checkpoint"] for b in built] == ["OPEN_30M"]
    assert (site / "index.html").is_file() and built[0]["native"] == "editions/2026-11-16-open-30m/index.html"
    state = amon_publish.front_page(rows)
    assert state["status"] == "fallback" and not state["crosses_session"]
    assert state["front_page"]["checkpoint"] == "OPEN_30M" and state["newest_offered"]["checkpoint"] == "HOURLY_1500"
    assert not state["newest_offered"]["admitted"]
    assert [(p["checkpoint"], p["refusal"], p["blocking"]) for p in state["passed_over"]] == [
        ("HOURLY_1500", amon_publish.BRIEF_DID_NOT_PUBLISH, False)]
    doc = handoff(folder, out, name="again")
    assert doc["status"] == "fallback" and doc["front_page"]["checkpoint"] == "OPEN_30M"
    assert doc["fallback"]["passed_over"][0]["refusal"] == "brief_did_not_publish"


def test_front_page_is_the_newest_admitted_edition_when_nothing_is_refused(tmp_path):
    folder, out, rows, _ = two_editions(tmp_path)
    state = amon_publish.front_page(rows)
    assert state["status"] == "current" and state["front_page"]["checkpoint"] == "HOURLY_1500"
    site, _, built = desk(folder, out)
    assert built[0]["checkpoint"] == "HOURLY_1500"


def test_a_published_run_the_desk_refuses_holds_the_handoff(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    record = stored_record()
    opening_archive(folder)
    # the Brief published this refresh, but the record it carries is not one the ledger can verify
    hourly_v2(folder, record, members={amon_ledger.RECORD_MEMBER: stored_record("another-revision")})
    rows, out = ledger(folder)
    row = by_file(rows)[REFRESH]
    assert not row["admitted"] and amon_publish.refusal_class(row) == amon_publish.DESK_REFUSED_PUBLISHED
    state = amon_publish.front_page(rows)
    assert state["status"] == "hold" and state["passed_over"][0]["blocking"]
    doc = handoff(folder, out, name="held")
    assert doc["status"] == "hold" and not doc["deployable"]
    assert doc["inputs"]["desk_refusals_of_published_runs"] == [REFRESH]


@pytest.mark.parametrize("row,klass", [
    (dict(reason="superseded by x.zip"), amon_publish.SUPERSEDED),
    (dict(reason="r", run_state=dict(experiment=True, published=True)), amon_publish.EXPERIMENT),
    (dict(reason="r", run_state=dict(mode="FIXTURE")), amon_publish.NOT_PRODUCTION),
    (dict(reason="r", run_state=dict(mode="LIVE", published=None, validation="FAILED")),
     amon_publish.BRIEF_DID_NOT_PUBLISH),
    (dict(reason="r", run_state=dict(mode="LIVE", published=True, validation="PASS")),
     amon_publish.DESK_REFUSED_PUBLISHED),
    (dict(reason="carried interpretation's origin edition was superseded"), amon_publish.DESK_REFUSED_PUBLISHED)])
def test_refusal_classes(row, klass):
    assert amon_publish.refusal_class(dict(file="f.zip", **row)) == klass


def test_no_admitted_edition_holds():
    state = amon_publish.front_page([dict(file="f.zip", admitted=False, observed="2026-11-16T20:00:00+00:00",
                                          session="2026-11-16", checkpoint="HOURLY_1500", reason="r",
                                          run_state=dict(mode="LIVE", published=None))])
    assert state["status"] == "hold" and state["front_page"] is None


# --- reconstructed-edition provenance ----------------------------------------------------------------------------

def test_provenance_names_where_the_record_came_from_and_whether_today_would_write_it(tmp_path):
    _, _, rows, record = two_editions(tmp_path)
    rows = by_file(rows)
    origin, refresh = rows[ORIGIN]["provenance"], rows[REFRESH]["provenance"]
    assert origin == dict(publication="published_at_time", record_basis="archive_v2",
                          record_matches_current_code=False, archive_schema="mb-run-archive/2", reconstruction=[])
    assert refresh["record_basis"] == "archive_v2" and refresh["reconstruction"] == []

    bundled = tmp_path / "bundled"
    bundled.mkdir()
    opening_archive(bundled)
    bundle(bundled, record)
    from test_mi_conv_03_wp2_ledger import hourly_archive
    hourly_archive(bundled, record)
    rows = by_file(ledger(bundled)[0])
    assert rows[ORIGIN]["provenance"]["record_basis"] == "continuity_bundle"
    assert rows[ORIGIN]["provenance"]["reconstruction"] == ["record_restored_from_continuity_bundle"]
    assert rows[REFRESH]["provenance"]["reconstruction"] == ["record_restored_from_continuity_bundle"]
    assert rows[ORIGIN]["provenance"]["archive_schema"] == "mb-run-archive/1"

    plain = tmp_path / "plain"
    plain.mkdir()
    opening_archive(plain)
    only = by_file(ledger(plain)[0])[ORIGIN]
    assert only["provenance"]["record_basis"] == "recomputed" and only["provenance"]["record_matches_current_code"]
    assert only["provenance"]["reconstruction"] == []


@pytest.fixture
def flag_on(tmp_path, monkeypatch):
    flags = tmp_path / "desk-flags.json"
    flags.write_text(json.dumps({"flags": {amon_ledger.FLAG: True}}))
    monkeypatch.setattr(amon_ledger, "DESK_FLAGS", flags)


def test_a_reconstructed_edition_says_on_its_page_and_in_the_index_that_no_page_was_published(tmp_path, flag_on):
    folder = tmp_path / "in"
    folder.mkdir()
    failed_hourly_archive(folder)
    rows, out = ledger(folder)
    row = rows[0]
    assert row["edition"] == amon_ledger.DATA_ONLY_UNPUBLISHED
    assert row["provenance"]["publication"] == "reconstructed_no_page"
    assert row["provenance"]["reconstruction"] == ["no_page_published_that_day"]
    site, _, _ = desk(folder, out)
    page = (site / "editions" / "2026-11-16-hourly-1500" / "index.html").read_text()
    assert "assembled afterward from the recorded observations of the run" in page
    assert "no page was published for this checkpoint at the time" in page
    index = (site / "editions" / "index.html").read_text()
    assert "rebuilt afterward from the recorded run, no page was published" in index
    assert "analysis unavailable" in index


def test_a_data_only_page_production_published_does_not_carry_the_reconstruction_sentence(tmp_path, flag_on):
    folder = tmp_path / "in"
    folder.mkdir()
    failed_hourly_archive(folder)
    edition = amon_ledger.data_only_inputs(folder / FAILED, "fixture")
    details = edition["kwargs"]["data_only"]
    assert details["published_that_day"] is False
    reconstructed = render(edition["packet"], target="amon_hen", site_root=".", recorded=True, data_only=details)[1]
    published = dict(details)
    published.pop("published_that_day")
    original = render(edition["packet"], target="amon_hen", site_root=".", recorded=True, data_only=published)[1]
    assert "assembled afterward" in reconstructed and "assembled afterward" not in original
    assert reconstructed.replace(" This page was assembled afterward from the recorded observations of the run; no "
                                 "page was published for this checkpoint at the time.", "") == original


# --- the publication handoff --------------------------------------------------------------------------------------

def test_the_handoff_is_byte_deterministic_and_pins_the_served_tree(tmp_path):
    folder, out, _, record = two_editions(tmp_path)
    first = handoff(folder, out, name="a")
    second = handoff(folder, out, name="b")
    assert amon_publish.dumps(first) == amon_publish.dumps(second)
    site = out / "a"
    assert first["served"]["list_sha256"] == amon_publish.sha256_bytes(
        amon_publish.served_list(amon_publish.tree_files(site)).encode())
    assert first["served"]["files"] == len(amon_publish.tree_files(site))
    assert first["status"] == "current" and first["hold_reasons"] == []
    assert first["mode"] == "shadow" and first["deployable"] is False and not first["automatic_publication_enabled"]
    assert [e["checkpoint"] for e in first["editions"]] == ["HOURLY_1500", "OPEN_30M"]
    assert first["front_page"]["checkpoint"] == "HOURLY_1500"
    assert first["editions"][0]["interpretation"] == dict(
        content_hash=record["content_hash"], record_sha256=amon_ledger.record_digest(record),
        source=f"{amon_ledger.RECORD_MEMBER} in {REFRESH}", carried_from=OPEN_RUN)
    assert first["binding"] == dict(verified=True, problems=[], records_unreferenced=0)
    assert first["rollback"]["hand_list_matches_pin"] and first["rollback"]["accepted_editions"] == 8
    text = json.dumps(first)
    assert str(tmp_path) not in text and "/home/" not in text


def test_the_handoff_names_how_much_of_the_archive_dependency_is_met(tmp_path):
    _, out, _, _ = two_editions(tmp_path)
    folder = tmp_path / "in"
    doc = handoff(folder, out)
    assert doc["archive_v2_dependency"] == dict(
        editions_needing_a_record=2, records_from_archive_v2=2, records_from_continuity_bundle=0,
        records_through_origin_or_recomputed=0, v1_archives=0, v2_archives=2, latest_v1_session=None,
        earliest_v2_session="2026-11-16")


def test_publish_mode_needs_the_flag_and_without_it_nothing_is_deployable(tmp_path):
    folder, out, _, _ = two_editions(tmp_path)
    assert json.loads((ROOT / "experiments" / "amon-hen" / "autopublish.json").read_text())["flags"] == {
        "automatic_publication": False}
    assert not amon_publish.flag_enabled()
    with pytest.raises(ValueError, match="automatic publication is disabled"):
        handoff(folder, out, mode="publish")
    for body in ('{"flags": {"automatic_publication": "true"}}', '{"flags": {"automatic_publication": 1}}',
                 "not json", '{"flags": []}'):
        flags = tmp_path / "bad.json"
        flags.write_text(body)
        assert not amon_publish.flag_enabled(flags)
    on = tmp_path / "on.json"
    on.write_text('{"flags": {"automatic_publication": true}}')
    doc = handoff(folder, out, mode="publish", flags=on)
    assert doc["deployable"] is True and doc["status"] == "current"


def test_a_handoff_without_passing_gates_is_on_hold_and_never_deployable(tmp_path):
    folder, out, _, _ = two_editions(tmp_path)
    on = tmp_path / "on.json"
    on.write_text('{"flags": {"automatic_publication": true}}')
    for checks, why in ((None, "no gate results"), (dict(GOOD, release_scan_findings=1), "release scan"),
                        (dict(GOOD, links_broken=2), "broken links"), (dict(GOOD, rebuild_identical=False), "second")):
        doc = handoff(folder, out, mode="publish", checks=checks, flags=on)
        assert doc["status"] == "hold" and doc["deployable"] is False
        assert any(why in r for r in doc["hold_reasons"]), doc["hold_reasons"]


def test_a_tampered_served_tree_or_records_file_holds_the_handoff(tmp_path):
    folder, out, _, _ = two_editions(tmp_path)
    site, private, _ = desk(folder, out)
    (site / "about").mkdir(exist_ok=True)
    (site / "about" / "extra.html").write_text("added after the build")
    doc = amon_publish.build_handoff(out / "editions.jsonl", out / "records.json", site, private, mode="shadow",
                                     code_revision="t", variant="release", checks=GOOD)
    assert doc["status"] == "hold"
    assert "the served tree is not the tree the private manifest pins" in doc["hold_reasons"]
    (site / "about" / "extra.html").unlink()
    body = json.loads((out / "records.json").read_text())
    body["records"] = {}
    (out / "records.json").write_text(json.dumps(body))
    doc = amon_publish.build_handoff(out / "editions.jsonl", out / "records.json", site, private, mode="shadow",
                                     code_revision="t", variant="release", checks=GOOD)
    assert doc["status"] == "hold" and not doc["binding"]["verified"]


def test_verify_rederives_the_handoff_and_refuses_anything_else(tmp_path):
    folder, out, _, _ = two_editions(tmp_path)
    on = tmp_path / "on.json"
    on.write_text('{"flags": {"automatic_publication": true}}')
    doc = handoff(folder, out, mode="publish", flags=on)
    path = out / "handoff.json"
    path.write_bytes(amon_publish.dumps(doc))
    args = (path, out / "editions.jsonl", out / "records.json", out / "site", out / "site-private")
    assert amon_publish.verify(*args, flags=on) == []
    assert amon_publish.verify(*args, for_publication=True, flags=on) == []
    assert any("disabled" in p for p in amon_publish.verify(*args, for_publication=True))
    stored = json.loads(path.read_text())
    stored["status"] = "current "
    path.write_text(json.dumps(stored, sort_keys=True, indent=1) + "\n")
    assert any("not what its ledger" in p for p in amon_publish.verify(*args, flags=on))

    shadow_doc = handoff(folder, out, name="shadow-site")
    path.write_bytes(amon_publish.dumps(shadow_doc))
    args = (path, out / "editions.jsonl", out / "records.json", out / "shadow-site", out / "shadow-site-private")
    assert amon_publish.verify(*args) == []
    assert "a shadow handoff is never deployable" in amon_publish.verify(*args, for_publication=True, flags=on)


# --- the hand-list rollback --------------------------------------------------------------------------------------

def test_the_ledger_and_the_hand_list_build_the_same_served_tree(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    record = recomputed()
    opening_archive(folder)
    from test_mi_conv_03_wp2_ledger import hourly_archive
    hourly_archive(folder, record)
    rows, out = ledger(folder)
    hand = [dict(file=r["file"], source=r["source"], sha256=r["sha256"]) for r in rows if r["admitted"]]
    (tmp_path / "hand.json").write_text(json.dumps(hand))
    amon_replay.build(folder, tmp_path / "hand-site", tmp_path / "hand.json", None, release=True)
    site, _, _ = desk(folder, out)
    assert amon_publish.tree_files(site) == amon_publish.tree_files(tmp_path / "hand-site")


def test_the_rollback_pin_names_the_repository_hand_list():
    pin = json.loads((ROOT / "experiments" / "amon-hen" / "rollback-pin.json").read_text())
    assert pin["hand_list_sha256"] == amon_publish.sha256_bytes(REPLAYS.read_bytes())
    block = amon_publish.rollback_block()
    assert block["hand_list_matches_pin"] and block["accepted_editions"] == len(json.loads(REPLAYS.read_text()))


@pytest.mark.skipif(not (INPUTS.is_dir() and LETTERS.is_dir() and ALL_ON.is_file()),
                    reason="needs the accepted launch inputs under local/")
def test_the_rollback_check_passes_on_a_true_pin_and_fails_on_a_false_one(tmp_path, monkeypatch):
    """The mechanism, on whatever tree this is. Whether the repository's own pin still describes the tree is the
    activation gate G5 (`autopublish.py rollback-check`): it fails, correctly, after a release-changing merge until the
    pin is re-issued, so it is not a unit test."""
    auto = load_script("autopublish")
    monkeypatch.setattr(experiments, "CONFIG", experiments.CONFIG)
    pin = json.loads((ROOT / "experiments" / "amon-hen" / "rollback-pin.json").read_text())
    for name, flags in (("release", None), ("release-flags-on", ALL_ON)):
        site = tmp_path / f"built-{name}"
        monkeypatch.setattr(experiments, "CONFIG", ROOT / "config" / "experiments.json")
        amon_replay.build(INPUTS, site, REPLAYS, LETTERS, flags=flags, release=True, private=tmp_path / f"p-{name}")
        files = amon_publish.tree_files(site)
        pin["variants"][name].update(served_files=len(files), served_list_sha256=amon_publish.sha256_bytes(
            amon_publish.served_list(files).encode()))
    (tmp_path / "pin.json").write_text(json.dumps(pin))
    monkeypatch.setattr(experiments, "CONFIG", ROOT / "config" / "experiments.json")

    class Args:
        inputs, letters, flags_on, work, pin = INPUTS, LETTERS, ALL_ON, tmp_path / "w", tmp_path / "pin.json"

    assert auto.rollback_check(Args) is True
    pin["variants"]["release"]["served_list_sha256"] = "0" * 64
    (tmp_path / "pin.json").write_text(json.dumps(pin))
    assert auto.rollback_check(Args) is False
    pin["variants"]["release"]["served_list_sha256"] = amon_publish.sha256_bytes(b"x")
    pin["hand_list_sha256"] = "0" * 64
    (tmp_path / "pin.json").write_text(json.dumps(pin))
    assert auto.rollback_check(Args) is False


@pytest.mark.skipif(not (INPUTS.is_dir() and LETTERS.is_dir()), reason="needs the accepted launch inputs under local/")
def test_a_ledger_over_the_accepted_inputs_builds_the_same_editions_as_the_hand_list(tmp_path):
    names = [e["file"] for e in json.loads(REPLAYS.read_text())]
    rows = amon_ledger.admit([INPUTS / n for n in names])
    refused = [(r["file"], r["reason"]) for r in rows if not r["admitted"]]
    assert refused == [], refused
    amon_ledger.write(rows, tmp_path / "editions.jsonl", {}, {}, tmp_path / "records.json", False)
    amon_replay.build(INPUTS, tmp_path / "ledger-site", tmp_path / "editions.jsonl", LETTERS, release=True,
                      records={})
    amon_replay.build(INPUTS, tmp_path / "hand-site", REPLAYS, LETTERS, release=True)
    assert amon_publish.tree_files(tmp_path / "ledger-site") == amon_publish.tree_files(tmp_path / "hand-site")


# --- the shadow comparison ---------------------------------------------------------------------------------------

def receipt_zip(folder, session, checkpoint, run, sha="a" * 40, outcome="published", at="12:00"):
    receipt = dict(session_date=session, checkpoint=checkpoint, outcome=outcome, publish_sha=sha, metadata_run=run,
                   scheduled_at=f"{session}T{at}:00+00:00", receipt_at=f"{session}T{at}:30+00:00", run_id=f"gh-{run}")
    with zipfile.ZipFile(folder / f"{session}_market-brief-receipt-{session}-{checkpoint}-{run}_1.zip", "w") as z:
        z.writestr("receipt.json", json.dumps(receipt))


def ledger_file(path, rows):
    header = dict(schema=amon_ledger.LEDGER_SCHEMA, archives_offered=len(rows))
    path.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in [header, *rows]))


def row(session, checkpoint, run, admitted=True, edition="analysis", reason=None, at="12:00"):
    return dict(file=f"{run}.zip", session=session, checkpoint=checkpoint, run_id=run, admitted=admitted,
                edition=edition if admitted else None, reason=reason or ("accepted" if admitted else "refused"),
                observed=f"{session}T{at}:00+00:00")


def matched_days(folder, sessions=("2026-12-07", "2026-12-08")):
    rows = []
    for s in sessions:
        for cp, at in (("PREMARKET", "10:00"), ("CLOSE_1M", "21:00")):
            run = f"{s}-{cp.lower()}"
            receipt_zip(folder, s, cp, run, at=at)
            rows.append(row(s, cp, run, at=at))
    return rows


def test_a_window_where_the_desk_and_the_brief_agree_is_accepted(tmp_path):
    rows = matched_days(tmp_path)
    ledger_file(tmp_path / "editions.jsonl", rows)
    report = shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=2)
    assert report["window"] == ["2026-12-07", "2026-12-08"] and report["window_agrees"] is True
    assert report["outcomes"] == {"published_and_admitted": 4} and report["anomalies"] == []
    # C5 and C6 were not evaluated, so the comparison is not accepted: acceptance needs all six criteria.
    assert report["not_evaluated"] == ["C5", "C6"] and report["accepted"] is False
    assert shadow.render(report).startswith("# Shadow comparison")


def test_each_kind_of_disagreement_is_named_and_fails_the_comparison(tmp_path):
    rows = matched_days(tmp_path)
    cases = {
        "published_but_refused": lambda r: r.__setitem__(0, dict(r[0], admitted=False, edition=None, reason="x")),
        "admitted_but_unpublished": None,
        "archive_missing": lambda r: r.pop(0),
        "run_identity_mismatch": lambda r: r.__setitem__(0, dict(r[0], run_id="another-run")),
        "archive_without_receipt": lambda r: r.append(row("2026-12-08", "OPEN_30M", "no-receipt", at="14:00")),
    }
    for expected, edit in cases.items():
        copy = [dict(r) for r in rows]
        folder = tmp_path / expected
        folder.mkdir()
        if expected == "admitted_but_unpublished":
            matched_days(folder)
            for z in folder.glob("*PREMARKET-2026-12-07*"):
                payload = json.loads(zipfile.ZipFile(z).read("receipt.json"))
                payload["publish_sha"] = None
                with zipfile.ZipFile(z, "w") as out:
                    out.writestr("receipt.json", json.dumps(payload))
        else:
            matched_days(folder)
            edit(copy)
        ledger_file(folder / "editions.jsonl", copy)
        report = shadow.compare(folder, folder / "editions.jsonl", sessions=2)
        assert expected in report["outcomes"], (expected, report["outcomes"])
        assert report["accepted"] is False
        assert expected in {a["outcome"] for a in report["anomalies"]}


def test_a_failed_deploy_is_a_match_a_replaced_rerun_is_a_match_and_an_unpublished_refusal_is_a_match(tmp_path):
    rows = matched_days(tmp_path)
    receipt_zip(tmp_path, "2026-12-08", "OPEN_30M", "deploy-failed", outcome="deploy_failed", at="14:00")
    rows.append(row("2026-12-08", "OPEN_30M", "deploy-failed", at="14:00"))
    receipt_zip(tmp_path, "2026-12-08", "HOURLY_1100", "first", at="16:00")
    receipt_zip(tmp_path, "2026-12-08", "HOURLY_1100", "second", sha="b" * 40, at="16:05")
    rows += [row("2026-12-08", "HOURLY_1100", "first", admitted=False, reason="superseded by second.zip", at="16:00"),
             row("2026-12-08", "HOURLY_1100", "second", at="16:05")]
    receipt_zip(tmp_path, "2026-12-08", "HOURLY_1200", "failed", sha=None, outcome="refused", at="17:00")
    rows.append(row("2026-12-08", "HOURLY_1200", "failed", admitted=False, reason="no accepted reading surface",
                    at="17:00"))
    ledger_file(tmp_path / "editions.jsonl", rows)
    report = shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=2)
    assert report["outcomes"] == {"published_and_admitted": 5, "published_and_replaced_by_rerun": 1,
                                  "published_deploy_failed_and_admitted": 1, "unpublished_and_refused": 1}
    assert report["anomalies"] == []


def test_only_closed_sessions_count_and_the_window_is_the_latest_ones(tmp_path):
    rows = matched_days(tmp_path, ("2026-12-04", "2026-12-07", "2026-12-08"))
    receipt_zip(tmp_path, "2026-12-09", "PREMARKET", "today", at="10:00")  # no close yet: session in progress
    rows.append(row("2026-12-09", "PREMARKET", "today", at="10:00"))
    ledger_file(tmp_path / "editions.jsonl", rows)
    report = shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=2)
    assert report["window"] == ["2026-12-07", "2026-12-08"]
    short = shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=10)
    assert short["accepted"] is False and len(short["window"]) == 3
    assert shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=2, end_session="2026-12-07")["window"] == [
        "2026-12-04", "2026-12-07"]


def test_a_session_whose_front_page_is_not_the_last_committed_page_fails(tmp_path):
    rows = matched_days(tmp_path, ("2026-12-07",))
    rows[1] = dict(rows[1], observed="2026-12-07T09:00:00+00:00")  # the close edition sorts before the premarket
    ledger_file(tmp_path / "editions.jsonl", rows)
    report = shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=1)
    assert report["sessions"][0]["front_is_last_committed"] is False and report["accepted"] is False


def test_the_report_is_deterministic(tmp_path):
    ledger_file(tmp_path / "editions.jsonl", matched_days(tmp_path))
    a = shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=2)
    b = shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=2)
    assert json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    assert str(tmp_path) not in json.dumps(a)


def test_a_session_neither_side_published_agrees_with_itself(tmp_path):
    rows = matched_days(tmp_path, ("2026-12-07",))
    receipt_zip(tmp_path, "2026-12-08", "PREMARKET", "rejected", sha=None, outcome="synthesis_rejected")
    receipt_zip(tmp_path, "2026-12-08", "CLOSE_1M", "no-page", sha=None, outcome="recorded_without_page", at="21:00")
    rows += [row("2026-12-08", "PREMARKET", "rejected", admitted=False, reason="no accepted reading surface"),
             row("2026-12-08", "CLOSE_1M", "no-page", admitted=False, reason="no accepted reading surface",
                 at="21:00")]
    ledger_file(tmp_path / "editions.jsonl", rows)
    report = shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=2)
    assert report["window_agrees"] is True and report["sessions"][1]["front_page"] is None


# --- findings of the verification pass --------------------------------------------------------------------------

def test_a_v2_analysis_archive_holding_another_runs_record_is_refused(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    foreign = interpretation_record(live(opening(), "a-different-run"), narrative(), CONTEXT, "0.0.9",
                                    digest(CONTEXT))
    assert foreign["origin"]["run_id"] != opening()["run"]["run_id"]
    opening_archive(folder, v2_record=foreign)
    row = amon_ledger.admit([folder / ORIGIN])[0]
    assert not row["admitted"] and "record of a different run" in row["reason"]


def front_rows(refused_observed):
    admitted = dict(file="a.zip", session="2026-12-08", checkpoint="OPEN_30M", observed="2026-12-08T14:30:00+00:00",
                    run_id="a", admitted=True, edition="analysis", run_state=dict(published=True))
    refused = dict(file="b.zip", session="2026-12-08", checkpoint="HOURLY_1100", observed=refused_observed,
                   run_id="b", admitted=False, edition=None, reason="refused by the desk",
                   run_state=dict(published=True, validation="PASS", mode="LIVE"))
    return [admitted, refused]


@pytest.mark.parametrize("observed", ["2026-12-08T16:00:00+00:00", None])
def test_a_run_the_brief_published_and_the_desk_refused_holds_with_or_without_a_time(observed):
    front = amon_publish.front_page(front_rows(observed))
    assert front["status"] == "hold" and "b.zip" in front["reasons"][0]


def test_a_publish_handoff_refuses_a_revision_that_is_not_a_clean_commit(tmp_path):
    folder, out, _, _ = two_editions(tmp_path)
    flag = tmp_path / "flag.json"
    flag.write_text('{"flags": {"automatic_publication": true}}')
    site, private, _ = desk(folder, out)
    kwargs = dict(mode="publish", variant="release", checks=GOOD, flags=flag)
    clean = amon_publish.build_handoff(out / "editions.jsonl", out / "records.json", site, private,
                                       code_revision="abc123", **kwargs)
    assert clean["deployable"] is True
    for revision in ("abc123-dirty", "unknown"):
        doc = amon_publish.build_handoff(out / "editions.jsonl", out / "records.json", site, private,
                                         code_revision=revision, **kwargs)
        assert doc["status"] == "hold" and not doc["deployable"]
        assert any("not a clean commit" in r for r in doc["hold_reasons"])


def test_the_driver_marks_a_dirty_working_tree(tmp_path, monkeypatch):
    auto = load_script("autopublish")
    repo = tmp_path / "repo"
    repo.mkdir()
    for args in (["init", "-q"], ["config", "user.name", "t"], ["config", "user.email", "t@example.invalid"]):
        subprocess.run(["git", "-C", str(repo), *args], check=True)
    (repo / "a.txt").write_text("a")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-q", "-m", "x"], check=True)
    monkeypatch.setattr(auto, "REPO", repo)
    assert not auto.code_revision().endswith("-dirty")
    (repo / "b.txt").write_text("b")
    assert auto.code_revision().endswith("-dirty")


def test_the_comparison_names_receipts_it_cannot_read_and_does_not_accept_them(tmp_path):
    rows = matched_days(tmp_path)
    ledger_file(tmp_path / "editions.jsonl", rows)
    (tmp_path / "2026-12-08_market-brief-receipt-junk_1.zip").write_text("not a zip")
    with zipfile.ZipFile(tmp_path / "2026-12-08_market-brief-receipt-partial_2.zip", "w") as z:
        z.writestr("receipt.json", json.dumps(dict(checkpoint="CLOSE_1M")))
    report = shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=2)
    assert {u["file"] for u in report["unreadable_receipts"]} == {
        "2026-12-08_market-brief-receipt-junk_1.zip", "2026-12-08_market-brief-receipt-partial_2.zip"}
    assert report["window_agrees"] is False and report["accepted"] is False


def test_the_comparison_is_accepted_only_when_all_six_criteria_hold(tmp_path, monkeypatch):
    rows = matched_days(tmp_path)
    ledger_file(tmp_path / "editions.jsonl", rows)
    ledger_sha = hashlib.sha256((tmp_path / "editions.jsonl").read_bytes()).hexdigest()
    good = tmp_path / "handoff.json"
    good.write_text(json.dumps(dict(status="current", hold_reasons=[], inputs=dict(ledger_sha256=ledger_sha))))
    monkeypatch.setattr(shadow, "blob_sha", lambda repo, sha: "same")
    monkeypatch.setattr(shadow, "original_sha", lambda inputs, file: "same")
    report = shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=2, handoff=good, blobs=tmp_path)
    assert report["accepted"] is True and report["not_evaluated"] == []
    # a handoff built from another ledger, one with a hold, and one that is not a handoff each fail C6
    for body in (dict(status="current", hold_reasons=[], inputs=dict(ledger_sha256="0" * 64)),
                 dict(status="hold", hold_reasons=["x"], inputs=dict(ledger_sha256=ledger_sha)),
                 dict(inputs=dict(ledger_sha256=ledger_sha))):
        good.write_text(json.dumps(body))
        assert shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=2, handoff=good,
                              blobs=tmp_path)["accepted"] is False
    with pytest.raises(ValueError, match="at least 1"):
        shadow.compare(tmp_path, tmp_path / "editions.jsonl", sessions=0)
