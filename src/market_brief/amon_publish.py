"""The deterministic publication handoff for the automatic Amon Hen desk (AH-AUTOPUBLICATION-01).

The edition ledger (`amon_ledger`) says which production runs become editions; `amon_replay.build` turns them into a
served tree and a private record. This module is the contract between that build and whatever would publish it: one
JSON document, `amon-publication-handoff/1`, that pins everything a publisher needs to decide and a verifier needs to
re-derive, and nothing that varies from run to run (no clock, no path, no environment).

    handoff = build_handoff(ledger, records, site, private, mode="shadow", code_revision=..., variant="release")
    problems = verify(handoff_path, ledger, records, site, private)

Two modes. `shadow` is what a ten-session comparison produces: a complete handoff that is never deployable.
`publish` additionally requires the desk flag `automatic_publication` (experiments/amon-hen/autopublish.json, off);
without it `build_handoff` refuses. Nothing in the scheduled workflow, the CLI or any collector calls this module.

A handoff is `hold` (not publishable) when any of these is true: the ledger and its records file do not bind, the
served tree is not the tree the private manifest pins, the built editions are not exactly the ledger's admitted rows,
the front page is not the newest admitted edition, the desk refused a run the Brief published that is newer than the
front page, no edition was admitted, or a recorded gate failed (release scan, links, identical rebuild). Otherwise it
is `current` (the front page is the newest run offered) or `fallback` (newer runs were refused because the Brief
itself did not publish them, so the desk keeps the previous edition and the handoff says so).

Offline and read-only: it reads the ledger, the records file, the served tree and the private manifest.
"""
import hashlib
import json
import re
from pathlib import Path

from .amon_ledger import (
    ANALYSIS,
    ARCHIVE_V2,
    CARRIED,
    LEDGER_SCHEMA,
    enabled,
    load_records,
    read_ledger,
    record_digest,
)

HANDOFF_SCHEMA = "amon-publication-handoff/1"
FLAG = "automatic_publication"
MODES = ("shadow", "publish")
ROOT = Path(__file__).resolve().parents[2]
AUTOPUBLISH_FLAGS = ROOT / "experiments" / "amon-hen" / "autopublish.json"
ROLLBACK_PIN = ROOT / "experiments" / "amon-hen" / "rollback-pin.json"
# Refusal classes a ledger row can fall into (see `refusal_class`).
BRIEF_DID_NOT_PUBLISH, DESK_REFUSED_PUBLISHED, SUPERSEDED, EXPERIMENT, NOT_PRODUCTION = (
    "brief_did_not_publish", "desk_refused_a_published_run", "superseded", "experiment", "not_production")


def flag_enabled(path=None):
    return enabled(FLAG, path or AUTOPUBLISH_FLAGS)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def served_list(served):
    """The sorted `sha256  path` text of a served tree, byte for byte the format of the frozen manifests."""
    return "".join(f"{sha}  {path}\n" for path, sha in sorted(served.items(), key=lambda kv: kv[0].encode()))


def tree_files(root):
    """{relative path: sha256} for every file under `root`."""
    root = Path(root)
    return {p.relative_to(root).as_posix(): sha256_bytes(p.read_bytes())
            for p in sorted(root.rglob("*")) if p.is_file()}


def refusal_class(row):
    """What a refused ledger row is, in terms of what the Brief itself did with that run.

    brief_did_not_publish: the run's own record says it published nothing (failed validation, a rejected synthesis,
    a refusal). The desk agrees with the Brief, which is the expected refusal.
    experiment / not_production: a manual or non-production run, never an edition.
    superseded: a later run of the same checkpoint replaced it.
    desk_refused_a_published_run: the run published a page and the desk would not admit it. Blocking."""
    state = row.get("run_state") or {}
    if str(row.get("reason") or "").startswith("superseded by"):
        return SUPERSEDED
    if state.get("experiment"):
        return EXPERIMENT
    if state.get("mode") not in (None, "LIVE"):
        return NOT_PRODUCTION
    if state.get("published") is True:
        return DESK_REFUSED_PUBLISHED
    if row.get("run_state") is None and row.get("reason"):
        return DESK_REFUSED_PUBLISHED  # admitted by the gate, then refused by a ledger rule: the Brief published it
    return BRIEF_DID_NOT_PUBLISH


