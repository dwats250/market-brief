"""Deterministic daily review input: one session's day sheet, built from its run archives (MI-CONVERGENCE-03 WP4).

The daily review reads the day's calls, watches, close table and editions from this sheet instead of stripping the
published HTML. Everything here is read from the retained run archives (`*_market-brief-run-<CHECKPOINT>-*.zip`) and,
optionally, the edition ledger (`editions.jsonl`, one admission row per run archive); nothing is fetched, inferred or
paraphrased. The same inputs always produce the same bytes (sorted keys, fixed order, no clock).

    python -m market_brief.day_sheet <archives dir> --session 2026-12-01 [--ledger editions.jsonl] [--format md]

Offline and read-only: no network, no model call, no write except `--out`.
"""

import argparse
import hashlib
import json
import re
import sys
import zipfile
from pathlib import Path

from .evidence import evidence_catalog
from .schedule import CHECKPOINT_KINDS

DAY_SHEET_SCHEMA = "mi-day-sheet/1"
CHECKPOINT_ORDER = tuple(CHECKPOINT_KINDS)
RUN_ARCHIVE = re.compile(r"^(?P<session>\d{4}-\d\d-\d\d)_market-brief-run-(?P<checkpoint>[A-Z0-9_]+)-\d+_\d+\.zip$")
# The close table holds the rows observed on the session date itself; dated background (prior closes, the previous
# business day's official curve) is the prior day's record and stays out.
CLOSE_FIELDS = ("id", "topic", "metric", "value", "unit", "baseline", "observed_at", "status", "magnitude")
WATCH_FIELDS = ("id", "origin_run_id", "checkpoint", "hypothesis", "confirmation", "contradiction", "horizon",
                "evidence_refs", "lifecycle", "evaluability")
ASSESSMENT_FIELDS = ("status", "run_id", "assessed_at", "reason", "origin")
JSON_MEMBERS = ("metadata.json", "narrative.json", "narrative.rejected.json", "edition_state.json", "evidence.json")


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_run_archive(path):
    """One run archive's identity and the JSON members a day sheet reads (`members[name]`), by base name."""
    path = Path(path)
    match = RUN_ARCHIVE.match(path.name)
    if not match:
        raise ValueError(f"not a run archive name: {path.name}")
    members = {}
    with zipfile.ZipFile(path) as archive:
        for name in sorted(archive.namelist()):
            base = Path(name).name
            # Run files live under <session>/<run_id>/; the bundle's attempt/checkpoint markers are not read.
            if base in JSON_MEMBERS and len(Path(name).parts) == 3 and base not in members:
                members[base] = json.loads(archive.read(name))
    metadata = members.get("metadata.json") or {}
    return dict(file=path.name, sha256=sha256_file(path), session_date=match["session"],
                checkpoint=metadata.get("checkpoint") or match["checkpoint"], run_id=metadata.get("run_id"),
                members=members)


def session_archives(directory, session):
    """The session's run archives in checkpoint order (then target time, then file name)."""
    runs = [read_run_archive(path) for path in sorted(Path(directory).iterdir())
            if (m := RUN_ARCHIVE.match(path.name)) and m["session"] == session]

    def order(run):
        checkpoint = run["checkpoint"]
        rank = CHECKPOINT_ORDER.index(checkpoint) if checkpoint in CHECKPOINT_ORDER else len(CHECKPOINT_ORDER)
        return rank, (run["members"].get("metadata.json") or {}).get("target_time") or "", run["file"]
    return sorted(runs, key=order)


def read_ledger(path):
    """Edition ledger rows by archive file name (the ledger's `file`).

    A ledger of format `amon-edition-ledger/2` opens with one header line (schema, counts, records digest); it is the
    only line without a `file` and is not a row."""
    rows = {}
    for line in Path(path).read_text().splitlines():
        if line.strip():
            row = json.loads(line)
            if "file" not in row and "schema" in row:
                continue
            rows[row["file"]] = row
    return rows


def edition_slug(session, checkpoint):
    """The edition's identity on the Amon Hen site (`amon_replay.build`): its session date and checkpoint."""
    return f'{session}-{checkpoint.lower().replace("_", "-")}'


