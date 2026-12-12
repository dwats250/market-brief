"""The edition ledger: every production run archive offered to the accepted Amon Hen gate (MI-CONVERGENCE-03 WP2).

Promotes the edition-admission proof of MI-CONVERGENCE-02 (P2, P2b) into the native renderer. Each run archive gets
one ledger row, admitted or refused with the gate's own reason, and the admitted rows are the edition list
`amon_replay.build` reads in place of the hand-written `experiments/amon-hen/replays.json` (which keeps working).

Admission is the accepted gate, unchanged: `amon_replay.inputs` for the run itself and
`continuity.admit_interpretation` (schema, content hash, origin, session) for a carried interpretation. A carried
interpretation is looked up, in this order, in (a) `interpretation_record.json` inside a v2 run archive
(`mb-run-archive/2`), (b) the record production stored in a continuity bundle, (c) the record recomputed from its
origin run's archive (the accepted builder's own rule). There is no relaxed lineage rule: a record whose hash does not
verify, or whose origin run is not itself an admitted edition, is refused.

A refresh run that published no page because no interpretation of its session was admitted may, with the desk flag
`data_only_editions` (experiments/amon-hen/desk-flags.json, default off), become a data-only edition: this run's own
observations under the data-only heading, no analysis, nothing from an earlier or rejected analysis. The ledger
records it as such.

    python -m market_brief.amon_ledger --inputs <archives> --ledger <out>/editions.jsonl --records <out>/records.json

Offline: no network, no model, no write outside the two named outputs.
"""
import argparse
import collections
import hashlib
import json
import re
import zipfile
from pathlib import Path

from .continuity import CONTINUITY_SCHEMA, _hash_ok, admit_interpretation

LEDGER_SCHEMA = "amon-edition-ledger/2"
LEDGER_SCHEMAS = ("amon-edition-ledger/1", LEDGER_SCHEMA)  # /1 (MI-CONVERGENCE-03) reads without row binding
RECORDS_SCHEMA = "amon-interpretation-records/1"
ARCHIVE_V2 = "mb-run-archive/2"
RECORD_MEMBER = "interpretation_record.json"
FLAG = "data_only_editions"
# The desk's own flag file (not config/experiments.json: these flags change no production run, only the local build).
DESK_FLAGS = Path(__file__).resolve().parents[2] / "experiments" / "amon-hen" / "desk-flags.json"
RUN_ARCHIVE = re.compile(r"^\d{4}-\d\d-\d\d_market-brief-run-[A-Z0-9_]+-\d+_\d+\.zip$")
CONTINUITY_BUNDLE = re.compile(r"^\d{4}-\d\d-\d\d_market-brief-continuity_\d+\.zip$")
NO_INTERPRETATION = "no accepted interpretation for this session"
# Edition kinds a ledger row can carry.
ANALYSIS, CARRIED, DATA_ONLY, DATA_ONLY_UNPUBLISHED = "analysis", "carried", "data_only", "data_only_unpublished"


def enabled(name=FLAG, path=None):
    """A desk flag: on only when the flag file says exactly `true`; anything unreadable reads as off."""
    try:
        flags = json.loads(Path(path or DESK_FLAGS).read_text()).get("flags", {})
    except (OSError, ValueError, AttributeError):
        return False
    return isinstance(flags, dict) and flags.get(name) is True


def sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def record_digest(record):
    """sha256 of an interpretation record in canonical form (sorted keys, compact). A ledger row pins the record it
    renders by this digest, so the pin does not depend on the key order the records file happens to keep."""
    return hashlib.sha256(json.dumps(record, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False).encode("utf-8")).hexdigest()


def read_ledger(path):
    """(header, rows) of a generated ledger; refuses a file that is not one (AH-AUTOPUBLICATION-01)."""
    lines = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    if not lines or lines[0].get("schema") not in LEDGER_SCHEMAS:
        raise ValueError(f"{Path(path).name} is not an edition ledger ({LEDGER_SCHEMA})")
    return lines[0], lines[1:]


