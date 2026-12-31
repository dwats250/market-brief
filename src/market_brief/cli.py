"""Thin local entry point for local brief generation and inspection."""

import argparse
import json
import os
import re
import subprocess
import sys
import uuid
import webbrowser
from datetime import date, datetime, timezone
from pathlib import Path

from . import (
    __version__,
    beneath,
    causes,
    editorial,
    experiments,
    glance,
    measurable,
    official_background,
    outcomes,
    payouts,
    run_archive,
)
from . import audit as receipt_audit
from .collect import ALPACA_UNIVERSE, SourceError, alpaca_probe, collect_live, cuttingboard_record
from .context import analyst_context, edition_profile
from .continuity import (
    ARTIFACT_NAME,
    FIRST_WORDING,
    SLOTS,
    WORKFLOW_PATH,
    admit_interpretation,
    admit_prior_state,
    advance_bundle,
    bundle_path,
    carried_state,
    compare_all,
    continuity_context,
    earlier_analysis,
    edition_state,
    first_analysis,
    interpretation_record,
    load_bundle,
    none_accepted_today,
    own_repository_run,
    restore_bundle,
    select_artifact,
    session_handoff,
    withheld_records,
    write_bundle,
)
from .evidence import (
    ROOT,
    USABLE,
    digest,
    finalize_coverage,
    normalize_packet,
    read_json,
    session_info,
    timestamp,
)
from .memory import MEMORY_FILE, eligible, session_memory
from .metrics import annotate_magnitude, derive
from .receipts import build_receipt, source_health, write_receipt
from .render import render
from .schedule import (
    CHECKPOINTS,
    ET,
    VANCOUVER,
    VANCOUVER_LABEL,
    checkpoint_kind,
    checkpoint_session,
    current_phase,
    due,
    scheduled_checkpoint,
)
from .synthesize import (
    NARRATIVE_SCHEMA,
    RETRY_RECORDS,
    NarrativeRejected,
    as_returned,
    construct_prompt,
    editorial_notes,
    failure_kind,
    known_rows,
    log_reason,
    narrative_schema,
    projection_record,
    recorded_depth,
    recorded_projection,
    recorded_wording,
    rows_to_name,
    style_notes,
    synthesize,
    validate_narrative,
)

# Assets (prompt, config, templates) come from ROOT; generated state lives under RUN_ROOT.
RUN_ROOT = ROOT
SAMPLE_CONTINUITY = ROOT / "tests/fixtures/continuity.sample.json"
CLOSING_DATA_FOR_HANDOFF = {"COMPLETED_SESSION", "PROVISIONAL_NEAR_CLOSE"}
# Attempt accounting, not continuity: one record per synthesis checkpoint per exchange session, written before a
# production provider request is sent and uploaded by the workflow as `market-brief-attempt-<session>-<checkpoint>`.
ATTEMPT_SCHEMA = "market-brief.synthesis-attempt.v1"
ATTEMPT_ARTIFACT = "market-brief-attempt"
# WP-MB-RECOVERY-01: the synthesis checkpoints whose rejected analysis, with no accepted analysis of the session to
# stand, may publish this run's observations alone. Nothing interpretive, no continuity, no acceptance record.
DATA_ONLY_CHECKPOINTS = ("PREMARKET", "OPEN_30M")
# WP2-B C1 (flag `source_health_gate`): the two Alpaca price feeds. When both read UNAVAILABLE no price row can exist,
# so a paid synthesis would be asked to interpret a tape that is not there (the 2026-12-04 shape).
PRICE_SOURCES = ("alpaca-daily", "alpaca-iex")
PRICE_SOURCES_DOWN = "required price sources unavailable"


def output_directory(root, mode, target, checkpoint="PREMARKET"):
    root = Path(root).resolve()
    base = root / "runs"
    if base.resolve() != base:
        raise ValueError("runs directory must not be a symlink")
    folder = base / target.strftime("%Y-%m-%d")
    if folder.resolve() != folder:
        raise ValueError("session directory must not be a symlink")
    # Named by the resolved checkpoint: a commissioning run carries the phase it collected in.
    folder = folder / f"{mode.lower()}-{checkpoint.lower()}-{target.strftime('%H%M%S')}-{uuid.uuid4().hex[:8]}"
    folder.mkdir(parents=True, exist_ok=False)
    return folder


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def latest_output_path(root=None):
    return Path(ROOT if root is None else root).resolve() / "output" / "latest.html"


def update_latest(root, page):
    output = Path(root).resolve() / "output"
    if output.exists() and output.is_symlink():
        raise ValueError("output directory must not be a symlink")
    output.mkdir(exist_ok=True)
    latest = output / "latest.html"
    if latest.is_symlink():
        raise ValueError("latest output cannot be a symlink")
    temporary = output / f"latest-{uuid.uuid4().hex}.tmp"
    temporary.write_text(page)
    temporary.replace(latest)


def open_latest(root=None, opener=None):
    if root is None:
        root = ROOT
    if opener is None:
        opener = webbrowser.open
    latest = latest_output_path(root)
    if not latest.is_file():
        print(f"No latest brief exists at {latest}; run 'python -m market_brief premarket --replay' first.",
              file=sys.stderr)
        return 2
    opener(latest.as_uri())
    print(latest)
    return 0


def publish_latest(root=None):
    root = Path(ROOT if root is None else root).resolve()
    latest = latest_output_path(root)
    if not latest.is_file():
        raise ValueError(f"No latest brief exists at {latest}; render a brief before publishing")
    publish = root / "publish"
    if publish.exists() and publish.is_symlink():
        raise ValueError("publish directory must not be a symlink")
    publish.mkdir(exist_ok=True)
    index = publish / "index.html"
    if index.is_symlink():
        raise ValueError("published index cannot be a symlink")
    temporary = publish / f"index-{uuid.uuid4().hex}.tmp"
    temporary.write_text(latest.read_text())
    temporary.replace(index)
    return index


def previous_brief(root=None):
    pointer = Path(RUN_ROOT if root is None else root) / "runs/latest-success.json"
    if not pointer.is_file() or pointer.is_symlink():
        return None
    try:
        value = json.loads(pointer.read_text())
        return value if isinstance(value, dict) else None
    except (OSError, ValueError, TypeError):
        return None


def checkpoint_marker(root, session_date, checkpoint):
    return Path(root) / "runs" / "checkpoints" / f"{session_date}-{checkpoint}.json"


def mark_checkpoint(root, session_date, checkpoint, actual_started_at):
    marker = checkpoint_marker(root, session_date, checkpoint)
    marker.parent.mkdir(parents=True, exist_ok=True)
    if marker.is_symlink():
        raise ValueError("checkpoint marker cannot be a symlink")
    write_json(marker, dict(session_date=session_date, checkpoint=checkpoint,
                            actual_started_at=actual_started_at))


def attempt_key(session_date, checkpoint):
    return f"{session_date}-{checkpoint}"


def attempt_path(root, session_date, checkpoint):
    return Path(root) / "runs" / "attempts" / f"{attempt_key(session_date, checkpoint)}.json"


def record_attempt(root, session_date, checkpoint, run_id, attempt):
    """Record that this checkpoint's paid synthesis was attempted, before its provider request is sent.

    Written whatever the synthesis then does and read only by `scheduled()`; never admitted, restored or rendered.
    A crash between this write and the request over-counts, never under-counts. A failed write is a ValueError,
    so nothing is sent. Rewritten before the one retry (grammar rate limit or Anthropic's exact 503) with both
    requests: the first's diagnostic and the second's intent."""
    path = attempt_path(root, session_date, checkpoint)
    retries = {key: attempt[key] for key in RETRY_RECORDS if attempt.get(key)}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise ValueError("attempt record cannot be a symlink")
        temporary = path.parent / f"attempt-{uuid.uuid4().hex}.tmp"
        write_json(temporary, dict(schema_version=ATTEMPT_SCHEMA, session_date=session_date, checkpoint=checkpoint,
                                   run_id=run_id, route=attempt.get("route"),
                                   requested_model=attempt.get("requested_model"),
                                   requested_at=attempt.get("requested_at"),
                                   **({"attempts": attempt.get("attempts"), **retries} if retries else {})))
        temporary.replace(path)
    except OSError:
        raise ValueError("the paid synthesis attempt could not be recorded; no provider request was sent") from None
    return path


