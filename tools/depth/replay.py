"""Replay the analytical-continuity view over recorded editions (MI-CONVERGENCE-05 WP3b). Invoke with --help.

Reads production run archives through the accepted gate (the edition ledger), computes `analysis_depth.view` for every
admitted edition of the chosen sessions with only strictly earlier editions as `earlier`, and writes a JSON record and a
readable markdown summary of which blocks appear and what they say. Offline: no network, no model call, no write
outside the two named outputs.

    python tools/depth/replay.py --inputs <run archives> --from 2026-12-01 --to 2026-12-10 \
        --json depth-replay.json --md depth-replay.md [--ledger editions.jsonl --records records.json] \
        [--notes notes.md]

Without --ledger the ledger is generated in memory from the archives (`amon_ledger.admit`). `--from` and `--to` choose
the sessions the views are written for; every admitted edition before them is still passed as earlier history.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from market_brief import amon_ledger, analysis_depth  # noqa: E402
from market_brief.continuity import admit_interpretation  # noqa: E402

BLOCKS = ("read", "changed", "rival", "scheduled", "invalidation", "sessions", "earlier_calls", "watch_prints")


def desk_editions(inputs, ledger=None, records=None):
    """Every admitted edition as the desk reads it, oldest first, in the shape `analysis_depth.view` takes."""
    inputs = Path(inputs)
    if ledger:
        _, rows = amon_ledger.read_ledger(ledger)
        stored = amon_ledger.load_records(ledger, records) if records else {}
    else:
        runs = sorted(p for p in inputs.iterdir() if amon_ledger.RUN_ARCHIVE.match(p.name))
        bundles = sorted(p for p in inputs.iterdir() if amon_ledger.CONTINUITY_BUNDLE.match(p.name))
        stored, sources, _ = amon_ledger.stored_records(runs, bundles)
        rows = amon_ledger.admit(runs, stored, sources)
    loaded = []
    for row in rows:
        if not row["admitted"]:
            continue
        entry = dict(file=row["file"], source=row["source"], edition=row["edition"])
        edition = amon_ledger.edition_inputs(inputs / row["file"], entry)
        edition["archive"] = inputs / row["file"]
        loaded.append(edition)
    for edition in loaded:  # an origin edition renders the record production stored that day
        own = amon_ledger.own_record(edition, stored) if stored else None
        if own is not None:
            edition["kwargs"]["interpretation"] = own
    by_hash = {i["content_hash"]: i for e in loaded if (i := e["kwargs"].get("interpretation"))}
    for edition in loaded:
        carried = edition["meta"].get("interpretation")
        if carried:
            record, _ = admit_interpretation(
                {"interpretation": by_hash.get(carried["content_hash"])}, edition["packet"]
            )
            edition["kwargs"]["interpretation"] = record
    loaded.sort(key=lambda e: e["packet"]["run"]["target_time"])
    return [analysis_depth.from_desk(e, e["archive"]) for e in loaded]


def replay(editions, first, last):
    """[(edition, view)] for the editions of sessions first..last, each with only its strictly earlier editions."""
    out = []
    for index, edition in enumerate(editions):
        session = edition["packet"]["run"]["session"]["date"]
        if first <= session <= last:
            out.append((edition, analysis_depth.view(edition, list(reversed(editions[:index])))))
    return out


def summary(view):
    """One line per block: what it says, in the words the page would use."""
    lines = []
    if view["read"]:
        r = view["read"]
        lines.append(
            f"read: made at the {r['made']['clock']['short']} {r['made']['word']}"
            f"{' (carried through ' + str(r['editions_since']) + ' later)' if r['carried'] else ''}; status "
            f"{r['status']['label']}" + (f"; prior read judged {r['prior']['label']}" if r["prior"] else "")
        )
    if view["changed"]:
        for w in view["changed"]["windows"]:
            lines.append(
                f"changed [{w['label']}]: {w['statement']} ({w['compared']} compared, {len(w['gaps'])} not; "
                f"{len(w['rows'])} shown)"
            )
    if view["rival"]:
        lines.append(
            f"rival: {len(view['rival']['alternatives'])} stored alternative(s), "
            f"{len(view['rival']['against'])} stored negative verdict(s)"
        )
    if view["scheduled"]:
        s = view["scheduled"]
        lines.append(
            f"scheduled: released {[e['title'] for e in s['released']]}, "
            f"due and not recorded {[e['title'] for e in s['waiting']]}, "
            f"new context {len(s['new_context'])}, upcoming {len(s['upcoming'])}"
        )
    if view["invalidation"]:
        v = view["invalidation"]
        lines.append(f"invalidation: take breaker {'yes' if v['take'] else 'no'}, {len(v['watches'])} live watch(es)")
    if view["sessions"]:
        s = view["sessions"]
        lines.append(
            f"sessions: inherited {'yes' if s['inherited'] else 'no'}, carried {len(s['carried'])}, "
            f"carries forward {'yes' if s['carries_forward'] else 'no'}"
        )
    if view["watch_prints"]:
        lines.append(
            "watch prints: "
            + "; ".join(
                f"{len(e['prints'])} cited print(s) for '{e['text'][:50]}'" for e in view["watch_prints"]["entries"]
            )
        )
    if view["earlier_calls"]:
        c = view["earlier_calls"]["counts"]
        lines.append(
            f"earlier calls: {c['ended']} watches ended ({c['with_verdict']} with a verdict, "
            f"{c['without_verdict']} without), relationships {c['relationships_reversed']} reversed / "
            f"{c['relationships_no_longer_carried']} no longer carried"
        )
    return lines


def markdown(results, notes):
    out = ["# Analytical continuity replay (MI-CONVERGENCE-05 WP3b)", ""]
    out.append(f"Rules `{analysis_depth.RULES}`. {len(results)} editions. A block that is absent is not shown.")
    out.append("")
    for edition, view in results:
        run = edition["packet"]["run"]
        title = f"{run['session']['date']} {run['checkpoint']}"
        if view is None:
            out += [f"## {title}", "", "No block: nothing the record supports.", ""]
            continue
        out += [f"## {title} · {view['kind']}{' · first of session' if view['first_of_session'] else ''}", ""]
        out += [f"- {line}" for line in summary(view)]
        out.append(f"- earlier editions used: {view['earlier_used']}, dropped: {view['earlier_dropped']}")
        out.append("")
    if notes:
        out += ["", Path(notes).read_text(encoding="utf-8")]
    return "\n".join(out) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--ledger", type=Path)
    parser.add_argument("--records", type=Path)
    parser.add_argument("--from", dest="first", required=True)
    parser.add_argument("--to", dest="last", required=True)
    parser.add_argument("--json", type=Path, required=True)
    parser.add_argument("--md", type=Path, required=True)
    parser.add_argument("--notes", type=Path, help="hand-written comparison notes appended to the markdown")
    args = parser.parse_args(argv)
    results = replay(desk_editions(args.inputs, args.ledger, args.records), args.first, args.last)
    record = [
        dict(
            session=e["packet"]["run"]["session"]["date"],
            checkpoint=e["packet"]["run"]["checkpoint"],
            target_time=e["packet"]["run"]["target_time"],
            blocks=None if v is None else [b for b in BLOCKS if v[b]],
            view=v,
        )
        for e, v in results
    ]
    body = json.dumps(record, indent=1, sort_keys=True, ensure_ascii=False) + "\n"
    args.json.write_text(body, encoding="utf-8")
    args.md.write_text(markdown(results, args.notes), encoding="utf-8")
    print(f"{len(record)} editions · json sha256 {hashlib.sha256(body.encode()).hexdigest()}")


if __name__ == "__main__":
    main()