def load_records(ledger, records_path):
    """The stored interpretation records a ledger relied on, after checking the file is the one the ledger header
    pins (AH-AUTOPUBLICATION-01, closes MI-CONVERGENCE-03 B-7). A swapped, edited or stale records file refuses."""
    header, _ = read_ledger(ledger)
    data = Path(records_path).read_bytes()
    if header.get("records_sha256") != hashlib.sha256(data).hexdigest():
        raise ValueError(f"{Path(records_path).name} is not the records file the ledger header pins")
    body = json.loads(data)
    if body.get("schema") != RECORDS_SCHEMA:
        raise ValueError(f"{Path(records_path).name} is not an interpretation records file ({RECORDS_SCHEMA})")
    return body["records"]


def _members(archive):
    """(folder, read) for a run archive: `read(name)` returns the member's bytes or None."""
    entry, = [n for n in archive.namelist() if Path(n).name == "metadata.json"]
    folder = Path(entry).parent
    names = set(archive.namelist())

    def read(name):
        member = str(folder / name)
        return archive.read(member) if member in names else None
    return folder, read


def run_state(path):
    """What a run archive says about its own run, read without the gate (identity and state for the ledger only)."""
    try:
        with zipfile.ZipFile(path) as archive:
            folder, read = _members(archive)
            meta = json.loads(read("metadata.json"))
            evidence = read("evidence.json")
            run = json.loads(evidence)["run"] if evidence is not None else {}
    except Exception as exc:  # noqa: BLE001 - an unreadable archive is recorded, never raised
        return dict(error=f"{type(exc).__name__}: {exc}")
    return dict(run_id=run.get("run_id") or meta.get("run_id") or folder.name,
                session=(run.get("session") or {}).get("date"),
                checkpoint=run.get("checkpoint") or meta.get("checkpoint"),
                observed=run.get("target_time") or meta.get("target_time"), code_revision=meta.get("code_revision"),
                validation=meta.get("validation"), published=meta.get("published"),
                publication=meta.get("publication"), error=meta.get("error"), mode=meta.get("mode"),
                experiment=bool(meta.get("experiment") or run.get("experiment")),
                archive_schema=meta.get("archive_schema"))


def archive_record(path):
    """The interpretation record a v2 run archive holds (frozen interface 1), or None for a v1 archive.

    Raises ValueError when a v2 archive's record is present but malformed or fails its own content hash."""
    with zipfile.ZipFile(path) as archive:
        _, read = _members(archive)
        meta = json.loads(read("metadata.json"))
        if meta.get("archive_schema") != ARCHIVE_V2:
            return None
        data = read(RECORD_MEMBER)
    if data is None:
        return None
    record = json.loads(data)
    if record is None:
        return None
    if not isinstance(record, dict) or record.get("kind") != "interpretation" or not _hash_ok(record):
        raise ValueError(f"{RECORD_MEMBER} in {Path(path).name} fails its own content hash")
    return record


def bundle_records(path):
    """(records, failing) from one continuity bundle: every interpretation record inside it, hash verified."""
    with zipfile.ZipFile(path) as archive:
        bundle = json.loads(archive.read("bundle.json"))
    found, failing = [], 0

    def walk(node):
        nonlocal failing
        if isinstance(node, dict):
            if node.get("kind") == "interpretation" and "content_hash" in node:
                if _hash_ok(node):
                    found.append(node)
                else:
                    failing += 1
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
    walk(bundle)
    return found, failing


def stored_records(run_archives, bundles):
    """(records, sources, stats): every stored interpretation record, keyed by content hash.

    v2 run archives first; a continuity bundle record is kept only for an origin run no v2 archive covers, so the
    record inside the run's own archive wins where both exist."""
    records, sources = {}, {}
    stats = collections.Counter()
    for path in sorted(run_archives):
        try:
            record = archive_record(path)
        except ValueError:
            stats["archive_records_failing_hash"] += 1
            continue
        if record is not None:
            stats["archive_records"] += 1
            records.setdefault(record["content_hash"], record)
            sources.setdefault(record["content_hash"], f"{RECORD_MEMBER} in {Path(path).name}")
    covered = {r["origin"].get("run_id") for r in records.values()}
    for path in sorted(bundles):
        stats["bundles_read"] += 1
        found, failing = bundle_records(path)
        stats["bundle_records_failing_hash"] += failing
        for record in found:
            if record["origin"].get("run_id") in covered and record["content_hash"] not in records:
                stats["bundle_records_superseded_by_archive"] += 1
                continue
            records.setdefault(record["content_hash"], record)
            sources.setdefault(record["content_hash"], f"continuity bundle {Path(path).name}")
    stats["records"] = len(records)
    return records, sources, dict(sorted(stats.items()))


