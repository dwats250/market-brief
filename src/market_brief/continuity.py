"""Structured session state: admission, deterministic comparisons, packaging, validation.

Deterministic code owns every persistent identity here (watch, relationship, comparison and
snapshot references). The analyst proposes new items and assessments of carried items; it never
names or renames a carried record. Observed/comparable change (`observed`) and model-authored
assessment (`assessment`) stay in separate blocks of every saved artifact so the point-in-time
factual record remains usable on its own.
"""

import json
import re
import uuid
from datetime import date, datetime, time, timedelta
from pathlib import Path

import exchange_calendars as xcals

from . import experiments, outcomes, verdict_check
from .curve import SPREAD_CHANGE, SPREAD_LEVEL, stale_movement
from .evidence import (
    ET,
    NEAR_CLOSE_WINDOW,
    PLACEHOLDER,
    USABLE,
    digest,
    evidence_catalog,
    model_packet,
    read_json,
    timestamp,
)
from .schedule import (
    CHECKPOINT_TITLES,
    VANCOUVER,
    VANCOUVER_LABEL,
    checkpoint_kind,
    next_session_date,
    next_synthesis,
)
from .state import live_snapshot
from .state import snapshot as market_snapshot

CONTINUITY_SCHEMA = "market-brief.continuity.v1"
BUNDLE_SCHEMA = "market-brief.continuity-bundle.v1"
ANCHORS = ("previous_close", "premarket", "latest")
# Bundle slots: the previous session's close handoff, this session's premarket and latest accepted
# edition states, and the last accepted synthesis frozen for deterministic refreshes to render.
SLOTS = ("close", "premarket", "latest", "interpretation")
# A frozen row keeps its original lineage (retrieval clock, formula and inputs) so a session record can cite it later.
INTERPRETATION_FIELDS = ("id", "topic", "metric", "value", "unit", "baseline", "observed_at", "window_start",
                         "frequency", "retrieved_at", "formula_version", "input_ids",
                         "source_id", "status", "magnitude", "title", "published_at", "scheduled_at",
                         "session_relation", "summary", "attribution", "published_on", "url", "fiscal_period", "basis",
                         "release_id")
ASSESSMENTS = ("new", "strengthened", "weakened", "reversed", "unresolved")
CARRIED_ASSESSMENTS = ("strengthened", "weakened", "reversed", "unresolved")
LIFECYCLES = ("active", "expired", "retired")
EVALUABILITY = ("assessable", "missing_evidence", "not_comparable")
COMPARISON_STATUSES = ("changed", "unavailable", "no_new_observation", "not_comparable")
CLOSING_DATA = ("COMPLETED_SESSION", "PROVISIONAL_NEAR_CLOSE", "EARLIER_HISTORY_ONLY", "NONE")
ANCHOR_INSTRUMENTS = ("SPY", "QQQ", "GLD", "US 2Y", "US 10Y")
CARRY_LIMIT = 3
CURVE_METRICS = {SPREAD_LEVEL, SPREAD_CHANGE}
SNAPSHOT_FIELDS = ("id", "topic", "metric", "value", "unit", "baseline", "observed_at", "frequency",
                   "status", "magnitude", "identity", "window_start",
                   # Lineage, so a session record can cite a snapshot with its original source and clocks.
                   "source_id", "retrieved_at", "formula_version", "input_ids")
HORIZON_PHRASES = {"OPENING_HOUR": "Through the opening hour", "SESSION": "Into the close",
                   "NEXT_CLOSE": "Into the next close", "NEXT_BRIEF": "By the next interpretation"}


def _hashed(record):
    body = {key: value for key, value in record.items() if key != "content_hash"}
    return dict(body, content_hash=digest(body))


def _hash_ok(record):
    return isinstance(record, dict) and record.get("content_hash") == digest(
        {key: value for key, value in record.items() if key != "content_hash"})


# --- horizons ---------------------------------------------------------------------------------

def resolve_horizon(horizon, now, events=(), current_checkpoint=None):
    """Turn a declared horizon into a resolved expiry session/time and a natural phrase.

    NEXT_BRIEF is the next synthesis checkpoint, the next time an analyst can judge the watch; a
    deterministic refresh in between only carries it. After the last synthesis of the day that is the
    next session's premarket.
    """
    cal = xcals.get_calendar("XNYS")
    day = now.astimezone(ET).date().isoformat()
    session = cal.date_to_session(day, direction="next")
    trading_today = cal.is_session(day)
    opening = cal.session_open(session).to_pydatetime()
    closing = cal.session_close(session).to_pydatetime()
    following = next_session_date(now)
    if horizon.startswith("EVENT("):
        ident = horizon[6:-1]
        event = next((row for row in events if row.get("id") == ident), None)
        if event is None:
            raise ValueError("watch references unknown event horizon")
        when = timestamp(event["scheduled_at"])
        return dict(declared=horizon, expires_at=when.isoformat(),
                    expires_session=when.astimezone(ET).date().isoformat(),
                    phrase=f"Around {event['title']}")
    if horizon == "OPENING_HOUR":
        end = opening + timedelta(minutes=60)
        if trading_today and now < end:
            return dict(declared=horizon, expires_at=end.isoformat(), expires_session=day,
                        phrase=HORIZON_PHRASES[horizon])
        # Today's opening hour has passed (or today is closed): the next session's opening hour.
        next_open = cal.next_session(session).date().isoformat() if trading_today else following
        later = cal.session_open(next_open).to_pydatetime() + timedelta(minutes=60)
        return dict(declared=horizon, expires_at=later.isoformat(), expires_session=next_open,
                    phrase="Through the next opening hour")
    if horizon in {"SESSION", "NEXT_CLOSE"}:
        if trading_today and now < closing:
            return dict(declared=horizon, expires_at=closing.isoformat(), expires_session=day,
                        phrase="Into the close")
        later = cal.session_close(following).to_pydatetime()
        return dict(declared=horizon, expires_at=later.isoformat(), expires_session=following,
                    phrase="Into the next session")
    if horizon == "NEXT_BRIEF":
        info = next_synthesis(now, current_checkpoint)
        when = timestamp(info["scheduled_at"]).astimezone(VANCOUVER)
        phrase = (f"By the {when.strftime('%-I:%M %p')} {VANCOUVER_LABEL} update" if info["session_date"] == day
                  else "By the next session's premarket")
        return dict(declared=horizon, expires_at=info["scheduled_at"], expires_session=info["session_date"],
                    phrase=phrase, next_checkpoint=info["checkpoint"],
                    next_checkpoint_label=CHECKPOINT_TITLES.get(info["checkpoint"], info["checkpoint"]))
    raise ValueError("unsupported watch horizon")


# --- bundle persistence -----------------------------------------------------------------------

def empty_bundle():
    return dict(schema_version=BUNDLE_SCHEMA, close=None, premarket=None, latest=None, interpretation=None,
                updated_at=None, updated_by_run=None)


def bundle_path(root):
    return Path(root) / "runs" / "continuity" / "bundle.json"


def load_bundle(path):
    """Read a bundle fail-closed: wrong schema or a record whose hash does not verify is absent."""
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        return empty_bundle(), "no continuity bundle"
    try:
        value = read_json(path)
    except (OSError, ValueError, TypeError):
        return empty_bundle(), "continuity bundle unreadable"
    if not isinstance(value, dict) or value.get("schema_version") != BUNDLE_SCHEMA:
        return empty_bundle(), "continuity bundle schema mismatch"
    bundle = empty_bundle()
    dropped = []
    for slot in SLOTS:
        record = value.get(slot)
        if record is None:
            continue
        if _hash_ok(record) and record.get("schema_version") == CONTINUITY_SCHEMA:
            bundle[slot] = record
        else:
            dropped.append(slot)
    bundle["updated_at"], bundle["updated_by_run"] = value.get("updated_at"), value.get("updated_by_run")
    return bundle, ("corrupt continuity records dropped: " + ", ".join(dropped)) if dropped else ""


