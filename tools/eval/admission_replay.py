"""Run narrative admission again, offline, on the stored model answer of every retained run.

    PYTHONPATH=src python tools/eval/admission_replay.py SOURCE [SOURCE ...] [--config FILE] [--rules A,B]
        [--baseline-rules A,B] [--from D] [--through D] [--rebuilt] [--received] [--md OUT.md] [--json OUT.json]

SOURCE is a folder of run archives: zips, or extracted runs. A run is any folder that holds `metadata.json`; one that
is archived twice is read once. Nothing is requested, written into a run or published: the answer production paid for
is on file (`narrative.returned.json` when a repair ran, `narrative.rejected.json` when it was refused, otherwise
`narrative.json`), and it goes through the same two calls production makes, `repair_citations` and `admit_narrative`,
against the run's own evidence and the analyst's own saved context. Evidence, context and accepted narrative are first
checked against the hashes the run recorded.

Each answer is judged twice: under the baseline (what production runs, `--baseline-rules`, by default the comparison
alias alone) and under the candidate (`--rules`, or the `analyst.repairs` of `--config`, by default this checkout's).
The proof of no regression is the column `same`: the admitted narrative, as canonical JSON, equals the one production
accepted, byte for byte.

`--rebuilt` also makes the analyst's context again, with this checkout's code, from the state that the earlier retained
runs left behind, and judges the answer against that. It answers a question the saved context cannot: whether the
analyst would today have been told that a reference is allowed. A run that has no retained predecessor says so. The
answer was written to the saved context, not to the rebuilt one, so this shows what the validator would say of it and
not what the analyst would have written.

`--received` walks every edition in order, deterministic ones included, and works out what each would have been given
from the one before and what it would have left behind: as production runs (the baseline rules), as the candidate
runs, and as the candidate would with both carry switches on, which change the paid request. It uses the stored
answers as they are. An answer written on a cold start says nothing of watches it was never shown, so the walk shows
what a later analysis would be handed, never what it would say of it.
"""

import argparse
import contextlib
import io
import json
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path

from market_brief import cli, continuity, experiments, synthesize
from market_brief.context import analyst_context, edition_profile
from market_brief.evidence import canonical, digest, timestamp

ANSWERS = ("narrative.returned.json", "narrative.rejected.json", "narrative.json")
MEMBERS = {*ANSWERS, "metadata.json", "evidence.json", "analyst_context.json", "edition_state.json",
           "session_handoff.json"}
PRODUCTION = (synthesize.COMPARISON_ALIAS,)


def folders(source):
    """`(run id, {member name: bytes})` of every run folder in `source`, whichever way it is stored."""
    for path in sorted(Path(source).iterdir()):
        if path.is_dir():
            for meta in sorted(path.rglob("metadata.json")):
                yield meta.parent.name, {p.name: p.read_bytes() for p in meta.parent.iterdir() if p.name in MEMBERS}
        elif path.suffix == ".zip":
            with zipfile.ZipFile(path) as archive:
                runs = {}
                for name in archive.namelist():
                    if (member := Path(name)).name in MEMBERS:
                        runs.setdefault(member.parent, {})[member.name] = archive.read(name)
            yield from ((folder.name, files) for folder, files in sorted(runs.items()) if "metadata.json" in files)


def load(sources, first="", last="9999"):
    """Every retained run once, in the order of its evidence cutoff, its members parsed."""
    found = {}
    for source in sources:
        for run_id, files in folders(source):
            if run_id not in found:
                found[run_id] = dict(run_id=run_id, **{name: json.loads(body) for name, body in files.items()})
    runs = sorted(found.values(), key=lambda run: timestamp(run["metadata.json"]["target_time"]))
    return [run for run in runs if first <= run["metadata.json"]["target_time"][:10] <= last]


def answer(run):
    """The stored model answer, or None for a run that made no call or received no answer."""
    return next((run[name] for name in ANSWERS if name in run), None) if "analyst_context.json" in run else None


def intact(run):
    """What of a run does not match the hash it recorded; empty when everything does."""
    meta = run["metadata.json"]
    pairs = (("evidence.json", "evidence_hash"), ("analyst_context.json", "context_hash"),
             ("narrative.json", "narrative_hash"))
    return [name for name, key in pairs if name in run and digest(run[name]) != meta.get(key)]