def own_record(edition, records):
    """The stored record of an origin edition's own interpretation, verified against that archive, else None.

    An origin edition (its own analysis, nothing carried) renders the record production stored that day when there
    is one: the same object the refreshes that carried it cite by hash. It must be a hash-verified interpretation
    record of this exact run: same run id, mode, checkpoint, evidence cutoff, evidence hash and session."""
    own = edition["kwargs"].get("interpretation")
    if not own or edition["meta"].get("interpretation") or not records:
        return None
    run_id = edition["run_id"]
    matches = [r for r in records.values() if isinstance(r, dict) and (r.get("origin") or {}).get("run_id") == run_id]
    if not matches or any(r["content_hash"] == own["content_hash"] for r in matches):
        return None  # nothing stored, or today's recomputation is the stored record
    verified = [r for r in matches if verify_own(r, edition)]
    if len(verified) > 1:
        raise ValueError(f"ambiguous stored interpretation records for {run_id}")
    if not verified:
        raise ValueError(f"stored interpretation record for {run_id} does not match its run archive")
    return verified[0]


def verify_own(record, edition):
    packet, meta = edition["packet"], edition["meta"]
    origin, run = record.get("origin") or {}, packet["run"]
    return (record.get("schema_version") == CONTINUITY_SCHEMA and record.get("kind") == "interpretation"
            and _hash_ok(record) and origin.get("run_id") == edition["run_id"] and origin.get("mode") == run["mode"]
            and origin.get("checkpoint") == run["checkpoint"] and origin.get("target_time") == run["target_time"]
            and origin.get("evidence_hash") == meta.get("evidence_hash")
            and not origin.get("commissioning") and not origin.get("experiment")
            and (record.get("session") or {}).get("date") == run["session"]["date"])


def data_only_inputs(path, source):
    """A refresh run that published nothing because no interpretation of its session was admitted, as a data-only
    edition (flag `data_only_editions`). Fails closed: the evidence hash, the run identity, a production LIVE
    refresh, the run's own recorded refusal, and the gates the live data-only refresh path uses
    (`cli.refresh_data_only`: current premarket coverage and a usable print from this session)."""
    from .amon_replay import checked
    from .cli import current_session_gate, missing_prints_reason
    from .schedule import CHECKPOINT_KINDS, checkpoint_kind

    with zipfile.ZipFile(path) as archive:
        folder, read = _members(archive)
        meta = json.loads(read("metadata.json"))
        evidence = read("evidence.json")
        if evidence is None:
            raise ValueError("archive has no evidence.json")
        packet = checked(json.loads(evidence), meta.get("evidence_hash"), "evidence")
    run = packet["run"]
    if (meta.get("mode") != "LIVE" or run.get("mode") != "LIVE" or meta.get("experiment") or run.get("experiment")
            or meta.get("commissioning") or run.get("commissioning")):
        raise ValueError("not a production LIVE run")
    run_id = run.get("run_id", folder.name)
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", run_id) or folder.name != run_id:
        raise ValueError("invalid run identity")
    if run.get("checkpoint") not in CHECKPOINT_KINDS or checkpoint_kind(run["checkpoint"]) != "refresh":
        raise ValueError(f"{run['checkpoint']} is not a deterministic refresh checkpoint")
    if meta.get("published") is True or meta.get("publication") or meta.get("interpretation"):
        raise ValueError("the run published a page or carried an interpretation")
    if not str(meta.get("error") or "").startswith(NO_INTERPRETATION):
        raise ValueError("the run did not record that no interpretation of its session was admitted")
    if not packet["coverage"].get("current_premarket"):
        raise ValueError(missing_prints_reason(packet))
    # A production LIVE checkpoint is a scheduled run; the gate's own remaining checks apply unchanged.
    prints, refusal = current_session_gate(packet, meta, True)
    if prints is None:
        raise ValueError(refusal)
    details = dict(basis="no_accepted_analysis", checkpoint=run["checkpoint"],
                   scheduled_at=meta.get("scheduled_checkpoint_at") or run.get("scheduled_checkpoint_at"),
                   reason=meta["error"], evidence_hash=meta["evidence_hash"], current_prints=len(prints),
                   latest_print=max(prints).isoformat(), published_that_day=False)
    # In memory only: the archive's own metadata is not rewritten. The desk lists the edition as data only.
    meta = dict(meta, publication="DATA_ONLY", data_only=details)
    return dict(run_id=run_id, packet=packet, meta=meta, legacy=None, kwargs=dict(data_only=details), source=source)


