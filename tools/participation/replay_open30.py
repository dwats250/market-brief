"""Replay the OPEN_30M participation treatment over retained evidence (offline; writes only under --out).

For every session that has a Brief OPEN_30M run archive and at least one retained Market Lab OPEN30 record, this
produces the Lab's `mi-participation-digest/2` with the Lab's own producer, runs the Brief's reader gates against that
Brief edition's own target time, builds the page view, and writes a table: admitted or refused (with the reason), the
rule's verdict and its inputs. Every retained variant of a session's OPEN30 record is run separately, so the table shows
which producer's record admits under the frozen 20-minute gate. No gate is loosened and nothing is repaired.

    python tools/participation/replay_open30.py [--lab-repo DIR] [--lab-data DIR] [--lab-records DIR] [--archives DIR]
                                                [--out DIR] [--only SESSION,SESSION]

Variants, by label:
  github-lab:main        <lab-data>/<date>/OPEN30.json (--lab-data, default <lab-repo>/data): the GitHub Lab's file
  github-lab:archive:<n> <lab-data>/<date>/archive/OPEN30_*.json (superseded or duplicate attempts)
  laptop-fallback        <lab-records>/<date>/OPEN30.json, a copy of the laptop collector's data/checkpoints record
The laptop directory itself is never read here; --lab-records holds sha256-checked copies (MANIFEST.sha256).

Selection for `digests/<session>-OPEN30.json` (the file the preview build reads): among the variants the Brief admits,
the first in the order github-lab:main, github-lab:archive, laptop-fallback; with none admitted, the first variant that
produced a digest in the same order (so the preview shows the Brief's honest "not measured" for that session). The
reader refuses a variant whose capture began after the edition's checkpoint, so such a variant is never selected while
another is admitted.
"""
import argparse
import hashlib
import importlib.util
import json
import sys
import zipfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from market_brief import participation  # noqa: E402
from market_brief.evidence import timestamp  # noqa: E402

HOME = Path.home()
WORK = HOME / "mi-convergence-05/work"
DEFAULTS = dict(lab_repo=HOME / "Projects/mi-conv-05-wp2-lab", lab_data=None, lab_records=WORK / "wp2/lab-records",
                archives=WORK / "inputs", out=WORK / "wp2")
ORDER = ("github-lab:main", "github-lab:archive", "laptop-fallback")


