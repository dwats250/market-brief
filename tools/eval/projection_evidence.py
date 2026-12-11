"""Losslessness and size evidence of the exact tabular projection over every retained synthesis request.

    python tools/eval/projection_evidence.py <archives dir> <out.json> [--md out.md] [--from D] [--through D]

For each retained synthesis run archive that recorded a request, the request is rebuilt under the code in this tree
(canonical and tabular) and checked:

- the canonical rebuild is the request production recorded (byte count; prompt hash when the run recorded one);
- the tabular request, decoded by an independent decoder written here (not `context.untabular_rows`), gives back the
  saved `analyst_context.json` exactly: the same canonical bytes (so the same hash, number formatting, types, nulls,
  empty lists, unicode and nesting), the same `supplied_ids`;
- the production decoder agrees with the independent one, and the projection really applied (no silent fallback);
- the bytes saved, the headroom under the edition profile's input limit, and the worst request.

Offline and read-only; no network, no model call, no clock: the same archives give the same bytes.
"""

import argparse
import contextlib
import hashlib
import io
import json
import statistics
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from harness import synthesis_archives  # noqa: E402  (sibling module of the evaluation harness)

from market_brief.context import (  # noqa: E402
    TABULAR_LAYOUT,
    edition_profile,
    supplied_ids,
    tabular_rows,
    untabular_rows,
)
from market_brief.evidence import canonical, digest  # noqa: E402
from market_brief.synthesize import construct_prompt  # noqa: E402

EVIDENCE_SCHEMA = "mi-projection-evidence/1"


def independent_decode(value):
    """A second, deliberately plain decoder of the tabular layout: a dict whose only keys are `cols` and `rows`."""
    if isinstance(value, dict):
        if sorted(value) == ["cols", "rows"]:
            return [{col: independent_decode(cell) for col, cell in zip(value["cols"], row, strict=True)}
                    for row in value["rows"]]
        return {key: independent_decode(item) for key, item in value.items()}
    if isinstance(value, list):
        return [independent_decode(item) for item in value]
    return value


def key_order_differences(value):
    """How many record lists the layout wrote as tables whose header (the records' own key order) is not sorted."""
    count = 0
    if isinstance(value, dict):
        count += sum(key_order_differences(item) for item in value.values())
    elif isinstance(value, list):
        count += sum(key_order_differences(item) for item in value)
        if len(value) >= 3 and all(isinstance(item, dict) for item in value) and value[0]:
            if all(list(item) == list(value[0]) for item in value) and list(value[0]) != sorted(value[0]):
                count += 1
    return count


def tables_in(value):
    if isinstance(value, dict):
        own = 1 if sorted(value) == ["cols", "rows"] else 0
        return own + sum(tables_in(item) for item in value.values())
    if isinstance(value, list):
        return sum(tables_in(item) for item in value)
    return 0


def check_request(item, checkpoint, context, metadata):
    packet = {"run": {"checkpoint": checkpoint}}
    with contextlib.redirect_stdout(io.StringIO()):
        system, canonical_user = construct_prompt(packet, context=context, projection="canonical")
        report = {}
        _, tabular_user = construct_prompt(packet, context=context, projection="tabular", report=report)
    model = metadata.get("model") or {}
    sent = json.loads(tabular_user)
    layout = sent.pop("context_layout", None)
    sent.pop("output_schema", None)
    decoded = independent_decode(sent)
    limit = edition_profile(checkpoint)["input_limit_bytes"]
    row = dict(
        item=item, run_id=metadata.get("run_id"), checkpoint=checkpoint,
        recorded_input_bytes=model.get("input_bytes"),
        canonical_matches_recorded_bytes=len(canonical_user.encode()) == model.get("input_bytes"),
        canonical_matches_recorded_prompt_hash=(
            None if not model.get("prompt_hash")
            else model["prompt_hash"] == digest(dict(system=system, user=canonical_user))),
        recorded_projection=model.get("context_projection", "canonical"),
        canonical_bytes=len(canonical_user.encode()), tabular_bytes=len(tabular_user.encode()),
        saved_bytes=len(canonical_user.encode()) - len(tabular_user.encode()),
        input_limit_bytes=limit, headroom_bytes=limit - len(tabular_user.encode()),
        applied=report.get("context_projection"), layout_note_ok=layout == TABULAR_LAYOUT,
        tables=tables_in(sent), key_order_differences=key_order_differences(context),
        exact_canonical_bytes=canonical(decoded) == canonical(context),
        # Before serialization (the wire sorts every other dict's keys, as the hash does): insertion order survives.
        exact_key_order=json.dumps(untabular_rows(tabular_rows(context)), ensure_ascii=False)
        == json.dumps(context, ensure_ascii=False),
        exact_digest=digest(decoded) == digest(context),
        exact_supplied_ids=supplied_ids(decoded) == supplied_ids(context),
        production_decoder_agrees=canonical(untabular_rows(sent)) == canonical(decoded),
        saved_context_sha256=hashlib.sha256(json.dumps(context, sort_keys=True).encode()).hexdigest())
    row["lossless"] = all(row[key] for key in (
        "layout_note_ok", "exact_canonical_bytes", "exact_key_order", "exact_digest", "exact_supplied_ids",
        "production_decoder_agrees")) and row["applied"] == "tabular"
    return row


def stats(values):
    values = sorted(values)
    return dict(n=len(values), min=values[0], median=statistics.median(values), max=values[-1]) if values else None


