"""Inference usage accounting (MI-CONVERGENCE-03 WP4).

One small record per model call, in the format `mi-inference-usage/1` (docs/analytical-depth.md), so every process
that pays for inference can be summed the same way:

- `usage_record` turns one synthesis attempt (the `model` record a run already keeps in `metadata.json`) into the
  record. With the `usage_record` experiment flag on, the synthesis call stores it beside the attempt it describes.
- `receipt_record` reads the same record from a published receipt (`synthesis` block), which is the only place the
  calls from 2026-10-19 to 2026-11-02 are recorded.
- `aggregate` sums records; `python -m market_brief.usage <archives dir> [--from D] [--through D]` reproduces the
  MI-CONVERGENCE-02 figures from the retained receipts. Offline: no network, no provider call.

A receipt record is one execution, not one checkpoint (MI-ULTRAREVIEW-02-R1): a checkpoint's receipt names the
workflow run and attempt that wrote it (`receipt_run_id`, `receipt_run_attempt`), so a duplicate wake that skipped and
an owner's repay are records of their own beside the checkpoint's first run. The same receipt read twice is one record;
two different receipts that name one execution are refused.

Schema, versioning, the validator and the record a process outside this repository (Market Review) must write are in
docs/inference-usage.md. A process that has no records is reported as "unrecorded" by `aggregate`, never as zero.

The billed cost is the provider's figure when it returned one. `cost_estimate_usd` prices the billed tokens with
`PRICES_USD_PER_MTOK` (implied by the provider's own `cost_details` on 2026-12-02: $4 per million prompt tokens,
$20 per million completion tokens); a model without a listed price gets no estimate rather than a guess.
"""

import argparse
import json
import re
import statistics
import sys
import zipfile
from pathlib import Path

USAGE_SCHEMA = "mi-inference-usage/1"
PROCESS = "market-brief.synthesis"
REVIEW_PROCESS = "market-review"
# Every process that pays for inference and is expected to write records; `aggregate` reports one with no record as
# "unrecorded". Market Review writes none today (docs/inference-usage.md, "Market Review").
EXPECTED_PROCESSES = (PROCESS, REVIEW_PROCESS)
USAGE_STATUSES = ("measured", "estimated", "unavailable")
COST_BASES = ("billed", "estimate", "unavailable")
BYTES_PER_PROMPT_TOKEN = 2.0  # measured over the retained calls (MI-CONVERGENCE-02 P4); used only for `estimated`
PRICES_USD_PER_MTOK = {"anthropic/claude-opus-5.5": {"prompt": 4.00, "completion": 20.00}}
SYNTHESIS_CHECKPOINTS = ("PREMARKET", "OPEN_30M")
RECEIPT_NAME = re.compile(r"_market-brief-receipt-")


def _number(value):
    return value if type(value) in (int, float) else None


def estimate_cost(model, prompt_tokens, completion_tokens):
    price = PRICES_USD_PER_MTOK.get(model)
    if price is None or prompt_tokens is None or completion_tokens is None:
        return None
    return round((prompt_tokens * price["prompt"] + completion_tokens * price["completion"]) / 1e6, 6)


def _status(prompt, completion, system_bytes, user_bytes, measured_reason=None):
    """`(usage_status, usage_reason, prompt_tokens_estimate)`: measured when the route reported both token counts,
    estimated from the request bytes when it reported none but the request size is known, else unavailable. The reason
    is stated for everything that is not measured."""
    if prompt is not None and completion is not None:
        return "measured", measured_reason, None
    if system_bytes is not None and user_bytes is not None:
        return ("estimated", "the route returned no token counts; prompt tokens estimated from the request bytes at "
                f"{BYTES_PER_PROMPT_TOKEN} bytes per token, completion tokens not measured",
                round((system_bytes + user_bytes) / BYTES_PER_PROMPT_TOKEN))
    return "unavailable", "the route returned no token counts and the request size is not on record", None


def _cost(billed, estimate):
    return "billed" if billed is not None else ("estimate" if estimate is not None else "unavailable")