def _edition(run, ledger):
    meta = run["members"].get("metadata.json") or {}
    members = run["members"]
    interpretation = meta.get("interpretation") or {}
    if "narrative.json" in members:
        synthesis = "accepted"
    elif "narrative.rejected.json" in members:
        synthesis = "rejected"
    else:
        synthesis = "none" if (meta.get("synthesis") or {}).get("calls", 0) == 0 else "no narrative"
    row = (ledger or {}).get(run["file"])
    # The edition identity the ledger gives (B-18): the site slug and route of an admitted edition, with the
    # ledger's own route kind (analysis, carried, data_only). Without a ledger row, or for a refused row, there is no
    # route.
    admitted = bool(row and row.get("admitted"))
    session = (row or {}).get("session") or run["session_date"]
    checkpoint = (row or {}).get("checkpoint") or run["checkpoint"]
    slug = edition_slug(session, checkpoint)
    return dict(
        edition_id=slug, route=f"editions/{slug}/" if admitted else None,
        edition_kind=row.get("edition") if row else None,
        ledger_run_id_matches=None if row is None else row.get("run_id") == run["run_id"],
        ledger_interpretation_hash=row.get("interpretation_hash") if row else None,
        checkpoint=run["checkpoint"], run_id=run["run_id"], kind=meta.get("kind"),
        target_time=meta.get("target_time"), published=meta.get("published"), validation=meta.get("validation"),
        coverage=meta.get("coverage"), synthesis=synthesis,
        interpretation_run_id=interpretation.get("run_id") or (run["run_id"] if synthesis == "accepted" else None),
        archive=dict(file=run["file"], sha256=run["sha256"]),
        ledger=None if row is None else dict(
            admitted=row.get("admitted"), reason=row.get("reason"), carried_from=row.get("carried_from"),
            archive_sha256_matches=row.get("sha256") == run["sha256"]))


def _call(run):
    narrative = run["members"].get("narrative.json")
    meta = run["members"].get("metadata.json") or {}
    if narrative is None:
        return dict(checkpoint=run["checkpoint"], run_id=run["run_id"],
                    status="rejected" if "narrative.rejected.json" in run["members"] else "absent",
                    validation=meta.get("validation"))
    banner = narrative.get("banner") or {}
    take = narrative.get("take") or {}
    character = narrative.get("character") or {}
    return dict(
        checkpoint=run["checkpoint"], run_id=run["run_id"], status="accepted", validation=meta.get("validation"),
        banner=dict(label=banner.get("label"), title=banner.get("title"), evidence_ids=banner.get("evidence_ids")),
        take=dict(text=take.get("text"), evidence_ids=take.get("evidence_ids")),
        character=character.get("text") if isinstance(character, dict) else character,
        attention=[dict(id=item.get("id"), why=item.get("why")) for item in narrative.get("attention") or []],
        changes=[{key: item.get(key) for key in ("comparison_id", "text") if key in item}
                 for item in narrative.get("changes") or []],
        watch_updates=[dict(carried_id=item.get("carried_id"), assessment=item.get("assessment"),
                            reason=item.get("reason"), evidence_ids=item.get("evidence_ids"))
                       for item in narrative.get("watch_updates") or []])


def _watches(runs):
    """Every watch any of the session's edition states holds, at its latest state in the session."""
    latest = {}
    for run in runs:
        state = run["members"].get("edition_state.json") or {}
        for watch in (state.get("assessment") or {}).get("watches") or []:
            if watch.get("id"):
                latest[watch["id"]] = dict(
                    {key: watch.get(key) for key in WATCH_FIELDS},
                    as_of_run_id=run["run_id"], as_of_checkpoint=run["checkpoint"],
                    assessments=[{key: a.get(key) for key in ASSESSMENT_FIELDS if key in a}
                                 for a in watch.get("assessments") or []])
    return [latest[key] for key in sorted(latest)]


def _close(runs):
    closes = [run for run in runs if run["checkpoint"] == "CLOSE_1M" and "evidence.json" in run["members"]]
    if not closes:
        return None
    run = closes[-1]
    meta = run["members"].get("metadata.json") or {}
    catalog = evidence_catalog(run["members"]["evidence.json"])
    rows = [{key: row[key] for key in CLOSE_FIELDS if key in row} for row in catalog.values()
            if "value" in row and str(row.get("observed_at") or "").startswith(run["session_date"])]
    return dict(run_id=run["run_id"], data_status=(meta.get("continuity") or {}).get("data_status"),
                note="Rows observed on the session date; metric names are as recorded by the run.",
                rows=sorted(rows, key=lambda row: (row.get("topic") or "", row.get("metric") or "", row["id"])))


