"""Reproducible evaluation of the context projection and the analytical-depth fields (MI-CONVERGENCE-03 WP4 and
MI-CONVERGENCE-05 WP3a; decision D8).

Arms over the same retained production requests:

- current:   the user message exactly as the canonical context lays it out (flag off). Its output already exists:
             the production run archive holds the narrative (or the rejected one) the analyst returned.
- tabular:   the same saved context in the exact tabular layout (what `analysis.context_projection` selects). Paid.
- depth:     tabular plus the analytical-depth addendum and schema (`analysis.depth_fields`). Paid.
- projected: the "compact" layout (rounded numbers and clocks), an explicit opt-in; sized and written, never planned
             by default. Paid only when chosen.

Commands (offline unless `execute` is given every guard below):

    python tools/eval/harness.py build   <archives dir> <out dir> [--from D] [--through D]
    python tools/eval/harness.py score   <out dir> <archives> --outputs <dir of <item>.json narratives> [--arm A]
    python tools/eval/harness.py blind   <out dir> --current <dir> --projected <dir> [--arm A] [--seed S]
    python tools/eval/harness.py execute <out dir> --arm tabular|depth|projected --execute --budget-usd N
                                         [--max-calls K]       (NOT run in MI-CONVERGENCE-03 or -05)

`build` is the dry run: it writes the arms' requests, the lossless and byte proofs, the offline acceptance of the
recorded production outputs (current arm) and the spend plan per arm, with deterministic bytes (two builds are
identical). `execute` refuses unless `--execute` is given, `--budget-usd` is given and at most 10, the WORST-CASE spend
of the calls selected fits the budget, the request files still match the dry run's manifest, and OPENROUTER_API_KEY is
set. See tools/eval/README.md.
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import statistics
import sys
import zipfile
from pathlib import Path

from market_brief.context import CONTEXT_LAYOUT, TABULAR_LAYOUT, tabular_rows, untabular_rows, wire_hygiene
from market_brief.day_sheet import RUN_ARCHIVE
from market_brief.synthesize import (
    NarrativeRejected,
    admit_narrative,
    construct_prompt,
    enabled_repairs,
    factored_transport_schema,
    narrative_schema,
    repair_citations,
)

HARNESS_SCHEMA = "mi-eval-harness/1"
BUDGET_CAP_USD = 10.0
LIMIT = 64_000
# Billed rates and the bytes-per-token ratio measured over the retained calls (MI-CONVERGENCE-02 P4).
USD_PER_PROMPT_TOKEN = 4.00 / 1e6
USD_PER_COMPLETION_TOKEN = 20.00 / 1e6
BYTES_PER_PROMPT_TOKEN = 2.0  # the expected spend: the median of the retained calls (1.997; 34 of 53 ran below 2.0)
# The WORST case must be an upper bound, so it uses fewer bytes per token than any retained call showed: the minimum of
# the 53 retained calls with usage is 1.961 (2026-11-09 OPEN_30M; system prompt counted at 11,000 B), and 1.9 leaves a
# margin under it. A prompt that tokenises worse than 1.9 bytes per token would still exceed the guard's figure.
WORST_BYTES_PER_PROMPT_TOKEN = 1.9
MAX_OUTPUT_TOKENS = 7000
SYNTHESIS = ("PREMARKET", "OPEN_30M")
_STAMP = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d+(Z|[+-]\d\d:\d\d)$")


class Refused(SystemExit):
    """`execute` declined to spend; the message says which guard."""


def size(value):
    return len(json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True).encode())


def sha256(data):
    return hashlib.sha256(data if isinstance(data, bytes) else data.encode()).hexdigest()


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))


def dumps(value):
    return json.dumps(value, sort_keys=True, indent=1, ensure_ascii=False, allow_nan=False) + "\n"


def _quiet(function, *args, **kwargs):
    with contextlib.redirect_stdout(io.StringIO()):
        return function(*args, **kwargs)


def synthesis_archives(directory, start=None, through=None):
    """Retained synthesis runs that recorded a request: (item, session, checkpoint, members) in name order."""
    for path in sorted(Path(directory).iterdir()):
        match = RUN_ARCHIVE.match(path.name)
        if not match or match["checkpoint"] not in SYNTHESIS:
            continue
        if (start and match["session"] < start) or (through and match["session"] > through):
            continue
        with zipfile.ZipFile(path) as archive:
            members = {Path(n).name: archive.read(n) for n in archive.namelist() if len(Path(n).parts) == 3}
        if "analyst_context.json" not in members or "metadata.json" not in members:
            continue
        metadata = json.loads(members["metadata.json"])
        if not (metadata.get("model") or {}).get("input_bytes"):
            continue
        yield f"{match['session']}_{match['checkpoint']}", match["session"], match["checkpoint"], path.name, members


def leaf_changes(before, after, path=""):
    """How the hygiene step changed values: (floats changed, max absolute change, clocks shortened, other changes)."""
    if isinstance(before, dict):
        totals = [0, 0.0, 0, 0]
        for key in before:
            for i, value in enumerate(leaf_changes(before[key], after[key], f"{path}.{key}")):
                totals[i] = max(totals[i], value) if i == 1 else totals[i] + value
        return tuple(totals)
    if isinstance(before, list):
        totals = [0, 0.0, 0, 0]
        for b, a in zip(before, after, strict=True):
            for i, value in enumerate(leaf_changes(b, a, path)):
                totals[i] = max(totals[i], value) if i == 1 else totals[i] + value
        return tuple(totals)
    if isinstance(before, float) and not isinstance(before, bool):
        changed = before != after
        return (int(changed), abs(before - after) if changed else 0.0, 0, 0)
    if isinstance(before, str) and _STAMP.match(before):
        return (0, 0.0, int(before != after), 0)
    return (0, 0.0, 0, int(before != after or type(before) is not type(after)))


def score(narrative, evidence, context, rules, depth=False):
    """Validator acceptance, exactly as production decides it: enabled repairs, then `admit_narrative` (with the
    analytical-depth contract when `depth`)."""
    try:
        repaired, _ = _quiet(repair_citations, narrative, context, rules)
        _quiet(admit_narrative, repaired, evidence, context, None, rules, depth=depth)
        return dict(accepted=True, reason=None)
    except (ValueError, NarrativeRejected, KeyError, TypeError) as exc:
        return dict(accepted=False, reason=str(exc).split("; diagnostic=")[0][:200])


ARMS = ("current", "tabular", "depth", "projected")
PAID_ARMS = ("tabular", "depth", "projected")
DEFAULT_PLAN_ARMS = ("tabular", "depth")  # "projected" (compact) is an opt-in and is sized but not planned by default
COMPLETION_TOKENS_EXPECTED = {"tabular": 2100, "projected": 2100, "depth": 2500}  # depth: an assumption, not measured
REQUEST_FILES = {"current": "current", "tabular": "tabular", "depth": "depth", "projected": "projected"}


def build(archives, out, start=None, through=None):
    """The dry run: every arm's requests, proofs, offline acceptance of the current arm, spend plan. No network."""
    out = Path(out)
    rules = enabled_repairs()
    items, manifest, systems, depth_systems = [], {}, set(), set()
    for item, session, checkpoint, file, members in synthesis_archives(archives, start, through):
        context = json.loads(members["analyst_context.json"])
        metadata = json.loads(members["metadata.json"])
        evidence = json.loads(members["evidence.json"]) if "evidence.json" in members else None
        packet = {"run": {"checkpoint": checkpoint}}
        row = dict(item=item, session=session, checkpoint=checkpoint, archive=file, run_id=metadata.get("run_id"),
                   recorded_input_bytes=metadata["model"]["input_bytes"])
        requests = {}
        for arm, mode, depth in (("current", "canonical", False), ("tabular", "tabular", False),
                                 ("depth", "tabular", True), ("projected", "compact", False)):
            try:
                system, user = _quiet(construct_prompt, packet, context=context, projection=mode, depth=depth)
            except ValueError as exc:
                row[f"{arm}_error"] = str(exc)[:200]
                continue
            requests[arm] = user
            row[f"{arm}_user_bytes"] = len(user.encode())
            if arm == "depth":
                row["depth_system_bytes"] = len(system.encode())
                depth_systems.add(system)
            elif arm == "current":
                row["system_bytes"] = len(system.encode())
                systems.add(system)
        # The proof's measure (P4): the saved context alone, before and after each layout.
        hygienic = wire_hygiene(context)
        tabular, compact = tabular_rows(context), tabular_rows(hygienic)
        row.update(context_bytes=size(context), hygiene_bytes=size(hygienic), tabular_bytes=size(tabular),
                   compact_bytes=size(compact))
        row["layout_saved_bytes"] = row["context_bytes"] - row["compact_bytes"]
        row["recorded_after_bytes"] = row["recorded_input_bytes"] - row["layout_saved_bytes"]
        # Lossless checks, on the wire bytes themselves.
        schema = factored_transport_schema(narrative_schema(context.get("edition"), depth=False))
        depth_contract = factored_transport_schema(narrative_schema(context.get("edition"), depth=True))
        for arm, target, note, contract in (("tabular", context, TABULAR_LAYOUT, schema),
                                            ("depth", context, TABULAR_LAYOUT, depth_contract),
                                            ("projected", hygienic, CONTEXT_LAYOUT, schema)):
            if arm not in requests:
                continue
            sent = json.loads(requests[arm])
            layout_ok = sent.pop("context_layout", None) == note
            schema_ok = sent.pop("output_schema", None) == json.loads(json.dumps(contract))
            row[f"{arm}_round_trip"] = layout_ok and schema_ok and untabular_rows(sent) == json.loads(
                json.dumps(target))
        floats, max_change, clocks, other = leaf_changes(context, hygienic)
        row["hygiene"] = dict(floats_changed=floats, max_abs_change=max_change, clocks_shortened=clocks,
                              other_values_changed=other)
        # Offline acceptance of the output production actually received for the current arm.
        if evidence is not None and "narrative.json" in members:
            row["current_recorded"] = dict(score(json.loads(members["narrative.json"]), evidence, context, rules),
                                           production="accepted")
        elif evidence is not None and "narrative.rejected.json" in members:
            row["current_recorded"] = dict(score(json.loads(members["narrative.rejected.json"]), evidence, context,
                                                 rules), production="rejected")
        else:
            row["current_recorded"] = None
        for arm, user in requests.items():
            if arm == "current":
                continue
            name = f"requests/{item}.{REQUEST_FILES[arm]}.json"
            write(out / name, user)
            manifest[name] = sha256(user)
        items.append(row)
    if not items:
        raise SystemExit("no synthesis run archive with a recorded request")
    if len(systems) != 1 or len(depth_systems) > 1:
        raise SystemExit("the system prompt is not the same for every request")
    system = systems.pop()
    write(out / "system.txt", system)
    manifest["system.txt"] = sha256(system)
    if depth_systems:
        system_depth = depth_systems.pop()
        write(out / "system.depth.txt", system_depth)
        manifest["system.depth.txt"] = sha256(system_depth)
    plan = spend_plan(items)
    summary = summarize(items, plan)
    write(out / "pairs.jsonl", "".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n" for r in items))
    write(out / "summary.json", dumps(summary))
    write(out / "manifest.json", dumps(dict(schema=HARNESS_SCHEMA, requests=manifest, plan=plan)))
    return summary


def worst_case_usd(user_bytes, system_bytes):
    prompt_tokens = (user_bytes + system_bytes) / WORST_BYTES_PER_PROMPT_TOKEN
    return prompt_tokens * USD_PER_PROMPT_TOKEN + MAX_OUTPUT_TOKENS * USD_PER_COMPLETION_TOKEN


def arm_system_bytes(row, arm):
    return row["depth_system_bytes"] if arm == "depth" else row["system_bytes"]


def arm_plan(items, arm):
    """One arm's calls: expected spend (measured bytes-per-token ratio and the expected completion), worst-case spend
    (the full output allowance), the request sizes against the input limit, and how many calls fit the cap when each is
    counted at its worst case."""
    calls = sorted((r for r in items if f"{arm}_user_bytes" in r), key=lambda r: r["item"])
    completion = COMPLETION_TOKENS_EXPECTED[arm]
    expected = sum(((r[f"{arm}_user_bytes"] + arm_system_bytes(r, arm)) / BYTES_PER_PROMPT_TOKEN)
                   * USD_PER_PROMPT_TOKEN + completion * USD_PER_COMPLETION_TOKEN for r in calls)
    worsts = [worst_case_usd(r[f"{arm}_user_bytes"], arm_system_bytes(r, arm)) for r in calls]
    fit, running = 0, 0.0
    for worst in worsts:
        if running + worst > BUDGET_CAP_USD:
            break
        running += worst
        fit += 1
    sizes = [r[f"{arm}_user_bytes"] for r in calls]
    return dict(calls=len(calls), not_buildable=sorted(r["item"] for r in items if f"{arm}_error" in r),
                expected_usd=round(expected, 2), worst_case_usd=round(sum(worsts), 2),
                calls_within_cap_at_worst_case=fit, worst_case_per_call_usd=round(max(worsts), 4) if worsts else None,
                completion_tokens_expected=completion,
                user_bytes=dict(median=statistics.median(sizes), max=max(sizes)) if sizes else None,
                headroom_bytes_min=LIMIT - max(sizes) if sizes else None)


def spend_plan(items):
    """Only the tabular and depth arms are planned by default; the current arm's output is the recorded production
    output. The top-level figures are the tabular arm's (the first paid evaluation); `arms` has every arm, "projected"
    (compact) included for sizing."""
    arms = {arm: arm_plan(items, arm) for arm in PAID_ARMS}
    first = arms["tabular"]
    return dict(calls=first["calls"], arm="tabular", expected_usd=first["expected_usd"],
                worst_case_usd=first["worst_case_usd"], cap_usd=BUDGET_CAP_USD,
                completion_tokens_expected=COMPLETION_TOKENS_EXPECTED["tabular"], max_output_tokens=MAX_OUTPUT_TOKENS,
                basis=("expected: prompt bytes / 2.0 per token at $4/M, completion at $20/M; worst case: prompt bytes "
                       "/ 1.9 per token (below the retained minimum 1.961) and the full output allowance per call; the "
                       "guard compares the WORST case of the calls selected with the budget"),
                default_arms=list(DEFAULT_PLAN_ARMS), arms=arms)


def _stats(values):
    values = sorted(v for v in values if v is not None)
    return dict(n=len(values), min=values[0], median=statistics.median(values), max=values[-1]) if values else None


def summarize(items, plan):
    worst = max(items, key=lambda r: r["recorded_input_bytes"])
    recorded = [r["current_recorded"] for r in items if r["current_recorded"]]
    return dict(
        schema=HARNESS_SCHEMA, requests=len(items), sessions=len({r["session"] for r in items}),
        first_session=min(r["session"] for r in items), last_session=max(r["session"] for r in items),
        recorded_input_bytes=_stats(r["recorded_input_bytes"] for r in items),
        hygiene_saved_bytes=_stats(r["context_bytes"] - r["hygiene_bytes"] for r in items),
        tabular_only_saved_bytes=_stats(r["context_bytes"] - r["tabular_bytes"] for r in items),
        compact_saved_bytes=_stats(r["layout_saved_bytes"] for r in items),
        compact_share_of_input_saved=round(statistics.median(r["layout_saved_bytes"] / r["recorded_input_bytes"]
                                                              for r in items), 3),
        wire_saved_bytes_with_layout_note=_stats(r["current_user_bytes"] - r["projected_user_bytes"] for r in items
                                                 if "current_user_bytes" in r and "projected_user_bytes" in r),
        worst_request=dict(item=worst["item"], recorded_input_bytes=worst["recorded_input_bytes"],
                           after_compact=worst["recorded_after_bytes"],
                           headroom_bytes=LIMIT - worst["recorded_after_bytes"]),
        round_trip=dict(tabular_exact=sum(bool(r.get("tabular_round_trip")) for r in items),
                        depth_exact=sum(bool(r.get("depth_round_trip")) for r in items),
                        projected_exact_after_hygiene=sum(bool(r.get("projected_round_trip")) for r in items),
                        of=len(items)),
        request_bytes={arm: _stats(r.get(f"{arm}_user_bytes") for r in items) for arm in
                       ("current", "tabular", "depth", "projected")},
        tabular_wire_saved_bytes=_stats(r["current_user_bytes"] - r["tabular_user_bytes"] for r in items
                                        if "current_user_bytes" in r and "tabular_user_bytes" in r),
        depth_added_bytes_over_tabular=_stats(r["depth_user_bytes"] + r["depth_system_bytes"]
                                              - r["tabular_user_bytes"] - r["system_bytes"] for r in items
                                              if "depth_user_bytes" in r and "tabular_user_bytes" in r),
        limit_bytes=LIMIT,
        over_the_limit={arm: sorted(r["item"] for r in items if r.get(f"{arm}_user_bytes", 0) > LIMIT
                                    or f"{arm}_error" in r) for arm in ("current", "tabular", "depth")},
        hygiene=dict(floats_changed=sum(r["hygiene"]["floats_changed"] for r in items),
                     max_abs_change=max(r["hygiene"]["max_abs_change"] for r in items),
                     clocks_shortened=sum(r["hygiene"]["clocks_shortened"] for r in items),
                     other_values_changed=sum(r["hygiene"]["other_values_changed"] for r in items)),
        errors={arm: sum(1 for r in items if f"{arm}_error" in r) for arm in ARMS},
        current_arm_recorded_outputs=dict(
            scored=len(recorded), production_accepted=sum(r["production"] == "accepted" for r in recorded),
            accepted_now=sum(r["accepted"] for r in recorded),
            production_accepted_but_rejected_now=sorted(
                r_item["item"] for r_item in items if (r_item["current_recorded"] or {}).get("production") == "accepted"
                and not r_item["current_recorded"]["accepted"])),
        spend_plan=plan)


def blind_layout(items, outputs, seed, other="projected"):
    """Reader packet: each item's two outputs (the current arm and `other`) as X and Y in an order fixed by
    sha256(seed:item); key kept apart."""
    packet, key = [], {}
    for item in items:
        pair = {arm: outputs[arm].get(item) for arm in ("current", other)}
        if None in pair.values():
            continue
        flip = int(sha256(f"{seed}:{item}")[:2], 16) % 2 == 1
        first, second = (other, "current") if flip else ("current", other)
        packet.append(dict(item=item, X=reading(pair[first]), Y=reading(pair[second])))
        key[item] = dict(X=first, Y=second)
    return packet, key


def reading(narrative):
    """The prose a reader judges: banner, summary, take, watches; ids and placeholders as written."""
    lines = [f"{narrative['banner']['label']}: {narrative['banner']['title']}"]
    lines += [p["text"] for p in narrative.get("summary", [])]
    lines.append(f"Take: {narrative['take']['text']}")
    lines += [f"Watch: {w['condition']} / confirms: {w['confirmation']} / contradicts: {w['contradiction']}"
              for w in narrative.get("watches", [])]
    return "\n".join(lines)


def execute(out, args, environ=None, requester=None):
    """The paid path. Every guard must pass before anything is sent; it was not run in MI-CONVERGENCE-03 or -05.

    The guard compares the budget with the WORST-CASE spend of the calls selected (each at its full output allowance),
    not with the plan's expected spend (B-17). `args.arm` picks the arm (default tabular); `args.max_calls` selects
    the first K requests in item order, so a plan whose worst case is over the budget can be run in parts."""
    environ = os.environ if environ is None else environ
    if not args.execute:
        raise Refused("refused: execute needs the explicit --execute flag (this path spends money)")
    if args.budget_usd is None:
        raise Refused("refused: execute needs --budget-usd")
    if not 0 < args.budget_usd <= BUDGET_CAP_USD:
        raise Refused(f"refused: --budget-usd must be greater than 0 and at most {BUDGET_CAP_USD:g}")
    arm = getattr(args, "arm", None) or "tabular"
    if arm not in PAID_ARMS:
        raise Refused(f"refused: --arm must be one of {', '.join(PAID_ARMS)}")
    max_calls = getattr(args, "max_calls", None)
    if max_calls is not None and max_calls < 1:
        raise Refused("refused: --max-calls must be at least 1")
    out = Path(out)
    manifest = json.loads((out / "manifest.json").read_text())
    for name, digest in manifest["requests"].items():
        if sha256((out / name).read_bytes()) != digest:
            raise Refused(f"refused: {name} no longer matches the dry run")
    system_name = "system.depth.txt" if arm == "depth" else "system.txt"
    if not (out / system_name).is_file():
        raise Refused(f"refused: {system_name} (the system prompt of the dry run) is missing")
    system = (out / system_name).read_text()
    names = sorted(n for n in manifest["requests"] if n.endswith(f".{REQUEST_FILES[arm]}.json"))
    if max_calls is not None:
        names = names[:max_calls]
    if not names:
        raise Refused(f"refused: the dry run holds no {arm} request")
    worsts = {name: worst_case_usd(len((out / name).read_bytes()), len(system.encode())) for name in names}
    worst_total = sum(worsts.values())
    if worst_total > args.budget_usd:
        fit, running = 0, 0.0
        for name in names:
            if running + worsts[name] > args.budget_usd:
                break
            running += worsts[name]
            fit += 1
        raise Refused(f"refused: the worst-case spend ${worst_total:.2f} of the {len(names)} {arm} calls exceeds the "
                      f"budget ${args.budget_usd:g}; at this budget {fit} fit (--max-calls {fit})")
    if not environ.get("OPENROUTER_API_KEY"):
        raise Refused("refused: OPENROUTER_API_KEY is not set")
    from market_brief.synthesize import _openrouter_post  # imported only past every guard
    requester = requester or _openrouter_post
    spent, results = 0.0, {}
    for name in names:
        user = (out / name).read_text()
        worst = worsts[name]
        if spent + worst > args.budget_usd:
            break  # no call whose worst case could cross the budget is ever sent; the rest stay unexecuted
        # The production payload (synthesize._synthesize_openrouter) with this arm's user message; the enforced
        # schema is the copy the request itself carries.
        schema = json.loads(user)["output_schema"]
        response = requester(dict(
            model="anthropic/claude-opus-5.5", max_tokens=MAX_OUTPUT_TOKENS,
            messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
            plugins=[{"id": "response-healing"}],
            provider={"order": ["anthropic"], "allow_fallbacks": False, "require_parameters": True},
            response_format={"type": "json_schema", "json_schema": {
                "name": "market_brief_narrative", "strict": True, "schema": schema}},
            reasoning={"effort": "low", "exclude": True}), environ["OPENROUTER_API_KEY"])
        billed = ((response or {}).get("usage") or {}).get("cost")
        spent += float(billed) if type(billed) in (int, float) else worst  # unknown cost counts as the worst case
        results[name] = response
    write(out / "outputs" / f"responses.{arm}.json", dumps(dict(arm=arm, spent_usd=round(spent, 4),
                                                                responses=results)))
    return spent


def main(argv=None):
    parser = argparse.ArgumentParser(prog="tools/eval/harness.py")
    sub = parser.add_subparsers(dest="command", required=True)
    b = sub.add_parser("build", help="dry run: paired requests, proofs and spend plan (offline)")
    b.add_argument("archives")
    b.add_argument("out")
    b.add_argument("--from", dest="start")
    b.add_argument("--through")
    e = sub.add_parser("execute", help="paid arm; refuses without every guard")
    e.add_argument("out")
    e.add_argument("--execute", action="store_true")
    e.add_argument("--budget-usd", type=float)
    e.add_argument("--arm", choices=PAID_ARMS, default="tabular")
    e.add_argument("--max-calls", type=int, help="run only the first K requests (worst case must fit the budget)")
    s = sub.add_parser("score", help="validator acceptance of a directory of <item>.json narratives")
    s.add_argument("out")
    s.add_argument("archives")
    s.add_argument("--outputs", required=True)
    s.add_argument("--arm", choices=ARMS, default="current", help="depth scores against the depth contract")
    bl = sub.add_parser("blind", help="blind-read packet from current and projected outputs")
    bl.add_argument("out")
    bl.add_argument("--current", required=True)
    bl.add_argument("--projected", required=True)
    bl.add_argument("--seed", default="mi-conv-03")
    bl.add_argument("--arm", choices=PAID_ARMS, default="projected", help="the second arm's name in the key")
    args = parser.parse_args(argv)
    if args.command == "build":
        summary = build(args.archives, args.out, args.start, args.through)
        sys.stdout.write(dumps(summary))
        return 0
    if args.command == "execute":
        try:
            execute(args.out, args)
        except Refused as exc:
            print(exc, file=sys.stderr)
            return 3
        return 0
    if args.command == "score":
        rules = enabled_repairs()
        results = {}
        for item, _session, _checkpoint, _file, members in synthesis_archives(args.archives):
            path = Path(args.outputs) / f"{item}.json"
            if path.is_file():
                results[item] = score(json.loads(path.read_text()), json.loads(members["evidence.json"]),
                                      json.loads(members["analyst_context.json"]), rules, depth=args.arm == "depth")
        write(Path(args.out) / "scores.json", dumps(dict(
            scored=len(results), accepted=sum(r["accepted"] for r in results.values()), items=results)))
        return 0
    if args.command == "blind":
        outputs = {arm: {p.stem: json.loads(p.read_text()) for p in sorted(Path(directory).glob("*.json"))}
                   for arm, directory in (("current", args.current), (args.arm, args.projected))}
        items = sorted(set(outputs["current"]) | set(outputs[args.arm]))
        packet, key = blind_layout(items, outputs, args.seed, args.arm)
        write(Path(args.out) / "blind-read.json", dumps(packet))
        write(Path(args.out) / "blind-key.json", dumps(key))
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
