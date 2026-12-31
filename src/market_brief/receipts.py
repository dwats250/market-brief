"""One receipt per scheduled checkpoint run: what each stage of the run did, so outcomes are counted, not inferred.

Written by the workflow's last `always()` step from the step outcomes GitHub reports and the run's own metadata, and
uploaded as `market-brief-receipt-<session>-<checkpoint>-<run id>` (W43 S1a). A receipt is accounting only: it is
never restored, admitted or rendered, and its failure gates nothing. Reader delivery is not known here; it stays
`pending` until a later observer verifies the live page (S1b). Classes keep the denominators honest: a degraded
opening is a delivered fallback, not an accepted synthesis; a stale-price refusal is an explained collection failure,
not accepted data.
"""

import json
from datetime import datetime
from pathlib import Path

from .continuity import bundle_path, withheld_records
from .evidence import finite
from .schedule import checkpoint_kind, checkpoint_session

RECEIPT_SCHEMA = "market-brief.receipt.v2"
STEPS = ("resolve", "restore", "pipeline", "continuity", "publish", "current",
         "deploy_attempt_1", "deploy_attempt_2", "deploy", "archive")
# Outcome classes under which the run itself claims a reader page. A claim only: the receipt audit also requires the
# workflow run's own conclusion to be success before it counts one as published.
PAGE_CLASSES = {"published": "published", "published_degraded": "published",
                "published_data_only": "published_data_only"}
# The data sources the page depends on whose failure does not always fail the run: an outage is recorded in the receipt
# (`source_health`) and judged by the receipt audit, so a green workflow cannot conceal one that stays down. The two
# Alpaca price feeds are listed because a synthesis checkpoint publishes a page that declares "no print" and ends green
# (INC-MB-01, 2026-12-04: HTTP 401 from 14:01Z, one such page at 15:01Z). Their DEGRADED reading at PREMARKET ("no IEX
# trade yet this session") is routine and is never three in a row. Optional feeds (NVIDIA, Cuttingboard) and the
# deliberately unautomated Fed calendar are not required.
REQUIRED_SOURCES = ("treasury", "treasury-real", "nyfed-sofr", "nyfed-effr", "bls", "bea", "fed",
                    "alpaca-daily", "alpaca-iex")
REASON_LIMIT = 160
# GitHub step outcomes; an absent step (never reached, or not in this run's path) reads as "" and is unknown.
OUTCOMES = {"success", "failure", "cancelled", "skipped"}
# What the private-archive push step reports of itself (scripts/archive_store, off unless MB_ARCHIVE_PUSH is 'true').
ARCHIVE_RESULTS = {"archived", "not_eligible", "sweep_incomplete", "failed"}
# The two archive records a receipt may carry (docs/run-archive-v2.md, "The receipt's archive records"). Both are
# optional keys of receipt schema `market-brief.receipt.v2`, which does not change: the receipt audit and every other
# reader tolerate their absence, and a receipt with neither is byte for byte what it was before they existed.
# `archive_push.sweep` and `archive_write` each carry their own `version`.
ARCHIVE_RECORD_VERSION = 1
# What the archive-push step leaves for the receipt step beside the run folder: `runs/archive-push-result.json`.
PUSH_RESULT_FILE = "archive-push-result.json"
PUSH_RESULT_SCHEMA = "mb-archive-push-result/1"
SWEEP_NAMES = 10
# MI-FOUNDATION-02 DB-02: the benchmarks whose print the receipt records, so the receipt audit can judge whether a
# regular-hours checkpoint collected a valid current one. An optional key of `market-brief.receipt.v2` with its own
# `version`, like the archive records. Version 2 (MI-FOUNDATION-02-R1) records the facts the audit checks itself
# (status, value, source time, receipt time) instead of a `current` flag the writer decided; version 1 was never
# released.
BENCHMARKS = ("SPY", "QQQ")
BENCHMARK_RECORD_VERSION = 2
# Every receipt from this version on declares the benchmark record version it was written under, whether or not the run
# left a record (a run that wrote no folder has none). The audit requires the record prospectively from the first
# declaring receipt, and only a session with no declaring receipt is legacy: its benchmark fact is unknown.
BENCHMARK_DECLARATION = "benchmark_record_version"