def edition_inputs(path, entry):
    """The builder's reader for one manifest entry: the accepted gate, or the flagged data-only reader."""
    from .amon_replay import inputs
    if entry.get("edition") == DATA_ONLY_UNPUBLISHED:
        if not enabled(FLAG):
            raise ValueError(f"data-only ledger editions are off (flag {FLAG})")
        return data_only_inputs(path, entry["source"])
    return inputs(path, entry["source"])


def manifest_entries(path):
    """The edition list `amon_replay.build` reads: the hand-written JSON list, or a ledger's admitted rows."""
    path = Path(path)
    if path.suffix != ".jsonl":
        return json.loads(path.read_text())
    header, rows = read_ledger(path)
    bound = header["schema"] == LEDGER_SCHEMA
    return [dict(file=r["file"], source=r["source"], sha256=r["sha256"], edition=r["edition"],
                 **(dict(bind={k: r.get(k) for k in BOUND_FIELDS}) if bound else {}))
            for r in rows if r["admitted"]]


# What a ledger row pins about the edition the desk builds from it (AH-AUTOPUBLICATION-01).
BOUND_FIELDS = ("run_id", "session", "checkpoint", "observed", "edition", "interpretation_hash", "record_sha256")


def bind_edition(entry, edition):
    """The desk's check that the edition it just read is the edition the ledger row admitted.

    A ledger row names an archive by file and sha256; this binds the row to what the gate then produced from it: the
    same run, session, checkpoint, evidence time and kind, and the same interpretation record (its content hash and
    its canonical digest). A ledger paired with another run's records, a row edited after admission, or an archive
    that now yields a different record refuses the build instead of rendering something the ledger never admitted.
    A hand-written list carries no binding and is not checked (that is the rollback path)."""
    pinned = entry.get("bind")
    if pinned is None:
        return
    run = edition["packet"]["run"]
    interpretation = edition["kwargs"].get("interpretation")
    actual = dict(run_id=edition["run_id"], session=run["session"]["date"], checkpoint=run["checkpoint"],
                  observed=run["target_time"], edition=_edition_kind(edition),
                  interpretation_hash=interpretation["content_hash"] if interpretation else None,
                  record_sha256=record_digest(interpretation) if interpretation else None)
    wrong = sorted(k for k in BOUND_FIELDS if pinned.get(k) != actual[k])
    if wrong:
        raise ValueError(f"ledger row for {entry['file']} does not bind the edition built from it: "
                         + ", ".join(wrong))


def _edition_kind(edition):
    meta = edition["meta"]
    if meta.get("publication") == "DATA_ONLY":
        return DATA_ONLY_UNPUBLISHED if (meta.get("data_only") or {}).get("published_that_day") is False else DATA_ONLY
    return CARRIED if meta.get("interpretation") else ANALYSIS


def _published(meta):
    """Whether the run published a page at the time: True or False as the run recorded it, None for a historical
    (v0) run that predates the flag."""
    return meta.get("published") if isinstance(meta.get("published"), bool) else None


def _provenance(meta, state, basis, matches, publication=None, reconstruction=()):
    """How an admitted edition relates to what was published that day (AH-AUTOPUBLICATION-01).

    publication: published_at_time (the run published this checkpoint), reconstructed_no_page (the run published
    nothing; the edition exists only in the desk), unknown_historical (a v0 run that predates the flag).
    record_basis: where the rendered interpretation record came from: archive_v2, continuity_bundle, recomputed,
    origin_edition (carried, resolved through its origin), or None (no interpretation on the page).
    record_matches_current_code: whether today's code recomputes that record's content hash (False means the
    stored record is rendered through the current renderer though today's code would write a different one)."""
    published = _published(meta)
    return dict(publication=publication or ("published_at_time" if published else
                                            "unknown_historical" if published is None else "not_published"),
                record_basis=basis, record_matches_current_code=matches,
                archive_schema=state.get("archive_schema") or "mb-run-archive/1",
                reconstruction=sorted(reconstruction))