def write_bundle(path, bundle):
    path = Path(path)
    if path.is_symlink():
        raise ValueError("continuity bundle cannot be a symlink")
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f"bundle-{uuid.uuid4().hex}.tmp"
    temporary.write_text(json.dumps(bundle, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
    temporary.replace(path)
    return path


def advance_bundle(bundle, state, handoff, now, interpretation=None):
    """Edition and close pointers stay separate: a premarket never overwrites the previous close.

    Only a synthesis edition supplies an `interpretation`; a deterministic refresh advances the observed
    state and leaves the frozen interpretation exactly as the analyst produced it.
    """
    updated = dict(bundle, latest=state, updated_at=now.isoformat(), updated_by_run=state["origin"]["run_id"])
    if state["origin"]["checkpoint"] == "PREMARKET":
        updated["premarket"] = state
    if handoff is not None:
        updated["close"] = handoff
    if interpretation is not None:
        updated["interpretation"] = interpretation
    return updated


# --- restore across runners -------------------------------------------------------------------

ARTIFACT_NAME = "market-brief-continuity"
WORKFLOW_PATH = ".github/workflows/schedule.yml"
# A run's conclusion speaks for the whole job, publication included; the continuity artifact speaks for
# acceptance. The workflow uploads it only when every earlier step, the pipeline among them, succeeded, and
# before it pushes or deploys Pages, so a run that failed after its upload still holds accepted state. A run
# that failed earlier uploaded none; a cancelled or unfinished run stays ineligible.
RESTORABLE_CONCLUSIONS = ("success", "failure")


def own_repository_run(run):
    """Whether a workflow run's head repository is the repository that owns the run.

    A fork's pull_request run executes the pull request's own edit of the workflow, so it can upload an artifact of
    any name, from a branch it named main, under this workflow's path and with any conclusion; none of those proves
    origin. GitHub's schema marks `repository` and `head_repository` (each with an integer `id`) as required on a run,
    but the head can come back null, for example once a fork is deleted; anything missing, null or malformed proves
    nothing and is not eligible.
    """
    owner, head = run.get("repository"), run.get("head_repository")
    if not isinstance(owner, dict) or not isinstance(head, dict):
        return False
    return type(owner.get("id")) is int and type(head.get("id")) is int and head["id"] == owner["id"]


def select_artifact(artifacts, run_lookup, branch="main", workflow_path=WORKFLOW_PATH, name=ARTIFACT_NAME):
    """Pick the newest unexpired continuity artifact of this repository's own expected-workflow run that concluded
    success or failure.

    The artifact name alone proves nothing; branch, workflow, conclusion and origin are checked. A push or Pages
    failure after the upload does not disqualify accepted state (see RESTORABLE_CONCLUSIONS); a run from any other
    head repository never qualifies (see own_repository_run), so it cannot outrank an older valid artifact.
    """
    candidates = [a for a in artifacts if isinstance(a, dict) and a.get("name") == name and not a.get("expired")
                  and isinstance(a.get("workflow_run"), dict)
                  and a["workflow_run"].get("head_branch") == branch and a.get("created_at")]
    for artifact in sorted(candidates, key=lambda a: a["created_at"], reverse=True):
        run = run_lookup(artifact["workflow_run"]["id"]) or {}
        if (run.get("conclusion") in RESTORABLE_CONCLUSIONS and run.get("path") == workflow_path
                and own_repository_run(run)):
            return artifact
    return None


def restore_bundle(source, destination, mode="LIVE"):
    """Validate a downloaded bundle and install it as this workspace's continuity state.

    Returns (bundle, note). Records from the wrong mode or from commissioning/experiment
    origins are dropped before anything is written; nothing valid means an explicit cold start.
    """
    bundle, note = load_bundle(source)
    dropped = []
    for slot in SLOTS:
        record = bundle.get(slot)
        if record is None:
            continue
        origin = record.get("origin", {})
        if origin.get("mode") != mode or origin.get("commissioning") or origin.get("experiment"):
            bundle[slot] = None
            dropped.append(slot)
    if dropped:
        note = "; ".join(filter(None, [note, "non-production records dropped: " + ", ".join(dropped)]))
    if any(bundle[slot] for slot in SLOTS):
        write_bundle(destination, bundle)
    return bundle, note


# --- admission ----------------------------------------------------------------------------------

def _origin_reason(record, packet, kind):
    if record is None:
        return "absent"
    if record.get("schema_version") != CONTINUITY_SCHEMA or record.get("kind") != kind:
        return "schema or kind mismatch"
    if not _hash_ok(record):
        return "content hash mismatch"
    origin = record.get("origin", {})
    if origin.get("mode") != packet["run"]["mode"]:
        return "mode mismatch"
    if origin.get("commissioning") or origin.get("experiment"):
        return "commissioning or experiment origin"
    try:
        if timestamp(origin["target_time"]) >= timestamp(packet["run"]["target_time"]):
            return "prior state is not earlier than this run"
    except (KeyError, TypeError, ValueError):
        return "malformed origin clock"
    return None


def _anchor_summary(record):
    origin = record["origin"]
    return dict(run_id=origin["run_id"], checkpoint=origin["checkpoint"], session_date=origin["session_date"],
                evidence_cutoff=origin["target_time"], evidence_hash=origin["evidence_hash"],
                data_status=record["observed"]["data_status"])


def _close_reason(record, packet):
    """Why a stored close handoff is not the previous exchange session's, or None."""
    reason = _origin_reason(record, packet, "session_handoff")
    previous = packet["run"]["session"]["previous_session"]
    if reason is None and record["session"]["date"] != previous:
        reason = (f"last accepted close handoff is for {record['session']['date']}, "
                  f"not the previous exchange session {previous}")
    return reason


CARRY_PAST_CLOSE = "carry_past_close"


def _previous_state(bundle, packet):
    """`(anchor, record, reason)`: the stored record that hands the previous exchange session to this one.

    It is that session's close handoff. With the flag `carry_past_close`, a session whose close was never recorded (the
    run failed, was cancelled or never came) hands over its last accepted edition instead: the stored state holds it,
    with the watches and relationships as they stood. It is admitted as `latest`, never as `previous_close`, so its
    prints keep their own clock and only one near enough to a horizon can decide a watch (`horizon_refs`)."""
    record = bundle.get("close")
    reason = _close_reason(record, packet)
    if reason and experiments.analysis_enabled(CARRY_PAST_CLOSE):
        last, previous = bundle.get("latest"), packet["run"]["session"]["previous_session"]
        if _origin_reason(last, packet, "edition_state") is None and last["session"]["date"] == previous:
            return "latest", last, None
    return "previous_close", record, reason


CARRY_PAST_PREMARKET = "carry_past_premarket"
FIRST_WORDING = "first_analysis_wording"
NO_PREMARKET = "there is no premarket read: no analysis of this session was accepted before this one"
PAST_PREMARKET = f"{NO_PREMARKET}; the prior state is the previous session's close"


def admit_prior_state(bundle, packet, first=False):
    """Choose which persisted records this run may see, by exchange session and checkpoint.

    Premarket admits only the previous exchange session's accepted close handoff (or, with a flag, what stands in for a
    close that was never recorded: `_previous_state`). Later checkpoints admit this session's premarket anchor and its
    latest accepted edition.

    With the flag `carry_past_premarket`, a later synthesis that is proved to be the session's first accepted analysis
    (`first`, from `none_accepted_today`) admits the close handoff through the premarket's own branch, so watches no
    edition has reviewed are not lost. An edition accepted earlier today would have reviewed them, and then this
    session's own state is admitted instead: nothing is carried twice.
    """
    now = timestamp(packet["run"]["target_time"])
    session = packet["run"]["session"]
    checkpoint = packet["run"]["checkpoint"]
    result = dict(status="cold_start", reason="", anchors={}, snapshots={}, watches=[], relationships=[],
                  closing_character=None, next_events=[])
    carrier = None
    late = (first and checkpoint != "PREMARKET" and checkpoint_kind(checkpoint) == "synthesis"
            and experiments.analysis_enabled(CARRY_PAST_PREMARKET)
            and _previous_state(bundle, packet)[2] is None)
    if checkpoint == "PREMARKET" or late:
        anchor, record, reason = _previous_state(bundle, packet)
        if reason:
            result["reason"] = f"close continuity unavailable: {reason}"
            return result
        result["anchors"][anchor] = _anchor_summary(record)
        result["snapshots"][anchor] = record["observed"]["snapshots"]
        result["closing_character"] = record["assessment"].get("closing_character")
        result["next_events"] = record.get("next_events", [])
        carrier = record
        if late:
            result.update(reason=PAST_PREMARKET, past_premarket=True)
        if anchor != "previous_close":
            taken = timestamp(record["origin"]["target_time"]).astimezone(ET)
            result["reason"] = "; ".join([
                f"the close of {record['session']['date']} was not recorded; the prior state is that session's last "
                f"accepted edition, of {taken:%-I:%M %p} New York time", *([NO_PREMARKET] if late else [])])
    else:
        reasons = []
        for slot in ("premarket", "latest"):
            record = bundle.get(slot)
            reason = _origin_reason(record, packet, "edition_state")
            if reason is None and record["session"]["date"] != session["date"]:
                reason = f"belongs to session {record['session']['date']}"
            if reason is None and slot == "latest" and "premarket" in result["anchors"] \
                    and record["origin"]["run_id"] == result["anchors"]["premarket"]["run_id"]:
                continue
            if reason:
                reasons.append(f"{slot}: {reason}")
                continue
            result["anchors"][slot] = _anchor_summary(record)
            result["snapshots"][slot] = record["observed"]["snapshots"]
            carrier = record
            if record["observed"].get("market_state"):
                # The last live market snapshot a refresh kept (`state.live_snapshot`), for this session's pages.
                result["market_state"] = record["observed"]["market_state"]
            if record["observed"].get("first_analysis"):
                result["first_analysis"] = record["observed"]["first_analysis"]  # reader wording for the same pages
        if not result["anchors"]:
            result["reason"] = "same-session continuity unavailable: " + "; ".join(reasons)
            return result
        if reasons:
            result["reason"] = "; ".join(reasons)
    result["status"] = "available"
    for watch in carrier["assessment"]["watches"]:
        carried = json.loads(json.dumps(watch))
        if carried["lifecycle"] == "active" and timestamp(carried["horizon"]["expires_at"]) <= now:
            carried["lifecycle"] = "expired"
        if carried["lifecycle"] != "retired":
            result["watches"].append(carried)
    result["relationships"] = json.loads(json.dumps(carrier["assessment"]["relationships"]))
    keep_horizon_prints(result, bundle, packet)
    if carrier["assessment"].get("read") and depth_enabled():
        # Only a depth edition has one. With the flag off the stored read is not admitted at all: it reaches neither
        # the analyst's request nor any state written from this prior (rollback; see `depth_enabled`).
        result["read"] = json.loads(json.dumps(carrier["assessment"]["read"]))
    return result


def keep_horizon_prints(result, bundle, packet):
    """Give an expired watch whose verdict was withheld this morning (`VERDICT_WITHHELD`) its horizon prints again.

    It stays open so that the session's next analysis can judge it, and what decides it are the prints of the previous
    session's close, which this session's own editions do not hold. They come from the stored close, for the rows such
    a watch names and no others, and they are never compared with today's (`compare_all`). Only with the flag
    `carry_past_premarket`, which decides whether an opening analysis is given the previous session's prints at all:
    they change the paid request. Without it the watch is still carried, and can only be left unresolved."""
    if not experiments.analysis_enabled(CARRY_PAST_PREMARKET):
        return
    held = [w for w in result["watches"] if w.get(VERDICT_WITHHELD) and w["lifecycle"] == "expired"]
    if not held or "previous_close" in result["snapshots"]:
        return
    anchor, record, reason = _previous_state(bundle, packet)
    if reason or anchor != "previous_close":
        return
    rows = record["observed"]["snapshots"]
    wanted = set().union(*({*w.get("evidence_refs", []), *named_prints(w, rows)} for w in held))
    if kept := {ident: rows[ident] for ident in sorted(wanted) if ident in rows}:
        result["snapshots"]["previous_close"] = kept
        result["horizon_prints_only"] = True


PAGE_TAG = re.compile(r"<html[^>]*>")


def analysis_was_out(page, today):
    """Whether `page`, the one main holds, shows that an analysis of the session `today` was published: it carries one,
    or it has none itself and is marked as having replaced one (`earlier_analysis`)."""
    tag = PAGE_TAG.search(page or "")
    return bool(tag and f'data-session-date="{today}"' in tag[0]
                and ('data-analysis="unavailable"' not in tag[0] or "data-earlier-analysis=" in tag[0]))


def earlier_analysis(page, packet):
    """What a page without an analysis must remember of the page it replaces: that one of this session was out.

    An analysis can be published and its run still end cancelled. Its state is then not restored, and the next page has
    no analysis; without the mark, nothing would be left to show that one was accepted. Only the two flags that rest
    on "no analysis was accepted before" need it, so with both off no page has it."""
    needed = experiments.enabled(FIRST_WORDING) or experiments.analysis_enabled(CARRY_PAST_PREMARKET)
    return bool(needed and analysis_was_out(page, packet["run"]["session"]["date"]))


def none_accepted_today(bundle, packet, note="", page=""):
    """Whether the stored state proves that no analysis of this session was accepted before this run.

    Proved only by the premarket and latest records both being sound and of earlier sessions: a record that is absent,
    was dropped (`note`, from `load_bundle`) or fails a check may have been this session's. `page` is the page main
    holds: one that carries an analysis of this session, or replaced one, shows that one was accepted.
    """
    today = packet["run"]["session"]["date"]
    if note or ((bundle.get("interpretation") or {}).get("session") or {}).get("date") == today:
        return False
    for slot in ("premarket", "latest"):
        record = bundle.get(slot)
        if _origin_reason(record, packet, "edition_state") or record["session"]["date"] >= today:
            return False
    return not analysis_was_out(page, today)


def first_analysis(bundle, packet, note="", page=""):
    """What the page may say of an analysis written with no earlier state of its session (reader wording only, never
    in the analyst's context): `first`, that it is proved to be the session's first accepted one, and `unreviewed`,
    that the previous session's close held watches or relationships, which this analysis was not given.

    It travels in the evidence (`continuity`) and the edition state, from which each later refresh takes it. It is not
    in the interpretation record: Amon Hen works that record out again with its own copy of this module, and one field
    more in it refuses every page that carries the analysis."""
    _, record, reason = _previous_state(bundle, packet)
    held = reason is None and any(
        record["assessment"].get(key) for key in ("watches", "relationships"))
    return dict(first=none_accepted_today(bundle, packet, note, page), unreviewed=bool(held))


def admit_interpretation(bundle, packet):
    """The frozen synthesis a deterministic refresh may render: this session's, production, hash-verified.

    Returns (record, reason); a refresh without an admitted interpretation has nothing to publish.
    """
    record = bundle.get("interpretation")
    reason = _origin_reason(record, packet, "interpretation")
    if reason is None and record["session"]["date"] != packet["run"]["session"]["date"]:
        reason = f"belongs to session {record['session']['date']}, not {packet['run']['session']['date']}"
    if reason:
        return None, f"no accepted interpretation for this session: {reason}"
    return record, ""


# --- deterministic comparisons ----------------------------------------------------------------

def _current_by_key(packet):
    rows = {}
    for row in [*packet["observations"], *packet["derived"]]:
        # A stale curve's changes are not current movement, so no comparison is built on one (`stale_movement`).
        if (row.get("status") in USABLE and row.get("value") is not None and row.get("identity")
                and not stale_movement(packet, row)):
            rows.setdefault(row["identity"]["key"], row)
    return rows


def _observation_date(row):
    value = row.get("observed_at") or ""
    if "T" in value:
        return timestamp(value).astimezone(ET).date().isoformat()
    return value


def _observed_clock(value):
    """An observation's place in time: a timestamp as given, a date at the start of its ET day."""
    if "T" in value:
        return timestamp(value)
    return datetime.combine(date.fromisoformat(value), time.min, tzinfo=ET)


def _move(prior_observed_at, current_observed_at, delta):
    """(status, reason) for an entry of the same measurement: `changed` only when it is later and its value moved.

    The same value at a later entry is nothing new to interpret, and an entry dated before the prior state (or whose
    clocks cannot be ordered) is no forward comparison at all. `compare_anchor` labels comparisons by this rule and
    `validate_state` re-checks every change against it.
    """
    try:
        current, prior = _observed_clock(current_observed_at), _observed_clock(prior_observed_at)
    except (TypeError, ValueError):
        return "not_comparable", "observation clocks cannot be ordered"
    if current < prior:
        return "not_comparable", "current observation predates the prior state"
    if current == prior:
        return "no_new_observation", "same observation as the prior state"
    if not delta:
        return "no_new_observation", "same value as the prior state"
    return "changed", ""


def compare_anchor(anchor, snapshots, packet):
    """Mathematically valid change only: same identity, compatible basis and session, a later entry that moved."""
    current = _current_by_key(packet)
    comparisons = []
    for ident, prior in snapshots.items():
        key = prior["identity"]["key"]
        row = current.get(key)
        record = dict(id=f"cmp-{anchor}-{ident}", anchor=anchor, metric_key=key, topic=prior["topic"],
                      metric=prior["metric"], unit=prior["unit"], prior_ref=f"{anchor}:{ident}",
                      prior_run_id=prior["run_id"], prior_value=prior["value"],
                      prior_observed_at=prior["observed_at"], current_ref=None, current_value=None,
                      current_observed_at=None, delta=None, status="unavailable",
                      reason="no usable current observation of this measurement")
        if row is None:
            comparisons.append(record)
            continue
        record.update(current_ref=row["id"], current_value=row["value"], current_observed_at=row["observed_at"])
        if row["unit"] != prior["unit"]:
            record.update(status="not_comparable", reason="unit differs")
        elif prior.get("frequency") == "intraday" and _observation_date(row) != _observation_date(prior):
            record.update(status="not_comparable", reason="intraday prints from different sessions")
        elif row["observed_at"] == prior["observed_at"]:
            record.update(status="no_new_observation", reason="same observation as the prior state")
        else:
            delta = round(row["value"] - prior["value"], 6)
            status, reason = _move(prior["observed_at"], row["observed_at"], delta)
            record.update(status=status, reason=reason, delta=delta if status == "changed" else None)
        comparisons.append(record)
    return comparisons


def compare_all(prior, packet):
    comparisons = []
    for anchor in ANCHORS:
        if anchor in prior.get("snapshots", {}) and not (anchor == "previous_close" and prior.get(
                "horizon_prints_only")):
            comparisons.extend(compare_anchor(anchor, prior["snapshots"][anchor], packet))
    return comparisons


HORIZON_WINDOW = NEAR_CLOSE_WINDOW  # how close to its horizon a print must be to stand for the horizon


def _is_daily(ref, watch, prior):
    """Is this evidence row a daily (prior-day background) measure? Read from any anchor's snapshot of it, or from the
    watch's own creation-time values when no snapshot kept it. Unknown counts as timestamped (stricter)."""
    rows = [(anchor_rows or {}).get(ref) for anchor_rows in prior.get("snapshots", {}).values()]
    rows.append((watch.get("values") or {}).get(ref))
    return any(row and row.get("frequency") == "daily" for row in rows)


def _horizon_print(ref, watch, prior):
    """The latest print of `ref` that stands for an expired watch's horizon, as `(instant, namespaced ref)`, or None
    (the rule `horizon_refs` states). The horizon's own clocks must parse; the caller answers for that."""
    horizon = watch.get("horizon") or {}
    written, ends = timestamp(watch["first_observed_at"]), timestamp(horizon["expires_at"])
    best = None
    for anchor in ANCHORS:
        row = (prior.get("snapshots", {}).get(anchor) or {}).get(ref)
        if (not row or row.get("frequency") != "intraday" or row.get("status") not in USABLE
                or row.get("value") is None or row.get("run_id") == watch.get("origin_run_id")
                or "T" not in str(row.get("observed_at") or "")):
            continue
        try:
            observed = timestamp(row["observed_at"])
        except (TypeError, ValueError):
            continue
        if (written < observed <= ends and ends - observed <= HORIZON_WINDOW
                and _observation_date(row) == horizon.get("expires_session")
                and (best is None or observed > best[0])):
            best = (observed, f"{anchor}:{ref}")
    return best


def named_prints(watch, rows):
    """The intraday rows of `rows` (`{id: row}`) whose instrument the watch's own tests name by symbol but whose print
    the watch does not cite (MI-INTEGRITY-01, DB-05): "NVDA matches or beats QQQ" citing NVDA alone names QQQ's."""
    tests = " ".join(str(watch.get(key) or "") for key in ("confirmation", "contradiction"))
    cited, read = set(watch.get("evidence_refs", [])), set()
    if experiments.analysis_enabled("named_horizon_prints"):  # "Amazon", "staples", "the weakest sector"
        read = verdict_check.named(verdict_check.read_for((watch.get("horizon") or {}).get("declared"),
                                                          watch.get("confirmation"), watch.get("contradiction")) or [])
    return {ident for ident, row in rows.items()
            if row.get("frequency") == "intraday" and ident not in cited and row.get("topic")
            and (row["topic"] in read or _named(row["topic"], tests))}


def _named(symbol, text):
    return re.search(rf"(?<![\w.]){re.escape(symbol)}(?!\w)", text)


# How a clause says that an instrument closes above or below its own fifty-session average, for `averaged`. The words
# are few on purpose: a clause that needs any other word to be understood admits nothing.
_PART_END = re.compile(r"([;:.](?=\s|$)|\b(?:while|whereas|as|with|despite|but|though|although|when|if|unless|after|"
                       r"before)\b)", re.I)
# After one of these words a list of instruments may belong to the word: "despite SPY, XLY and XLK close above ...".
_TAKES_A_LIST = {"as", "with", "despite", "but", "after", "before"}
_JOINED = r"(?:, and |, | and )"
_ONE = r"[A-Z]{2,5}"
_MANY, _ANY = (rf"{_ONE}(?:{_JOINED}{_ONE}){times}" for times in "+*")
_AT = (r"(?: (?:(?:at|by|into|to) the (?:regular |shortened )?close|on the (?:day|session)|"
       r"(?:for|through|throughout) the session))?")
_MEAN = r"(?:50|fifty)[- ]?(?:DMA|(?:day|session)(?: moving)? average)"
_CLOSES = r"(?:closes|finishes|ends|stays|remains|holds|trades|falls|moves|rises|is)(?: the (?:session|day))?"
_CLOSE = r"(?:close|finish|end|stay|remain|hold|trade|fall|move|rise|are)(?: the (?:session|day))?"
_TESTED = re.compile(
    rf"(?<!\S)(?:(?P<many>{_MANY}) (?:both |all )?"
    rf"(?:{_CLOSE}(?: back| still)? (?:above|below)|reclaim|regain|hold|lose) (?:their|the) {_MEAN}s?"
    rf"|(?P<one>{_ONE}) (?:{_CLOSES}(?: back| still)? (?:above|below)|reclaims|regains|holds|loses) "
    rf"(?:its|the) {_MEAN})"
    rf"{_AT}(?=\s*$|,? and |, (?:{_ONE}\b|(?:beating|leading|outpacing|outperforming|trailing|lagging) ))")
# What may stand before such a clause and end where its subject begins: whole clauses about one level each and, before
# a single instrument with a singular verb, a comparison ("XLK beats SPY and XLY closes above ...").
_ONE_LEVEL = (rf"{_ANY} (?:(?:(?:{_CLOSES}|{_CLOSE}|turns?)(?: back| still| both)? )?(?:positive|negative|higher|lower)"
              rf"|(?:{_CLOSES}|{_CLOSE})(?: back| still| both)? (?:above|below) (?:its|their|the) "
              rf"(?:prior closes?|{_MEAN}s?)|leads?|lags?){_AT}")
_COMPARED = (rf"{_ANY} (?:beats?|outperforms?|outpaces?|leads?|trails?|lags?|(?:{_CLOSES}|{_CLOSE}) "
             rf"(?:ahead of|behind|above|below|stronger than|weaker than)) {_ANY}{_AT}")
_BEFORE_MANY = re.compile(rf"(?:{_ONE_LEVEL}{_JOINED})*")
_BEFORE_ONE = re.compile(rf"(?:(?:{_ONE_LEVEL}|{_COMPARED}){_JOINED})*")


def averaged(text):
    """The instruments, by symbol, that a test says close above or below their own fifty-session average.

    An instrument only mentioned beside such a clause is not one: "XLK beats SPY and XLY closes above its
    fifty-session average" gives XLY alone. Where the subject cannot be told, it gives nothing: words before it that
    are not read, a list with a singular verb, a list that may be the object of a comparison, or a word after the
    average that changes what is measured ("... relative to SPY")."""
    found, word = set(), ""
    pieces = _PART_END.split(str(text or ""))
    for part, following in zip(pieces[::2], [*pieces[1::2], ""], strict=True):
        part = part.strip()
        for match in _TESTED.finditer(part):
            before = part[:match.start()]
            if match["many"]:
                if word not in _TAKES_A_LIST and _BEFORE_MANY.fullmatch(before):
                    found |= set(re.findall(_ONE, match["many"]))
            elif _BEFORE_ONE.fullmatch(before):
                found.add(match["one"])
        word = following.lower()
    return found


def session_rows(watch, rows):
    """The ids of the daily `rows` (`{id: row}`, this edition's evidence) that measure an expired watch's own test on
    the session its horizon closed (rule `horizon-daily-row.v1`).

    On Dec 22, 2026 "XLY closes above its fifty-session average" was to be judged on XLY's last print, a return, which
    cannot say where the average was; the row dated Dec 21 could, and citing it cost the paid analysis. A row counts
    only when the watch was declared for a close and its horizon is that session's official one (an opening hour or an
    event is not; an early close is the calendar's), the row is an instrument's distance from its fifty-session
    average, a daily one with a date and no time, that date is the horizon's session, and the confirmation or the
    contradiction tests that very instrument against that average (`averaged`). A test of a day's move needs no such
    row: the horizon prints decide it. Any doubt means no."""
    horizon = watch.get("horizon") or {}
    session = horizon.get("expires_session")
    try:
        calendar = xcals.get_calendar("XNYS")
        if (watch.get("lifecycle") != "expired" or horizon.get("declared") not in ("SESSION", "NEXT_CLOSE")
                or not calendar.is_session(session)
                or timestamp(horizon["expires_at"]) != calendar.session_close(session).to_pydatetime()):
            return []
    except (KeyError, TypeError, ValueError, AttributeError):
        return []
    tested = averaged(watch.get("confirmation")) | averaged(watch.get("contradiction"))
    return sorted(ident for ident, row in rows.items()
                  if row.get("metric") == "distance from 50DMA" and row.get("topic") in tested
                  and row.get("frequency") == "daily" and row.get("observed_at") == session
                  and row.get("status") in USABLE and isinstance(row.get("value"), (int, float)))


def comparator_refs(watch, prior):
    """Horizon prints of the instruments a decided watch is tested against but does not cite, as namespaced refs.

    They meet the same horizon rule as the watch's own prints and only widen what its verdict may cite beside them:
    they never make a watch assessable, never stand alone, and their absence never blocks one."""
    own = horizon_refs(watch, prior)
    if not own:
        return []
    named = set().union(*(named_prints(watch, rows or {}) for rows in prior.get("snapshots", {}).values()))
    return [found[1] for ref in sorted(named) if (found := _horizon_print(ref, watch, prior)) and found[1] not in own]


def horizon_refs(watch, prior):
    """The prints that decide an expired watch at its horizon, as namespaced prior refs (WP-MB-TRUTH-01).

    A close test is decided by the session's last regular-session prints, not by the next morning's premarket
    (another session) or by their absence. An admitted earlier edition's snapshot of one of the watch's own
    evidence rows qualifies when it is a usable timestamped print of the session the horizon closed, taken by a
    later run than the watch's, after the watch was written, no later than the horizon (an after-hours trade never
    stands for the session) and within `HORIZON_WINDOW` of it. The latest qualifying print per row is named. Every
    timestamped print the watch cites needs one, or none are named: a partly covered horizon stays undecided, and a
    later session's print never fills the gap. Daily rows it cites are prior-day background and need none.

    A watch that cites daily rows alone has no print of its own to be judged on (DB-16): before the open no print of a
    sector fund exists, so none could be cited. With `analysis.named_horizon_prints` on it is judged on the prints of
    the instruments its confirmation is about, when the confirmation is a test our own reading understands
    (`verdict_check`) and every instrument that test names has a print at the horizon.
    """
    if watch.get("lifecycle") != "expired":
        return []
    try:
        timestamp(watch["first_observed_at"]), timestamp((watch.get("horizon") or {})["expires_at"])
    except (KeyError, TypeError, ValueError):
        return []
    refs, needed = [], 0
    for ref in watch.get("evidence_refs", []):
        if _is_daily(ref, watch, prior):
            continue
        needed += 1
        best = _horizon_print(ref, watch, prior)
        if best:
            refs.append(best[1])
    if not needed and (clauses := _daily_only_test(watch, prior)):
        prints = {symbol: _horizon_print(f"{symbol}-intraday", watch, prior)
                  for symbol in verdict_check.named(clauses)}
        if all(prints.values()):
            return [prints[symbol][1] for symbol in dict.fromkeys(name for clause in clauses for name in clause["who"])]
    return refs if refs and len(refs) == needed else []


def _daily_only_test(watch, prior):
    """The clauses of a readable confirmation whose watch cites daily rows alone; None otherwise, and while
    `analysis.named_horizon_prints` is off."""
    if not experiments.analysis_enabled("named_horizon_prints") or not all(
            _is_daily(ref, watch, prior) for ref in watch.get("evidence_refs", [])):
        return None
    return verdict_check.read_for((watch.get("horizon") or {}).get("declared"), watch.get("confirmation"),
                                  watch.get("contradiction"))


def evaluability(watch, prior, comparisons):
    """Can the carried watch be judged on current evidence, or (expired) on its horizon's prints? Missing data is
    not survival."""
    if horizon_refs(watch, prior):
        return "assessable"
    refs = set(watch.get("evidence_refs", []))
    if clauses := _daily_only_test(watch, prior):
        # The prints its test is about, when each has moved since an earlier edition: the next brief's own, for one.
        wanted = {f"{symbol}-intraday" for symbol in verdict_check.named(clauses)}
        if wanted <= {c["prior_ref"].split(":", 1)[1] for c in comparisons if c["status"] == "changed"}:
            refs |= wanted
    statuses = [c["status"] for c in comparisons if c["prior_ref"].split(":", 1)[1] in refs]
    expired_session = (watch.get("horizon") or {}).get("expires_session") if watch.get("lifecycle") == "expired" \
        else None
    if expired_session:
        # Judged after its horizon: only a timestamped move in the horizon's own session can decide it. A later
        # session's print, or a daily measure that moved, never stands in for missing horizon prints.
        statuses = ["not_comparable" if status == "changed" and (
                        "T" not in str(c.get("current_observed_at") or "")
                        or _observation_date(dict(observed_at=c["current_observed_at"])) != expired_session)
                    else status
                    for status, c in zip(statuses, [c for c in comparisons
                                                    if c["prior_ref"].split(":", 1)[1] in refs])]
    if not statuses or all(status == "unavailable" for status in statuses):
        return "missing_evidence"
    if expired_session and prior.get("past_premarket"):
        # Reviewed an hour later than the premarket would have: a horizon that ended this morning (a release) has passed
        # by then, and only a print taken by an earlier edition can stand for it, never this run's later one.
        return "not_comparable"
    if any(status == "changed" for status in statuses):
        return "assessable"
    return "not_comparable"


# --- the standing read (flag `depth_fields`; docs/analytical-depth-schema.md) ----------------------------

def depth_enabled():
    """Whether the standing read exists for the analyst. Admission is the one gate: `admit_prior_state` copies a stored
    read into the prior only when the flag is on, and every later use (the request's `prior_state`, the citable
    identities, the carried state) reads the prior. So with the flag off a stored read is invisible to the analyst and
    to every state written afterwards: the next request equals the request built from the same bundle with the read
    stripped, and no later edition or refresh carries it. It is DROPPED at admission, not migrated or rewritten: the
    bundle's close pointer still holds it, dormant, until the next close writes a new handoff (a close accepted with
    the flag off carries none). Turning the flag on again before that close would admit it again; after it, a new
    read starts. Rewriting stored bundles on rollback was rejected: rollback must not need a data migration."""
    return experiments.analysis_enabled("depth_fields")


def depth_records(narrative):
    """The records of a narrative's `depth` object that quote evidence, each with an `evidence_ids` list."""
    depth = narrative["depth"]
    records = [depth["read"], depth["rival"], depth["expectation"], depth["breaks_if"], *depth["changed_since"],
               *depth["prior_calls"]]
    records += [dict(evidence_ids=[item["evidence_id"]], note=item["note"]) for item in depth["counterevidence"]]
    return records


def read_record(packet, narrative, prior, run_id, now, catalog):
    """The standing read an accepted edition carries into the next one, or None when it states none and no earlier
    read stands. The id of a read is stable while it is continued; its origin edition is the one that first stated it.
    An earlier read that this edition could not restate is kept, with this edition's `not_testable` assessment."""
    depth = narrative.get("depth")
    if not depth or not depth_enabled():
        return None
    read, calls = depth["read"], {c["carried_id"]: c for c in depth["prior_calls"]}
    earlier = json.loads(json.dumps(prior.get("read"))) if prior.get("read") else None
    refs = [ref for ref in read["evidence_ids"] if ":" not in ref]
    if not read["text"]:
        if earlier is None:
            return None
        earlier["assessments"].append(dict(status="not_testable", run_id=run_id, assessed_at=now.isoformat(),
                                           reason="this edition stated no read", origin="analyst"))
        return earlier
    call = calls.get(read["carried_id"]) or {}
    assessment = dict(status=read["status"], run_id=run_id, assessed_at=now.isoformat(),
                      reason=call.get("reason", ""), origin="analyst")
    texts = [read["text"], depth["breaks_if"]["condition"], depth["rival"]["text"]]
    ids = {ident for text in texts for ident in PLACEHOLDER.findall(text)}
    return dict(
        id=read["carried_id"] if earlier and read["carried_id"] == earlier["id"] else f"read-{run_id}",
        origin_run_id=earlier["origin_run_id"] if earlier and read["carried_id"] == earlier["id"] else run_id,
        first_observed_at=(earlier["first_observed_at"] if earlier and read["carried_id"] == earlier["id"]
                           else now.isoformat()),
        checkpoint=packet["run"]["checkpoint"], text=read["text"], status=read["status"], evidence_refs=refs,
        breaks_if=dict(condition=depth["breaks_if"]["condition"], horizon=depth["breaks_if"]["horizon"],
                       evidence_refs=[r for r in depth["breaks_if"]["evidence_ids"] if ":" not in r]),
        rival=dict(text=depth["rival"]["text"], favored_by=depth["rival"]["favored_by"]),
        counterevidence=[item["evidence_id"] for item in depth["counterevidence"]],
        expectation=dict(state=depth["expectation"]["state"], text=depth["expectation"]["text"],
                         evidence_refs=list(depth["expectation"]["evidence_ids"])),
        values={ident: {key: catalog[ident][key] for key in INTERPRETATION_FIELDS if key in catalog[ident]}
                for ident in sorted(ids) if ident in catalog},
        assessments=(earlier["assessments"] if earlier and read["carried_id"] == earlier["id"] else []) + [assessment])


def read_evaluability(read, prior, comparisons):
    """Can the carried read be judged on current evidence? The watch rule over the read's own evidence refs."""
    return evaluability(dict(evidence_refs=read.get("evidence_refs", []), lifecycle="active"), prior, comparisons)


# --- the analyst's view --------------------------------------------------------------------------

COMPARISON_FIELDS = ("id", "anchor", "topic", "metric", "unit", "status", "prior_ref", "current_ref",
                     "prior_value", "current_value", "delta", "prior_observed_at", "current_observed_at")


def _citable_idents(prior, comparisons):
    """Prior identities a light edition may cite: carried-record dependencies and changed measurements."""
    idents = set()
    for record in [*prior["watches"], *prior["relationships"], *([prior["read"]] if prior.get("read") else [])]:
        idents |= set(record.get("evidence_refs", []))
    idents |= {c["prior_ref"].split(":", 1)[1] for c in comparisons if c["status"] == "changed"}
    idents |= {ref.split(":", 1)[1] for watch in prior["watches"]
               for ref in [*horizon_refs(watch, prior), *comparator_refs(watch, prior)]}
    return idents


def continuity_context(prior, comparisons, profile=None, dated=None):
    """Prior state as bounded hypotheses plus deterministic comparisons, separately namespaced.

    A "changed" (light) profile keeps every comparison's identity and status but supplies the full
    record only for `changed` comparisons, the only ones a narrative may interpret, and supplies prior
    snapshots only for identities a carried record or a changed comparison depends on. Evaluability
    is computed from the complete comparison list before that projection. Rich profiles are unchanged.

    `dated` is the supplied evidence (`{id: row}`) when the analyst is to be told which daily rows a verdict on each
    expired watch may cite (`synthesize.rows_to_name`), else None and the context is what it was.
    """
    if prior["status"] != "available":
        return dict(prior_state=dict(status="cold_start", reason=prior["reason"]), comparisons=[])
    # A "changed" context, or a full catalog with "changed" comparisons (the opening profile, W43 S2e), bounds the
    # continuity records the same way: only `changed` comparisons carry values.
    bounded = bool(profile and (profile.get("context") == "changed" or profile.get("comparisons") == "changed"))
    citable = _citable_idents(prior, comparisons) if bounded else None
    changed_refs = {c["prior_ref"] for c in comparisons if c["status"] == "changed"}
    observed = set()
    watches = []
    deciding, relative, measured = set(), False, False
    for watch in prior["watches"]:
        record = dict(id=watch["id"], lifecycle=watch["lifecycle"],
                      evaluability=evaluability(watch, prior, comparisons),
                      hypothesis=watch["hypothesis"], confirmation=watch["confirmation"],
                      contradiction=watch["contradiction"], horizon=watch["horizon"],
                      evidence_refs=watch["evidence_refs"], origin_run_id=watch["origin_run_id"],
                      latest_assessment=watch["assessments"][-1]["status"])
        decided_by = horizon_refs(watch, prior)
        if decided_by:
            # Present only when the horizon's own prints decide the watch, so other contexts are unchanged.
            record["horizon_refs"] = decided_by
            deciding |= set(decided_by)
            compared_with = comparator_refs(watch, prior)
            if compared_with:
                # Present only when the watch's tests name an instrument it does not cite.
                record["comparator_refs"] = compared_with
                deciding |= set(compared_with)
                relative = True
            if by_day := session_rows(watch, dated or {}):
                record["session_rows"] = by_day
                measured = True
        if watch.get("values"):
            # The numbers the criteria quote, as the author saw them, with the identity that labels them;
            # they are not current evidence.
            record["values"] = {ident: {key: row[key] for key in ("topic", "metric", "frequency", "value", "unit",
                                                                 "observed_at") if key in row}
                                for ident, row in watch["values"].items()}
        if watch["id"] in prior.get("payout_marks", {}):
            record["payout_decides"] = prior["payout_marks"][watch["id"]]  # `payouts.watch_marks`
        watches.append(record)
    relationships = [dict(id=r["id"], instruments=r["instruments"], statement=r["statement"],
                          latest_assessment=r["assessments"][-1]["status"]) for r in prior["relationships"]]
    snapshots = []
    for anchor, rows in prior["snapshots"].items():
        for ident, row in rows.items():
            if citable is not None:
                # Anchors are visited in order; a later anchor's identical observation adds nothing
                # unless it is the prior side of a changed comparison, which stays citable.
                observation = (ident, row["value"], row["observed_at"])
                ref = f"{anchor}:{ident}"
                if ident not in citable or (observation in observed and ref not in changed_refs
                                            and ref not in deciding):
                    continue
                observed.add(observation)
            snapshots.append(dict(ref=f"{anchor}:{ident}", topic=row["topic"], metric=row["metric"],
                                  value=row["value"], unit=row["unit"], observed_at=row["observed_at"]))
    prior_state = {"status": "available", "class": "INTERPRETATION", "note": (
        "Prior relationships, watches, and character are earlier analyst hypotheses, not evidence. "
        "Describe current conditions from current evidence first; cite prior refs only in changes, "
        "relationships, and watch_updates."), "anchors": prior["anchors"], "watches": watches,
        "relationships": relationships, "closing_character": prior["closing_character"], "snapshots": snapshots}
    if prior.get("read"):
        # Present only when an earlier edition stated a read (flag `depth_fields`), so other contexts are unchanged.
        read = prior["read"]
        prior_state["read"] = dict(
            id=read["id"], origin_run_id=read["origin_run_id"], checkpoint=read["checkpoint"], text=read["text"],
            status=read["status"], evaluability=read_evaluability(read, prior, comparisons),
            evidence_refs=read["evidence_refs"], breaks_if=read["breaks_if"], rival=read["rival"],
            latest_assessment=read["assessments"][-1]["status"],
            **({"values": {ident: {key: row[key] for key in ("topic", "metric", "frequency", "value", "unit",
                                                             "observed_at") if key in row}
                           for ident, row in read["values"].items()}} if read.get("values") else {}))
        prior_state["note"] += (" `read` is the earlier standing read: an analyst interpretation to judge in "
                                "`depth.prior_calls`, never evidence.")
    if deciding:
        prior_state["note"] += (
            " An expired watch with horizon_refs is judged on those snapshots, the last regular-session prints at "
            "its horizon, never on later prints from another session; a verdict cites only them.")
    if relative:
        prior_state["note"] += (" It may also cite its comparator_refs, the same prints for the instruments its test "
                                "names, beside a horizon ref.")
    if measured:
        prior_state["note"] += (" It may also cite its session_rows, this edition's daily rows dated the horizon's own "
                                "session that measure its test, beside a horizon ref; no other current row.")
    if prior.get("reason"):
        prior_state["limitation"] = prior["reason"]
    if not bounded:
        return dict(prior_state=prior_state,
                    comparisons=[{key: c[key] for key in COMPARISON_FIELDS} for c in comparisons])
    compact = [{key: c[key] for key in COMPARISON_FIELDS} if c["status"] == "changed"
               else dict(id=c["id"], status=c["status"]) for c in comparisons]
    counts = {}
    for c in comparisons:
        counts[c["status"]] = counts.get(c["status"], 0) + 1
    summary = dict(mode="changed", counts=counts, note=(
        "Only changed comparisons carry values; the others are listed by id and status because "
        "they cannot be interpreted as changes. Prior snapshots cover carried-record dependencies "
        "and changed measurements only, once per distinct observation."))
    return dict(prior_state=prior_state, comparisons=compact, comparison_summary=summary)


def prior_values(context):
    """Values for numeric placeholders that cite prior snapshots, keyed by namespaced ref."""
    prior = (context or {}).get("prior_state", {})
    return {row["ref"]: row for row in prior.get("snapshots", [])}


# --- validation of the analyst's continuity records ------------------------------------------

# An acceptance rule (`analyst.repairs`, off unless listed). 2026-12-04 PREMARKET: both price feeds were down, and
# "No current GDX or GLD prints are available to test it", a true sentence, cost the paid analysis. The rule does not
# check the sentence: an untrue "unresolved" about the absent instrument passes too. That is harmless only while no
# surface prints an unresolved relationship (the page and its Markdown list verdicts only, and continuity keeps the
# carried statement); a surface that does must check it first.
UNTESTABLE_RELATIONSHIP = "untestable-relationship.v1"


def validate_state(narrative, context, shown, topics, rules=(), dated=None):
    """Carried IDs, allowed transitions, evaluability, and prior-ref namespacing.

    With `UNTESTABLE_RELATIONSHIP` in `rules`, a carried relationship left `unresolved` may name the carried record's
    own instruments although this edition has no row for them. Any other verdict still needs the rows.

    `dated` is the supplied evidence (`{id: row}`) when the rule `horizon-daily-row.v1` is enabled, else None: a verdict
    decided at its horizon may then also cite its `session_rows`, always beside a horizon print. The print stays
    required: it is what made the watch assessable, and it shows from a second source that the session was seen."""
    prior = (context or {}).get("prior_state", {"status": "cold_start"})
    available = prior.get("status") == "available"
    carried_watches = {w["id"]: w for w in prior.get("watches", [])} if available else {}
    carried_relationships = {r["id"]: r for r in prior.get("relationships", [])} if available else {}
    prior_refs = set(prior_values(context)) if available else set()
    comparisons = {c["id"]: c for c in (context or {}).get("comparisons", [])} if available else {}

    def check_refs(record, allow_prior, path):
        # The record and the reference are named: the analyst's own identifiers explain the rejection.
        for ref in record["evidence_ids"]:
            if ":" in ref:
                if not allow_prior or ref not in prior_refs:
                    raise ValueError(f"prior evidence reference not admitted for this record at {path}: {ref}")
            elif ref not in shown:
                raise ValueError(f"unknown, unavailable, or unsupplied evidence reference at {path}: {ref}")

    check_refs(narrative["character"], False, "character")
    seen = set()
    for index, update in enumerate(narrative["watch_updates"]):
        watch = carried_watches.get(update["carried_id"])
        if watch is None or update["carried_id"] in seen:
            raise ValueError("watch update names an unknown or repeated carried watch")
        seen.add(update["carried_id"])
        if watch["evaluability"] != "assessable" and update["assessment"] != "unresolved":
            raise ValueError("a watch without comparable current evidence can only be unresolved")
        check_refs(update, True, f"watch_updates[{index}]")
        if watch.get("horizon_refs"):
            # Decided at its horizon: a verdict rests on those prints, never on another session's alone.
            # Its horizon prints, plus only dated prior-day background (a daily snapshot); never a current print.
            cited = set(update["evidence_ids"])
            background = {ref for ref in cited if ":" in ref and "T" not in str(
                (prior_values(context).get(ref) or {}).get("observed_at") or "T")}
            required, beside = set(watch["horizon_refs"]), set(watch.get("comparator_refs", []))
            beside |= set(session_rows(watch, dated)) if dated else set()
            foreign = cited - required - beside - background
            if update["assessment"] != "unresolved" and (foreign or not cited & required):
                found = [f"not allowed {', '.join(sorted(foreign))}"] if foreign else []
                found.append(f"required one of {', '.join(watch['horizon_refs'])}")
                found += [f"also allowed {', '.join(sorted(beside))}"] if beside else []
                raise ValueError(f"a verdict on an expired watch must cite only its horizon prints at "
                                 f"watch_updates[{index}]: {'; '.join(found)}")
        elif not any(":" not in ref for ref in update["evidence_ids"]) and watch["evaluability"] == "assessable":
            raise ValueError("an assessed watch must cite current evidence")
    seen = set()
    for index, relationship in enumerate(narrative["relationships"]):
        carried = relationship["carried_id"]
        if carried is None and relationship["assessment"] != "new":
            raise ValueError("a new relationship must be assessed as new")
        if carried is not None and (carried not in carried_relationships or relationship["assessment"] == "new"):
            raise ValueError("relationship names an unknown carried record or restarts it as new")
        if carried is not None and carried in seen:  # as for watches: `edition_state` has one place for each record
            raise ValueError(f"repeated carried relationship at relationships[{index}]: {carried}")
        seen.add(carried)
        known = topics
        if UNTESTABLE_RELATIONSHIP in rules and carried is not None and relationship["assessment"] == "unresolved":
            known = topics | set(carried_relationships[carried]["instruments"])
        if not set(relationship["instruments"]) <= known:
            outside = sorted(set(relationship["instruments"]) - known)
            raise ValueError(f"relationship names an instrument outside the supplied evidence at "
                             f"relationships[{index}]: {', '.join(outside)}")
        check_refs(relationship, carried is not None, f"relationships[{index}]")
    seen = set()
    for index, change in enumerate(narrative["changes"]):
        comparison = comparisons.get(change["comparison_id"])
        if comparison is None or change["comparison_id"] in seen:
            raise ValueError("change names an unknown or repeated comparison")
        seen.add(change["comparison_id"])
        if comparison["status"] != "changed":
            raise ValueError("only a deterministic changed comparison can be interpreted as a change")
        # A move is a later entry whose value moved, whatever label the record carries.
        status, reason = _move(comparison.get("prior_observed_at"), comparison.get("current_observed_at"),
                               comparison.get("delta"))
        if status != "changed":
            raise ValueError(f"change names a comparison that is not a move: {reason}")
        # Bound to what the comparison measured: its own current and prior operands, nothing else admitted.
        foreign = set(change["evidence_ids"]) - {comparison.get("current_ref"), comparison.get("prior_ref")}
        if foreign:
            raise ValueError("change cites evidence outside its comparison: " + ", ".join(sorted(foreign)))
        check_refs(change, True, f"changes[{index}]")
    return narrative


# --- packaging ----------------------------------------------------------------------------------

def closing_data(packet):
    """What a post-close run actually has: completed prices, near-close prints, or older history."""
    session_date = packet["run"]["session"]["date"]
    daily = next((r for r in packet["derived"] if r["id"] == "SPY-daily" and r["status"] in USABLE), None)
    if daily and daily["observed_at"] == session_date and not packet.get("history_lag"):
        return dict(status="COMPLETED_SESSION", reason="completed-session daily bars admitted")
    prints = [r for r in packet["observations"] if r.get("frequency") == "intraday" and r["status"] in USABLE
              and _observation_date(r) == session_date]
    if prints:
        latest = max(r["observed_at"] for r in prints)
        return dict(status="PROVISIONAL_NEAR_CLOSE",
                    reason=f"timestamped session prints through {latest}; not an official closing bar")
    # Price history only: the Treasury curve's derived spreads say nothing about how the equity session ended.
    if any(row.get("metric") not in CURVE_METRICS for row in packet["derived"]):
        return dict(status="EARLIER_HISTORY_ONLY",
                    reason="only history through an earlier completed session; no observation from this session")
    return dict(status="NONE", reason="no usable price observations")


def data_status(packet):
    if packet["run"]["checkpoint"] == "CLOSE_1M":
        return closing_data(packet)
    if packet["coverage"].get("current_premarket"):
        return dict(status="INTRADAY_OBSERVATIONS", reason="timestamped current prints admitted")
    return dict(status="PRIOR_CLOSE_ONLY", reason="dated prior-close context only")


def admitted_rows(packet):
    """The analyst-legal valued rows (`model_packet` decides which), as originally recorded, so frozen values and
    snapshots keep their lineage (retrieval clock, formula, inputs) that the model projection drops."""
    full = evidence_catalog(packet)
    return {ident: full[ident] for ident, row in evidence_catalog(model_packet(packet)).items()
            if "value" in row and ident in full}


def _snapshot(row, run_id):
    return dict({key: row[key] for key in SNAPSHOT_FIELDS if key in row}, run_id=run_id)


def criterion_values(watch, catalog):
    """The rows a watch's criteria quote as `{{evidence-id}}`, at the values its author saw. They travel
    with the watch so a carried criterion never drifts when newer market data exists."""
    ids = set()
    for key in ("condition", "confirmation", "contradiction", "hypothesis"):
        ids |= set(PLACEHOLDER.findall(watch.get(key) or ""))
    return {ident: {key: catalog[ident][key] for key in INTERPRETATION_FIELDS if key in catalog[ident]}
            for ident in sorted(ids) if ident in catalog}


def _watch_record(watch, run_id, now, packet, catalog, ordinal):
    refs = [ref for ref in watch["evidence_ids"] if ":" not in ref]
    rows = [catalog[ref] for ref in refs if ref in catalog]
    return dict(id=f"watch-{run_id}-{ordinal}", version=1, supersedes=None, origin_run_id=run_id,
                first_observed_at=now.isoformat(), checkpoint=packet["run"]["checkpoint"],
                instruments=sorted({row["topic"] for row in rows}),
                metric_keys=sorted({row["identity"]["key"] for row in rows if row.get("identity")}),
                hypothesis=watch["condition"], confirmation=watch["confirmation"],
                contradiction=watch["contradiction"], values=criterion_values(watch, catalog),
                horizon=resolve_horizon(watch["horizon"], now, packet["events"], packet["run"]["checkpoint"]),
                evidence_refs=refs, lifecycle="active", evaluability="assessable", criteria_version=1,
                assessments=[dict(status="new", run_id=run_id, assessed_at=now.isoformat(),
                                  current_refs=refs, previous_refs=[], reason="", origin="analyst")])


def _first_analysis_kept(packet):
    """The packet's `first_analysis` for the state written from it; no key when there is none."""
    known = (packet.get("continuity") or {}).get("first_analysis")
    return dict(first_analysis=known) if known else {}


# On a carried record whose verdict was left out of an accepted analysis (`synthesize.CARRIED_VERDICT`): which run left
# it out and why, in fixed words. It keeps the record open, beyond `CARRY_LIMIT` and past its horizon, until the next
# analysis has had its turn; that analysis then ends it as any other, whatever it says and whether it says anything.
VERDICT_WITHHELD = "verdict_withheld"


def withheld_verdicts(repairs):
    """`{carried id: reason}` of the verdicts on carried records left out of this analysis, in our own words."""
    return {w["carried_id"]: w["reason"] for w in withheld_records(repairs) if w.get("carried_id")}


def hold_open(record, reason, run_id, now):
    """Say on a carried record that this edition's verdict on it was withheld; whether it stays open because of it.
    Once only: a verdict withheld a second time does not hold the record a second time."""
    again = record.pop(VERDICT_WITHHELD, None)
    if reason is None:
        return False
    record["assessments"].append(dict(status="unresolved", run_id=run_id, assessed_at=now.isoformat(), current_refs=[],
                                      previous_refs=[], origin="deterministic",
                                      reason=f"the analysis's verdict was withheld: {reason}"))
    if again:
        return False
    record[VERDICT_WITHHELD] = dict(run_id=run_id, reason=reason)
    return True


def within_limit(records):
    """The first `CARRY_LIMIT` of `records`, and after them any record held open for its withheld verdict."""
    return [r for place, r in enumerate(records) if place < CARRY_LIMIT or r.get(VERDICT_WITHHELD)]


def edition_state(packet, narrative, prior, comparisons, context_hash, narrative_hash, app_version, repairs=None):
    """Package one accepted edition. Model-authored records are labeled interpretation. `repairs` are the response's
    own: a carried record whose verdict was withheld is kept open (`hold_open`)."""
    withheld = withheld_verdicts(repairs)
    run = packet["run"]
    run_id = run["run_id"]
    now = timestamp(run["target_time"])
    catalog = admitted_rows(packet)
    # Carried watches: append this edition's assessment, refresh lifecycle/evaluability.
    updates = {u["carried_id"]: u for u in narrative["watch_updates"]}
    carried, retired = [], []
    for watch in prior.get("watches", []):
        record = json.loads(json.dumps(watch))
        record["evaluability"] = evaluability(record, prior, comparisons)
        if not record.get("values"):
            # A record written before criteria carried their values is frozen at this carry, the best
            # record available, so it stops drifting from here on.
            record["values"] = criterion_values(record, catalog)
        update = updates.get(record["id"])
        if update:
            record["assessments"].append(dict(
                status=update["assessment"], run_id=run_id, assessed_at=now.isoformat(),
                current_refs=[r for r in update["evidence_ids"] if ":" not in r],
                previous_refs=[r for r in update["evidence_ids"] if ":" in r],
                reason=update["reason"], origin="analyst"))
            if update["assessment"] == "reversed":
                record["lifecycle"] = "retired"
        held = hold_open(record, withheld.get(record["id"]), run_id, now)
        if record["lifecycle"] == "active" or held:
            carried.append(record)
        else:
            retired.append(record)
    new_watches = [_watch_record(w, run_id, now, packet, catalog, i + 1) for i, w in enumerate(narrative["watches"])]
    watches = (new_watches + sorted(carried, key=lambda w: w["first_observed_at"], reverse=True))
    kept = within_limit(watches)
    for overflow in [w for w in watches if w not in kept]:
        overflow = dict(overflow, lifecycle="retired")
        overflow["assessments"].append(dict(status="unresolved", run_id=run_id, assessed_at=now.isoformat(),
                                            current_refs=[], previous_refs=[], origin="deterministic",
                                            reason="dropped: at most three watches are carried"))
        retired.append(overflow)
    watches = kept
    # Relationships: carried assessments appended, new ones assigned a code-owned ID.
    prior_relationships = {r["id"]: json.loads(json.dumps(r)) for r in prior.get("relationships", [])}
    relationships, new_ordinal = [], 0
    for proposal in narrative["relationships"]:
        assessment = dict(status=proposal["assessment"], run_id=run_id, assessed_at=now.isoformat(),
                          current_refs=[r for r in proposal["evidence_ids"] if ":" not in r],
                          previous_refs=[r for r in proposal["evidence_ids"] if ":" in r],
                          reason=proposal["reason"], origin="analyst")
        if proposal["carried_id"] is None:
            new_ordinal += 1
            relationships.append(dict(id=f"rel-{run_id}-{new_ordinal}", origin_run_id=run_id,
                                      first_observed_at=now.isoformat(), instruments=proposal["instruments"],
                                      statement=proposal["statement"],
                                      evidence_refs=assessment["current_refs"], assessments=[assessment]))
        else:
            record = prior_relationships.pop(proposal["carried_id"])
            record["assessments"].append(assessment)
            record.pop(VERDICT_WITHHELD, None)
            if proposal["assessment"] != "reversed":
                relationships.append(record)
    # A carried relationship the analysis says nothing about ends here; one whose verdict was withheld does not.
    relationships += [r for r in prior_relationships.values() if hold_open(r, withheld.get(r["id"]), run_id, now)]
    relationships = within_limit(relationships)
    # Snapshots: anchors, every dependency of carried/new records, and the character's evidence.
    wanted = {ident for ident, row in catalog.items() if row["topic"] in ANCHOR_INSTRUMENTS}
    for watch in watches:
        wanted |= set(watch["evidence_refs"])
        wanted |= named_prints(watch, catalog)
    for relationship in relationships:
        wanted |= set(relationship["evidence_refs"])
    wanted |= set(narrative["character"]["evidence_ids"])
    read = read_record(packet, narrative, prior, run_id, now, catalog)
    if read:
        wanted |= set(read["evidence_refs"])
    snapshots = {ident: _snapshot(catalog[ident], run_id) for ident in sorted(wanted) if ident in catalog}
    for watch in [*watches, *([read] if read else [])]:
        for ref in watch["evidence_refs"]:
            if ref not in snapshots:
                for anchor_rows in prior.get("snapshots", {}).values():
                    if ref in anchor_rows:
                        snapshots[ref] = anchor_rows[ref]
                        break
    state = dict(
        schema_version=CONTINUITY_SCHEMA, kind="edition_state",
        origin=dict(run_id=run_id, mode=run["mode"], checkpoint=run["checkpoint"],
                    session_date=run["session"]["date"], target_time=run["target_time"],
                    evidence_hash=digest(packet), context_hash=context_hash, narrative_hash=narrative_hash,
                    app_version=app_version, commissioning=bool(run.get("commissioning")),
                    experiment=bool(run.get("experiment"))),
        session=dict(date=run["session"]["date"], previous_session=run["session"]["previous_session"],
                     next_session=run["session"].get("next_session"), close=run["session"]["close"],
                     evidence_cutoff=run["target_time"]),
        observed=dict(data_status=data_status(packet), anchors=prior.get("anchors", {}),
                      continuity=prior["status"], continuity_reason=prior.get("reason", ""),
                      comparisons=comparisons, snapshots=snapshots, **_first_analysis_kept(packet),
                      **outcomes.kept(packet, new_watches)),
        assessment={"class": "INTERPRETATION", "origin": "analyst",
                    "character": dict(text=narrative["character"]["text"],
                                      label=narrative["banner"]["label"],
                                      evidence_refs=list(narrative["character"]["evidence_ids"])),
                    "relationships": relationships, "watches": watches, "retired": retired,
                    "changes": [dict(comparison_id=c["comparison_id"], text=c["text"],
                                     evidence_refs=list(c["evidence_ids"])) for c in narrative["changes"]]},
        next_events=[dict(id=e["id"], title=e["title"], scheduled_at=e["scheduled_at"],
                          session_date=e.get("session_date"))
                     for e in packet["events"] if e.get("session_relation") == "NEXT SESSION"],
    )
    if read:
        state["assessment"]["read"] = read  # absent unless the narrative holds depth: v2 states are unchanged
    return _hashed(state)


def session_handoff(state):
    """The close-designated state, derived from the same accepted state without another model call.

    A deterministic close carries the last accepted character forward (labeled with the checkpoint that
    interpreted it); without any same-session interpretation the handoff still carries the observed close.
    """
    if state["origin"]["checkpoint"] != "CLOSE_1M":
        return None, "not a post-close edition"
    closing = state["observed"]["data_status"]
    if closing["status"] not in {"COMPLETED_SESSION", "PROVISIONAL_NEAR_CLOSE"}:
        return None, f"closing character unavailable: {closing['reason']}"
    handoff = {key: value for key, value in state.items() if key != "content_hash"}
    handoff = json.loads(json.dumps(handoff))
    handoff["kind"] = "session_handoff"
    handoff["observed"]["closing_data"] = closing
    character = state["assessment"].get("character")
    handoff["assessment"]["closing_character"] = (
        dict(character, provisional=closing["status"] == "PROVISIONAL_NEAR_CLOSE") if character else None)
    return _hashed(handoff), ""


# --- frozen interpretation and deterministic refreshes -----------------------------------------

def cited_ids(narrative, attention=(), carried=()):
    """Every evidence reference the page will resolve: the narrative's cited IDs and numeric placeholders
    (the take's included), the selected triggers' rows, and the placeholders inside carried watches' criteria
    (written by an earlier analyst, rendered again beside this narrative)."""
    ids = set()
    records = [narrative["banner"], narrative["character"], *narrative["summary"], *narrative["watches"],
               *narrative.get("relationships", []), *narrative.get("watch_updates", []),
               *narrative.get("changes", [])]
    records += [p for section in narrative["sections"].values() for p in section]
    if narrative.get("take"):  # a narrative frozen under the v1 contract has no take
        records.append(narrative["take"])
    if narrative.get("depth"):  # only a v3 narrative has one
        records += depth_records(narrative)
    for record in records:
        ids |= set(record.get("evidence_ids", []))
        for value in record.values():
            if isinstance(value, str):
                ids |= set(PLACEHOLDER.findall(value))
    for item in attention:
        ids |= set(item.get("evidence_ids", []))
    for watch in carried:
        # A watch that carries its own creation-time values needs nothing frozen for them here; a legacy
        # watch without them is frozen at the values of this run, the best record available.
        if not watch.get("values"):
            for key in ("hypothesis", "confirmation", "contradiction"):
                ids |= set(PLACEHOLDER.findall(watch.get(key) or ""))
        ids |= set(watch.get("evidence_refs", []))
    return ids


# Why a record was withheld, in our words. The validator's own message can quote what the analyst wrote (an invented
# attention id, a cited reference), so only these openings are repeated; any other reason is stated in general.
WITHHELD_REASONS = (
    "SMALL observations cannot anchor a watch", "unknown attention trigger", "repeated attention trigger",
    "literal numeric claim in attention reason", "trade language in attention reason",
    "watch references unknown event horizon", "literal numeric claim or malformed evidence placeholder",
    "numeric placeholder not grounded in cited observation",
    "unknown, unavailable, or unsupplied evidence reference",
    "a verdict on an expired watch must cite only its horizon prints",
    "a verdict on an expired watch contradicts the daily row it cites",
    "a watch without comparable current evidence can only be unresolved",
    "an assessed watch must cite current evidence", "prior evidence reference not admitted for this record",
    "relationship names an instrument outside the supplied evidence")


def withheld_records(repairs):
    """What the page, the receipt and the audit say of each analyst record left out of an accepted analysis
    (`synthesize.withhold_records`): its place and why, never its text or a part of it. The full reason and the record
    stay in the run's own `repairs`. A verdict on something carried also names the carried record, by the id our own
    code gave it: the page must say which question lost its verdict."""
    def said(reason):
        return next((known for known in WITHHELD_REASONS if reason.startswith(known)),
                    "a rule of the evidence contract")
    return [dict(path=r["path"], reason=said(r["reason"]),
                 **({"carried_id": r["record"]["carried_id"]} if r.get("rule") == "carried-verdict.v1" else {}))
            for r in repairs or [] if "record" in r]


def interpretation_record(packet, narrative, context=None, app_version="", context_hash=None, origin=None,
                          repairs=None):
    """Freeze one accepted synthesis for the deterministic refreshes that follow it.

    The record holds the narrative, every row it cites at the values the analyst saw, the prior state it
    assessed, its resolved watch horizons, and its selected attention triggers. A refresh renders exactly
    this record under a later data clock; nothing in it is recomputed from newer evidence.
    `origin` overrides identity fields for a fictional replay only. `repairs` are the response's own: a withheld
    record is noted here (`withheld`, absent otherwise), so every page that carries this analysis says so.
    """
    run = packet["run"]
    now = timestamp(run["target_time"])
    context = context or {}
    prior = context.get("prior_state") or {"status": "cold_start", "reason": ""}
    values = dict(evidence_catalog(packet), **prior_values(context))
    selected = {item["id"] for item in narrative.get("attention", [])}
    attention = [dict(id=a["id"], symbol=a["symbol"], reason=a["reason"], date=a.get("date"),
                      evidence_ids=list(a["evidence_ids"]))
                 for a in packet.get("attention", []) if a["id"] in selected]
    ids = cited_ids(narrative, attention, prior.get("watches", []))
    evidence = {ident: {key: row[key] for key in INTERPRETATION_FIELDS if key in row}
                for ident, row in values.items() if ident in ids}
    counts = {}
    for comparison in context.get("comparisons", []):
        counts[comparison["status"]] = counts.get(comparison["status"], 0) + 1
    horizons = []
    for watch in narrative["watches"]:
        try:
            horizons.append(resolve_horizon(watch["horizon"], now, packet.get("events", []), run["checkpoint"]))
        except ValueError:
            horizons.append(dict(declared=watch["horizon"], phrase=watch["horizon"].replace("_", " ").title()))
    record = dict(
        schema_version=CONTINUITY_SCHEMA, kind="interpretation",
        origin=dict(run_id=run.get("run_id"), mode=run["mode"], checkpoint=run["checkpoint"],
                    session_date=run["session"]["date"], target_time=run["target_time"],
                    evidence_hash=digest(packet), context_hash=context_hash, narrative_hash=digest(narrative),
                    app_version=app_version, commissioning=bool(run.get("commissioning")),
                    experiment=bool(run.get("experiment"))),
        session=dict(date=run["session"]["date"], previous_session=run["session"]["previous_session"],
                     close=run["session"]["close"], evidence_cutoff=run["target_time"]),
        narrative=narrative, evidence=evidence,
        prior_state=dict(status=prior.get("status", "cold_start"), reason=prior.get("reason", ""),
                         anchors=prior.get("anchors", {}),
                         # Anchors accepted but never published (cli.unpublished_anchors): reader wording only, frozen
                         # here so every refresh under this interpretation says the same. Not in the analyst context.
                         unpublished=list(packet.get("continuity", {}).get("unpublished", [])),
                         # A carried watch keeps its question and the criteria that test it; a record frozen
                         # before the criteria were kept renders the question alone.
                         watches=[{key: watch[key] for key in ("id", "lifecycle", "evaluability", "hypothesis",
                                                               "confirmation", "contradiction", "horizon",
                                                               "evidence_refs", "values", "payout_decides")
                                   if key in watch}
                                  for watch in prior.get("watches", [])]),
        continuity=dict(comparisons=sum(counts.values()), changed=counts.get("changed", 0),
                        repeated=counts.get("no_new_observation", 0)),
        horizons=horizons, attention=attention,
        # The prints this analysis was written on, reduced to the measures `state.divergence` compares (additive,
        # deterministic, never shown to the analyst); a record frozen without it simply has no divergence check.
        market_state=market_snapshot(packet))
    if origin:
        record["origin"].update(origin)
    withheld = withheld_records(repairs)
    if withheld:
        # The record keeps the carried watches but not the relationships: the page needs the one it must name.
        stated = {r["id"]: r["statement"] for r in prior.get("relationships", [])
                  if not PLACEHOLDER.search(r["statement"])}
        record["withheld"] = [dict(w, statement=stated[w["carried_id"]]) if w.get("carried_id") in stated else w
                              for w in withheld]
    checks = verdict_check.findings(packet, narrative, context)
    if checks:  # absent otherwise (flag `verdict_check`)
        record["verdict_checks"] = checks
    return _hashed(record)


def carried_state(packet, prior, comparisons, interpretation, app_version=""):
    """Package a deterministic refresh: fresh observed state, the carried assessment unchanged.

    Watches keep their lifecycle as admitted (a passed horizon has expired, nothing is reassessed),
    relationships carry unchanged, and the character is the interpretation's, labeled with the checkpoint
    that produced it. Snapshots come from this run's evidence so the next comparison sees fresh values.
    """
    run = packet["run"]
    run_id = run["run_id"]
    catalog = admitted_rows(packet)
    watches = []
    for watch in prior.get("watches", []):
        record = json.loads(json.dumps(watch))
        record["evaluability"] = evaluability(record, prior, comparisons)
        if not record.get("values"):
            record["values"] = criterion_values(record, catalog)  # legacy record: freeze at this carry
        watches.append(record)
    watches = within_limit(watches)
    relationships = within_limit([json.loads(json.dumps(r)) for r in prior.get("relationships", [])])
    character, interpreted_by = None, None
    if interpretation is not None:
        narrative = interpretation["narrative"]
        interpreted_by = interpretation["origin"]["run_id"]
        character = dict(text=narrative["character"]["text"], label=narrative["banner"]["label"],
                         evidence_refs=list(narrative["character"]["evidence_ids"]),
                         interpreted_at=interpretation["origin"]["target_time"],
                         checkpoint=interpretation["origin"]["checkpoint"], run_id=interpreted_by)
    wanted = {ident for ident, row in catalog.items() if row["topic"] in ANCHOR_INSTRUMENTS}
    for watch in watches:
        wanted |= set(watch["evidence_refs"])
        wanted |= named_prints(watch, catalog)
    for relationship in relationships:
        wanted |= set(relationship["evidence_refs"])
    if character:
        wanted |= set(character["evidence_refs"])
    snapshots = {ident: _snapshot(catalog[ident], run_id) for ident in sorted(wanted) if ident in catalog}
    for watch in watches:
        for ref in watch["evidence_refs"]:
            if ref not in snapshots:
                for anchor_rows in prior.get("snapshots", {}).values():
                    if ref in anchor_rows:
                        snapshots[ref] = anchor_rows[ref]
                        break
    state = dict(
        schema_version=CONTINUITY_SCHEMA, kind="edition_state",
        origin=dict(run_id=run_id, mode=run["mode"], checkpoint=run["checkpoint"],
                    session_date=run["session"]["date"], target_time=run["target_time"],
                    evidence_hash=digest(packet), context_hash=None, narrative_hash=None,
                    app_version=app_version, commissioning=bool(run.get("commissioning")),
                    experiment=bool(run.get("experiment")), interpretation_run_id=interpreted_by),
        session=dict(date=run["session"]["date"], previous_session=run["session"]["previous_session"],
                     next_session=run["session"].get("next_session"), close=run["session"]["close"],
                     evidence_cutoff=run["target_time"]),
        observed=dict(data_status=data_status(packet), anchors=prior.get("anchors", {}),
                      continuity=prior["status"], continuity_reason=prior.get("reason", ""),
                      comparisons=comparisons, snapshots=snapshots,
                      # The last live market snapshot of this session (`state.live_snapshot`): this run's own when
                      # comparable, else the one an earlier refresh kept. Display evidence only; never compared as
                      # continuity and never shown to the analyst.
                      market_state=live_snapshot(market_snapshot(packet), prior.get("market_state"),
                                                 (interpretation or {}).get("market_state")),
                      **_first_analysis_kept(packet), **outcomes.kept(packet)),
        assessment={"class": "INTERPRETATION", "origin": "carried", "interpretation_run_id": interpreted_by,
                    "character": character, "relationships": relationships, "watches": watches,
                    "retired": [], "changes": []},
        next_events=[dict(id=e["id"], title=e["title"], scheduled_at=e["scheduled_at"],
                          session_date=e.get("session_date"))
                     for e in packet["events"] if e.get("session_relation") == "NEXT SESSION"],
    )
    if prior.get("read"):
        state["assessment"]["read"] = json.loads(json.dumps(prior["read"]))  # carried unchanged, nothing reassessed
        for ref in state["assessment"]["read"]["evidence_refs"]:
            if ref not in snapshots:
                for anchor_rows in prior.get("snapshots", {}).values():
                    if ref in anchor_rows:
                        snapshots[ref] = anchor_rows[ref]
                        break
    return _hashed(state)