def earlier_attempt(args, session_date, checkpoint):
    """Where this session's paid synthesis of `checkpoint` was already attempted, or None.

    This workspace's own record first; then, on Actions, a record uploaded by this repository's own run of the
    schedule workflow on the expected branch, whatever that run concluded (the upload proves the attempt, not its
    acceptance). Origin is decided as for continuity restore, by `own_repository_run` on the run details, never by
    the listing's optional repository ids. The workflow's one concurrency group starts no run before the previous one
    has finished uploading. Raises when the uploaded records cannot be listed, so the caller never pays on an
    unanswered question."""
    local = attempt_path(RUN_ROOT, session_date, checkpoint)
    if local.is_file():
        return f"record {local.name}"
    repository = getattr(args, "repository", None) or os.environ.get("GITHUB_REPOSITORY")
    if not repository:
        return None  # not on Actions: no other runner shares this checkpoint
    name = f"{ATTEMPT_ARTIFACT}-{attempt_key(session_date, checkpoint)}"
    listing = _gh_json([f"repos/{repository}/actions/artifacts?name={name}&per_page=100"])
    artifacts = listing.get("artifacts") if isinstance(listing, dict) else None
    if not isinstance(artifacts, list):
        raise ValueError("attempt records could not be listed")
    for artifact in artifacts:
        if not isinstance(artifact, dict) or artifact.get("name") != name:
            continue
        run = artifact.get("workflow_run")
        if not isinstance(run, dict) or run.get("head_branch") != getattr(args, "branch", "main"):
            continue
        details = _gh_json([f"repos/{repository}/actions/runs/{run['id']}"])
        # A fork's pull_request run can run its own edit of schedule.yml; only this repository's own run counts.
        if isinstance(details, dict) and details.get("path") == WORKFLOW_PATH and own_repository_run(details):
            return f"artifact {artifact.get('id')} from run {run['id']}"
    return None


def merge_input(collected, supplied):
    if supplied.get("mode") != "LIVE":
        raise ValueError("sample input cannot be relabeled as a live run")
    for key in ("sources", "observations", "history", "events", "context_items"):
        records = {row["id"]: row for row in collected.get(key, [])}
        records.update({row["id"]: row for row in supplied.get(key, [])})
        collected[key] = list(records.values())
    return collected


def guard_manual_repay(args, session_date, checkpoint, target, metadata):
    """A manual production synthesis pays again only when the owner says so (W43 S2a).

    The scheduled path never pays twice for a checkpoint (`scheduled()`); a manual dispatch bypasses that gate, so a
    checkpoint whose paid attempt is already recorded is refused, before any request, unless `--repay` is given. A
    manual run outside the checkpoint's due window is the owner's recovery: allowed and recorded as such."""
    ready, info = due(target, checkpoint)
    if not ready:
        metadata["outside_window"] = dict(scheduled_at=info["scheduled_at"], collected_at=target.isoformat())
        print(f"OUTSIDE WINDOW / {checkpoint} / manual run collected {target.isoformat(timespec='seconds')}; "
              f"scheduled {info['scheduled_at']}", flush=True)
    if getattr(args, "repay", False):
        metadata["repay"] = True
        print(f"REPAY / {checkpoint} / the owner asked for another paid attempt", flush=True)
        return
    try:
        earlier = earlier_attempt(args, session_date, checkpoint)
    except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired):
        raise ValueError(f"earlier paid attempts for {checkpoint} on {session_date} could not be checked; no provider "
                         "request was made (dispatch with repay to pay regardless)") from None
    if earlier:
        raise ValueError(f"paid synthesis of {checkpoint} already attempted for {session_date} ({earlier}); no "
                         "provider request was made (dispatch with repay to pay again)")


class SynthesisSkipped(ValueError):
    """The paid synthesis was not requested because a required input is down (WP2-B C1). Nothing was sent, so nothing
    was rejected: it takes the no-analysis paths a rejected synthesis takes, without being recorded as a rejection."""


def price_sources_down(packet):
    """`{source id: reason}` when both Alpaca price sources read UNAVAILABLE in this run's own packet, else None. One
    source degraded or out is the routine partial feed and is never a reason to skip the analysis."""
    health = source_health(packet)
    if all((health.get(ident) or {}).get("status") == "UNAVAILABLE" for ident in PRICE_SOURCES):
        return {ident: health[ident]["reason"] or "no reason recorded" for ident in PRICE_SOURCES}
    return None


# The provider failures, by the class the exchange assigned (`synthesize.failure_kind`), that may publish without an
# accepted analysis: an outage, an unusable response, a spent allowance. Everything else (a refused credential, a
# request the provider rejects, an unclassified failure, a failed retry record) is a fault to fix and stays red.
EVIDENCE_ONLY_KINDS = ("transient", "unusable", "credit")
ALARMS = dict(
    credit=dict(kind="credit_exhausted", title="analyst credit exhausted",
                action="OpenRouter reports the allowance is spent (HTTP 402). Add credit to the OpenRouter account; "
                       "until then every premarket and opening analysis fails and the page carries observations only."),
    authentication=dict(kind="authentication", title="analyst credential refused",
                        action="OpenRouter refused the credential (HTTP 401 or 403). Replace the OPENROUTER_API_KEY "
                                "repository secret; no analysis can be accepted until then."),
    configuration=dict(kind="configuration", title="analyst request refused",
                       action="OpenRouter will not accept the request as sent (a permanent HTTP 4xx) or the pinned "
                              "model has no endpoint. Check the request shape, the pinned model and the provider "
                              "settings; retrying will not help."),
    accounting=dict(kind="accounting", title="paid retry not recorded",
                    action="The paid retry could not be recorded durably, so it was not sent. Inspect the run log "
                           "and the attempt record; no second request was made."))


def alarm_for(exc):
    """The operational alarm a synthesis failure raises, or None. Names the class and the action that fixes it; it
    describes the failure and changes no outcome. `fails_run` asks the workflow's final step to end the run red after
    any page has been published, so the failure email is immediate."""
    attempt = getattr(exc, "attempt", None)
    kind = failure_kind(exc)
    if kind not in ALARMS and isinstance(attempt, dict) \
            and any(isinstance(v, dict) and v.get("outcome") == "not sent" for v in attempt.values()):
        kind = "accounting"
    return dict(ALARMS[kind], fails_run=True) if kind in ALARMS else None


def degradable(exc):
    """Whether a synthesis failure may publish as the deterministic refresh (OD-1): the analysis was attempted and
    not accepted (a rejected response, or a classified outage, unusable response or spent allowance after the
    request was sent), or the context was over budget before any request. A skipped synthesis (C1) was never
    attempted, but the same no-analysis outcomes apply to it. A refused credential, a request the provider rejects
    and an unclassified failure are not: they fail closed whether or not the session already holds an accepted
    interpretation."""
    kind = failure_kind(exc)
    if kind is not None:
        return isinstance(getattr(exc, "attempt", None), dict) and kind in EVIDENCE_ONLY_KINDS
    return isinstance(exc, (NarrativeRejected, SynthesisSkipped)) or "edition budget" in str(exc)