def load_lab_digest(lab_repo):
    path = Path(lab_repo) / "lab" / "digest.py"
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("lab_digest", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def minutes(delta):
    return round(delta.total_seconds() / 60, 1)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def brief_editions(archives):
    """`{session: [(run_id, target_time, archive file)]}` for every OPEN_30M run archive."""
    found = {}
    for path in sorted(Path(archives).glob("*_market-brief-run-OPEN_30M-*.zip")):
        with zipfile.ZipFile(path) as bundle:
            names = [n for n in bundle.namelist() if n.endswith("/evidence.json")]
            if not names:
                continue
            run = json.loads(bundle.read(names[0]))["run"]
        found.setdefault(run["session"]["date"], []).append((run.get("run_id") or Path(names[0]).parent.name,
                                                             run["target_time"], path.name))
    return found


def lab_variants(session, lab_data, lab_records):
    """`[(label, record bytes, where)]` for one session, in selection order."""
    out = []
    main = Path(lab_data) / session / "OPEN30.json"
    if main.exists():
        out.append(("github-lab:main", main.read_bytes(), f"lab data/{session}/OPEN30.json"))
    for n, path in enumerate(sorted((Path(lab_data) / session / "archive").glob("OPEN30_*.json")), 1):
        out.append((f"github-lab:archive:{n}", path.read_bytes(), f"lab data/{session}/archive/{path.name}"))
    copy = Path(lab_records) / session / "OPEN30.json"
    if copy.exists():
        out.append(("laptop-fallback", copy.read_bytes(),
                    f"lab-records/{session}/OPEN30.json (copy of the laptop data/checkpoints record)"))
    return out


def verify_manifest(lab_records):
    """Problems with the sha256 manifest of the laptop-record copies; empty when every listed file matches."""
    manifest = Path(lab_records) / "MANIFEST.sha256"
    if not manifest.exists():
        return ["no MANIFEST.sha256"]
    bad = []
    for line in manifest.read_text().splitlines():
        digest, _, name = line.partition("  ")
        path = Path(lab_records) / name
        if not path.exists() or sha(path.read_bytes()) != digest:
            bad.append(name)
    return bad


def evaluate(lab, session, brief, label, record, where):
    run_id, target, archive = brief
    target_at = timestamp(target)
    row = dict(session=session, variant=label, record=where, record_sha256=sha(record), brief_run_id=run_id,
               brief_target_time=target, brief_archive=archive)
    try:
        raw = json.loads(record)
        row["record_utc"] = raw.get("utc")
        row["record_status"] = raw.get("status")
        row["record_errors"] = sorted((raw.get("errors") or {}))
        collection = raw.get("collection") if isinstance(raw.get("collection"), dict) else {}
        row["collected_at"] = collection.get("collected_at")
        row["delay_min"] = collection.get("delay_min")
    except ValueError:
        pass
    try:
        digest = lab.digest2(record)
    except lab.Refused as refusal:
        return dict(row, produced=False, admitted=False, refusal=f"producer {refusal.code}: {refusal.reason}",
                    reasons=[refusal.code], digest=None, verdict={}, inputs={}), None
    refused, missing = participation.assess(digest, session, target_at, "OPEN_30M")
    result = participation.block(digest, session, target_at, brief_checkpoint="OPEN_30M")
    view = participation.section(digest, dict(run=dict(checkpoint="OPEN_30M", target_time=target,
                                                       session=dict(date=session))))
    oldest = datetime.fromisoformat(digest["as_of_oldest"])
    captured = participation._instant(digest["source"].get("captured_at"))
    row.update(captured_at=digest["source"].get("captured_at"),
               captured_minus_target_s=None if captured is None else round((captured - target_at).total_seconds(), 1))
    row.update(produced=True, producer_origin=digest["source"]["origin"], as_of_oldest=digest["as_of_oldest"],
               as_of_newest=digest["as_of_newest"],
               oldest_age_min=minutes(target_at - oldest),
               newest_minus_target_min=minutes(datetime.fromisoformat(digest["as_of_newest"]) - target_at),
               admitted=result["status"] == "measured",
               reasons=sorted(set(refused) | {c for v in missing.values() for c in v}),
               not_measured_components=sorted(missing), view_status=view["status"],
               limitations=sorted({x["code"] for x in digest["limitations"]}))
    row["refusal"] = None if row["admitted"] else view["reason"]
    verdict, inputs = {}, {}
    if view["status"] in ("measured", "partial"):
        for ix in view["indexes"]:
            if ix["status"] != "measured":
                continue
            verdict[ix["key"]] = dict(label=ix["verdict"]["label"], key=ix["verdict"]["key"],
                                      concentration=ix["concentration"]["key"], dispersion=ix["dispersion"]["key"])
            inputs[ix["key"]] = dict(adv_pct=ix["adv_pct"], median_pct=ix["median_pct"],
                                     coverage=ix["coverage"]["display"],
                                     index_move_pct=ix["move"]["pct"] if ix["move"] else None,
                                     equal_minus_cap_pp=ix["concentration"].get("spread_pp"),
                                     up_1pct=ix["up_1pct"], down_1pct=ix["down_1pct"])
        row["sentence"] = view["sentence"]
    row.update(verdict=verdict, inputs=inputs)
    return row, digest


def pick(rows_digests):
    """The variant whose digest the preview reads: first admitted in ORDER, else first produced in ORDER."""
    def rank(item):
        return next((n for n, name in enumerate(ORDER) if item[0]["variant"].startswith(name)), len(ORDER))
    produced = sorted((x for x in rows_digests if x[1] is not None), key=rank)
    admitted = [x for x in produced if x[0]["admitted"]]
    return (admitted or produced or [None])[0]


def summarise(rows):
    out = {}
    for row in rows:
        kind = "github-lab:archive" if row["variant"].startswith("github-lab:archive") else row["variant"]
        entry = out.setdefault(kind, dict(variants=0, produced=0, admitted=0, sessions_admitted=set(), sessions=set()))
        entry["variants"] += 1
        entry["produced"] += bool(row["produced"])
        entry["admitted"] += bool(row["admitted"])
        entry["sessions"].add(row["session"])
        if row["admitted"]:
            entry["sessions_admitted"].add(row["session"])
    return {k: dict(variants=v["variants"], produced=v["produced"], admitted=v["admitted"], sessions=len(v["sessions"]),
                    sessions_admitted=len(v["sessions_admitted"])) for k, v in sorted(out.items())}


def _cell(row, key):
    i = row.get("inputs", {}).get(key)
    if not i:
        return "-"
    move = "n/a" if i["index_move_pct"] is None else i["index_move_pct"]
    gap = "n/a" if i["equal_minus_cap_pp"] is None else i["equal_minus_cap_pp"]
    return f"{i['adv_pct']:.1f} / {move} / {gap}"


def markdown(rows, summary, selected, notes):
    yes = lambda flag: "yes" if flag else "no"  # noqa: E731
    lines = ["# OPEN_30M participation replay", "",
             "Offline replay over retained evidence. Gates: schema, producer, session, source identity, Brief",
             "checkpoint binding, a stated capture time that is not after the Brief edition's own target time, no",
             "component labelled after it, no component more than 20 minutes before it, coverage of at least 90%",
             "per index, and plausible ranges. No gate was loosened and no record repaired.", "",
             "What an admitted row proves: the digest's component labels and the moment the Lab's capture BEGAN are",
             "not after the edition's target time. What it does not prove: when each price was read. The Lab does not",
             "record fetch completion; a bar labelled 10:00 is the start of the bar then forming and the price is the",
             "last trade at fetch time, so a capture that began shortly before the target may still have fetched after",
             "it. The page says so in its disclosure; no margin is assumed.", ""]
    lines += [f"- {n}" for n in notes] + [""]
    lines += ["## Admission by producer (frozen 20-minute gate)", "",
              "| Producer | Sessions | Sessions admitted | Variants | Digests produced | Variants admitted |",
              "|---|---|---|---|---|---|"]
    for kind, v in summary.items():
        lines.append(f"| {kind} | {v['sessions']} | {v['sessions_admitted']} | {v['variants']} | {v['produced']} "
                     f"| {v['admitted']} |")
    lines += ["", "## Selected variant per session (the file the preview reads)", "",
              "| Session | Variant | Admitted | Verdict S&P 500 | Verdict Nasdaq-100 | Reason if refused |",
              "|---|---|---|---|---|---|"]
    for session, row in sorted(selected.items()):
        v = row.get("verdict", {})
        lines.append(f"| {session} | {row['variant']} | {yes(row['admitted'])} | "
                     f"{v.get('SPX', {}).get('label', '-')} | {v.get('NDX', {}).get('label', '-')} | "
                     f"{row.get('refusal') or ''} |")
    lines += ["", "## Every variant", "",
              "| Session | Variant | Produced | Oldest age at target (min) | Newest minus target (min) "
              "| Capture began minus target (s) | Admitted | Codes | SPX adv% / move% / EW-CW pp "
              "| NDX adv% / move% / EW-CW pp |",
              "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lines.append(f"| {r['session']} | {r['variant']} | {'yes' if r['produced'] else r['refusal']} "
                     f"| {r.get('oldest_age_min', '-')} | {r.get('newest_minus_target_min', '-')} "
                     f"| {r.get('captured_minus_target_s', '-')} | {yes(r['admitted'])} "
                     f"| {','.join(r['reasons']) or '-'} | {_cell(r, 'SPX')} | {_cell(r, 'NDX')} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser()
    for name, default in DEFAULTS.items():
        ap.add_argument("--" + name.replace("_", "-"), default=default, type=Path)
    ap.set_defaults()
    ap.add_argument("--only", default=None, help="comma-separated sessions")
    args = ap.parse_args(argv)
    for what, path in (("lab repo", args.lab_repo / "lab/digest.py"), ("brief archives", args.archives)):
        if not Path(path).exists():
            print(f"missing {what}: {path}", file=sys.stderr)
            return 2
    lab = load_lab_digest(args.lab_repo)
    notes = []
    bad = verify_manifest(args.lab_records) if args.lab_records.exists() else ["lab-records directory absent"]
    notes.append("laptop-record copies verified against MANIFEST.sha256" if not bad
                 else f"laptop-record copies NOT verified: {bad[:3]}")
    editions = brief_editions(args.archives)
    only = set(args.only.split(",")) if args.only else None
    rows, selected, digests = [], {}, {}
    for session in sorted(editions):
        if only and session not in only:
            continue
        variants = lab_variants(session, args.lab_data or args.lab_repo / "data", args.lab_records)
        if not variants:
            continue
        brief = editions[session][0]
        if len(editions[session]) > 1:
            notes.append(f"{session}: {len(editions[session])} Brief OPEN_30M archives; used {brief[0]}")
        pairs = [evaluate(lab, session, brief, label, record, where) for label, record, where in variants]
        rows += [r for r, _ in pairs]
        chosen = pick(pairs)
        if chosen:
            selected[session] = chosen[0]
            digests[session] = chosen[1]
        else:
            selected[session] = pairs[0][0]
    summary = summarise(rows)
    out = Path(args.out)
    (out / "digests").mkdir(parents=True, exist_ok=True)
    for session, digest in digests.items():
        (out / "digests" / f"{session}-OPEN30.json").write_bytes(lab.serialise(digest))
    report = dict(schema="mi-open30-replay/1", rule_version=participation.RULE_VERSION, sessions=len(selected),
                  summary=summary, notes=notes, rows=rows,
                  selected={k: dict(variant=v["variant"], admitted=v["admitted"]) for k, v in selected.items()})
    (out / "open30-replay.json").write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    (out / "open30-replay.md").write_text(markdown(rows, summary, selected, notes), encoding="utf-8")
    print(f"{len(selected)} sessions, {len(rows)} variants; admitted by producer: "
          + "; ".join(f"{k} {v['sessions_admitted']}/{v['sessions']}" for k, v in summary.items()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