def build(archives, start=None, through=None):
    rows = []
    for item, _session, checkpoint, _file, members in synthesis_archives(archives, start, through):
        rows.append(check_request(item, checkpoint, json.loads(members["analyst_context.json"]),
                                  json.loads(members["metadata.json"])))
    if not rows:
        raise SystemExit("no synthesis run archive with a recorded request")
    worst = max(rows, key=lambda r: r["canonical_bytes"])  # the request nearest the limit as production sends it
    worst_tabular = max(rows, key=lambda r: r["tabular_bytes"])
    return dict(
        schema=EVIDENCE_SCHEMA, requests=len(rows), sessions=len({r["item"].split("_")[0] for r in rows}),
        first=rows[0]["item"], last=rows[-1]["item"],
        lossless=dict(exact=sum(r["lossless"] for r in rows), of=len(rows),
                      failures=[r["item"] for r in rows if not r["lossless"]]),
        canonical_rebuild_matches_recorded=dict(
            bytes=sum(r["canonical_matches_recorded_bytes"] for r in rows),
            prompt_hash=sum(bool(r["canonical_matches_recorded_prompt_hash"]) for r in rows), of=len(rows)),
        recorded_requests_with_a_projection=sum(r["recorded_projection"] != "canonical" for r in rows),
        tables_written=sum(r["tables"] for r in rows),
        tables_whose_header_is_not_alphabetical=sum(r["key_order_differences"] for r in rows),
        saved_bytes=stats(r["saved_bytes"] for r in rows),
        saved_share=round(statistics.median(r["saved_bytes"] / r["canonical_bytes"] for r in rows), 4),
        canonical_bytes=stats(r["canonical_bytes"] for r in rows),
        tabular_bytes=stats(r["tabular_bytes"] for r in rows),
        headroom_bytes_tabular=stats(r["headroom_bytes"] for r in rows),
        headroom_bytes_canonical=stats(r["input_limit_bytes"] - r["canonical_bytes"] for r in rows),
        worst_request=dict(item=worst["item"], canonical_bytes=worst["canonical_bytes"],
                           tabular_bytes=worst["tabular_bytes"], input_limit_bytes=worst["input_limit_bytes"],
                           headroom_bytes=worst["headroom_bytes"]),
        largest_tabular_request=dict(item=worst_tabular["item"], tabular_bytes=worst_tabular["tabular_bytes"],
                                     headroom_bytes=worst_tabular["headroom_bytes"]),
        smallest_saving=min(rows, key=lambda r: r["saved_bytes"])["item"],
        per_request=rows)


def markdown(evidence):
    e = evidence
    worst, rebuilt, saved = e["worst_request"], e["canonical_rebuild_matches_recorded"], e["saved_bytes"]
    lines = [
        f"# Tabular projection evidence ({e['first']} to {e['last']})", "",
        f"- Requests: {e['requests']} over {e['sessions']} sessions.",
        f"- Lossless: {e['lossless']['exact']} of {e['lossless']['of']} "
        f"(failures: {e['lossless']['failures'] or 'none'}). Decoded by an independent decoder: the same canonical "
        "bytes, the same digest and the same supplied ids as the saved context.",
        f"- The canonical rebuild is the recorded production request: bytes {rebuilt['bytes']}/{e['requests']}, "
        f"prompt hash {rebuilt['prompt_hash']} of {rebuilt['of']}. Recorded requests carrying a projection: "
        f"{e['recorded_requests_with_a_projection']}.",
        f"- Tables written: {e['tables_written']}; the header is each list's own key order "
        f"({e['tables_whose_header_is_not_alphabetical']} are not alphabetical), so decoding also restores the "
        "saved file's key order.",
        f"- Bytes saved per request: median {saved['median']:g} ({e['saved_share']:.1%} of the request), "
        f"min {saved['min']} ({e['smallest_saving']}), max {saved['max']}.",
        f"- Worst request: {worst['item']}, {worst['canonical_bytes']} B canonical, {worst['tabular_bytes']} B "
        f"tabular against the {worst['input_limit_bytes']} B limit: headroom {worst['headroom_bytes']} B "
        f"(canonical headroom, minimum {e['headroom_bytes_canonical']['min']} B). Largest request after the layout: "
        f"{e['largest_tabular_request']['item']}, {e['largest_tabular_request']['tabular_bytes']} B, headroom "
        f"{e['largest_tabular_request']['headroom_bytes']} B.",
        "", "| Item | Canonical B | Tabular B | Saved B | Headroom B | Lossless |", "|---|---|---|---|---|---|"]
    for r in e["per_request"]:
        lines.append(f"| {r['item']} | {r['canonical_bytes']} | {r['tabular_bytes']} | {r['saved_bytes']} | "
                     f"{r['headroom_bytes']} | {'yes' if r['lossless'] else 'NO'} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="tools/eval/projection_evidence.py")
    parser.add_argument("archives")
    parser.add_argument("out")
    parser.add_argument("--md")
    parser.add_argument("--from", dest="start")
    parser.add_argument("--through")
    args = parser.parse_args(argv)
    evidence = build(args.archives, args.start, args.through)
    Path(args.out).write_bytes((json.dumps(evidence, sort_keys=True, indent=1, ensure_ascii=False,
                                           allow_nan=False) + "\n").encode())
    if args.md:
        Path(args.md).write_bytes(markdown(evidence).encode())
    ok = evidence["lossless"]["exact"] == evidence["lossless"]["of"]
    print(f"lossless {evidence['lossless']['exact']}/{evidence['lossless']['of']}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