def _ranked(row):
    return (row.get("observed") or "", row["file"])


def front_page(rows):
    """The front page, the newest run offered, and every refused run newer than the front page.

    The desk's front page is the newest admitted edition (`amon_replay.build` sorts by evidence time). When a newer
    run was refused the desk keeps the previous edition; this names what it kept and what it passed over."""
    seen = [r for r in rows if r.get("observed")]
    admitted = [r for r in rows if r["admitted"]]
    front = max(admitted, key=_ranked) if admitted else None
    newest = max(seen, key=_ranked) if seen else None
    # A refused run with no readable time cannot be shown to be older than the front page. When the Brief published
    # it, it counts as newer; a refused run the Brief did not publish never blocks, so it is not listed.
    behind = [r for r in rows if not r["admitted"] and (
        (r.get("observed") and (front is None or r["observed"] > front["observed"]))
        or (not r.get("observed") and refusal_class(r) == DESK_REFUSED_PUBLISHED))]
    passed_over = [dict(file=r["file"], session=r["session"], checkpoint=r["checkpoint"], observed=r["observed"],
                        refusal=refusal_class(r), blocking=refusal_class(r) == DESK_REFUSED_PUBLISHED,
                        reason=re.sub(r"\S+\.zip", "<archive>", str(r.get("reason") or "")))
                   for r in sorted(behind, key=_ranked, reverse=True)]
    reasons = []
    if front is None:
        status = "hold"
        reasons.append("no archive was admitted as an edition")
    elif any(p["blocking"] for p in passed_over):
        status = "hold"
        reasons += [f"the desk refused a run the Brief published, newer than the front page: {p['file']}"
                    for p in passed_over if p["blocking"]]
    else:
        status = "fallback" if passed_over else "current"
    return dict(status=status, reasons=reasons,
                front_page=None if front is None else dict(
                    file=front["file"], session=front["session"], checkpoint=front["checkpoint"],
                    observed=front["observed"], run_id=front["run_id"], edition=front["edition"]),
                newest_offered=None if newest is None else dict(
                    file=newest["file"], session=newest["session"], checkpoint=newest["checkpoint"],
                    observed=newest["observed"], admitted=newest["admitted"]),
                crosses_session=bool(front and newest and front["session"] != newest["session"]),
                passed_over=passed_over)


def verify_binding(header, rows, records):
    """Problems binding the ledger to its records: what a build would otherwise render without noticing."""
    problems = []
    if header.get("schema") != LEDGER_SCHEMA:
        problems.append(f"the ledger is {header.get('schema')}, which does not bind its rows ({LEDGER_SCHEMA})")
        return problems, 0
    referenced = set()
    for row in rows:
        if not row["admitted"]:
            continue
        has_record = row["edition"] in (ANALYSIS, CARRIED)
        if has_record != (row.get("interpretation_hash") is not None and row.get("record_sha256") is not None):
            problems.append(f"{row['file']}: the row does not pin an interpretation record exactly when it needs one")
            continue
        if not has_record:
            continue
        referenced.add(row["interpretation_hash"])
        stored = records.get(row["interpretation_hash"])
        if stored is not None and record_digest(stored) != row["record_sha256"]:
            problems.append(f"{row['file']}: the records file holds a different record than the row pins")
    return problems, len(set(records) - referenced)


def rollback_block(hand_list=None, pin=None):
    """The hand-list rollback as the handoff states it, and whether the repository still matches its pin."""
    pin_path = Path(pin or ROLLBACK_PIN)
    pinned = json.loads(pin_path.read_text())
    hand = ROOT / pinned["hand_list"] if hand_list is None else Path(hand_list)
    actual = sha256_bytes(hand.read_bytes())
    return dict(base=pinned["base"], hand_list=pinned["hand_list"], hand_list_sha256=actual,
                hand_list_matches_pin=actual == pinned["hand_list_sha256"],
                accepted_editions=len(json.loads(hand.read_text())),
                variants={k: dict(served_files=v["served_files"], served_list_sha256=v["served_list_sha256"])
                          for k, v in sorted(pinned["variants"].items())},
                command=("python -m market_brief.amon_replay --inputs <pinned inputs> --manifest "
                         f"{pinned['hand_list']} --letters <pinned letters> --output <dir> --release"))