def admit(narrative, packet, context, rules):
    """What production does with a returned answer under `rules`: `dict(status, error, repairs, narrative)`."""
    rules = set(rules)
    with contextlib.redirect_stdout(io.StringIO()):  # the production log lines, not this tool's
        repaired, repairs = synthesize.repair_citations(json.loads(json.dumps(narrative)), context, rules)
        try:
            accepted, contained = synthesize.admit_narrative(repaired, packet, context, None, rules)
        except (ValueError, TypeError, AttributeError) as exc:
            return dict(status="REJECTED", error=str(exc), repairs=repairs, narrative=None)
    repairs = repairs + contained
    if synthesize.as_returned(accepted, repairs) != narrative:
        raise AssertionError("the answer cannot be rebuilt from the accepted narrative and its repairs")
    return dict(status="ACCEPTED", error="", repairs=repairs, narrative=accepted)


def told(repair):
    """One repair in a few words: the rule, the place, and what changed or was left out."""
    if "aliases" in repair:
        return f"{repair['rule']} {repair['path']}: " + "; ".join(
            f"{name} became {', '.join(meant)}" for name, meant in repair["aliases"].items())
    reason = repair["reason"].split("; diagnostic")[0]
    if "record" in repair:
        return f"{repair['rule']} left out {repair['path']} ({reason})"
    return f"{repair['rule']} was needed ({reason})"


# --- the state each run would have been given ---------------------------------------------------------------------

def rebuilt_context(run, bundle):
    """`(packet, context)` made again with this checkout's code from the stored state `bundle`.

    The packet differs from the retained one only in its `continuity` block, which production fills from the same
    stored state just before the context is built."""
    packet = json.loads(json.dumps(run["evidence.json"]))
    prior = continuity.admit_prior_state(bundle, packet, first=continuity.none_accepted_today(bundle, packet))
    comparisons = continuity.compare_all(prior, packet)
    packet["continuity"] = dict(packet.get("continuity") or {}, status=prior["status"], reason=prior["reason"],
                                anchors=prior["anchors"], comparisons=comparisons)
    profile = edition_profile(packet["run"]["checkpoint"])
    context = analyst_context(packet, profile, comparisons, prior)
    context.update(continuity.continuity_context(prior, comparisons, profile,
                                                 dated=synthesize.rows_to_name(packet, context)))
    return packet, context


def advanced(bundle, run):
    """`bundle` after this run, exactly when production advanced it: an accepted run's own stored state."""
    meta = run["metadata.json"]
    if not (meta.get("continuity") or {}).get("advanced") or "edition_state.json" not in run:
        return bundle
    interpretation = None
    if meta["kind"] == "synthesis" and "narrative.json" in run and meta["validation"] == "PASS":
        interpretation = continuity.interpretation_record(
            run["evidence.json"], run["narrative.json"], run["analyst_context.json"], meta["app_version"],
            meta["context_hash"], repairs=(meta.get("model") or {}).get("repairs"))
    return continuity.advance_bundle(bundle, run["edition_state.json"], run.get("session_handoff.json"),
                                     datetime.fromisoformat(meta["target_time"]), interpretation)


def replay(runs, baseline, candidate, rebuild=False):
    """One row per stored answer, plus the runs whose request got none. `runs` as `load` gives them."""
    rows, bundle, covered = [], continuity.empty_bundle(), False
    for run in runs:
        meta, returned = run["metadata.json"], answer(run)
        if returned is None:
            if meta["kind"] == "synthesis":
                rows.append(dict(day=meta["target_time"][:10], checkpoint=meta["checkpoint"], run_id=run["run_id"],
                                 production=meta["validation"], no_answer=meta.get("error", "").split("; diag")[0]))
            bundle = advanced(bundle, run)
            continue
        packet, context = run["evidence.json"], run["analyst_context.json"]
        before, after = (admit(returned, packet, context, rules) for rules in (baseline, candidate))
        row = dict(day=meta["target_time"][:10], checkpoint=meta["checkpoint"], run_id=run["run_id"],
                   production=meta["validation"], damaged=intact(run),
                   recorded_error=(meta.get("error") or "").split("; diagnostic")[0],
                   baseline=before["status"], baseline_error=before["error"], candidate=after["status"],
                   candidate_error=after["error"], repairs=[told(r) for r in after["repairs"]],
                   records=[r for r in after["repairs"]],
                   same=("narrative.json" in run and after["narrative"] is not None
                         and canonical(after["narrative"]) == canonical(run["narrative.json"])))
        if rebuild:
            if covered:
                packet, context = rebuilt_context(run, bundle)
                again = admit(returned, packet, context, candidate)
                row["rebuilt"] = dict(status=again["status"], error=again["error"],
                                      repairs=[told(r) for r in again["repairs"]],
                                      context_same=canonical(context["prior_state"]) == canonical(
                                          run["analyst_context.json"]["prior_state"]))
            else:
                row["rebuilt"] = dict(status="NO EARLIER RUN", error="", repairs=[], context_same=None)
        rows.append(row)
        bundle = advanced(bundle, run)
        covered = True
    return rows


# --- what each edition receives and leaves behind -------------------------------------------------------------------