def usage_record(model, session_date=None, checkpoint=None, run_id=None, system_bytes=None, process=PROCESS):
    """The usage record of one attempt; `model` is the attempt/model record the run keeps (`metadata.model`)."""
    model = model or {}
    usage = model.get("usage") if isinstance(model.get("usage"), dict) else {}
    details = usage.get("prompt_tokens_details") if isinstance(usage.get("prompt_tokens_details"), dict) else {}
    name = model.get("resolved_model") or model.get("requested_model") or model.get("model")
    prompt, completion = _number(usage.get("prompt_tokens")), _number(usage.get("completion_tokens"))
    billed = _number(usage.get("cost"))
    estimate = estimate_cost(name, prompt, completion)
    user_bytes = _number(model.get("input_bytes"))
    status, reason, prompt_estimate = _status(prompt, completion, system_bytes, user_bytes)
    return dict(
        schema=USAGE_SCHEMA, process=process, session_date=session_date, checkpoint=checkpoint, run_id=run_id,
        requested_at=model.get("requested_at"), route=model.get("route"), model=name,
        response_id=model.get("response_id"), finish_reason=model.get("finish_reason"),
        calls=_number(model.get("attempts")) if model.get("attempts") is not None else (1 if usage else None),
        request_bytes=dict(system=system_bytes, user=user_bytes),
        context_projection=model.get("context_projection", "canonical"),
        usage_status=status, usage_reason=reason, prompt_tokens_estimate=prompt_estimate,
        prompt_tokens=prompt, completion_tokens=completion,
        cached_tokens=_number(details.get("cached_tokens")),
        cache_write_tokens=_number(details.get("cache_write_tokens")),
        cost_usd=billed, cost_estimate_usd=estimate, cost_basis=_cost(billed, estimate))