def run_folder(root, session_date, checkpoint):
    """This run's folder for `checkpoint` (the one holding its metadata), or None. A fresh runner holds at most one."""
    folder = Path(root) / "runs" / session_date
    found = sorted(folder.glob(f"live-{checkpoint.lower()}-*/metadata.json")) if folder.is_dir() else []
    return found[-1].parent if found else None


def run_metadata(root, session_date, checkpoint):
    """The metadata of this run's attempt at `checkpoint`, or None when the pipeline wrote none (a skip, a failed
    restore, a crash before the run folder existed). A fresh runner holds at most one such folder."""
    folder = run_folder(root, session_date, checkpoint)
    if folder is None:
        return None
    try:
        value = json.loads((folder / "metadata.json").read_text())
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def benchmark_prints(folder):
    """The benchmark record for this run's evidence, or None when the run wrote no folder.

    Read from the run's own `evidence.json`: for each benchmark its `<SYMBOL>-intraday` row's status, value, source time
    (`observed_at`) and receipt time (`retrieved_at`, recorded as `received_at`), each None when the row lacks it or it
    is not a usable type. The record states facts and decides nothing: the receipt audit judges the print. A missing
    row is recorded as all None. An unreadable evidence file is recorded as such, never as a print. Accounting only:
    the page, its validation and the outcome class are unchanged."""
    if folder is None:
        return None
    try:
        packet = json.loads((Path(folder) / "evidence.json").read_text())
        rows = {row.get("id"): row for row in packet.get("observations") or [] if isinstance(row, dict)}
    except (OSError, ValueError, AttributeError):
        return dict(version=BENCHMARK_RECORD_VERSION, error="evidence unreadable")
    record = dict(version=BENCHMARK_RECORD_VERSION)
    for symbol in BENCHMARKS:
        row = rows.get(f"{symbol}-intraday")
        row = row if isinstance(row, dict) and row.get("frequency") == "intraday" else {}

        def text(key):
            return row.get(key) if isinstance(row.get(key), str) else None
        record[symbol] = dict(status=text("status"), value=row.get("value") if finite(row.get("value")) else None,
                              observed_at=text("observed_at"), received_at=text("retrieved_at"))
    return record


def outcome_class(outcomes, metadata):
    """The one class a checkpoint run is counted under. Ordered: the earliest stage that decided the run wins."""
    if outcomes["restore"] == "failure":
        return "restore_failed"
    if outcomes["pipeline"] in ("cancelled", ""):
        return "not_finished"
    if metadata is None:
        return "skipped" if outcomes["pipeline"] == "success" else "pipeline_crashed"
    validation, error = metadata.get("validation"), metadata.get("error") or ""
    # WP-MB-RECOVERY-01: publication is recorded apart from the validator. A data-only page keeps its synthesis
    # FAILED (or not applicable on a refresh) and is classed by the page it published, never as an accepted analysis.
    data_only = metadata.get("publication") == "DATA_ONLY" and metadata.get("published") is True
    if outcomes["pipeline"] == "failure" and (validation != "FAILED" or data_only):
        # The pipeline step failed without a diagnosed refusal (a crash after the run folder existed).
        return "pipeline_crashed"
    if validation == "FAILED" and not data_only:
        if ("no timestamped current prints" in error or "has no observation from this session" in error
                or "required price sources unavailable" in error):
            return "refused_stale_data"
        return "synthesis_rejected" if metadata.get("kind") == "synthesis" else "refused"
    if outcomes["continuity"] == "failure":
        return "continuity_upload_failed"
    if outcomes["publish"] != "success":
        return "push_failed"
    if outcomes["current"] == "success" and outcomes["deploy"] != "success":
        return "deploy_failed" if outcomes["deploy"] in ("failure", "cancelled") else "not_deployed"
    if validation == "DEGRADED":
        return "published_degraded"
    if data_only:
        # Current observations only, no analysis; never an accepted synthesis.
        return "published_data_only"
    if not metadata.get("published", True):
        return "recorded_without_page"
    return "published"