CARRY = (continuity.CARRY_PAST_PREMARKET, continuity.CARRY_PAST_CLOSE)


@contextlib.contextmanager
def carrying(on):
    """The two carry switches as given; every other analysis flag as committed."""
    committed = experiments.analysis_enabled
    experiments.analysis_enabled = lambda name, path=None: on[name] if name in on else committed(name, path)
    try:
        yield
    finally:
        experiments.analysis_enabled = committed


def walk(runs, rules, switches):
    """One row per edition, with the state it was given and the outcome it would have had under this checkout."""
    rows, bundle = [], continuity.empty_bundle()
    with carrying(switches):
        for run in runs:
            meta, packet = run["metadata.json"], run["evidence.json"]
            prior = continuity.admit_prior_state(bundle, packet, first=continuity.none_accepted_today(bundle, packet))
            comparisons = continuity.compare_all(prior, packet)
            row = dict(day=meta["target_time"][:10], at=meta["target_time"][11:16], checkpoint=meta["checkpoint"],
                       recorded=(meta.get("continuity") or {}).get("status"), given=prior["status"],
                       reason=prior["reason"], anchors=sorted(prior["anchors"]),
                       watches=len(prior["watches"]), relationships=len(prior["relationships"]),
                       assessable=sum(continuity.evaluability(w, prior, comparisons) == "assessable"
                                      for w in prior["watches"]))
            rows.append(row)
            if packet["run"].get("experiment") or packet["run"].get("commissioning"):
                row["outcome"] = "a trial run: production's stored state stays as it was"
                continue
            narrative, repairs, interpretation = None, [], None
            returned = answer(run)
            if returned is not None:
                outcome = admit(returned, packet, run["analyst_context.json"], rules)
                narrative, repairs = outcome["narrative"], outcome["repairs"]
            known, note = continuity.admit_interpretation(bundle, packet)
            if narrative is not None:
                interpretation = continuity.interpretation_record(
                    packet, narrative, run["analyst_context.json"], meta["app_version"], meta["context_hash"],
                    repairs=repairs)
                # The answer may name records of the context it was given, never one of this walk's that it did not see.
                state = continuity.edition_state(packet, given_only(narrative, prior), prior, comparisons,
                                                 meta["context_hash"], digest(narrative), meta["app_version"], repairs)
                row["outcome"] = "analysis"
            elif meta["kind"] == "close":
                if continuity.closing_data(packet)["status"] not in ("COMPLETED_SESSION", "PROVISIONAL_NEAR_CLOSE"):
                    row["outcome"] = "nothing: no price of this session"
                    continue
                state = continuity.carried_state(packet, prior, comparisons, known, meta["app_version"])
                row["outcome"] = "close recorded" + ("" if known else " without a page")
            elif not packet["coverage"].get("current_premarket"):
                row["outcome"] = "nothing: no current price"
                continue
            elif known is None:
                refusal = "" if meta["kind"] == "synthesis" else cli.refresh_data_only(packet, meta, note, True)[1]
                row["outcome"] = f"nothing: {refusal}" if refusal else "prices only, no analysis"
                continue
            else:
                state = continuity.carried_state(packet, prior, comparisons, known, meta["app_version"])
                row["outcome"] = "refresh under the last analysis"
            handoff, _ = continuity.session_handoff(state)
            bundle = continuity.advance_bundle(bundle, state, handoff, timestamp(meta["target_time"]), interpretation)
    return rows


def given_only(narrative, prior):
    """`narrative` without its records on a carried watch or relationship that this walk did not hand it."""
    watches, relationships = ({r["id"] for r in prior[key]} for key in ("watches", "relationships"))
    return dict(narrative, watch_updates=[u for u in narrative["watch_updates"] if u["carried_id"] in watches],
                relationships=[r for r in narrative["relationships"]
                               if r["carried_id"] is None or r["carried_id"] in relationships])


def received(before, after, carried):
    """The editions whose given state or outcome differs between the walks, and every one that ended in nothing."""
    said = lambda row: (f"{row['given'].replace('_', ' ')}: {row['watches']} watches ({row['assessable']} can be "  # noqa: E731
                        f"judged), {row['relationships']} relationships; {row['outcome']}")
    lines = ["", "## What each edition would be given", "",
             f"{sum(r['recorded'] == r['given'] for r in before)} of {len(before)} editions are given the same kind of "
             "state in the walk under production's settings as they recorded. Below, each edition that the candidate "
             "changes, or that ends with nothing to publish.", "",
             "| Day | UTC | Edition | As production runs | As the candidate | With both carry switches on |",
             "|---|---|---|---|---|---|"]
    for old, new, kept in zip(before, after, carried, strict=True):
        keys = ("given", "watches", "assessable", "relationships", "outcome")
        if any(old[k] != other[k] for k in keys for other in (new, kept)) or old["outcome"].startswith("nothing"):
            lines.append(f"| {old['day']} | {old['at']} | {old['checkpoint']} | {said(old)} | {said(new)} | "
                         f"{said(kept) if any(new[k] != kept[k] for k in keys) else 'the same'} |")
    return "\n".join(lines) + "\n"