def build_day_sheet(runs, session, ledger=None):
    """The day sheet of `session` from its run archives (`session_archives`) and optional ledger rows."""
    seen = {run["checkpoint"] for run in runs}
    return dict(
        schema=DAY_SHEET_SCHEMA, session_date=session,
        source=dict(archives=len(runs), ledger=ledger is not None),
        missing_checkpoints=[c for c in CHECKPOINT_ORDER if c not in seen],
        editions=[_edition(run, ledger) for run in runs],
        calls=[_call(run) for run in runs if CHECKPOINT_KINDS.get(run["checkpoint"]) == "synthesis"],
        watches=_watches(runs),
        close=_close(runs))


def dumps(sheet):
    """Deterministic bytes: sorted keys, two-space indent, UTF-8, trailing newline."""
    return json.dumps(sheet, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def _figure(value):
    return f"{value:.2f}" if isinstance(value, float) else str(value)


def render_markdown(sheet):
    """A plain reading of the same sheet; every line comes from the JSON form."""
    lines = [f"# Day sheet {sheet['session_date']}", ""]
    if sheet["missing_checkpoints"]:
        lines += [f"Missing checkpoints: {', '.join(sheet['missing_checkpoints'])}", ""]
    lines += ["## Editions", "", "| Checkpoint | Edition | Run | Synthesis | Published | Ledger |",
              "|---|---|---|---|---|---|"]
    for e in sheet["editions"]:
        ledger = e["ledger"]
        if ledger is None:
            admitted = "-"
        else:
            admitted = "admitted" if ledger["admitted"] else f"not admitted: {ledger['reason']}"
        edition = e["route"] or (f"{e['edition_id']} (no page)" if ledger is not None else e["edition_id"])
        kind = f" ({e['edition_kind']})" if e["edition_kind"] else ""
        lines.append(f"| {e['checkpoint']} | {edition}{kind} | {e['run_id']} | {e['synthesis']} | {e['published']} "
                     f"| {admitted} |")
    lines += ["", "## Calls", ""]
    for c in sheet["calls"]:
        if c["status"] != "accepted":
            lines += [f"- {c['checkpoint']} ({c['run_id']}): {c['status']}"]
            continue
        lines += [f"### {c['checkpoint']} · {c['banner']['label']} · {c['banner']['title']}", "",
                  f"Take: {c['take']['text']}", ""]
        if c["character"]:
            lines += [f"Character: {c['character']}", ""]
        for u in c["watch_updates"]:
            lines.append(f"- {u['carried_id']}: {u['assessment']} ({u['reason']})")
        if c["watch_updates"]:
            lines.append("")
    lines += ["## Watches", ""]
    for w in sheet["watches"]:
        last = (w["assessments"] or [{}])[-1]
        horizon = (w["horizon"] or {}).get("declared") if isinstance(w["horizon"], dict) else w["horizon"]
        lines += [f"- {w['id']} [{w['lifecycle']}, {horizon}, last {last.get('status')}]: {w['hypothesis']}",
                  f"  - confirms: {w['confirmation']}", f"  - contradicts: {w['contradiction']}"]
    close = sheet["close"]
    lines += ["", "## Close", ""]
    if close is None:
        lines.append("No close run archive for this session.")
    else:
        status = (close["data_status"] or {}).get("status")
        lines += [f"Run {close['run_id']}; data status {status}. {close['note']}", "",
                  "| Topic | Metric | Value | Unit | Observed | Status |", "|---|---|---|---|---|---|"]
        for r in close["rows"]:
            lines.append(f"| {r.get('topic')} | {r.get('metric')} | {_figure(r.get('value'))} | {r.get('unit', '')} "
                         f"| {r.get('observed_at')} | {r.get('status')} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m market_brief.day_sheet",
                                     description="Build one session's day sheet from retained run archives.")
    parser.add_argument("archives", help="directory holding *_market-brief-run-*.zip archives")
    parser.add_argument("--session", required=True, help="session date, YYYY-MM-DD (America/New_York)")
    parser.add_argument("--ledger", help="edition ledger (editions.jsonl) to attach admission rows from")
    parser.add_argument("--format", choices=("json", "md"), default="json")
    parser.add_argument("--out", help="write here instead of standard output")
    args = parser.parse_args(argv)
    runs = session_archives(args.archives, args.session)
    if not runs:
        print(f"no run archives for session {args.session}", file=sys.stderr)
        return 2
    sheet = build_day_sheet(runs, args.session, read_ledger(args.ledger) if args.ledger else None)
    text = dumps(sheet) if args.format == "json" else render_markdown(sheet)
    if args.out:
        Path(args.out).write_bytes(text.encode("utf-8"))
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