def bundle_present(root):
    """Whether a continuity bundle is on disk as a regular file (never a symlink). The workflow uploads it with
    `if-no-files-found: ignore`, so a successful upload step alone does not prove a bundle was carried."""
    path = bundle_path(root)
    return not path.is_symlink() and path.is_file()


def stage_health(outcomes, metadata, outcome, bundle=False):
    """Each stage's own state for the receipt audit (WP-MB-RECOVERY-01), from the step outcomes, the run's metadata
    and whether a continuity bundle exists: collection, the page the run claims, evidence archived, continuity.
    Claims only; the audit decides publication."""
    if metadata is not None:
        collection = "completed" if metadata.get("evidence_hash") else "attempted"
    else:
        collection = "attempted" if outcomes["pipeline"] in ("failure", "cancelled") else "not_attempted"
    advanced = bool(((metadata or {}).get("continuity") or {}).get("advanced"))
    if outcomes["continuity"] == "failure":
        continuity = "upload_failed"
    elif not bundle:
        continuity = "not_present"  # nothing to carry: an ignored empty upload preserves and advances nothing
    elif outcomes["continuity"] == "success":
        # An advanced bundle uploaded, or the restored bundle re-uploaded unchanged.
        continuity = "advanced" if advanced else "preserved"
    elif not advanced:
        continuity = "unchanged"  # on disk, but its upload did not succeed: never claimed as preserved
    else:
        continuity = "unknown"
    evidence = {"success": "preserved", "failure": "not_preserved", "cancelled": "not_preserved",
                "skipped": "not_preserved"}.get(outcomes["archive"], "unknown")
    if evidence == "preserved" and not (metadata or {}).get("evidence_hash"):
        # The archive step ignores an empty upload: success with no collected evidence preserves nothing.
        evidence = "none_collected"
    data_only = (metadata or {}).get("data_only")
    return dict(collection=collection, page=PAGE_CLASSES.get(outcome, "not_published"), evidence=evidence,
                continuity=continuity, published=bool((metadata or {}).get("published")) and outcome in PAGE_CLASSES,
                data_only=data_only.get("basis") if isinstance(data_only, dict) else None,
                analysis_accepted=(metadata or {}).get("validation") == "PASS" and (metadata or {}).get("kind") ==
                "synthesis")


def source_health(packet):
    """Each required source's status for the receipt: `{id: {status, reason, observed_through}}`, from the run's own
    packet. `observed_through` is the latest daily observation date the source supplied (None when it supplied none).
    A source switched off in config is not a failure and is left out; so is every source not required."""
    through = {}
    for row in packet.get("observations") or []:
        ident, day = row.get("source_id"), row.get("observed_at")
        if ident in REQUIRED_SOURCES and row.get("frequency") == "daily" and isinstance(day, str):
            through[ident] = max(through.get(ident, day), day)
    result = {}
    for record in packet.get("sources") or []:
        ident, reason = record.get("id"), str(record.get("reason") or "")
        if ident not in REQUIRED_SOURCES or reason.startswith("switched off"):
            continue
        result[ident] = dict(status=record.get("status"), reason=reason[:REASON_LIMIT],
                             observed_through=through.get(ident))
    return result