def cli_usage_record(envelope, requested_model, resolved_models=None, session_date=None, checkpoint=None, run_id=None,
                     system_bytes=None, user_bytes=None, context_projection="canonical", process=PROCESS):
    """The usage record of one Claude CLI call (the fallback route when no OpenRouter key is configured).

    Tokens are the CLI's own report (`usage` in its JSON envelope: input, cache-creation and cache-read tokens make the
    prompt, as OpenRouter counts it). The CLI's `total_cost_usd` is a client-side figure, not a bill, so it is recorded
    as an estimate and never as `cost_usd`; with no `usage` in the envelope the record says `estimated` or
    `unavailable` and why."""
    envelope = envelope if isinstance(envelope, dict) else {}
    reported = envelope.get("usage") if isinstance(envelope.get("usage"), dict) else {}
    parts = [_number(reported.get(key)) for key in
             ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")]
    completion = _number(reported.get("output_tokens"))
    prompt = sum(p or 0 for p in parts) if parts[0] is not None else None
    reported_cost = _number(envelope.get("total_cost_usd"))
    name = (resolved_models or [None])[0] if resolved_models and resolved_models != ["not exposed"] else None
    name = name or requested_model
    status, reason, prompt_estimate = _status(
        prompt, completion, system_bytes, user_bytes,
        "tokens as reported by the Claude CLI; its cost figure is the CLI's own, not a bill")
    estimate = reported_cost if reported_cost is not None else estimate_cost(name, prompt, completion)
    return dict(
        schema=USAGE_SCHEMA, process=process, session_date=session_date, checkpoint=checkpoint, run_id=run_id,
        requested_at=None, route="claude-cli", model=name, response_id=None, finish_reason=None, calls=1,
        request_bytes=dict(system=system_bytes, user=user_bytes), context_projection=context_projection,
        usage_status=status, usage_reason=reason, prompt_tokens_estimate=prompt_estimate,
        prompt_tokens=prompt, completion_tokens=completion,
        cached_tokens=parts[2], cache_write_tokens=parts[1],
        cost_usd=None, cost_estimate_usd=estimate, cost_basis=_cost(None, estimate))


def receipt_record(receipt):
    """The usage record of a synthesis checkpoint's receipt, or None for a checkpoint that never calls a model."""
    if receipt.get("checkpoint") not in SYNTHESIS_CHECKPOINTS:
        return None
    synthesis = receipt.get("synthesis") or {}
    prompt, completion = _number(synthesis.get("prompt_tokens")), _number(synthesis.get("completion_tokens"))
    billed = _number(synthesis.get("cost"))
    estimate = estimate_cost(synthesis.get("model"), prompt, completion)
    status, reason, _ = _status(prompt, completion, None, None, "tokens and cost as the published receipt records them")
    if status != "measured":
        reason = "the published receipt records no token counts for this call (no response, or none kept)"
    return dict(
        schema=USAGE_SCHEMA, process=PROCESS, session_date=receipt.get("session_date"),
        checkpoint=receipt.get("checkpoint"), run_id=receipt.get("metadata_run"), requested_at=None,
        route=None, model=synthesis.get("model"), response_id=synthesis.get("response_id"), finish_reason=None,
        calls=_number(synthesis.get("calls")), request_bytes=dict(system=None, user=None),
        context_projection=None, usage_status=status, usage_reason=reason, prompt_tokens_estimate=None,
        prompt_tokens=prompt, completion_tokens=completion, cached_tokens=None, cache_write_tokens=None,
        cost_usd=billed, cost_estimate_usd=estimate, cost_basis=_cost(billed, estimate),
        outcome=receipt.get("outcome"), status=synthesis.get("status"),
        receipt_run_id=_identity(receipt.get("run_id")), receipt_run_attempt=_identity(receipt.get("run_attempt")))


def _identity(value):
    """A workflow run id or attempt as the receipt states it, as text, or None when it states none."""
    return str(value) if type(value) in (int, str) and str(value).strip() else None


# The record's fields: name -> (kind, nullable). `docs/inference-usage.md` documents each; `validate_record` checks.
USAGE_FIELDS = dict(
    schema=("schema", False), process=("text", False), session_date=("date", True), checkpoint=("text", True),
    run_id=("text", True), requested_at=("text", True), route=("text", True), model=("text", True),
    response_id=("text", True), finish_reason=("text", True), calls=("count", True), request_bytes=("bytes", False),
    context_projection=("projection", True), usage_status=("usage_status", False), usage_reason=("text", True),
    prompt_tokens_estimate=("count", True), prompt_tokens=("count", True), completion_tokens=("count", True),
    cached_tokens=("count", True), cache_write_tokens=("count", True), cost_usd=("money", True),
    cost_estimate_usd=("money", True), cost_basis=("cost_basis", False))
# Present only on a record built from a published receipt: its outcome, and the execution (workflow run and attempt)
# that wrote it.
RECEIPT_FIELDS = ("outcome", "status", "receipt_run_id", "receipt_run_attempt")
_DATE = re.compile(r"^\d{4}-\d\d-\d\d$")


def _kind_problem(kind, value):
    if kind == "schema":
        return None if value == USAGE_SCHEMA else f"must be {USAGE_SCHEMA}"
    if kind == "text":
        return None if isinstance(value, str) and value else "must be a non-empty string"
    if kind == "date":
        return None if isinstance(value, str) and _DATE.match(value) else "must be a YYYY-MM-DD date"
    if kind == "count":
        return None if type(value) is int and value >= 0 else "must be a non-negative integer"
    if kind == "money":
        ok = type(value) in (int, float) and value == value and value not in (float("inf"),) and value >= 0
        return None if ok else "must be a non-negative finite number"
    if kind == "projection":
        return None if value in ("canonical", "tabular", "compact") else "must be canonical, tabular or compact"
    if kind == "usage_status":
        return None if value in USAGE_STATUSES else f"must be one of {', '.join(USAGE_STATUSES)}"
    if kind == "cost_basis":
        return None if value in COST_BASES else f"must be one of {', '.join(COST_BASES)}"
    if kind == "bytes":
        ok = isinstance(value, dict) and set(value) == {"system", "user"} and all(
            v is None or (type(v) is int and v >= 0) for v in value.values())
        return None if ok else "must be {system, user}, each a non-negative integer or null"
    return "unknown field kind"


def validate_record(record):
    """The problems of one usage record (empty list when it conforms to `mi-inference-usage/1`).

    Beyond each field's own type, the record must be coherent: `measured` has both token counts, `estimated` has a
    prompt estimate and no measured prompt tokens, `unavailable` has neither, and the last two state a reason;
    `billed` has `cost_usd`, `estimate` has only `cost_estimate_usd`, `unavailable` has neither."""
    if not isinstance(record, dict):
        return ["record is not an object"]
    problems = []
    for name, (kind, nullable) in USAGE_FIELDS.items():
        if name not in record:
            problems.append(f"{name}: missing")
        elif record[name] is None:
            if not nullable:
                problems.append(f"{name}: must not be null")
        elif (why := _kind_problem(kind, record[name])):
            problems.append(f"{name}: {why}")
    problems += [f"{name}: not a field of {USAGE_SCHEMA}" for name in sorted(set(record) - set(USAGE_FIELDS)
                                                                            - set(RECEIPT_FIELDS))]
    if problems:
        return problems
    status, basis = record["usage_status"], record["cost_basis"]
    if status == "measured" and (record["prompt_tokens"] is None or record["completion_tokens"] is None):
        problems.append("usage_status measured needs prompt_tokens and completion_tokens")
    if status == "estimated" and (record["prompt_tokens_estimate"] is None or record["prompt_tokens"] is not None):
        problems.append("usage_status estimated needs prompt_tokens_estimate and no measured prompt_tokens")
    if status == "unavailable" and (record["prompt_tokens"] is not None
                                    or record["prompt_tokens_estimate"] is not None):
        problems.append("usage_status unavailable cannot carry token counts")
    if status != "measured" and not record["usage_reason"]:
        problems.append(f"usage_status {status} must state usage_reason")
    if basis == "billed" and record["cost_usd"] is None:
        problems.append("cost_basis billed needs cost_usd")
    if basis == "estimate" and (record["cost_usd"] is not None or record["cost_estimate_usd"] is None):
        problems.append("cost_basis estimate needs cost_estimate_usd and no cost_usd")
    if basis == "unavailable" and (record["cost_usd"] is not None or record["cost_estimate_usd"] is not None):
        problems.append("cost_basis unavailable cannot carry a cost")
    return problems


def execution_key(record):
    """The identity of one execution: the editorial checkpoint (session, checkpoint) and the workflow run and attempt
    that wrote its receipt. A receipt that names no run keeps the checkpoint alone, as every receipt did before."""
    return (record.get("session_date") or "", record.get("checkpoint") or "", record.get("receipt_run_id") or "",
            record.get("receipt_run_attempt") or "")


def read_receipts(directory, start=None, through=None):
    """Every synthesis receipt in a directory of receipt archives (`*_market-brief-receipt-*.zip`), one record per
    execution. A checkpoint run more than once (a duplicate wake that skipped, an owner's repay) gives one record per
    run; the same receipt read twice (the same artifact captured twice) is one record; two different receipts naming
    one execution are refused, since neither can be told to be the true one."""
    records = {}
    for path in sorted(Path(directory).iterdir()):
        if not RECEIPT_NAME.search(path.name) or path.suffix != ".zip":
            continue
        with zipfile.ZipFile(path) as archive:
            for name in sorted(archive.namelist()):
                if not name.endswith(".json"):
                    continue
                record = receipt_record(json.loads(archive.read(name)))
                if record is None:
                    continue
                day = record["session_date"] or ""
                if (start and day < start) or (through and day > through):
                    continue
                key = execution_key(record)
                if key in records and records[key] != record:
                    raise ValueError(f"two different receipts for {key[0]} {key[1]}"
                                     + (f" run {key[2]} attempt {key[3] or '?'}" if key[2] else ""))
                records[key] = record
    return [records[key] for key in sorted(records)]


def _stats(values):
    values = sorted(values)
    if not values:
        return None
    return dict(n=len(values), min=values[0], median=statistics.median(values), max=values[-1])


def _process_summary(records, expected):
    """Per process: its totals when it has records, else "unrecorded" (not zero: nothing was measured)."""
    names = list(expected) + sorted({r.get("process") for r in records if r.get("process")} - set(expected))
    summary = {}
    for name in names:
        mine = [r for r in records if r.get("process") == name]
        if not mine:
            summary[name] = dict(status="unrecorded", records=0,
                                 note="no usage records for this process: its inference spend is not measured here "
                                      "and is not zero")
            continue
        billed = [r for r in mine if r.get("cost_usd") is not None]
        summary[name] = dict(
            status="recorded", records=len(mine), billed_calls=len(billed),
            cost_usd=round(sum(r["cost_usd"] for r in billed), 3),
            usage_status={k: sum(1 for r in mine if r.get("usage_status") == k) for k in USAGE_STATUSES})
    return summary


def aggregate(records, expected=EXPECTED_PROCESSES):
    """Totals over usage records. A call is "with usage" when the provider returned token counts.

    The totals cover the processes that recorded usage; `processes` lists every expected process and reports one with
    no records as "unrecorded", so a total is never read as the whole spend."""
    records = list(records)
    used = [r for r in records if r.get("prompt_tokens") is not None]
    billed = [r for r in used if r.get("cost_usd") is not None]
    rejected = [r for r in billed if r.get("status") not in (None, "accepted")]
    by_checkpoint = {}
    for checkpoint in sorted({r.get("checkpoint") for r in records if r.get("checkpoint")}):
        mine = [r for r in billed if r.get("checkpoint") == checkpoint]
        runs = [r for r in records if r.get("checkpoint") == checkpoint]
        # Checkpoints are editorial (one per session); executions are the runs recorded for them, which a duplicate
        # wake or a repay makes more than one. Each paid call is counted, once, under `calls_with_usage`.
        by_checkpoint[checkpoint] = dict(
            checkpoints=len({r["session_date"] for r in runs if r.get("session_date")})
            + sum(1 for r in runs if not r.get("session_date")), calls_with_usage=len(mine),
            cost_usd=round(sum(r["cost_usd"] for r in mine), 3),
            prompt_tokens=_stats([r["prompt_tokens"] for r in mine]),
            completion_tokens=_stats([r["completion_tokens"] for r in mine]),
            cost_per_call_usd=_stats([r["cost_usd"] for r in mine]))
    sessions = sorted({r.get("session_date") for r in records if r.get("session_date")})
    total = sum(r["cost_usd"] for r in billed)
    return dict(
        schema=USAGE_SCHEMA, records=len(records), sessions=len(sessions),
        processes=_process_summary(records, expected),
        first_session=sessions[0] if sessions else None, last_session=sessions[-1] if sessions else None,
        calls_with_usage=len(used), billed_calls=len(billed), cost_usd=round(total, 3),
        cost_per_session_usd=round(total / len(sessions), 3) if sessions else None,
        cost_per_call_mean_usd=round(total / len(billed), 4) if billed else None,
        paid_but_rejected=dict(calls=len(rejected), cost_usd=round(sum(r["cost_usd"] for r in rejected), 3)),
        prompt_tokens=_stats([r["prompt_tokens"] for r in used]),
        completion_tokens=_stats([r["completion_tokens"] for r in used if r.get("completion_tokens") is not None]),
        cost_estimate_usd=round(sum(r["cost_estimate_usd"] for r in used if r.get("cost_estimate_usd") is not None), 3),
        by_checkpoint=by_checkpoint)


def dumps(value):
    """Deterministic bytes: sorted keys, two-space indent, trailing newline."""
    return json.dumps(value, sort_keys=True, indent=2, ensure_ascii=False, allow_nan=False) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m market_brief.usage",
                                     description="Sum the inference usage recorded in retained receipt archives.")
    parser.add_argument("archives", nargs="?", help="directory holding *_market-brief-receipt-*.zip archives")
    parser.add_argument("--validate", metavar="USAGE.JSONL",
                        help="instead: check every line of a usage.jsonl against the schema (exit 1 on a problem)")
    parser.add_argument("--from", dest="start", help="first session date (YYYY-MM-DD)")
    parser.add_argument("--through", help="last session date (YYYY-MM-DD)")
    parser.add_argument("--records", help="also write one usage record per line (JSONL) to this path")
    args = parser.parse_args(argv)
    if args.validate:
        bad = 0
        for number, line in enumerate(Path(args.validate).read_text().splitlines(), 1):
            if line.strip():
                try:
                    problems = validate_record(json.loads(line))
                except ValueError as exc:
                    problems = [f"not JSON: {exc}"]
                for problem in problems:
                    bad += 1
                    print(f"line {number}: {problem}", file=sys.stderr)
        return 1 if bad else 0
    if not args.archives:
        parser.error("the receipt archives directory is required (or --validate)")
    records = read_receipts(args.archives, args.start, args.through)
    if args.records:
        Path(args.records).write_text("".join(json.dumps(r, sort_keys=True, separators=(",", ":")) + "\n"
                                              for r in records))
    summary = aggregate(records)
    summary["record_problems"] = {f"{r['session_date']} {r['checkpoint']}"
                                  + (f" run {r['receipt_run_id']}" if r.get("receipt_run_id") else ""): problems
                                  for r in records if (problems := validate_record(r))}
    sys.stdout.write(dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