def admit(paths, records=None, sources=None, data_only=False):
    """One ledger row per run archive, admitted or refused with its reason. Rows follow `paths` order.

    Rules beyond the accepted gate are the ones `amon_replay.build` enforces by raising for the whole site: a carried
    interpretation resolves to an admitted origin edition, and a (session, checkpoint) appears once (the later run
    supersedes the earlier). A v2 run archive is held to its own contract (AH-AUTOPUBLICATION-01): an accepted
    edition's `interpretation_record.json` must be present and verify, and a carried one must be the record its
    metadata names; a contradiction refuses the edition instead of falling back to another source."""
    from .amon_replay import inputs
    records, sources = records or {}, sources or {}
    rows, loaded, unpublished, states = [], {}, {}, {}
    for path in paths:
        path = Path(path)
        state = states[path.name] = run_state(path)
        row = dict(file=path.name, sha256=sha256_file(path), source=f"production run archive {path.name}",
                   admitted=False, edition=None, reason=None, interpretation_from=None, carried_from=None,
                   interpretation_hash=None, record_sha256=None, provenance=None,
                   **{k: state.get(k) for k in ("run_id", "session", "checkpoint", "observed", "code_revision")})
        try:
            edition = inputs(path, row["source"])
        except Exception as exc:  # noqa: BLE001 - the gate refuses by raising; the ledger records why
            row["reason"] = f"{type(exc).__name__}: {exc}"
            row["run_state"] = {k: state.get(k) for k in ("validation", "published", "publication", "error", "mode",
                                                          "experiment")}
            if data_only and str(state.get("error") or "").startswith(NO_INTERPRETATION):
                try:
                    unpublished[path.name] = data_only_inputs(path, row["source"])
                except Exception as refusal:  # noqa: BLE001
                    row["data_only_refusal"] = f"{type(refusal).__name__}: {refusal}"
            rows.append(row)
            continue
        packet, meta = edition["packet"], edition["meta"]
        row.update(run_id=edition["run_id"], session=packet["run"]["session"]["date"],
                   checkpoint=packet["run"]["checkpoint"], observed=packet["run"]["target_time"],
                   edition=_edition_kind(edition),
                   carried_from=(meta.get("interpretation") or {}).get("run_id"))
        row["run_state"] = {k: state.get(k) for k in ("validation", "published", "publication", "error", "mode",
                                                      "experiment")}
        conflict = _v2_conflict(path, row["edition"], meta, row["run_id"])
        if conflict:
            row["reason"] = f"ValueError: {conflict}"
            rows.append(row)
            continue
        loaded[path.name] = (path, edition)
        rows.append(row)

    origins = {}  # origin run id -> (row, the interpretation it renders, where that record came from)
    for row in rows:
        if row["file"] in loaded and row["edition"] == ANALYSIS:
            edition = loaded[row["file"]][1]
            try:
                stored = own_record(edition, records)
            except ValueError as exc:
                row["reason"] = f"ValueError: {exc}"
                continue
            record = stored or edition["kwargs"]["interpretation"]
            where = sources.get(record["content_hash"], "stored record") if stored else "own run (recomputed)"
            held = sources.get(record["content_hash"])  # a stored record, even one today's code also recomputes
            basis = ("archive_v2" if held and held.startswith(RECORD_MEMBER) else
                     "continuity_bundle" if held else "recomputed")
            matches = record["content_hash"] == edition["kwargs"]["interpretation"]["content_hash"]
            restored = basis == "continuity_bundle" and not matches
            origins[edition["run_id"]] = (row, record, where, basis, matches)
            row.update(admitted=True, interpretation_from=where, reason="accepted publication: own analysis",
                       interpretation_hash=record["content_hash"], record_sha256=record_digest(record),
                       provenance=_provenance(edition["meta"], states[row["file"]], basis, matches,
                                              reconstruction=["record_restored_from_continuity_bundle"]
                                              if restored else ()))
        elif row["file"] in loaded and row["edition"] == DATA_ONLY:
            row.update(admitted=True, reason="accepted publication: data-only page published that day",
                       provenance=_provenance(loaded[row["file"]][1]["meta"], states[row["file"]], None, None))
    for row in rows:
        if row["file"] not in loaded or row["edition"] != CARRIED:
            continue
        path, edition = loaded[row["file"]]
        carried = edition["meta"]["interpretation"]
        found, where = None, None
        try:
            own = archive_record(path)
        except ValueError as exc:
            row["reason"] = f"ValueError: {exc}"
            continue
        if own is not None and own["content_hash"] == carried["content_hash"]:
            found, where = own, f"{RECORD_MEMBER} in {path.name}"
        elif carried["content_hash"] in records:
            found, where = records[carried["content_hash"]], sources.get(carried["content_hash"], "stored record")
        origin = origins.get(carried["run_id"])
        if found is None and origin and origin[1]["content_hash"] == carried["content_hash"]:
            found, where = origin[1], origin[2]
        record, reason = admit_interpretation({"interpretation": found}, edition["packet"])  # the accepted gate
        if not record or any(record["origin"][k] != carried[k] for k in ("run_id", "checkpoint", "target_time")):
            row["reason"] = reason or "carried interpretation identity mismatch"
            continue
        if origin is None or not origin[0]["admitted"]:
            row["reason"] = "carried interpretation's origin run is not an admitted edition"
            continue
        if origin[1]["content_hash"] != carried["content_hash"]:
            row["reason"] = "carried interpretation is not the record its origin edition renders"
            continue
        basis = ("archive_v2" if where.startswith(RECORD_MEMBER) else
                 "continuity_bundle" if where.startswith("continuity bundle") else "origin_edition")
        row.update(admitted=True, interpretation_from=where,
                   reason=f"carried interpretation admitted by the strict check ({where})",
                   interpretation_hash=origin[1]["content_hash"], record_sha256=record_digest(origin[1]),
                   provenance=_provenance(edition["meta"], states[row["file"]], basis, origin[4],
                                          reconstruction=origin[0]["provenance"]["reconstruction"]))

    for row in rows:  # flagged: a refresh with no admitted interpretation of its session publishes data only
        edition = unpublished.get(row["file"])
        if edition is None:
            continue
        earlier = [r for r in rows if r["admitted"] and r["session"] == row["session"]
                   and r["edition"] in (ANALYSIS, CARRIED) and r["observed"] < row["observed"]]
        if earlier:
            row["data_only_refusal"] = (f"an interpretation of this session was admitted earlier "
                                        f"({earlier[0]['checkpoint']}); a data-only page would hide it")
            continue
        row.update(admitted=True, edition=DATA_ONLY_UNPUBLISHED, refused_reason=row["reason"],
                   reason=f"data-only: no interpretation of this session was admitted (flag {FLAG})",
                   provenance=_provenance(edition["meta"], states[row["file"]], None, None,
                                          publication="reconstructed_no_page",
                                          reconstruction=["no_page_published_that_day"]))

    latest = {}
    for row in rows:  # one edition per (session, checkpoint): the later archive supersedes
        if row["admitted"]:
            key = (row["session"], row["checkpoint"])
            if key in latest:
                older, newer = sorted((latest[key], row), key=lambda r: (r["observed"], r["file"]))
                older.update(admitted=False, reason=f"superseded by {newer['file']}")
                latest[key] = newer
            else:
                latest[key] = row
    admitted_origins = {r["run_id"] for r in rows if r["admitted"] and r["edition"] == ANALYSIS}
    for row in rows:
        if row["admitted"] and row["edition"] == CARRIED and row["carried_from"] not in admitted_origins:
            row.update(admitted=False, reason="carried interpretation's origin edition was superseded")
    return rows