def archive_push(environment, root=None):
    """The private-archive push of this run, or None when the step did not run (the archive is off, which is every
    run today: the receipt is then byte for byte what it was before the step existed).

    Accounting only, and never part of `steps`, the outcome class or publication: the step is `continue-on-error`,
    so a failed or timed-out push leaves the run green and is visible here and to the receipt audit instead.
    `state` is the tool's own result when the step succeeded and reported one; anything else is `failed` (a step that
    failed, was cancelled or timed out reports nothing reliable).

    With `root`, the step's own result file (`runs/archive-push-result.json`) adds `sweep` when it names this run:
    how many earlier artifacts the sweep quarantined (skipped after repeated failures; reported apart from a failed
    push) and how many it accepted without a digest check because GitHub listed none. A missing, unreadable or
    foreign file adds nothing."""
    step = environment.get("RECEIPT_ARCHIVE_PUSH", "").strip()
    if step not in ("success", "failure", "cancelled"):
        return None
    result = environment.get("RECEIPT_ARCHIVE_PUSH_RESULT", "").strip()
    result = result if result in ARCHIVE_RESULTS else None
    if step == "success" and result in ("archived", "not_eligible"):
        state = result
    else:
        state = result if result == "sweep_incomplete" else "failed"
    record = dict(step=step, result=result, state=state)
    value = push_result(environment, root) if root is not None else None
    sweep = push_sweep(environment, root) if value else None
    if sweep is not None:
        record["sweep"] = sweep
    if value and isinstance(value.get("token"), str):
        record["token"] = value["token"][:10]  # when the archive token ends (docs/credentials.md); never the token
    custody = push_custody(value) if value else None
    if custody is not None:
        record["custody"] = custody
    return record


def push_custody(value):
    """What the push at the close found missing from the archive (`archive_store.custody`), bounded; `error` when
    GitHub's list could not be read; None when it did not ask."""
    found = value.get("custody")
    if not isinstance(found, dict):
        return None
    count, names, day = found.get("overdue"), found.get("names"), found.get("first_expiry")
    if type(count) is not int or count < 0:
        return dict(error=True)
    return dict(overdue=count, first_expiry=str(day)[:10] if day else None,
                names=[str(name)[:REASON_LIMIT] for name in names[:SWEEP_NAMES]] if isinstance(names, list) else [])


def push_result(environment, root):
    """The push step's own result file, or None. Read only when it names this very workflow run and attempt."""
    try:
        value = json.loads((Path(root) / "runs" / PUSH_RESULT_FILE).read_text())
    except (OSError, ValueError):
        return None
    if (not isinstance(value, dict) or value.get("schema") != PUSH_RESULT_SCHEMA
            or str(value.get("run_id")) != environment.get("GITHUB_RUN_ID", "")
            or str(value.get("run_attempt")) != environment.get("GITHUB_RUN_ATTEMPT", "")):
        return None
    return value


def push_sweep(environment, root):
    """The sweep accounting of this run's archive push from its result file (`push_result`), or None; counts are plain
    integers and names are bounded strings."""
    value = push_result(environment, root)
    if value is None:
        return None
    counts = {key: value.get(key) for key in ("quarantined", "unverified")}
    if any(type(count) is not int or count < 0 for count in counts.values()):
        return None
    if not (counts["quarantined"] or counts["unverified"]):
        return None
    names = value.get("quarantined_artifacts")
    names = [str(name)[:REASON_LIMIT] for name in names[:SWEEP_NAMES]] if isinstance(names, list) else []
    return dict(version=ARCHIVE_RECORD_VERSION, quarantined=counts["quarantined"], unverified=counts["unverified"],
                quarantined_artifacts=names)


def archive_write(metadata):
    """The failed v2 run-archive write of this run, or None (the write succeeded, or the run wrote no metadata).

    Only a failure is recorded: `metadata.archive_error` is set by `run_archive.complete` when it could not write the
    v2 members and left the run folder a v1 archive. Accounting only: the page, evidence and continuity are unchanged
    by it, and the daily audit reports it without changing its exit code."""
    error = (metadata or {}).get("archive_error")
    if not isinstance(error, str) or not error.strip():
        return None
    return dict(version=ARCHIVE_RECORD_VERSION, state="failed", error=" ".join(error.split())[:REASON_LIMIT])