# --- the table ----------------------------------------------------------------------------------------------------

def table(rows, baseline, candidate):
    answered = [r for r in rows if "no_answer" not in r]
    accepted = [r for r in answered if r["production"] == "PASS"]
    refused = [r for r in answered if r["production"] != "PASS"]
    same = [r for r in accepted if r["same"] and not r["records"]]
    lines = ["# Admission replay", "", f"Baseline rules: {', '.join(sorted(baseline)) or 'none'}. "
             f"Candidate rules: {', '.join(sorted(candidate)) or 'none'}.", "",
             f"{len(answered)} stored answers: {len(accepted)} accepted in production, {len(refused)} refused. "
             f"{sum(bool(r['damaged']) for r in answered)} do not match their recorded hashes.", "",
             "## Refused in production", "",
             "| Day | Checkpoint | Under the baseline | Under the candidate | What the candidate changed or left out |",
             "|---|---|---|---|---|"]
    clean = lambda text: re.sub(r"\s+", " ", str(text)).replace("|", "/")  # noqa: E731
    for r in rows:
        if "no_answer" in r:
            lines.append(f"| {r['day']} | {r['checkpoint']} | no answer to judge: {clean(r['no_answer'])[:160]} | "
                         "nothing to replay | |")
        elif r["production"] != "PASS":
            lines.append(f"| {r['day']} | {r['checkpoint']} | {r['baseline']}: {clean(r['baseline_error'])} | "
                         f"{r['candidate']}{': ' + clean(r['candidate_error']) if r['candidate_error'] else ''} | "
                         f"{clean('; '.join(r['repairs']))} |")
    lines += ["", "## Accepted in production", "",
              f"{len(same)} of {len(accepted)} are admitted by the candidate to the same narrative, byte for byte, "
              "with no repair.", ""]
    for r in accepted:
        if r not in same:
            lines.append(f"- {r['day']} {r['checkpoint']} differs: {r['candidate']} {clean(r['candidate_error'])} "
                         f"{clean('; '.join(r['repairs']))}")
    if any("rebuilt" in r for r in answered):
        known = [r for r in answered if r.get("rebuilt", {}).get("context_same") is not None]
        lines += ["", "## Against the context as this checkout would build it", "",
                  f"{sum(r['rebuilt']['context_same'] for r in known)} of {len(known)} rebuilt prior states equal the "
                  "saved one. Every answer that was refused, or whose outcome differs from the one above:", ""]
        for r in known:
            if r["production"] != "PASS" or r["rebuilt"]["status"] != r["candidate"]:
                lines.append(f"- {r['day']} {r['checkpoint']}: {r['rebuilt']['status']} "
                             f"{clean(r['rebuilt']['error'])} {clean('; '.join(r['rebuilt']['repairs']))}".rstrip())
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("sources", nargs="+", type=Path)
    parser.add_argument("--config", type=Path, help="an editions.json whose analyst.repairs is the candidate")
    parser.add_argument("--rules", help="the candidate's rules by name, in place of a config file")
    parser.add_argument("--baseline-rules", default=",".join(PRODUCTION))
    parser.add_argument("--from", dest="first", default="")
    parser.add_argument("--through", dest="last", default="9999")
    parser.add_argument("--rebuilt", action="store_true")
    parser.add_argument("--received", action="store_true")
    parser.add_argument("--md", type=Path)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args(argv)

    def named(text):
        return {name for name in text.split(",") if name}
    candidate = named(args.rules) if args.rules is not None else synthesize.enabled_repairs(
        json.loads(args.config.read_text()) if args.config else None)
    baseline = named(args.baseline_rules)
    runs = load(args.sources, args.first, args.last)
    rows = replay(runs, baseline, candidate, args.rebuilt)
    text = table(rows, baseline, candidate)
    if args.received:
        walks = [walk(runs, rules, dict.fromkeys(CARRY, on))
                 for rules, on in ((baseline, False), (candidate, False), (candidate, True))]
        text += received(*walks)
    if args.md:
        args.md.write_text(text)
    if args.json:
        args.json.write_text(json.dumps(rows, indent=1, ensure_ascii=False) + "\n")
    print(text)
    lost = [r for r in rows if r["production"] == "PASS" and "no_answer" not in r and not r["same"]]
    return 1 if lost or any(r.get("damaged") for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