def _v2_conflict(path, kind, meta, run_id=None):
    """Why a v2 run archive contradicts its own contract, or None. A v1 archive has no contract to break."""
    try:
        record = archive_record(path)
    except ValueError as exc:
        return str(exc)
    if (meta.get("archive_schema") != ARCHIVE_V2 or kind not in (ANALYSIS, CARRIED)):
        return None
    if record is None:
        return f"v2 archive has no {RECORD_MEMBER} for its accepted edition"
    carried = (meta.get("interpretation") or {}).get("content_hash")
    if kind == ANALYSIS and (record.get("origin") or {}).get("run_id") != run_id:
        return f"{RECORD_MEMBER} is the record of a different run than the one this archive holds"
    if kind == CARRIED and record["content_hash"] != carried:
        return f"{RECORD_MEMBER} contradicts the interpretation this run's metadata names"
    return None


def summary(rows):
    """Admitted and refused counts, refusals grouped by what the run itself recorded."""
    reasons = collections.Counter()
    for row in rows:
        if row["admitted"]:
            continue
        state = row.get("run_state")
        if state and state.get("experiment"):
            reasons["run was an experiment"] += 1
        elif state and state.get("mode") not in (None, "LIVE"):
            reasons[f"run was not production (mode={state.get('mode')})"] += 1
        elif state and (state.get("validation") not in ("PASS", "DEGRADED") or state.get("published") is not True):
            reasons[f"run was not an accepted publication (validation={state.get('validation')}, "
                    f"published={state.get('published')})"] += 1
        else:
            reasons[re.sub(r"[0-9a-f]{8,}|\d{4}-\d\d-\d\d\S*|\S+\.zip", "<id>", row["reason"] or "")] += 1
    admitted = [r for r in rows if r["admitted"]]
    return dict(archives_offered=len(rows), admitted=len(admitted), refused=len(rows) - len(admitted),
                refusal_reasons=dict(sorted(reasons.items())),
                admitted_by_edition=dict(sorted(collections.Counter(r["edition"] for r in admitted).items())),
                admitted_by_interpretation_source=dict(sorted(collections.Counter(
                    re.sub(r" \S+\.zip$", "", r["interpretation_from"]) for r in admitted
                    if r["interpretation_from"]).items())))