def build_receipt(environment, root, now):
    """The receipt for this run from its environment (`RECEIPT_*` step outcomes, the checkpoint, the run identity)."""
    checkpoint = environment.get("RECEIPT_CHECKPOINT", "")
    outcomes = {step: environment.get(f"RECEIPT_{step.upper()}", "").strip() for step in STEPS}
    outcomes = {step: (value if value in OUTCOMES else "") for step, value in outcomes.items()}
    # The receipt step runs minutes after the checkpoint, on the same exchange session.
    info = checkpoint_session(now, checkpoint)
    metadata = run_metadata(root, info["session_date"], checkpoint)
    benchmarks = benchmark_prints(run_folder(root, info["session_date"], checkpoint)) if metadata is not None else None
    started = (metadata or {}).get("started_at")
    kind = checkpoint_kind(checkpoint)
    model = (metadata or {}).get("model") or {}
    usage = model.get("usage") if isinstance(model.get("usage"), dict) else {}
    synthesis = None
    if kind == "synthesis":
        validation = (metadata or {}).get("validation")
        synthesis = dict(status={"PASS": "accepted", "DEGRADED": "rejected_degraded", "FAILED": "rejected"}.get(
                             validation, "not_run"),
                         calls=((metadata or {}).get("synthesis") or {}).get("calls", 0),
                         model=model.get("resolved_model") or model.get("requested_model"),
                         response_id=model.get("response_id"), prompt_tokens=usage.get("prompt_tokens"),
                         completion_tokens=usage.get("completion_tokens"), cost=usage.get("cost"),
                         repairs=len((metadata or {}).get("repairs") or []))
        # Present only when an accepted analysis was published without one of its records.
        withheld = withheld_records((metadata or {}).get("repairs")) if validation == "PASS" else []
        if withheld:
            synthesis["withheld"] = [dict(w, reason=" ".join(w["reason"].split())[:REASON_LIMIT]) for w in withheld]
    scheduled_at = info["scheduled_at"]
    lag = (now - datetime.fromisoformat(scheduled_at)).total_seconds() if scheduled_at else None
    outcome = outcome_class(outcomes, metadata)
    archive = archive_push(environment, root)
    written = archive_write(metadata)
    return dict(
        **({} if archive is None else {"archive_push": archive}),
        **({} if written is None else {"archive_write": written}),
        **({} if benchmarks is None else {"benchmarks": benchmarks}),
        **stage_health(outcomes, metadata, outcome, bundle_present(root)),
        **{BENCHMARK_DECLARATION: BENCHMARK_RECORD_VERSION},
        schema_version=RECEIPT_SCHEMA, session_date=info["session_date"], checkpoint=checkpoint, kind=kind,
        run_id=environment.get("GITHUB_RUN_ID"), run_attempt=environment.get("GITHUB_RUN_ATTEMPT"),
        scheduled_at=scheduled_at, started_at=started, receipt_at=now.isoformat(), steps=outcomes,
        outcome=outcome,
        validation=(metadata or {}).get("validation"), publication=(metadata or {}).get("publication"),
        error=(metadata or {}).get("error"),
        coverage=(metadata or {}).get("coverage"), sources=(metadata or {}).get("sources"), synthesis=synthesis,
        degraded_from=(metadata or {}).get("degraded_from"),
        alarm=(metadata or {}).get("alarm"),
        publish_sha=environment.get("RECEIPT_PUBLISH_SHA") or None,
        # Deployed is GitHub's word; delivery is the reader's page, verified separately (S1b).
        deployed=outcomes["deploy"] == "success", delivery="pending" if outcomes["deploy"] == "success" else "none",
        lag_seconds=None if lag is None else round(lag),
        evidence_cutoff=(metadata or {}).get("target_time"), metadata_run=(metadata or {}).get("run_id"))


def write_receipt(root, receipt):
    folder = Path(root) / "runs" / "receipts"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{receipt['session_date']}-{receipt['checkpoint']}-{receipt['run_id'] or 'local'}.json"
    path.write_text(json.dumps(receipt, indent=2, sort_keys=True) + "\n")
    return path