def current_session_gate(packet, metadata, scheduled):
    """(prints, None) when this run is a scheduled production LIVE checkpoint holding valid current-session market
    evidence, else (None, reason). WP-MB-RECOVERY-01, shared by every data-only page. Fails closed: usable (READY or
    PARTIAL) coverage, a session date equal to the evidence cutoff's exchange date, and at least one usable,
    timestamped intraday print from that session at or before the cutoff."""
    run = packet["run"]
    if (not scheduled or run.get("mode") != "LIVE" or run.get("commissioning") or run.get("experiment")
            or run.get("display_status") or metadata.get("commissioning") or metadata.get("experiment")):
        return None, "not a scheduled production LIVE checkpoint"
    coverage = packet["coverage"].get("status")
    if coverage not in ("READY", "PARTIAL"):
        return None, f"coverage {coverage}"
    try:
        cutoff = timestamp(run["target_time"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return None, "no evidence cutoff"
    session_date = (run.get("session") or {}).get("date")
    if session_date != cutoff.astimezone(ET).date().isoformat() or metadata.get("target_time") != run["target_time"]:
        return None, "the session is not the evidence cutoff's date"
    prints = []
    for row in packet["observations"]:
        if (row.get("frequency") != "intraday" or row.get("status") not in USABLE
                or not isinstance(row.get("value"), (int, float)) or isinstance(row.get("value"), bool)):
            continue
        try:
            observed = timestamp(row["observed_at"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue  # an undated or naive print proves nothing
        if observed <= cutoff and observed.astimezone(ET).date().isoformat() == session_date:
            prints.append(observed)
    if not prints:
        return None, f"no usable timestamped print from {session_date} at or before the cutoff"
    return prints, None


def data_only_fallback(exc, packet, context, metadata, folder, scheduled):
    """(fallback, None) when a rejected synthesis may publish today's observations alone, else (None, reason).

    WP-MB-RECOVERY-01. The caller has established a production run and that no analysis of this session was
    accepted. Every gate here fails closed. Two failures qualify, both of exactly this request, on PREMARKET or
    OPEN_30M: the strict validator's own rejection (`NarrativeRejected`, with the saved rejected response), and
    (MI-BRIEF-HARDENING-02) any other failure after the request was sent (a provider outage or error, a spent
    allowance, a cut connection, an unusable response), which has no response to keep. A refused credential and a
    retry that could not be accounted for are excluded: they are faults to fix, not outages. Both need the request
    on record with its identity, the evidence and context it was built from unchanged on disk and in memory, plus
    `current_session_gate`. A failure before any request was sent carries no attempt and stays closed. No model call,
    retry, replay or repair; the strict validator is not touched."""
    checkpoint = packet["run"].get("checkpoint")
    rejected = isinstance(exc, NarrativeRejected)
    if not rejected and not isinstance(exc, ValueError):
        return None, "not a validator rejection or a failure after the request"
    if checkpoint not in DATA_ONLY_CHECKPOINTS or checkpoint_kind(checkpoint) != "synthesis":
        return None, f"{checkpoint} is not a data-only synthesis checkpoint"
    attempt = getattr(exc, "attempt", None)
    if (not isinstance(attempt, dict) or not isinstance(context, dict)
            or (rejected and getattr(exc, "narrative", None) is None)):
        return None, "the request or the rejected response is not on record"
    if not rejected:
        # Admission is an allowlist of classes the exchange assigned, never an exception type or a message. A
        # configuration or local fault must stay a red run for the owner: a refused credential or request, an
        # unclassified failure, or a retry whose own accounting could not be written (never sent).
        kind = failure_kind(exc)
        if kind not in EVIDENCE_ONLY_KINDS:
            return None, ("the failure is not classified as an outage, an unusable response or a spent allowance"
                          if kind is None else
                          f"the provider failure is a {kind} fault to fix, not an outage")
        if any(isinstance(v, dict) and v.get("outcome") == "not sent" for v in attempt.values()):
            return None, "the retry's own accounting failed (a local fault, not an outage)"
    try:
        # The request is rebuilt in the layout the attempt recorded, never in whatever the flag says today (B-15).
        projection, depth = recorded_projection(attempt), recorded_depth(attempt)
        parts = recorded_wording(attempt)
    except ValueError as reason:
        return None, str(reason)
    try:
        evidence_hash = digest(packet)
        context_hash = digest(context)
        rebuilt = {}
        system, user = construct_prompt(packet, context=context, projection=projection, report=rebuilt, depth=depth,
                                        wording_parts=parts)
        if rebuilt.get("context_projection") != projection or bool(rebuilt.get("depth_fields")) != depth \
                or recorded_wording(rebuilt) != parts:
            return None, "the recorded layout cannot be rebuilt from the saved context"
        on_disk = (digest(read_json(folder / "evidence.json")), digest(read_json(folder / "analyst_context.json")))
    except (OSError, ValueError, TypeError, KeyError):
        return None, "the saved evidence or context could not be re-read"
    if not (attempt.get("evidence_hash") == metadata.get("evidence_hash") == context.get("evidence_hash")
            == on_disk[0] == evidence_hash):
        return None, "evidence changed after the request"
    if not (metadata.get("context_hash") == on_disk[1] == context_hash):
        return None, "analyst context changed after the request"
    if not attempt.get("prompt_hash") or attempt["prompt_hash"] != digest(dict(system=system, user=user)):
        return None, "the request does not match this evidence and context"
    prints, refusal = current_session_gate(packet, metadata, scheduled)
    if prints is None:
        return None, refusal
    return dict(basis="synthesis_rejected" if rejected else "synthesis_unavailable", checkpoint=checkpoint,
                scheduled_at=metadata.get("scheduled_checkpoint_at"), reason=str(exc),
                evidence_hash=evidence_hash, context_hash=context_hash, prompt_hash=attempt["prompt_hash"],
                response_id=attempt.get("response_id"), current_prints=len(prints),
                latest_print=max(prints).isoformat()), None


def skipped_data_only(exc, packet, metadata, scheduled):
    """(fallback, None) when a skipped synthesis (C1) may publish this run's observations alone, else (None, reason).

    Every gate of `current_session_gate` except its last holds: a scheduled production LIVE checkpoint, usable
    coverage, a session that is the evidence cutoff's date. The one it does not require is a current print, because
    the skip exists exactly when no price feed answered; the page then says so, shows no price, and writes no
    continuity. PREMARKET and OPEN_30M only, as for a rejected synthesis."""
    checkpoint = packet["run"].get("checkpoint")
    if checkpoint not in DATA_ONLY_CHECKPOINTS or checkpoint_kind(checkpoint) != "synthesis":
        return None, f"{checkpoint} is not a data-only synthesis checkpoint"
    prints, refusal = current_session_gate(packet, metadata, scheduled)
    if prints is None and not refusal.startswith("no usable timestamped print"):
        return None, refusal
    return dict(basis="price_sources_unavailable", checkpoint=checkpoint,
                scheduled_at=metadata.get("scheduled_checkpoint_at"), reason=str(exc),
                evidence_hash=metadata.get("evidence_hash"), current_prints=len(prints or []),
                latest_print=max(prints).isoformat() if prints else None), None


def refresh_data_only(packet, metadata, note, scheduled):
    """(fallback, None) when a deterministic refresh with no accepted interpretation of this session may publish its
    own collection alone, else (None, reason). WP-MB-RECOVERY-01: no synthesis call is made or implied; the refresh
    renders only what it collected, under `current_session_gate`. Only `refresh` checkpoints qualify.

    CLOSE_1M is excluded at the close handoff boundary. A data-only page writes no edition state, session handoff,
    session record or continuity bundle, but the close is the one checkpoint whose job is exactly those writes: with no
    accepted interpretation it still records the closing snapshot (`carried_state`), writes `session_handoff.json` and
    advances the bundle so the next session admits this one's closing state. Skipping them to publish a page would
    drop the session's handoff; doing both would publish a data-only page beside an advanced continuity. Neither is
    safe, so the close keeps its own fail-closed / recorded-without-a-page path."""
    checkpoint = packet["run"].get("checkpoint")
    if checkpoint_kind(checkpoint) != "refresh":
        return None, f"{checkpoint} is not a deterministic refresh checkpoint"
    if not packet["coverage"].get("current_premarket"):
        return None, missing_prints_reason(packet)
    prints, refusal = current_session_gate(packet, metadata, scheduled)
    if prints is None:
        return None, refusal
    return dict(basis="no_accepted_analysis", checkpoint=checkpoint,
                scheduled_at=metadata.get("scheduled_checkpoint_at"), reason=note,
                evidence_hash=metadata.get("evidence_hash"), current_prints=len(prints),
                latest_print=max(prints).isoformat()), None


def publish_data_only(packet, data_only, metadata, folder, mode, overseas):
    """Publish this run's observations under the data-only heading (WP-MB-RECOVERY-01). A rejected synthesis stays
    rejected; a refresh made no synthesis call.

    A rejected synthesis is recorded (`record_rejection`) first, so its response, usage and cost, response ID and
    diagnostic are on record. Writes the page and nothing else: no narrative.json, edition state, session handoff,
    session record, latest-success pointer or continuity bundle, so `continuity.advanced` stays False and the
    restored bundle is exactly what the next run restores."""
    try:
        markdown, page = render(packet, glance=overseas, data_only=data_only)
    except Exception as exc:  # noqa: BLE001 - a rendering defect leaves the run unpublished, as it was
        raise ValueError(f"{data_only['reason']}; data-only render failed ({type(exc).__name__}: {exc})") from None
    (folder / "brief.md").write_text(markdown)
    (folder / "brief.html").write_text(page)
    update_latest(RUN_ROOT, page)
    if mode == "LIVE":
        publish_latest(RUN_ROOT)
    # Publication is recorded apart from the validator's outcome, which stays true: a rejected synthesis keeps
    # validation FAILED with its error, model, cost and rejected response (set by `record_rejection`); a refresh made
    # no model call, so nothing was validated and its synthesis is not applicable.
    if (checkpoint_kind(packet["run"]["checkpoint"]) != "synthesis"
            or data_only.get("basis") == "price_sources_unavailable"):
        metadata["validation"] = "NOT_APPLICABLE"
    metadata.update(markdown_hash=digest(markdown), html_hash=digest(page), publication="DATA_ONLY", published=True,
                    data_only=data_only)
    print("No accepted analysis of this session; published current market observations only (no analysis). "
          "Continuity unchanged.", flush=True)
    print(f"{mode} / {packet['coverage']['status']} / data only: {folder / 'brief.html'}")
    return 0


def record_rejection(folder, metadata, exc):
    """A rejected run's accounting: the error, the paid call it was (at what it cost when known) and the response."""
    metadata.update(validation="FAILED", error=str(exc))
    attempt = getattr(exc, "attempt", None)
    if isinstance(attempt, dict):
        # A request was sent: the rejection is recorded as the paid call it was, at what it cost when known.
        metadata.update(model_route=attempt.get("route", metadata["model_route"]), model=attempt)
        usage = attempt.get("usage")
        if isinstance(usage, dict) and usage:
            # The log line an accepted call prints, so a rejected call's cost is visible without the artifact.
            print("Synthesis usage (not accepted): " + " ".join(f"{k}={v}" for k, v in usage.items()), flush=True)
    rejected = getattr(exc, "narrative", None)
    if rejected is not None:
        # The generated output is the diagnostic; keep it beside the evidence it failed against.
        write_json(folder / "narrative.rejected.json", rejected)


def missing_prints_reason(packet):
    """Why a refresh has no current print, from the packet: none returned, or how many came back too old and when the
    newest was stamped (2026-10-15 HOURLY_1400: the feed stopped at 12:56 ET, an hour before the run)."""
    prints = [r for r in packet["observations"] if r.get("frequency") == "intraday"]
    if not prints:
        return ("refresh has no timestamped current prints: the price source returned none; "
                "the last accepted page stands")
    statuses = {}
    for row in prints:
        statuses[row.get("status") or "unknown"] = statuses.get(row.get("status") or "unknown", 0) + 1
    detail = ", ".join(f"{count} {status.lower()}" for status, count in sorted(statuses.items()))
    stamped = []
    for row in prints:
        if row.get("status") == "STALE":
            try:
                stamped.append(timestamp(row["observed_at"]))
            except (KeyError, TypeError, ValueError, AttributeError):
                pass
    if stamped:
        newest = max(stamped)
        detail += (f"; the newest stale print was stamped {newest.astimezone(ET):%-I:%M:%S %p} ET / "
                   f"{newest.astimezone(VANCOUVER):%-I:%M:%S %p} {VANCOUVER_LABEL}")
    return (f"refresh has no timestamped current prints: {len(prints)} intraday prints ({detail}); "
            "the last accepted page stands")


def sample_interpretation(packet, prior, comparisons):
    """A fictional replay of a deterministic checkpoint renders the fixture narrative as the carried
    interpretation, dated to the session's premarket so the two clocks read as they would in production."""
    profile = edition_profile("PREMARKET")
    context = dict(analyst_context(packet, profile, comparisons, prior),
                   **continuity_context(prior, comparisons, profile))
    fixture = "narrative.continuity.json" if prior["status"] == "available" else "narrative.sample.json"
    narrative = validate_narrative(read_json(ROOT / "tests/fixtures" / fixture), packet, context)
    premarket = checkpoint_session(timestamp(packet["run"]["target_time"]), "PREMARKET")
    # Never dated after the replayed data: a fixture targeted before its premarket slot keeps its own clock.
    interpreted_at = min(premarket["scheduled_at"], packet["run"]["target_time"], key=timestamp)
    origin = dict(run_id="sample-premarket-fixture", checkpoint="PREMARKET", target_time=interpreted_at)
    return interpretation_record(packet, narrative, context, __version__, digest(context), origin)


def before_the_close(started):
    """Why a production close may not start yet, or None.

    A close sent by hand during the session was stored as the session's close, and the real one was then skipped as
    already completed: the next morning compared with midday prices named the previous close. The exchange calendar
    decides, never a fixed 16:00: the session ends at 13:00 New York on a day like Dec 24."""
    closing = timestamp(session_info(started, "CLOSE_1M")["close"])
    if started >= closing:
        return None
    local = closing.astimezone(ET)
    return f"the session of {local:%Y-%m-%d} closes at {local:%-I:%M %p} New York time"


def run(args):
    started = datetime.now(timezone.utc)
    mode = "SAMPLE" if args.replay else "LIVE"
    commissioning = bool(getattr(args, "commissioning", False))
    experiment = bool(getattr(args, "experiment", False))
    production = mode == "LIVE" and not experiment and not commissioning
    if production and args.checkpoint == "CLOSE_1M" and (early := before_the_close(started)):
        print(f"NOT RUN / CLOSE_1M / {early}; nothing was collected or written", file=sys.stderr)
        return 2
    full = bool(getattr(args, "full_packet", False))
    if args.replay:
        raw = read_json(args.input or ROOT / "tests/fixtures/evidence.sample.json")
        target = timestamp(raw["target_time"])
        # External source quotations must pass the same narrow adapter in replay.
        if raw.get("cuttingboard"):
            raw["cuttingboard"] = cuttingboard_record(raw["cuttingboard"], target, target)
    else:
        raw = collect_live(started, include_cuttingboard=args.cuttingboard)
        if args.input:
            raw = merge_input(raw, read_json(args.input))
        # The evidence cutoff is when collection finished. At the run's start, every print reported during
        # collection read as a future observation, and the busiest tickers lost their current print.
        target = datetime.now(timezone.utc)
    # A commissioning run describes the market phase it actually collected in.
    checkpoint = current_phase(target) if commissioning else args.checkpoint
    kind = checkpoint_kind(checkpoint)
    packet = normalize_packet(raw, target, mode, checkpoint)
    if commissioning:
        packet["run"]["commissioning"] = True
    if experiment:
        packet["run"]["experiment"] = True
    packet["previous"] = previous_brief()
    universe = read_json(ROOT / "config/universe.json")
    thresholds = read_json(ROOT / "config/magnitude.json")
    derive(packet, universe, thresholds)
    annotate_magnitude(packet, thresholds)
    payouts.attach(packet)  # switch `analysis.payout_companion`, off: the packet is returned as it came
    finalize_coverage(packet)
    if experiments.enabled("session_relative_label"):
        editorial.label_return_bases(packet)  # WP2-B C4: additive field, the metric string is untouched
    if experiments.enabled("observation_contract"):
        from .observation_contract import annotate  # MI-CONV-03 WP3: additive contract_unit / baseline_date
        annotate(packet)
    if experiments.enabled("participation_digest"):
        from .participation import attach  # MI-CONV-03 WP3: Lab digest or "not measured"; page-only rows
        attach(packet)
    # Make unavailable, unimplemented categories explicit in every packet/report.
    config = read_json(ROOT / "config/sources.json")
    packet["coverage"]["limitations"].append("Not automated: " + ", ".join(config["deferred"]))
    checkpoint_data = checkpoint_session(target, checkpoint)
    packet["run"].update(collection_started_at=started.isoformat(), actual_started_at=started.isoformat(),
                         collection_completed_at=datetime.now(timezone.utc).isoformat(),
                         scheduled_checkpoint_at=checkpoint_data["scheduled_at"],
                         app_version=__version__, universe_hash=digest(universe),
                         sources_config_hash=digest(config), manual_input=bool(args.input))
    folder = output_directory(RUN_ROOT, mode, target, checkpoint)
    # The folder name is the run identity every artifact of this run carries.
    packet["run"]["run_id"] = folder.name
    # Structured prior state: admitted by exchange session, compared deterministically.
    continuity_source = (getattr(args, "continuity", None) or SAMPLE_CONTINUITY) if args.replay \
        else bundle_path(RUN_ROOT)
    bundle, bundle_note = load_bundle(continuity_source)
    page = Path(RUN_ROOT) / "publish" / "index.html"
    published_page = page.read_text() if page.is_file() else ""
    prior = admit_prior_state(bundle, packet, first=none_accepted_today(bundle, packet, bundle_note, published_page))
    if bundle_note and prior["status"] != "available":
        prior["reason"] = f"{prior['reason']}; {bundle_note}" if prior["reason"] else bundle_note
    if marks := payouts.watch_marks(packet, prior):
        prior["payout_marks"] = marks
    comparisons = compare_all(prior, packet)
    packet["continuity"] = dict(status=prior["status"], reason=prior["reason"], anchors=prior["anchors"],
                                comparisons=comparisons,
                                unpublished=unpublished_anchors(prior["anchors"], published_page))
    # A page without an analysis keeps the mark that one of this session was out before it.
    mark = dict(earlier_analysis=True) if earlier_analysis(published_page, packet) else {}
    if (kind == "synthesis" and checkpoint != "PREMARKET" and prior["status"] != "available"
            and experiments.enabled(FIRST_WORDING)):
        packet["continuity"]["first_analysis"] = first_analysis(bundle, packet, bundle_note, published_page)
    elif kind != "synthesis" and prior.get("first_analysis"):
        packet["continuity"]["first_analysis"] = prior["first_analysis"]  # the analysis this page will carry
    outcomes.attach(packet, bundle)  # flag `watch_outcomes`, off: the packet is returned as it came
    # Optional Global Equity Proxies line (five US-listed country ETFs): display only, never in the packet, so
    # evidence, continuity and the analyst's context are unchanged; any failure is a quiet line, never a failed run.
    glance_record = (glance.resolve(target, packet["run"]["session"], checkpoint)
                     if mode == "LIVE" and not experiment else None)
    overseas = glance.view(glance_record)
    # Display only, kept in the run's own `beneath.json`: never in the packet, so the evidence, its hash, continuity and
    # the analyst's context are unchanged; switches off, nothing is measured or written.
    beside = beneath.resolve(packet, checkpoint) if mode == "LIVE" and not experiment else None
    if kind != "synthesis" and prior.get("market_state"):
        # A deterministic page may need the session's last live market snapshot for "Since the analysis" when its
        # own prints cannot be compared (the close's are all DELAYED). A synthesis's evidence never carries it.
        packet["continuity"]["market_state"] = prior["market_state"]
    write_json(folder / "evidence.json", packet)
    evidence_hash = digest(packet)
    context, interpretation, interpretation_note = None, None, ""
    if kind == "synthesis":
        # The analyst reads exactly this saved projection; the validator checks references against it.
        profile = edition_profile(checkpoint)
        context = analyst_context(packet, profile, comparisons, prior)
        context.update(continuity_context(prior, comparisons, profile, dated=rows_to_name(packet, context)))
        write_json(folder / "analyst_context.json", context)
    else:
        # A deterministic checkpoint renders the last accepted synthesis of this session, unchanged.
        interpretation, interpretation_note = admit_interpretation(bundle, packet)
    revision = subprocess.run(["git", "rev-parse", "HEAD"], cwd=ROOT,
                              capture_output=True, text=True, check=False).stdout.strip()
    metadata = dict(app_version=__version__, code_revision=revision or "unknown", mode=mode,
                    run_id=folder.name,
                    target_time=target.isoformat(), started_at=started.isoformat(),
                    meaningful_premarket=packet["run"]["session"]["meaningful_premarket"],
                    checkpoint=checkpoint, kind=kind, actual_started_at=started.isoformat(),
                    scheduled_checkpoint_at=checkpoint_data["scheduled_at"],
                    coverage=packet["coverage"]["status"], sources=source_health(packet),
                    evidence_hash=evidence_hash, context_schema=context["schema_version"] if context else None,
                    context_hash=digest(context) if context else None,
                    validation="NOT_RUN", model_route="none", synthesis=dict(kind=kind, calls=0),
                    experiment=experiment, commissioning=commissioning,
                    synthesis_projection="full" if full else "compact",
                    continuity=dict(status=prior["status"], reason=prior["reason"],
                                    anchors={k: v["run_id"] for k, v in prior["anchors"].items()},
                                    comparisons=len(comparisons), advanced=False))
    if experiments.active():
        metadata["experiments"] = experiments.active()  # absent with every flag off: metadata is unchanged
    try:
        if packet["coverage"]["status"] == "INSUFFICIENT":
            raise ValueError("no usable observations/events/context; evidence diagnostic only")
        narrative = None
        degraded = None
        if kind == "synthesis":
            try:
                if args.replay and not args.synthesize:
                    fixture = "narrative.continuity.json" if prior["status"] == "available" else "narrative.sample.json"
                    narrative = read_json(ROOT / "tests/fixtures" / fixture)
                    validate_narrative(narrative, packet, None if full else context, NARRATIVE_SCHEMA if full else None)
                    wire = {}
                    system, prompt = construct_prompt(packet, full=full, context=context, report=wire)
                    model = dict(route="fixture-replay", resolved_models=[],
                                 prompt_hash=digest(dict(system=system, user=prompt)),
                                 evidence_hash=evidence_hash, **projection_record(wire))
                else:
                    down = price_sources_down(packet) if experiments.enabled("source_health_gate") else None
                    if down:
                        # C1: no paid request is built, recorded or sent for a tape that is not there.
                        reason = (f"paid synthesis skipped: {PRICE_SOURCES_DOWN} ("
                                  + "; ".join(f"{ident}: {why}" for ident, why in down.items()) + ")")
                        metadata["synthesis"].update(skipped=reason, calls=0)
                        print(reason, flush=True)
                        raise SynthesisSkipped(reason)
                    if production and not getattr(args, "scheduled", False):
                        guard_manual_repay(args, packet["run"]["session"]["date"], checkpoint, target, metadata)
                    print("Evidence collected; requesting one isolated structured synthesis.", flush=True)

                    def requesting(attempt):
                        # The paid-attempt boundary, immediately before the provider request is sent. A production
                        # attempt is recorded first, so no later runner pays for this checkpoint again whatever the
                        # response turns out to be; if the record cannot be written, nothing is sent.
                        if production:
                            # Keyed like every acceptance record (page, bundle origin): the run's own exchange-calendar
                            # date. On a trading day that is the session `scheduled()` asks about; a run on a weekend or
                            # holiday never stands for the next session's checkpoint.
                            record = record_attempt(RUN_ROOT, packet["run"]["session"]["date"], checkpoint, folder.name,
                                                    attempt)
                            metadata["attempt_record"] = str(record.relative_to(RUN_ROOT))
                        # Two only when the one retry (grammar rate limit or exact 503) is about to be sent.
                        metadata["synthesis"]["calls"] = attempt.get("attempts", 1)
                        metadata.update(model_route=attempt["route"], model=attempt)
                    narrative, model = synthesize(packet, full=full, context=context, on_request=requesting)
                    metadata["synthesis"]["calls"] = max(metadata["synthesis"]["calls"], 1)
                repairs = model.get("repairs") or []
                if repairs:
                    # The response as the analyst returned it stays beside the one accepted after the rewrite.
                    write_json(folder / "narrative.returned.json", as_returned(narrative, repairs))
                    metadata["repairs"] = repairs
                for withheld in withheld_records(repairs):
                    announce_withheld(withheld)
                # Overshoot is the analyst's: measured on the response as returned, not on the rewrite.
                notes = editorial_notes(as_returned(narrative, repairs),
                                        NARRATIVE_SCHEMA if full else narrative_schema(context["edition"]))
                metadata["editorial"] = notes
                for note in notes:
                    print(f"Editorial overshoot kept: {note['path']} {note['keyword']} {note['actual']} > "
                          f"{note['limit']}", flush=True)
                # Voice telemetry, observation only: it never changes acceptance, publication or the call count.
                metadata["style"] = style_notes(narrative)
                if experiments.enabled("cause_notes"):  # kept with the run, never on a page or in the public log
                    metadata["causes"] = causes.notes(narrative, known_rows(packet, None if full else context))
                metadata.update(model_route=model["route"], model=model, narrative_hash=digest(narrative))
                # The accepted response is on disk before anything else can fail; it is paid for.
                write_json(folder / "narrative.json", narrative)
                # Package this edition's state from the same validated response; no second model call.
                state = edition_state(packet, narrative, prior, comparisons, metadata["context_hash"],
                                      metadata["narrative_hash"], __version__, repairs=repairs)
                interpretation = interpretation_record(packet, narrative, context, __version__,
                                                       metadata["context_hash"], repairs=repairs)
                for check in interpretation.get("verdict_checks", []):  # the public log: the place, no text
                    print(f"Verdict check: {check['path']} {check['assessment']}, "
                          f"{check['status'] if 'change' in check['status'] else 'confirmation ' + check['status']}",
                          flush=True)
                if review := measurable.noted(narrative, interpretation["horizons"],
                                                 timestamp(packet["run"]["target_time"])):
                    metadata["watch_measurability"] = review  # absent while `analysis.measurable_watches` is off
            except ValueError as exc:
                # A rejected opening analysis still publishes the checkpoint: the deterministic refresh of this same
                # collection under the session's last accepted interpretation (owner ruling OD-1). No second model
                # call, nothing recollected, and it never counts as a synthesis: the frozen interpretation is not
                # replaced. Without an accepted interpretation (a rejected PREMARKET) the run fails closed as before.
                # Only a production generation that was actually attempted and not accepted degrades: a rejected
                # response, a failure after the request was sent, or an over-budget context that could not be sent.
                # A refusal before any request, an experiment or a commissioning run fails closed as before.
                alarm = alarm_for(exc) if production else None
                if alarm:
                    metadata["alarm"] = alarm
                    announce(alarm)
                if not production or not degradable(exc):
                    raise
                interpretation, interpretation_note = admit_interpretation(bundle, packet)
                if interpretation is None:
                    # No analysis of this session to stand (WP-MB-RECOVERY-01): this run's observations alone, under
                    # every gate of `data_only_fallback`, or the run fails closed as before.
                    skipped = isinstance(exc, SynthesisSkipped)
                    scheduled = bool(getattr(args, "scheduled", False))
                    data_only, refusal = (skipped_data_only(exc, packet, metadata, scheduled) if skipped else
                                          data_only_fallback(exc, packet, context, metadata, folder, scheduled))
                    if data_only is None:
                        print(f"No data-only page: {refusal}.", flush=True)
                        raise
                    if not skipped:
                        record_rejection(folder, metadata, exc)  # a skipped synthesis sent nothing to reject
                    return publish_data_only(packet, dict(data_only, **mark), metadata, folder, mode, overseas)
                if interpretation["origin"].get("checkpoint") == checkpoint:
                    # This checkpoint's own analysis already stands.
                    raise
                if not isinstance(exc, SynthesisSkipped):
                    record_rejection(folder, metadata, exc)
                degraded = dict(checkpoint=checkpoint, scheduled_at=checkpoint_data["scheduled_at"], reason=str(exc))
                narrative = None
                print(f"Synthesis {'skipped' if isinstance(exc, SynthesisSkipped) else 'not accepted'} "
                      f"({log_reason(exc)}); publishing the deterministic refresh under interpretation "
                      f"{interpretation['origin']['run_id']}.", flush=True)
        if kind != "synthesis" or degraded:
            if interpretation is None and args.replay:
                # A fictional replay carries the fixture narrative; a fixture mismatch is a diagnosed rejection.
                interpretation, interpretation_note = sample_interpretation(packet, prior, comparisons), ""
            if kind == "refresh" and interpretation is None and production:
                # No accepted analysis of this session to carry (WP-MB-RECOVERY-01): this refresh's own collection
                # alone, under every gate of `refresh_data_only`, or the run fails closed as before. No synthesis.
                data_only, refusal = refresh_data_only(packet, metadata, interpretation_note,
                                                       bool(getattr(args, "scheduled", False)))
                if data_only is None:
                    print(f"No data-only page: {refusal}.", flush=True)
                    # F2 (flag `source_health_gate`): the run's recorded error is the refusal that decided it, not the
                    # absent interpretation that merely preceded it.
                    raise ValueError(refusal if experiments.enabled("source_health_gate") else interpretation_note)
                return publish_data_only(packet, dict(data_only, **mark), metadata, folder, mode, overseas)
            if kind == "refresh" or degraded:
                if interpretation is None:
                    raise ValueError(interpretation_note)
                if not packet["coverage"].get("current_premarket"):
                    raise ValueError(missing_prints_reason(packet))
            state = carried_state(packet, prior, comparisons, interpretation, __version__)
            closing = state["observed"]["data_status"]
            if kind == "close" and closing["status"] not in CLOSING_DATA_FOR_HANDOFF:
                raise ValueError(f"close snapshot has no observation from this session ({closing['reason']}); "
                                 "the last accepted page stands")
            metadata["interpretation"] = None if interpretation is None else dict(
                run_id=interpretation["origin"]["run_id"], checkpoint=interpretation["origin"]["checkpoint"],
                target_time=interpretation["origin"]["target_time"], content_hash=interpretation["content_hash"])
        write_json(folder / "edition_state.json", state)
        handoff, handoff_reason = session_handoff(state)
        if handoff is not None:
            write_json(folder / "session_handoff.json", handoff)
        memory = None
        if eligible(kind, production, handoff):
            # The session record (A1): a pure projection of what this accepted close already holds, no model call. A
            # projection defect is a ValueError here, so the close fails closed before PASS or any advance.
            memory = session_memory(packet, handoff, bundle, universe,
                                    dict(run_id=folder.name, target_time=packet["run"]["target_time"],
                                         code_revision=metadata["code_revision"], evidence_hash=evidence_hash))
        published = False
        if interpretation is not None:
            try:
                repairs = None if degraded else (metadata.get("model") or {}).get("repairs")
                markdown, page = render(packet, narrative, None if degraded else context,
                                        interpretation=interpretation, glance=overseas, repairs=repairs,
                                        degraded=degraded)
            except Exception as exc:  # noqa: BLE001 - any rendering defect is diagnosed like a rejection
                # The accepted narrative is already on disk; nothing has been published.
                stage = "the degraded refresh" if degraded else "acceptance"
                failure = ValueError(f"render failed after {stage} ({type(exc).__name__}: {exc})")
                # The defect's own message may quote the analysis; the public log names its type alone.
                failure.public = f"render failed after {stage} ({type(exc).__name__})"
                raise failure from None
            (folder / "brief.md").write_text(markdown)
            (folder / "brief.html").write_text(page)
            update_latest(RUN_ROOT, page)
            if mode == "LIVE" and not experiment:
                publish_latest(RUN_ROOT)
            metadata.update(markdown_hash=digest(markdown), html_hash=digest(page))
            published = True
        else:
            # Only a close reaches here: the session hands off even when no synthesis was accepted today.
            print(f"Close snapshot recorded without a page ({interpretation_note}).", flush=True)
        if memory is not None:
            # In the run folder, which the always-run archive step uploads: a later push or Pages failure cannot
            # lose it. Removed again below if this close is not accepted after all.
            write_json(folder / MEMORY_FILE, memory)
            metadata["memory"] = dict(file=MEMORY_FILE, content_hash=memory["content_hash"], gaps=len(memory["gaps"]))
        metadata.update(validation="DEGRADED" if degraded else "PASS", published=published)
        if degraded:
            metadata["degraded_from"] = degraded
        metadata["continuity"].update(data_status=state["observed"]["data_status"],
                                      handoff="written" if handoff else handoff_reason,
                                      watches=[w["id"] for w in state["assessment"]["watches"]])
        if not production:
            # Said in the record: an accepted run with a handoff beside `advanced: false` reads like a lost one.
            why = "experiment" if experiment else "commissioning" if commissioning else "sample"
            metadata["continuity"]["not_advanced"] = f"{why} run: the stored state is not touched"
        if production and packet["coverage"]["status"] in {"READY", "PARTIAL"}:
            pointer = RUN_ROOT / "runs/latest-success.json"
            if pointer.is_symlink():
                raise ValueError("latest-success pointer cannot be a symlink")
            temporary = RUN_ROOT / "runs" / f"latest-{uuid.uuid4().hex}.tmp"
            write_json(temporary, {"run": str(folder.relative_to(RUN_ROOT)), "evidence_hash": digest(packet)})
            temporary.replace(pointer)
            # Only accepted production state advances the bundle; SAMPLE, experiment and
            # commissioning runs never touch it. A refresh never rewrites the frozen interpretation.
            write_bundle(bundle_path(RUN_ROOT),
                         advance_bundle(bundle, state, handoff, datetime.now(timezone.utc),
                                        interpretation if kind == "synthesis" and not degraded else None))
            metadata["continuity"]["advanced"] = True
    except (ValueError, OSError) as exc:
        # A session record exists only beside an accepted close (PASS and continuity advanced). A filesystem failure
        # (the latest-success pointer, the bundle) is a rejection too, recorded truthfully rather than left at PASS.
        (folder / MEMORY_FILE).unlink(missing_ok=True)
        metadata.pop("memory", None)
        record_rejection(folder, metadata, exc)
        print(f"Brief not accepted: {log_reason(exc)}. Diagnostic: {folder}", file=sys.stderr)
        return 2
    finally:
        if not metadata["continuity"]["advanced"]:
            # Any other interruption after the record was written (a defect, a cancelled job): no record survives
            # beside a close whose continuity did not advance.
            (folder / MEMORY_FILE).unlink(missing_ok=True)
            metadata.pop("memory", None)
        metadata["completed_at"] = datetime.now(timezone.utc).isoformat()
        # Run archive v2: the carried interpretation record and the glance as data, beside the page (never a gate).
        run_archive.complete(folder, metadata, interpretation, glance_record, overseas)
        beneath.write(folder, metadata, beside)
        try:
            write_json(folder / "metadata.json", metadata)
        except OSError:
            # Without its acceptance metadata a session record would stand alone in the archived run folder.
            (folder / MEMORY_FILE).unlink(missing_ok=True)
            raise
        if metadata.get("publication") == "DATA_ONLY" and mode == "LIVE" and not experiment:
            official_background.keep(folder, packet)  # a data-only page has returned: the same last step as below
    outcome = ("degraded to refresh" if degraded else "validated" if kind == "synthesis"
               else "refreshed" if published else "recorded")
    print(f"{mode} / {packet['coverage']['status']} / {outcome}: {folder / 'brief.html'}")
    if mode == "LIVE" and not experiment:
        # Last, with the edition finished and its record on disk: optional, page-only, bounded, off by default.
        official_background.keep(folder, packet)
    return 0


def raise_alarm(now=None):
    """The workflow's final step: end the run red when this checkpoint's run recorded an operational alarm (a spent
    allowance, a refused credential, a request the provider rejects), after every page has been published, so the
    failure email is immediate and the fix is named. It reads the run's own metadata and changes nothing. Exit 1 only
    when an alarm asks for it; any run without one, or without readable metadata, exits 0."""
    try:
        alarm = build_receipt(os.environ, RUN_ROOT, now or datetime.now(timezone.utc)).get("alarm")
    except (ValueError, OSError, KeyError, TypeError):
        print("ALARM / unknown / the run's alarm could not be read; this step never fails a run it cannot judge",
              flush=True)
        return 0
    if not isinstance(alarm, dict) or not alarm.get("fails_run"):
        print("ALARM / none / this checkpoint's run recorded no operational alarm", flush=True)
        return 0
    announce(alarm)
    return 1


def _gh_json(args, runner=subprocess.run):
    result = runner(["gh", "api", *args], capture_output=True, text=True, check=False, timeout=60)
    if result.returncode != 0:
        raise ValueError("GitHub API request failed")
    return json.loads(result.stdout)


def _gh_bytes(args, runner=subprocess.run):
    """A binary GitHub API response (an artifact's zip), read-only. Every failure is a ValueError, so an unreadable
    receipt payload is reported per checkpoint and never hides the missed-wake answer."""
    try:
        result = runner(["gh", "api", *args], capture_output=True, check=False, timeout=60)
    except subprocess.TimeoutExpired:
        raise ValueError("GitHub API request timed out") from None
    if result.returncode != 0:
        raise ValueError("GitHub API request failed")
    return result.stdout


def audit_receipts(args, runner=subprocess.run):
    """Fail (exit 1) when a checkpoint the calendar expected left no receipt, and (exit 3) when a required data source
    stayed down across the session's latest checkpoints, and (exit 6) when a private-archive push failed, and (exit 7)
    when the session is otherwise below complete, and (exit 9) when a token is about to end; read-only. See audit.py
    for every code and its precedence."""
    repository = args.repository or os.environ.get("GITHUB_REPOSITORY")
    if not repository:
        raise ValueError("repository not configured")
    try:
        session = None if args.date is None else date.fromisoformat(args.date).isoformat()
        if getattr(args, "once", False):
            # The punctual trigger and the GitHub schedule backstop: one audit per session.
            target = session or receipt_audit.audit_target(receipt_audit.utc_now())[0]
            if target is not None:
                try:
                    earlier = receipt_audit.already_audited(lambda request: _gh_json(request, runner), repository,
                                                            target, os.environ.get("GITHUB_RUN_ID"))
                except (ValueError, OSError, subprocess.TimeoutExpired):
                    earlier = None
                    print(f"AUDIT ONCE / {target} / earlier audit runs could not be read; auditing")
                if earlier is not None:
                    print(f"AUDIT ONCE / {target} / already audited by punctual run {earlier}; this run does not "
                          "audit it again (one audit per session)")
                    return 0
        code, lines = receipt_audit.audit(receipt_audit.utc_now(), lambda request: _gh_json(request, runner),
                                          repository, session, args.branch,
                                          gh_bytes=lambda request: _gh_bytes(request, runner),
                                          **({"credentials": {"GH_DISPATCH_TOKEN": told}} if (
                                              told := os.environ.get("AUDIT_DISPATCH_TOKEN_ENDS")) else {}),
                                          **({"archive_watch": True} if os.environ.get("MB_ARCHIVE_WATCH") == "on"
                                             else {}))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired) as exc:
        # Not a missed wake: the audit itself could not verify. Exit 2 still fails the job, so it still emails.
        print(f"AUDIT ERROR / receipts could not be verified ({type(exc).__name__})")
        return 2
    print("\n".join(lines))
    if os.environ.get("GITHUB_ACTIONS") == "true":
        # What runs out, as an annotation too: a watch outside this repository may read those, and may not read a log.
        for line in lines:
            if line.startswith("CREDENTIAL EXPIRY /"):
                print(f"::error title=Market Brief upkeep::{line}")
    record_verdict(code, lines, session or receipt_audit.audit_target(receipt_audit.utc_now())[0])
    return code


def record_verdict(code, lines, session=None):
    """In GitHub Actions, write `verdict=<exit code>` to the step's outputs when the audit reached a verdict, so the
    workflow's verdict step runs and a later `--once` run can read that this run audited. Only a recognised verdict
    code and headline (`audit.reached_verdict`) is written: an error (exit 2, `AUDIT ERROR`), a run that checked
    nothing (`NOT AUDITED`) and a run `--once` stopped write nothing. A failed write costs at most a second audit."""
    output = os.environ.get("GITHUB_OUTPUT")
    if not output or not receipt_audit.reached_verdict(code, lines):
        return
    try:
        with open(output, "a", encoding="utf-8") as handle:
            handle.write(f"verdict={code}\n")
            # Not about this session, so not in the code: the workflow's `upkeep` job sends it (`audit.upkeep_due`).
            if session and (due := receipt_audit.upkeep_due(session, receipt_audit.utc_now())):
                due = " ".join(due.split())
                handle.write(f"upkeep={due}\n")
                if os.environ.get("GITHUB_ACTIONS") == "true":  # for the outside watch, as in `audit_receipts`
                    print("::warning title=Market Brief upkeep::"
                          + due.replace("PAYOUT DATES / ", "PAYOUT DATES END / ", 1))
    except OSError:
        print("AUDIT VERDICT / could not be recorded; a later run may audit this session again")


def restore_continuity(args, runner=subprocess.run):
    """Install the newest accepted production bundle from a prior runner, or cold start explicitly.

    Only the absence of accepted state is a cold start: no eligible artifact (none yet, or only foreign, ineligible
    or expired ones), or a bundle whose records the content rules drop. A restore that cannot finish (the GitHub
    API, a run lookup, the download, a timeout, installing the bundle) returns non-zero, so the workflow stops
    before collection: a cold bundle from this run would otherwise replace accepted state for every later run.
    """
    destination = bundle_path(RUN_ROOT)
    try:
        if args.from_file:
            source = Path(args.from_file)
            origin = f"file {source}"
        else:
            repository = args.repository or os.environ.get("GITHUB_REPOSITORY")
            if not repository:
                raise ValueError("repository not configured")
            listing = _gh_json([f"repos/{repository}/actions/artifacts?name={ARTIFACT_NAME}&per_page=50"], runner)
            artifact = select_artifact(listing.get("artifacts", []),
                                       lambda run_id: _gh_json([f"repos/{repository}/actions/runs/{run_id}"], runner),
                                       branch=args.branch)
            if artifact is None:
                print("Continuity: cold start; no accepted bundle from a main-branch run.")
                return 0
            download = RUN_ROOT / "runs" / "continuity" / "restore"
            download.mkdir(parents=True, exist_ok=True)
            result = runner(["gh", "run", "download", str(artifact["workflow_run"]["id"]), "-n", ARTIFACT_NAME,
                             "-D", str(download), "-R", repository],
                            capture_output=True, text=True, check=False, timeout=120)
            if result.returncode != 0:
                raise ValueError("artifact download failed")
            source = download / "bundle.json"
            if not source.is_file():
                # The accepted artifact exists; a download that yields no bundle is a failed restore, not absence.
                raise ValueError("artifact download held no bundle")
            origin = f"artifact {artifact.get('id')} from run {artifact['workflow_run']['id']}"
        bundle, note = restore_bundle(source, destination)
        slots = {slot: (bundle[slot]["origin"]["run_id"] if bundle.get(slot) else None) for slot in SLOTS}
        if any(slots.values()):
            print(f"Continuity: restored {origin}; " + ", ".join(f"{k}={v}" for k, v in slots.items())
                  + (f"; {note}" if note else ""))
        else:
            print(f"Continuity: cold start; {origin} held no usable production state" + (f" ({note})" if note else ""))
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.TimeoutExpired) as exc:
        print(f"Continuity: restore failed ({type(exc).__name__}); stopping before collection.")
        return 2
    return 0


EVIDENCE_CUTOFF_ATTRIBUTE = re.compile(r'<html[^>]*\sdata-evidence-cutoff="([^"]+)"')


def unpublished_anchors(anchors, page):
    """The same-session anchors that were collected and accepted but never reached readers.

    `page` is the page main holds in this run's checkout (`publish/index.html`), the newest one published. An anchor
    whose evidence cutoff is later than that page's was accepted (its continuity upload proves it) and then not
    published, for example when the push was refused (2026-10-12 OPEN_1M). The anchor stays the analytical
    comparison; only its reader wording changes. A page without the attribute, or no page, decides nothing.
    """
    match = EVIDENCE_CUTOFF_ATTRIBUTE.search(page or "")
    if not match:
        return []
    try:
        published = timestamp(match.group(1))
        return [slot for slot, anchor in anchors.items() if slot != "previous_close"
                and timestamp(anchor["evidence_cutoff"]) > published]
    except (KeyError, TypeError, ValueError):
        return []


def completed_in_bundle(root, session_date, checkpoint):
    """Whether the restored continuity bundle already holds an accepted production record of this
    checkpoint for this session. The bundle survives runner boundaries, so a wake whose checkout predates
    the earlier run's publish still sees that the checkpoint (and any paid synthesis) already happened."""
    bundle, _ = load_bundle(bundle_path(root))
    for slot in SLOTS:
        origin = (bundle.get(slot) or {}).get("origin") or {}
        if (origin.get("session_date") == session_date and origin.get("checkpoint") == checkpoint
                and origin.get("mode") == "LIVE" and not origin.get("commissioning")
                and not origin.get("experiment")):
            return True
    return False


def scheduled(args):
    now = datetime.now(timezone.utc)
    ready, info = due(now, args.checkpoint)
    if not info["trading_day"]:
        print(f"SKIP / {args.checkpoint} / non-trading session {info['session_date']}")
        return 0
    if not ready:
        print(f"SKIP / {args.checkpoint} / outside checkpoint window; scheduled {info['scheduled_at']}")
        return 0
    marker = checkpoint_marker(RUN_ROOT, info["session_date"], args.checkpoint)
    published = Path(RUN_ROOT) / "publish" / "index.html"
    already_published = (published.is_file()
                         and f'data-session-date="{info["session_date"]}"' in published.read_text()
                         and f'data-checkpoint="{args.checkpoint}"' in published.read_text())
    if marker.is_file() or already_published or completed_in_bundle(RUN_ROOT, info["session_date"], args.checkpoint):
        print(f"SKIP / {args.checkpoint} / already completed for {info['session_date']}")
        return 0
    if checkpoint_kind(args.checkpoint) == "synthesis":
        # One paid generation per synthesis checkpoint and session: the authority is that a provider request was
        # attempted, never that its analysis was accepted (accepted state stays the continuity bundle's).
        try:
            earlier = earlier_attempt(args, info["session_date"], args.checkpoint)
        except (ValueError, OSError, KeyError, TypeError, subprocess.TimeoutExpired):
            print(f"NOT RUN / {args.checkpoint} / earlier paid attempts for {info['session_date']} could not be "
                  "checked; no provider request was made", file=sys.stderr)
            return 2
        if earlier:
            print(f"SKIP / {args.checkpoint} / paid synthesis already attempted for {info['session_date']} "
                  f"({earlier})")
            return 0
    args.replay = False
    args.scheduled = True  # this gate already established that the checkpoint was never paid for
    result = run(args)
    if result == 0:
        mark_checkpoint(RUN_ROOT, info["session_date"], args.checkpoint, now.isoformat())
    return result


# INC-MB-01 (2026-12-04): Alpaca refused the repository credential (HTTP 401) from 14:01Z; every refresh failed with a
# generic message and the one synthesis checkpoint published "no print" and ended green, so nothing named the cause.
# The probe now says what to replace and how to re-check it, as a log line and a GitHub annotation, and exits 3.
# Same line and annotation shape as the other operational alarms, so one grep finds them all.
ALPACA_REFUSED = {"Alpaca HTTP 401": "refused the credential (HTTP 401)",
                  "Alpaca HTTP 403": "refused the request (HTTP 403, the key is not entitled to the IEX feed)"}
ALPACA_ALARM = dict(kind="alpaca_authentication", title="price credential refused")


def announce(alarm):
    """One greppable line, and a GitHub annotation when running in Actions."""
    print(f"ALARM / {alarm['kind']} / {alarm['action']}", flush=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::error title=Market Brief {alarm['title']}::{alarm['action']}", flush=True)


def announce_withheld(withheld):
    """An accepted analysis that lost one record is not a clean one: one greppable line and, on Actions, a warning.
    One bounded line: the reason quotes the analyst's identifiers, which must never start a workflow command."""
    text = " ".join(f"{withheld['path']}: {withheld['reason']}".split())[:300]
    print(f"WITHHELD / analyst record / {text}", flush=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning title=Market Brief analysis published with one record withheld::{text}", flush=True)


def alpaca_refusal(exc):
    """The alarm for an Alpaca refusal of the credential, or None for any other failure (a timeout or a 5xx is not
    one, and a retry may well succeed). Names the secrets to replace and the non-spending way to prove the fix."""
    why = ALPACA_REFUSED.get(str(exc))
    if why is None:
        return None
    return dict(ALPACA_ALARM, action=(
        f"Alpaca {why}, so no price can be collected. Replace the APCA_API_KEY_ID and APCA_API_SECRET_KEY repository "
        "secrets with a working pair for the IEX feed; retrying will not help. Prove it without spending or "
        "publishing: dispatch Scheduled Market Brief with checkpoint HOURLY_1400 and experiment on, and read the "
        "Alpaca probe steps."))


def main(argv=None):
    parser = argparse.ArgumentParser(description="One local pre-market briefing, grounded in evidence")
    parser.add_argument("command", choices=["premarket", "schedule", "resolve-scheduled",
                                             "alpaca-probe", "open", "publish", "continuity-restore",
                                             "glance-baseline", "receipt", "receipt-audit", "alarm"])
    parser.add_argument("--replay", action="store_true", help="offline fictional evidence + narrative")
    parser.add_argument("--input", type=Path, help="sourced input JSON; SAMPLE for replay, LIVE otherwise")
    parser.add_argument("--synthesize", action="store_true", help="call Claude even for SAMPLE evidence")
    parser.add_argument("--cuttingboard", action="store_true", help="optional public GET-only quotation")
    parser.add_argument("--checkpoint", choices=CHECKPOINTS, default="PREMARKET")
    parser.add_argument("--full", action="store_true", help="probe the configured full Alpaca universe")
    parser.add_argument("--full-packet", action="store_true",
                        help="diagnostic: send the original evidence-plus-catalog payload "
                             "instead of the compact projection")
    parser.add_argument("--experiment", action="store_true",
                        help="retain the run locally without publishing or recording success")
    parser.add_argument("--commissioning", action="store_true",
                        help="label a manual live run by its actual collection time and market phase")
    parser.add_argument("--repay", action="store_true",
                        help="manual synthesis: pay again although this checkpoint's attempt is already recorded")
    parser.add_argument("--continuity", type=Path,
                        help="replay only: continuity bundle to admit instead of the sample fixture")
    parser.add_argument("--from-file", type=Path, help="continuity-restore: install this bundle file")
    parser.add_argument("--repository", help="continuity-restore: owner/repo (default GITHUB_REPOSITORY)")
    parser.add_argument("--branch", default="main", help="continuity-restore: expected artifact branch")
    parser.add_argument("--date", help="receipt-audit: the session to audit (default: the session that just closed)")
    parser.add_argument("--once", action="store_true",
                        help="receipt-audit: do nothing when a punctual audit of the same session reached a verdict")
    args = parser.parse_args(argv)
    try:
        if args.command == "alpaca-probe":
            try:
                result = alpaca_probe(datetime.now(timezone.utc), ALPACA_UNIVERSE if args.full else ("SPY", "QQQ"))
            except SourceError as exc:
                alarm = alpaca_refusal(exc)
                if alarm is None:
                    raise
                announce(alarm)
                return 3
            print(json.dumps(result, sort_keys=True))
            return 0
        if args.command == "open":
            return open_latest(RUN_ROOT)
        if args.command == "publish":
            print(publish_latest(RUN_ROOT))
            return 0
        if args.command == "continuity-restore":
            return restore_continuity(args)
        if args.command == "glance-baseline":
            # Manual, once: --from-file closes.csv (market,date,close; about three years per index).
            if not args.from_file:
                raise ValueError("glance-baseline needs --from-file")
            print(glance.write_baseline(args.from_file))
            return 0
        if args.command == "resolve-scheduled":
            now = datetime.now(timezone.utc)
            checkpoint = scheduled_checkpoint(now)
            if checkpoint is None:
                # The workflow captures stdout as the checkpoint; the reason goes to the log.
                print(f"SKIP / - / no checkpoint due at {now.isoformat(timespec='seconds')}", file=sys.stderr)
            print(checkpoint or "SKIP")
            return 0
        if args.command == "schedule":
            return scheduled(args)
        if args.command == "receipt-audit":
            return audit_receipts(args)
        if args.command == "alarm":
            return raise_alarm()
        if args.command == "receipt":
            # Accounting only, after everything else: it reads the step outcomes and this run's metadata.
            receipt = build_receipt(os.environ, RUN_ROOT, datetime.now(timezone.utc))
            path = write_receipt(RUN_ROOT, receipt)
            print(f"RECEIPT / {receipt['checkpoint']} / {receipt['outcome']} / delivery {receipt['delivery']}: {path}")
            return 0
        return run(args)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        # Input/provider/model contents and credential-bearing exceptions never enter logs.
        print(f"Market Brief could not run ({type(exc).__name__}); check input schema/access.",
              file=sys.stderr)
        return 2