def write(rows, ledger, records, sources, records_path, data_only):
    """Write the ledger (header line, then one row per archive) and the stored-record file it relies on."""
    # Records keep their stored key order: the renderer lists a record's evidence in that order, so sorting the keys
    # would change the page though not the content hash. Order is deterministic (archives and bundles by file name).
    body = json.dumps(dict(schema=RECORDS_SCHEMA, records=records, sources=sources),
                      separators=(",", ":"), ensure_ascii=False) + "\n"
    Path(records_path).write_text(body, encoding="utf-8")
    header = dict(schema=LEDGER_SCHEMA, archives_offered=len(rows), data_only_editions=bool(data_only),
                  records_file=Path(records_path).name, records_sha256=hashlib.sha256(body.encode()).hexdigest())
    Path(ledger).write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in [header, *rows]), encoding="utf-8")


def generate(inputs, ledger, records_path, flags=None):
    """Offer every run archive in `inputs` to the gate; write the ledger and the stored records. Returns the rows."""
    inputs = Path(inputs)
    global DESK_FLAGS
    if flags is not None:  # a labelled local review of candidate flags; the repository's flag file is never edited
        DESK_FLAGS = Path(flags)
    data_only = enabled(FLAG)
    runs = sorted(p for p in inputs.iterdir() if RUN_ARCHIVE.match(p.name))
    bundles = sorted(p for p in inputs.iterdir() if CONTINUITY_BUNDLE.match(p.name))
    records, sources, _ = stored_records(runs, bundles)
    rows = admit(runs, records, sources, data_only)
    write(rows, ledger, records, sources, records_path, data_only)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, required=True, help="folder of production run archives and bundles")
    parser.add_argument("--ledger", type=Path, required=True, help="the edition ledger to write (.jsonl)")
    parser.add_argument("--records", type=Path, required=True, help="the stored interpretation records to write")
    parser.add_argument("--desk-flags", type=Path,
                        help="local review only: a desk flag file to read in place of desk-flags.json")
    args = parser.parse_args()
    print(json.dumps(summary(generate(args.inputs, args.ledger, args.records, args.desk_flags)), indent=1))