def build_handoff(ledger, records_path, site, private, *, mode, code_revision, variant, checks=None, rollback=None,
                  flags=None):
    """The handoff for one built desk. Pure: the same inputs give the same bytes.

    `checks` are the gate results the driver measured (release_scan_findings, links_checked, links_broken,
    rebuild_identical); a handoff without them is never deployable. `rollback` defaults to the repository's pin."""
    if mode not in MODES:
        raise ValueError(f"mode must be one of {MODES}")
    if mode == "publish" and not flag_enabled(flags):
        raise ValueError("automatic publication is disabled (experiments/amon-hen/autopublish.json)")
    header, rows = read_ledger(ledger)
    binding_problems = []
    try:
        records = load_records(ledger, records_path)
    except ValueError as exc:
        records = {}
        binding_problems.append(str(exc))
    more, unreferenced = verify_binding(header, rows, records)
    binding_problems += more
    problems = list(binding_problems)

    site, private = Path(site), Path(private)
    manifest_bytes = (private / "manifest.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    served = tree_files(site)
    if served != manifest["served"]:
        problems.append("the served tree is not the tree the private manifest pins")

    admitted = {r["run_id"]: r for r in rows if r["admitted"]}
    built = {e["run_id"]: e for e in manifest["editions"]}
    if set(built) != set(admitted):
        problems.append("the built editions are not exactly the ledger's admitted rows")
    fb = front_page(rows)
    if manifest["editions"] and fb["front_page"] and manifest["editions"][0]["run_id"] != fb["front_page"]["run_id"]:
        problems.append("the built front page is not the newest admitted edition")

    editions = []
    for run_id, e in sorted(built.items(), key=lambda kv: (kv[1]["observed"], kv[0]), reverse=True):
        row = admitted.get(run_id)
        if row is None:
            continue
        editions.append(dict(
            id=Path(e["native"]).parent.name, session=e["session"], checkpoint=e["checkpoint"],
            observed=e["observed"], run_id=run_id, kind=row["edition"],
            archive=dict(file=row["file"], sha256=row["sha256"], code_revision=row.get("code_revision")),
            native=dict(path=e["native"], sha256=served.get(e["native"])),
            original=None if e["original"] is None else dict(path=e["original"], sha256=e["original_sha256"]),
            interpretation=None if row["interpretation_hash"] is None else dict(
                content_hash=row["interpretation_hash"], record_sha256=row["record_sha256"],
                source=row["interpretation_from"], carried_from=row["carried_from"]),
            provenance=row["provenance"]))

    def count(key):
        out = {}
        for e in editions:
            for value in ([e["provenance"][key]] if not isinstance(e["provenance"][key], list)
                          else e["provenance"][key]):
                out[str(value)] = out.get(str(value), 0) + 1
        return dict(sorted(out.items()))
    needing = [e for e in editions if e["kind"] in (ANALYSIS, CARRIED)]
    v1 = [e for e in editions if e["provenance"]["archive_schema"] != ARCHIVE_V2]
    refused = [r for r in rows if not r["admitted"]]
    blocking = sorted(r["file"] for r in refused if refusal_class(r) == DESK_REFUSED_PUBLISHED)

    checks = dict(checks or {})
    gate_failures = []
    if not checks:
        gate_failures.append("no gate results were recorded for this tree")
    else:
        if checks.get("release_scan_findings") != 0:
            gate_failures.append("the release scan has findings")
        if checks.get("links_broken") != 0:
            gate_failures.append("the served tree has broken links")
        if checks.get("rebuild_identical") is not True:
            gate_failures.append("a second build was not identical")
    rollback = rollback if rollback is not None else rollback_block()
    if not rollback["hand_list_matches_pin"]:
        problems.append("the hand list differs from the rollback pin")

    passed_over_files = {p["file"] for p in fb["passed_over"]}
    older_blocking = [f"the desk refused a run the Brief published: {f}" for f in blocking
                      if f not in passed_over_files]
    unclean = ([f"the code revision is not a clean commit ({code_revision})"]
               if mode == "publish" and (code_revision == "unknown" or str(code_revision).endswith("-dirty")) else [])
    hold = problems + fb["reasons"] + older_blocking + unclean + gate_failures
    status = "hold" if hold else fb["status"]
    enabled_now = flag_enabled(flags)
    doc = dict(
        schema=HANDOFF_SCHEMA, mode=mode, variant=variant, status=status, hold_reasons=hold,
        deployable=bool(mode == "publish" and enabled_now and status != "hold"),
        automatic_publication_enabled=enabled_now,
        code=dict(revision=code_revision, renderer="amon_replay.build, native render(recorded=True)",
                  ledger_schema=header.get("schema")),
        inputs=dict(ledger_sha256=sha256_bytes(Path(ledger).read_bytes()),
                    records_sha256=header.get("records_sha256"), archives_offered=len(rows),
                    archives_admitted=len(admitted), archives_refused=len(refused),
                    refusals=dict(sorted(_tally(refusal_class(r) for r in refused).items())),
                    desk_refusals_of_published_runs=blocking),
        binding=dict(verified=not binding_problems, problems=binding_problems, records_unreferenced=unreferenced),
        holds=manifest["holds"], audience=manifest["audience"],
        front_page=fb["front_page"], newest_offered=fb["newest_offered"], fallback=dict(
            crosses_session=fb["crosses_session"], passed_over=fb["passed_over"]),
        editions=editions,
        counts=dict(editions=len(editions), by_kind=count_kind(editions),
                    publication=count("publication"), reconstruction=count("reconstruction")),
        served=dict(files=len(served), bytes=sum((site / p).stat().st_size for p in served),
                    list_sha256=sha256_bytes(served_list(served).encode())),
        private_manifest_sha256=sha256_bytes(manifest_bytes),
        checks=checks, rollback=rollback,
        archive_v2_dependency=dict(
            editions_needing_a_record=len(needing),
            records_from_archive_v2=sum(1 for e in needing if e["provenance"]["record_basis"] == "archive_v2"),
            records_from_continuity_bundle=sum(
                1 for e in needing if e["provenance"]["record_basis"] == "continuity_bundle"),
            records_through_origin_or_recomputed=sum(
                1 for e in needing if e["provenance"]["record_basis"] in ("origin_edition", "recomputed")),
            v1_archives=len(v1), v2_archives=len(editions) - len(v1),
            latest_v1_session=max((e["session"] for e in v1), default=None),
            earliest_v2_session=min((e["session"] for e in editions if e["provenance"]["archive_schema"]
                                     == ARCHIVE_V2), default=None)))
    return doc


def count_kind(editions):
    return dict(sorted(_tally(e["kind"] for e in editions).items()))


def _tally(values):
    out = {}
    for value in values:
        out[value] = out.get(value, 0) + 1
    return out


def dumps(doc):
    """The handoff as bytes: sorted keys, fixed indent, newline-terminated. The only serialisation that is pinned."""
    return (json.dumps(doc, sort_keys=True, indent=1, ensure_ascii=False) + "\n").encode("utf-8")


def verify(handoff_path, ledger, records_path, site, private, *, for_publication=False, flags=None):
    """Re-derive the handoff from its inputs and compare. Returns the problems; an empty list means the document
    on disk is exactly what these inputs produce. With `for_publication` it additionally refuses anything a
    deployment must not accept: a shadow handoff, a hold, a flag that is off, a missing gate result."""
    stored = json.loads(Path(handoff_path).read_text())
    problems = []
    if stored.get("schema") != HANDOFF_SCHEMA:
        return [f"not a publication handoff ({HANDOFF_SCHEMA})"]
    try:
        again = build_handoff(ledger, records_path, site, private, mode=stored["mode"], variant=stored["variant"],
                              code_revision=stored["code"]["revision"], checks=stored.get("checks"), flags=flags)
    except ValueError as exc:
        return [str(exc)]
    if dumps(again) != Path(handoff_path).read_bytes():
        problems.append("the handoff is not what its ledger, records, served tree and private record produce")
    if for_publication:
        if stored["mode"] != "publish":
            problems.append("a shadow handoff is never deployable")
        if stored["status"] == "hold" or stored["hold_reasons"]:
            problems.append("the handoff is on hold: " + "; ".join(stored["hold_reasons"]))
        if not stored["deployable"] or not again["deployable"]:
            problems.append("the handoff is not deployable")
        if not flag_enabled(flags):
            problems.append("automatic publication is disabled (experiments/amon-hen/autopublish.json)")
    return problems
