"""Daily receipt audit: did every checkpoint the exchange calendar expected today leave a receipt?

A checkpoint whose wake never started (a Cloudflare cron that did not fire, a dispatch GitHub refused) leaves no run,
so no failed run and no failure email. This audit runs on GitHub's own schedule, independent of Cloudflare, after the
session's close: it lists this repository's receipt artifacts (`market-brief-receipt-<session>-<checkpoint>-<run>`)
and fails when an expected checkpoint has none, so GitHub's existing failure email reports it. It is read-only:
no collection, model call, publication, replay or recovery. A run that started and failed already emails; its
receipt still counts here, because the exit code answers only whether the wake happened.

A third verdict (MI-BRIEF-RELIABILITY-01) judges the required data sources from the receipts' own `sources` records: a
source unavailable or degraded at the last SOURCE_RUN or more consecutive checkpoints fails the audit with its own exit
code (3), so a successful workflow cannot conceal a source that stays down.

A further verdict (MI-ARCHIVE-PRODUCTION-01) exists only once the private archive push is switched on: a checkpoint
whose receipt records a failed or timed-out push (the step never fails its run) fails the audit with exit code 6.
Its precedence is the lowest of these failure codes (1 missed wake, 5 silent publication, 4 synthesis or alarm, 3
source, 6 archive; only the incomplete session, 7, and the end of the payout dates, 8, rank below it), and no verdict
hides another: every verdict line is always reported. Two archive findings are report-only and never change an exit
code (MI-CONVERGENCE-05 WP1): `ARCHIVE WRITE /` (a v2 run-archive write that failed and left the run folder a v1
archive) and, inside the `ARCHIVE /` line, the sweep's quarantined and accepted-without-digest artifacts.

A last verdict (MI-FOUNDATION-02 DB-02) counts the session as N of M checkpoints complete and names every shortfall: a
page not published by a successful run (including one committed but superseded before deployment, and a close
recorded without a page), a PREMARKET or OPEN_30M analysis not accepted (a data-only or degraded page is a page, not an
analysis), a run whose evidence was not retained, a regular-hours checkpoint that did not collect a valid current SPY
and QQQ print, and a delivery the receipt records as failed. Any shortfall fails the audit with exit code 7, below
every other code, and the `SESSION /` line is reported in every case. Delivery to a reader is not checked here: a
receipt records the Pages deployment only.

The benchmark fact (MI-FOUNDATION-02-R1) is judged by the audit from the facts the receipt's versioned record states,
never from a flag its writer set: a print counts only with a usable status (AVAILABLE, DELAYED, or PROVISIONAL near
the close; never BACKGROUND or STALE), a finite value, a source time and a receipt time in that order, a source time on
the session date and inside its regular session. PREMARKET is exempt: the feed has no trade before the open. It is
evidence collected at the checkpoint, not proof that the page displayed it. From the first receipt that declares the
record's version (`receipts.BENCHMARK_DECLARATION`, in this session or the previous session's analyst receipts), a
regular-hours page whose receipt has no record, a null one, an unreadable one or one of another version is a shortfall.
A session with no declaring receipt is legacy: its benchmark fact is unknown, which is neither complete nor failed. A
`LEGACY SESSION /` headline says so, the session's completeness is "not established", pages, analyses and retained
runs are still counted and judged on their own, and the unknown alone does not change the exit code (see `audit`).

A warning that is not about the session (MI-CHRISTMAS-03): the payout dates kept in `config/ex_dates.json` run out, and
after the last covered day a missing payout note on a page says nothing. From PAYOUT_NOTICE sessions before that day
until the next schedule is entered, every audit adds a `PAYOUT DATES /` line (`payout_dates_line`). It never decides the
exit code: a session with nine good pages passes. On the first session of each week the command also hands the line to
the workflow (`upkeep_due`), whose second job, named as no fault of the session, fails and so sends the existing email
(MI-CHRISTMAS-04; before, only the audit of the last covered session failed, with exit code 8).

Two paths answer exit 0 without auditing completeness, and say `NOT AUDITED` (MI-FOUNDATION-02 review B6): a session
audited before its close plus grace, and a call without a payload reader (`gh_bytes`, a library path; the CLI supplies
it). Their exit code stays 0, as tests pin it: anything that reads exit 0 must also read the first line.

Beside that answer it reports each found checkpoint's stage health (WP-MB-RECOVERY-01): collection, synthesis,
page, evidence and continuity, read from the receipt payload inside the artifact. The artifact's existence is never
publication health, and a page counts as published only when its run also concluded `success`; a data-only page
(current observations, no analysis) is counted apart from accepted analysis.
"""

import io
import json
import math
import re
import zipfile
from datetime import date, datetime, timedelta, timezone

import exchange_calendars as xcals

from . import ex_dates, payout_coverage
from .continuity import WORKFLOW_PATH, own_repository_run
from .evidence import timestamp
from .receipts import BENCHMARK_DECLARATION, BENCHMARK_RECORD_VERSION, RECEIPT_SCHEMA
from .schedule import CHECKPOINTS, ET, checkpoint_session, tolerance_minutes

RECEIPT_NAME = re.compile(r"^market-brief-receipt-(\d{4}-\d{2}-\d{2})-([A-Z0-9_]+)-(\d+)$")
# How long after the session's CLOSE_1M the audit waits before a missing receipt counts: the close run, its receipt
# upload and a liveness retry all finish well inside it. The workflow's cron sits hours later still.
GRACE = timedelta(minutes=60)
# A receipt counts for its checkpoint only when its run was created inside that checkpoint's wake window: from a few
# minutes before the scheduled minute to the scheduler's own due tolerance plus queueing slack. A manual run at another
# time (a weekend test, a morning rerun of the close) proves nothing about the wake and never hides a missed one.
EARLY_SLACK = timedelta(minutes=5)
QUEUE_SLACK = timedelta(minutes=15)
# Sessions searched back for the latest one that has closed (a delayed schedule still audits it).
LOOKBACK_DAYS = 7
MAX_PAGES = 10
# A receipt is a few kilobytes; anything far larger is not one.
MAX_RECEIPT_BYTES = 1_000_000
# A required source that is unavailable or degraded at this many consecutive latest checkpoints of the session is
# failing (a day has six to nine checkpoints, so three in a row is no blip). Exit code for that verdict.
SOURCE_RUN = 3
SOURCE_FAILURE = 3
SOURCE_STATUSES = ("AVAILABLE", "DEGRADED", "UNAVAILABLE")
# MI-BRIEF-HARDENING-03. Two consecutive synthesis opportunities (PREMARKET and OPEN_30M, the only checkpoints that ask
# the analyst, counted across session boundaries) that did not yield an accepted analysis are a sustained failure,
# and so is any receipt carrying an operational alarm (a spent allowance, a refused credential): exit code 4. Hourly
# deterministic refreshes are not opportunities and neither count nor reset the run.
SYNTHESIS_RUN = 2
SYNTHESIS_FAILURE = 4
SYNTHESIS_CHECKPOINTS = ("PREMARKET", "OPEN_30M")
# A run that concluded success and left no page it can vouch for (exit code 5), apart from the outcomes that are not a
# failure to publish: a close recorded without a page by design, and a page not deployed because main already holds a
# newer one (a delayed run never overwrites it).
SILENT_FAILURE = 5
NO_PAGE_BY_DESIGN = ("recorded_without_page", "not_deployed")
# Further receipts of one checkpoint's wake window that are read when the first is a duplicate dispatch that did no
# work (a SKIP), so a late duplicate never hides the run that published.
MAX_ALTERNATES = 2
# A checkpoint's private-archive push failed while every wake was observed and nothing above is failing
# (MI-ARCHIVE-PRODUCTION-01). Only reachable once the archive is switched on (MB_ARCHIVE_PUSH): no receipt carries an
# archive record before that. The candidate was written on a main where 4 was free; on this line 4 and 5 are the
# synthesis and silent-publication verdicts, so the archive verdict takes the next code and the lowest precedence.
ARCHIVE_FAILURE = 6
# MI-FOUNDATION-02 DB-02. A session below complete fails the audit with its own code and the lowest precedence, after
# every verdict above: every receipt observed, yet some checkpoint lacks a published page, an accepted analysis (the
# two synthesis checkpoints), a retained run, a current SPY and QQQ print (regular-hours pages), or records a failed
# delivery. Before it, 8 of 9 pages from a red run, a rejected OPEN_30M or PREMARKET with a page, and a page superseded
# before deployment all exited 0.
INCOMPLETE_SESSION = 7
# The payout dates of `config/ex_dates.json` run out: said from this many sessions before the last covered one
# (`payout_dates_line`). Three weeks: State Street and VanEck wrote their 2026 files anew on Dec 9 2026, and no 2027
# schedule was out on Dec 22.
PAYOUT_NOTICE = 15
# MI-CHRISTMAS-04. A token GitHub gave an end (docs/credentials.md): said once when the end comes within the notice, and
# by every audit of the last week. The lowest code; it fails no session. 8 was the end of the payout dates, which the
# workflow's `upkeep` job now says (`upkeep_due`); it is not used again.
CREDENTIAL_EXPIRY = 9
CREDENTIAL_NOTICE_DAYS = 14
CREDENTIAL_LAST_DAYS = 7
CREDENTIAL_COST = {"GH_DISPATCH_TOKEN": "after it every scheduled edition stops",
                   "MB_ARCHIVE_TOKEN": "after it no run reaches the private archive"}
# The premarket run has no current ETF print on this feed (no IEX trade yet: 2026-12-17 shows SPY absent and QQQ
# STALE at 09:02 ET), so it is never short of a benchmark; every later checkpoint is a regular-hours page.
BENCHMARK_EXEMPT = ("PREMARKET",)
BENCHMARKS = ("SPY", "QQQ")
# The statuses under which a collected benchmark print can count (MI-FOUNDATION-02-R1, review B7): a live or delayed
# regular-session trade, or the provisional print from the final minutes before the close. Never BACKGROUND (a daily
# value), STALE, UNAVAILABLE or anything else, though the evidence module admits BACKGROUND as usable for other rows.
BENCHMARK_STATUSES = ("AVAILABLE", "DELAYED", "PROVISIONAL")
BENCHMARK_NOTE = "collected at the checkpoint, not proof that the page displayed them"
# Receipt `delivery` values that record a failed delivery. No writer records one today: the receipt writes `pending`
# after a successful Pages deployment and `none` otherwise, and what a reader received is checked elsewhere
# (AB-INCIDENT-01). A Pages deployment that failed is the receipt's own record of a failed delivery attempt.
DELIVERY_FAILED = ("failed",)
DELIVERY_NOTE = ("delivery not checked by this audit (receipts record the Pages deployment only; what a reader "
                 "received is checked elsewhere)")


def expected_checkpoints(session_date):
    """The calendar's checkpoint infos on `session_date` (holidays: none; early closes: no late hourlies) and the
    session's CLOSE_1M time, or ([], None) when it is not a session."""
    cal = xcals.get_calendar("XNYS")
    if not cal.is_session(session_date):
        return [], None
    probe = datetime.fromisoformat(f"{session_date}T12:00:00").replace(tzinfo=ET)
    infos = [checkpoint_session(probe, checkpoint) for checkpoint in CHECKPOINTS]
    close = next(info["scheduled_at"] for info in infos if info["checkpoint"] == "CLOSE_1M")
    return [info for info in infos if info["applicable"]], datetime.fromisoformat(close)


def audit_target(now):
    """The most recent session whose CLOSE_1M plus GRACE has passed, or (None, reason). A run on a holiday re-audits
    the session before it; a schedule GitHub delayed (even past midnight) still audits the session that closed. A run
    GitHub drops entirely is not caught up: the next run audits its own session."""
    cal = xcals.get_calendar("XNYS")
    day = now.astimezone(ET).date()
    for back in range(LOOKBACK_DAYS + 1):
        candidate = (day - timedelta(days=back)).isoformat()
        if not cal.is_session(candidate):
            continue
        _, close = expected_checkpoints(candidate)
        if now >= close + GRACE:
            return candidate, None
    return None, f"no session closed in the {LOOKBACK_DAYS} days before {day.isoformat()}"


def wake_window(info):
    scheduled = datetime.fromisoformat(info["scheduled_at"])
    return (scheduled - EARLY_SLACK,
            scheduled + timedelta(minutes=tolerance_minutes(info["checkpoint"])) + QUEUE_SLACK)


def found_receipts(artifacts, run_lookup, session_date, infos, branch="main", workflow_path=WORKFLOW_PATH,
                   kept=None, alternates=None):
    """(found, outside): checkpoint -> run id for this session's receipts whose run is this repository's own completed
    run of the expected workflow on `branch`, created inside the checkpoint's wake window; `outside` lists the
    otherwise valid receipts from runs created at another time (reported, never counted). `kept`, when given, is
    filled with checkpoint -> (artifact, run details) for each counted receipt, for `receipt_health`. `alternates`,
    when given, is filled with checkpoint -> up to MAX_ALTERNATES further `(artifact, run details)` of the same wake
    window (older duplicates), read only when the counted receipt is a SKIP.

    The artifact name alone proves nothing. Any conclusion counts: a run that failed already sent its own email, and a
    cancelled one (a stall the liveness Worker cleared) still ran its always() receipt step; the question here is
    only whether the wake happened."""
    windows = {info["checkpoint"]: wake_window(info) for info in infos}
    found, outside = {}, {}
    for artifact in artifacts:
        if not isinstance(artifact, dict) or artifact.get("expired"):
            continue
        match = RECEIPT_NAME.match(str(artifact.get("name", "")))
        run = artifact.get("workflow_run")
        if not match or match.group(1) != session_date or match.group(2) not in windows:
            continue
        if not isinstance(run, dict) or run.get("head_branch") != branch or str(run.get("id")) != match.group(3):
            continue
        checkpoint = match.group(2)
        if checkpoint in found and (alternates is None or len(alternates.get(checkpoint, ())) >= MAX_ALTERNATES):
            continue
        details = run_lookup(run["id"])
        if not isinstance(details, dict) or details.get("status") != "completed" \
                or details.get("path") != workflow_path or not own_repository_run(details):
            continue
        # Created (dispatched) or started inside the window: a wake queued behind an earlier run decides its
        # checkpoint when it starts, so its start time is the one that matches.
        times = []
        for key in ("created_at", "run_started_at"):
            try:
                when = datetime.fromisoformat(str(details.get(key)).replace("Z", "+00:00"))
            except ValueError:
                continue  # an absent time proves nothing
            if when.tzinfo is not None:
                times.append(when)
        start, end = windows[checkpoint]
        if any(start <= when <= end for when in times):
            if checkpoint in found:
                alternates.setdefault(checkpoint, []).append((artifact, details))
                continue
            found[checkpoint] = run["id"]
            outside.pop(checkpoint, None)
            if kept is not None:
                kept[checkpoint] = (artifact, details)
        elif checkpoint in found:
            continue
        else:
            outside.setdefault(checkpoint, []).append(run["id"])
    return found, outside


def receipt_payload(archive, session_date, checkpoint, run_id):
    """The one receipt JSON inside a downloaded receipt artifact (a zip), or None when it is not exactly this
    checkpoint's receipt from this run. Never raises on content: a malformed payload proves nothing."""
    try:
        if not isinstance(archive, (bytes, bytearray)) or len(archive) > MAX_RECEIPT_BYTES:
            return None
        with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
            members = [m for m in bundle.infolist() if not m.is_dir()]
            if len(members) != 1 or members[0].file_size > MAX_RECEIPT_BYTES:
                return None
            value = json.loads(bundle.read(members[0]))
    except (zipfile.BadZipFile, ValueError, OSError, KeyError, RuntimeError):
        return None
    if (not isinstance(value, dict) or value.get("schema_version") != RECEIPT_SCHEMA
            or value.get("session_date") != session_date or value.get("checkpoint") != checkpoint
            or str(value.get("run_id")) != str(run_id)):
        return None
    return value


def alarm_only_failure(receipt, conclusion):
    """Whether a red conclusion is the run's own final alarm step: the receipt records an alarm that asks to fail the
    run, and every stage that publishes (push, the freshness check, the Pages deployment) succeeded. The page was
    delivered; the run is red so the failure email is immediate."""
    alarm, steps = receipt.get("alarm"), receipt.get("steps")
    return (conclusion == "failure" and isinstance(alarm, dict) and alarm.get("fails_run") is True
            and isinstance(steps, dict) and all(steps.get(step) == "success" for step in ("publish", "current",
                                                                                           "deploy")))


def receipt_health(receipt, details):
    """One checkpoint's stage states, from its receipt payload and its workflow run (WP-MB-RECOVERY-01). Read-only.

    The receipt is the run's own claim. Publication counts only when the run also concluded `success`: a red run
    whose receipt claims a page and a deployment is reported as not published. A data-only page (observations only,
    no analysis) is published but never an accepted analysis; its synthesis stays rejected or not applicable."""
    if receipt is None:
        return "receipt payload unreadable; stage health unknown", None
    conclusion = (details or {}).get("conclusion")
    synthesis = receipt.get("synthesis")
    synthesis = (synthesis.get("status") if isinstance(synthesis, dict) else None) or (
        "not_applicable" if receipt.get("kind") in ("refresh", "close") else "not_run")
    synthesis = str({"rejected_degraded": "rejected"}.get(synthesis, synthesis)).replace("_", " ")
    claimed = receipt.get("page") in ("published", "published_data_only") and receipt.get("deployed") is True
    state = receipt.get("page") if claimed and (conclusion == "success" or alarm_only_failure(receipt, conclusion)) \
        else None
    if state:
        page = ("published (data only: current observations, no analysis)" if state == "published_data_only"
                else "published")
    elif claimed:
        page = f"not published (run concluded {conclusion or 'unknown'}; the receipt's page claim is not counted)"
    else:
        page = f"not published ({receipt.get('outcome') or 'unknown'})"
    evidence = receipt.get("evidence") or "unknown"
    continuity = receipt.get("continuity") or "unknown"
    withheld = withheld_text(receipt)
    if withheld:
        synthesis = f"{synthesis} ({records_withheld(withheld)}: {withheld})"
    return (f"collection {str(receipt.get('collection') or 'unknown').replace('_', ' ')} · synthesis "
            f"{synthesis} · page {page} · evidence {str(evidence).replace('_', ' ')} · "
            f"continuity {str(continuity).replace('_', ' ')}"), state


LISTED = "; "


def records_withheld(text):
    """How many records `withheld_text` lists, in words: the reasons are fixed and hold no separator of their own."""
    count = text.count(LISTED) + 1
    return "one record withheld" if count == 1 else f"{count} records withheld"


def withheld_text(receipt):
    """What an accepted analysis was published without, from its receipt ("watches[0], why"), or ""."""
    synthesis = receipt.get("synthesis") if isinstance(receipt, dict) else None
    listed = synthesis.get("withheld") if isinstance(synthesis, dict) else None
    return LISTED.join(f"{str(w.get('path'))[:40]}, {str(w.get('reason'))[:160]}"
                     for w in (listed if isinstance(listed, list) else []) if isinstance(w, dict))


def moment(value):
    """A timezone-aware time from an ISO string, or None."""
    try:
        return timestamp(value) if isinstance(value, str) else None
    except (ValueError, TypeError):
        return None


def print_problems(entry, bounds, receipt_at):
    """Plain reasons one recorded benchmark print is not a valid current print collected at the checkpoint, [] when it
    is one. `bounds` is `(session date, regular open, regular close)`; `receipt_at` the receipt's own time, or None."""
    if not isinstance(entry, dict):
        return ["not recorded"]
    session_date, opening, closing = bounds
    problems = []
    status = entry.get("status")
    if status not in BENCHMARK_STATUSES:
        problems.append(f"status {str(status)[:20]}" if status else "no status")
    value = entry.get("value")
    if type(value) not in (int, float) or not math.isfinite(value):
        problems.append("no finite value")
    observed, received = moment(entry.get("observed_at")), moment(entry.get("received_at"))
    if observed is None:
        problems.append("no source time")
    if received is None:
        problems.append("no receipt time")
    if observed and received and observed > received:
        problems.append("source time after receipt time")
    if received and receipt_at and received > receipt_at:
        problems.append("receipt time after the receipt was written")
    if observed:
        if observed.astimezone(ET).date().isoformat() != session_date:
            problems.append("source time not on the session date")
        elif not opening <= observed <= closing:
            problems.append("source time outside the regular session")
    return problems


def benchmark_fact(checkpoint, receipt, state, bounds, required):
    """`(fact, text, reasons)` for the benchmark prints the checkpoint collected: `ok`, `short` (with a plain reason for
    each shortfall), `unknown` (a legacy receipt: no record, and no receipt of the session declares the version; never
    present, never complete, never failed) or `exempt` (PREMARKET, or no page to judge).

    The audit judges each print from the record's own facts (`print_problems`); the writer's opinion is never read.
    Once `required` (a receipt declares the record's version), a missing, null, unreadable or other-version record is a
    shortfall. Each required symbol is judged separately (review B1, B2)."""
    exempt = checkpoint in BENCHMARK_EXEMPT or state is None
    record = receipt.get("benchmarks")
    if record is None:
        if exempt:
            return "exempt", "benchmarks not recorded", []
        if not required:
            return "unknown", "benchmarks UNKNOWN (legacy receipt, written before the benchmark record existed)", []
        return "short", "benchmarks not recorded", [
            f"benchmark record missing (required from record version {BENCHMARK_RECORD_VERSION} on)"]
    if not isinstance(record, dict) or record.get("error") or record.get("version") != BENCHMARK_RECORD_VERSION:
        cause = (f"a {type(record).__name__}, not a record" if not isinstance(record, dict)
                 else str(record.get("error"))[:40] if record.get("error")
                 else f"version {str(record.get('version'))[:10]}, not {BENCHMARK_RECORD_VERSION}")
        reason = f"benchmark record unreadable ({cause})"
        return ("exempt" if exempt else "short"), f"benchmarks unreadable ({cause})", [] if exempt else [reason]
    receipt_at = moment(receipt.get("receipt_at"))
    problems = {symbol: print_problems(record.get(symbol), bounds, receipt_at) for symbol in BENCHMARKS}
    shown = ", ".join(
        f"{symbol} " + (f"valid ({record[symbol]['status']})" if not problems[symbol]
                        else f"not valid ({', '.join(problems[symbol])})")
        for symbol in BENCHMARKS)
    if exempt:
        return "exempt", f"benchmarks collected: {shown}", []
    reasons = [f"no valid {symbol} print collected at the checkpoint ({', '.join(problems[symbol])})"
               for symbol in BENCHMARKS if problems[symbol]]
    return ("short" if reasons else "ok"), f"benchmarks collected: {shown}", reasons


def checkpoint_facts(checkpoint, receipt, details, state, bounds, required=False):
    """`(facts, shortfalls, detail)` for one checkpoint whose receipt was read: the four outcomes kept apart (page,
    analysis, retained run, delivery) and the benchmark prints, each `ok`, `short`, `unknown`, `exempt`,
    `not_applicable` or (delivery) `unchecked`; a plain reason for each shortfall; and the benchmark and delivery text
    for the checkpoint's line. A page is not an accepted analysis, and a deployment is not a delivery. `bounds` and
    `required` are `benchmark_fact`'s."""
    conclusion = (details or {}).get("conclusion") or "unknown"
    outcome = str(receipt.get("outcome") or "unknown")
    steps = receipt.get("steps") if isinstance(receipt.get("steps"), dict) else {}
    deploy_failed = outcome == "deploy_failed" or steps.get("deploy") in ("failure", "cancelled")
    facts, short = {}, []
    if state:
        facts["page"] = "ok"
    else:
        facts["page"] = "short"
        short.append({"not_deployed": "page committed but never deployed (a newer page was already live)",
                      "recorded_without_page": "no page (the close was recorded without one)",
                      "skipped": "no page (only a skipped duplicate run)"}.get(
            outcome, f"page not published ({outcome.replace('_', ' ')}, run concluded {conclusion})"))
    if checkpoint in SYNTHESIS_CHECKPOINTS:
        synthesis = receipt.get("synthesis")
        status = synthesis.get("status") if isinstance(synthesis, dict) else None
        if status == "accepted":
            facts["analysis"] = "ok"
        else:
            facts["analysis"] = "short"
            page = {"published_data_only": "the page is data only", "published_degraded":
                    "the page fell back to the refresh", "refused_stale_data": "collection refused stale prices"}.get(
                outcome, "no analysis on the page")
            short.append(f"analysis {'not run' if status in (None, 'not_run') else 'rejected'} ({page})")
    else:
        facts["analysis"] = "not_applicable"
    evidence = str(receipt.get("evidence") or "unknown")
    facts["run"] = "ok" if evidence == "preserved" else "short"
    if facts["run"] == "short":
        short.append(f"run not retained (evidence {evidence.replace('_', ' ')})")
    facts["benchmarks"], benchmark_text, benchmark_reasons = benchmark_fact(checkpoint, receipt, state, bounds,
                                                                            required)
    short.extend(benchmark_reasons)
    delivery = str(receipt.get("delivery") or "none")
    if deploy_failed or delivery in DELIVERY_FAILED:
        facts["delivery"] = "short"
        short.append("delivery failed (" + ("the Pages deployment failed" if deploy_failed
                                            else "recorded failed in the receipt") + ")")
    else:
        facts["delivery"] = "unchecked"
    detail = f"{benchmark_text} · delivery " + ("failed" if facts["delivery"] == "short" else
                                                f"not checked (receipt: {delivery[:20]})")
    return facts, short, detail


def session_verdict(session_date, expected, found, outside, facts, shortfalls):
    """`(headline or None, line)`: the session's completeness as N of M checkpoints and every shortfall, by checkpoint;
    the `INCOMPLETE SESSION /` headline exists only when there is a shortfall.

    `facts` maps each read checkpoint to its `checkpoint_facts`; `shortfalls` maps every checkpoint with any to its
    plain reasons (a missing or unreadable receipt included). Counts keep the four outcomes apart: pages published by a
    successful run, analyses accepted (PREMARKET and OPEN_30M only), runs whose evidence was retained, and delivery,
    which this audit does not check. A legacy benchmark fact is unknown: never present, never failed, and its
    checkpoint never counted complete; the session's completeness is then "not established".

    Returns `(headline, line, legacy headline or None)`."""
    total = len(expected)
    for checkpoint in expected:
        if checkpoint not in found:
            shortfalls.setdefault(checkpoint, []).insert(0, (
                "receipt only from a run outside its wake window" if checkpoint in outside else
                "no receipt from its wake") + " (page, analysis, run and delivery unknown)")
    clear = [checkpoint for checkpoint in expected if checkpoint in facts and not shortfalls.get(checkpoint)]
    # A legacy checkpoint with no other shortfall is not complete and not failed: its benchmark fact is unknown.
    unchecked = [checkpoint for checkpoint in clear if facts[checkpoint].get("benchmarks") == "unknown"]
    complete = [checkpoint for checkpoint in clear if checkpoint not in unchecked]
    complete_text = f"{len(complete)} of {total} checkpoints complete" + (
        f"; completeness not established for {len(unchecked)} more (no other shortfall, benchmark fact UNKNOWN: "
        "legacy receipts)" if unchecked else "")

    def count(fact):
        return sum(1 for checkpoint in expected if (facts.get(checkpoint) or {}).get(fact) == "ok")
    analyses = [checkpoint for checkpoint in expected if checkpoint in SYNTHESIS_CHECKPOINTS]
    # Every regular-hours page stays in the denominator; only a print the audit judged valid counts.
    pages = [c for c in expected if (facts.get(c) or {}).get("benchmarks") in ("ok", "short", "unknown")]
    unknown = [c for c in expected if (facts.get(c) or {}).get("benchmarks") == "unknown"]
    benchmarks = (f"valid current SPY and QQQ collected at {count('benchmarks')} of {len(pages)} regular-hours "
                  "checkpoints" if pages else "valid current SPY and QQQ: no regular-hours page to check")
    if unknown:
        benchmarks += (f"; UNKNOWN at {len(unknown)} (legacy receipt{'s' if len(unknown) != 1 else ''}, written "
                       "before the benchmark record existed: neither present nor absent)")
    failed_delivery = sum(1 for checkpoint in expected if (facts.get(checkpoint) or {}).get("delivery") == "short")
    parts = [complete_text,
             f"pages: {count('page')} of {total} published by a successful run",
             f"analyses: {count('analysis')} of {len(analyses)} accepted",
             f"runs: {count('run')} of {total} retained",
             f"benchmarks: {benchmarks} (premarket exempt; {BENCHMARK_NOTE})",
             (f"delivery: {failed_delivery} recorded failure{'s' if failed_delivery != 1 else ''}; otherwise "
              if failed_delivery else "") + DELIVERY_NOTE]
    listed = "; ".join(f"{checkpoint}: {', '.join(shortfalls[checkpoint])}" for checkpoint in expected
                       if shortfalls.get(checkpoint))
    if listed:
        parts.append("SHORTFALLS: " + listed)
    headline = (f"INCOMPLETE SESSION / {session_date} / {complete_text}: {listed}"
                if listed else None)
    legacy = (f"LEGACY SESSION / {session_date} / completeness not established: the benchmark fact is UNKNOWN at "
              f"{len(unknown)} regular-hours checkpoint{'s' if len(unknown) != 1 else ''} (receipts written before the "
              "benchmark record existed; unknown is neither complete nor failed); pages, analyses and retained runs "
              "are judged on their own; an exit 0 from this audit does not certify this session"
              if unknown else None)
    return headline, f"SESSION / {session_date} / " + " · ".join(parts), legacy


def source_verdict(session_date, expected, receipts):
    """`(failing, line)`: the session's required-source verdict from the receipts' own `sources` records.

    `receipts` maps checkpoint -> payload (or None when unreadable). A source is failing when its status is not
    AVAILABLE at the last SOURCE_RUN or more consecutive checkpoints that reported it; one that failed earlier and is
    AVAILABLE at its latest report is named as recovered. Only checkpoints that reported the source count: a
    checkpoint with no receipt payload, no `sources`, a malformed entry or an unknown status is skipped, never counted
    as available or as down. A flapping source that is never down three reports in a row is not failing. A receipt
    without `sources` (an older run, a run that collected nothing) reports nothing."""
    series = {}
    for checkpoint in expected:
        sources = (receipts.get(checkpoint) or {}).get("sources")
        if not isinstance(sources, dict):
            continue
        for ident, entry in sources.items():
            if isinstance(entry, dict) and entry.get("status") in SOURCE_STATUSES:
                series.setdefault(ident, []).append((checkpoint, entry))
    if not series:
        return {}, f"SOURCES / {session_date} / not reported by these receipts"
    failing, recovered, watch = {}, [], []
    for ident, entries in sorted(series.items()):
        run = 0
        for _, entry in reversed(entries):
            if entry["status"] == "AVAILABLE":
                break
            run += 1
        latest = entries[-1][1]
        if run >= SOURCE_RUN:
            reason = str(latest.get("reason") or "no reason recorded")
            through = latest.get("observed_through")
            names = [name for name, _ in entries[-run:]]
            failing[ident] = (f"{ident} ({latest['status']} at {run} consecutive reporting checkpoints, "
                              f"{names[0]} to {names[-1]}: {reason}; "
                              + (f"daily data through {through}" if through else "no daily observation from it") + ")")
        elif run:
            watch.append(f"{ident} ({latest['status']} at the last {run} reporting checkpoints, below the "
                         f"{SOURCE_RUN} that count as failing)")
        elif any(entry["status"] != "AVAILABLE" for _, entry in entries):
            recovered.append(ident)
    parts = []
    if failing:
        parts.append("FAILING: " + "; ".join(failing.values()))
    if recovered:
        parts.append("recovered: " + ", ".join(recovered) + " (not available earlier in the session, available at "
                     "the latest checkpoint)")
    if watch:
        parts.append("watch: " + "; ".join(watch))
    if not parts:
        parts.append(f"all {len(series)} required sources available at the latest checkpoint")
    return failing, f"SOURCES / {session_date} / " + " · ".join(parts)


def archive_states(expected, receipts):
    """checkpoint -> the private-archive push state its receipt records (`archived`, `not_eligible`,
    `sweep_incomplete`, `failed`, or whatever else the record names), for the checkpoints whose receipt has one."""
    records = {}
    for checkpoint in expected:
        record = (receipts.get(checkpoint) or {}).get("archive_push")
        if isinstance(record, dict):
            records[checkpoint] = str(record.get("state") or "failed")
    return records


def archive_sweeps(expected, receipts):
    """`(quarantined, unverified, names)` from the receipts' `archive_push.sweep` records: the distinct artifacts the
    sweep skipped after repeated failures (every later push names them again, so they are not summed), and the
    artifacts it accepted without a digest check (each is accepted once, so those are summed). Malformed records
    count as nothing."""
    totals, names = {"quarantined": 0, "unverified": 0}, []
    for checkpoint in expected:
        record = (receipts.get(checkpoint) or {}).get("archive_push")
        sweep = record.get("sweep") if isinstance(record, dict) else None
        if not isinstance(sweep, dict):
            continue
        for key in totals:
            value = sweep.get(key)
            if type(value) is int and value > 0:
                totals[key] = totals[key] + value if key == "unverified" else max(totals[key], value)
        listed = sweep.get("quarantined_artifacts")
        if isinstance(listed, list):
            names.extend(str(name) for name in listed if str(name) not in names)
    return max(totals["quarantined"], len(names)), totals["unverified"], names


def archive_custody(expected, receipts):
    """`(headline part or None, line part or None)` from the last receipt that compared GitHub's list with the archive
    (MI-CHRISTMAS-04; only the push at the close asks, and only when switched on)."""
    for checkpoint in reversed(expected):
        record = (receipts.get(checkpoint) or {}).get("archive_push")
        found = record.get("custody") if isinstance(record, dict) else None
        if not isinstance(found, dict):
            continue
        count, names = found.get("overdue"), found.get("names")
        if type(count) is not int or count < 0:
            return None, "GitHub's list could not be compared with the archive"
        if not count:
            return None, "nothing older than a day is missing from GitHub's list"
        first = [str(name) for name in names[:5]] if isinstance(names, list) else []
        said = (f"{count} artifact{'s' if count != 1 else ''} older than a day {'are' if count != 1 else 'is'} not in "
                f"the private archive; GitHub deletes the first on {str(found.get('first_expiry'))[:10]}"
                + (": " + ", ".join(first) + (" and others" if count > len(first) else "") if first else ""))
        return said, said
    return None, None


def archive_unrecorded(expected, receipts):
    """What to say when the archive's switch is lost (MI-CHRISTMAS-04), or None. The push step is then skipped, no
    receipt mentions the archive, and the comparison with GitHub's list, which that step makes, is never asked. The
    session's last readable receipt decides, so a switch lost during the day is heard the same evening. Asked only
    while the archive is watched: elsewhere a receipt without a record means that the archive is off on purpose."""
    read = [checkpoint for checkpoint in expected if isinstance(receipts.get(checkpoint), dict)]
    recorded = archive_states(expected, receipts)
    if not read or read[-1] in recorded:
        return None
    return ((f"no run after {[*recorded][-1]}" if recorded else "no run of this session")
            + " pushed to the private archive or tried to: MB_ARCHIVE_PUSH must be exactly `true`; GitHub deletes the "
            "first files 30 days after their run")


def archive_verdict(session_date, expected, receipts):
    """(failing checkpoints, report line or None) for the private-archive push (MI-ARCHIVE-PRODUCTION-01).

    The push step never fails its run, so a failed or timed-out push is a green workflow; each receipt records it
    (`archive_push`) and it is judged here. A checkpoint is failing when its push did not end `archived` or
    `not_eligible`: the run's files, or earlier runs' receipts and attempt records, are then not in the private
    archive and must be reconciled from the 30-day artifacts. No receipt with an archive record (the archive is off)
    gives no line at all, so the report is unchanged.

    Two findings are reported on the line and never fail it (MI-CONVERGENCE-05 WP1): earlier artifacts the sweep
    quarantined after repeated failures or on expiry before archiving (named: they are not a failed push, and the
    owner reconciles them by hand), and artifacts it accepted without a digest check because GitHub listed none
    (counted)."""
    records = archive_states(expected, receipts)
    if not records:
        return [], None
    failing = [checkpoint for checkpoint, state in records.items() if state not in ("archived", "not_eligible")]
    archived = sum(1 for state in records.values() if state == "archived")
    parts = [f"{archived} of {len(records)} recorded pushes archived their run",
             f"{sum(1 for state in records.values() if state == 'not_eligible')} not eligible (no page, not accepted)"]
    if failing:
        parts.append("FAILED: " + ", ".join(f"{checkpoint} ({records[checkpoint].replace('_', ' ')})"
                                              for checkpoint in failing)
                     + "; reconcile the private archive from the 30-day artifacts")
    quarantined, unverified, names = archive_sweeps(expected, receipts)
    if quarantined:
        parts.append(f"{quarantined} earlier artifact{'s' if quarantined != 1 else ''} quarantined by the sweep after "
                     "repeated failures or expiry (not a failed push; reconcile by hand)"
                     + (": " + ", ".join(names[:5]) + (" and others" if len(names) > 5 else "") if names else ""))
    if unverified:
        parts.append(f"{unverified} swept artifact{'s' if unverified != 1 else ''} accepted without a digest check "
                     "(GitHub listed none)")
    compared = archive_custody(expected, receipts)[1]
    if compared:
        parts.append(compared)
    return failing, f"ARCHIVE / {session_date} / " + " · ".join(parts)


def archive_failure_headline(session_date, expected, receipts):
    """The `ARCHIVE FAILURE /` headline, or None. A push that did not reach the archive and a push whose own run is
    archived but whose sweep of earlier receipts is incomplete are different findings and are named apart: the
    second must not read as a missing run folder."""
    records = archive_states(expected, receipts)
    missing = [c for c, state in records.items() if state not in ("archived", "not_eligible", "sweep_incomplete")]
    partial = [c for c, state in records.items() if state == "sweep_incomplete"]
    parts = []
    if missing:
        parts.append(f"{len(missing)} checkpoint{'s' if len(missing) != 1 else ''} not in the private archive: "
                     + ", ".join(missing))
    if partial:
        parts.append(f"{len(partial)} checkpoint{'s' if len(partial) != 1 else ''} archived "
                     f"{'their' if len(partial) != 1 else 'its'} own run but not every earlier receipt or attempt "
                     "record (sweep incomplete): " + ", ".join(partial))
    return f"ARCHIVE FAILURE / {session_date} / " + "; ".join(parts) if parts else None


def archive_write_verdict(session_date, expected, receipts):
    """The report-only `ARCHIVE WRITE /` line, or None (MI-CONVERGENCE-05 WP1). A checkpoint whose receipt carries an
    `archive_write` record failed to write its v2 run-archive members and left the run folder a v1 archive: the
    page, evidence and continuity are unaffected and the 30-day artifact is complete, so this never changes the exit
    code (the archive push, off by default, owns exit 6; this write is always on once v2 is merged). No such record
    gives no line, so the report is unchanged."""
    failed = []
    for checkpoint in expected:
        record = (receipts.get(checkpoint) or {}).get("archive_write")
        if isinstance(record, dict) and record.get("state") == "failed":
            failed.append(f"{checkpoint} ({str(record.get('error') or 'no reason recorded')[:80]})")
    if not failed:
        return None
    return (f"ARCHIVE WRITE / {session_date} / {len(failed)} checkpoint{'s' if len(failed) != 1 else ''} wrote no v2 "
            "run archive and stayed v1 (report only; the page and the 30-day artifact are unaffected): "
            + "; ".join(failed))


def payout_dates_line(session_date, now):
    """How far the payout dates held for the funds of `payout_coverage.YEAR_AHEAD` still reach, from PAYOUT_NOTICE
    sessions before an end and until the next period is entered; else None.

    A fund that ran out unattended does not hide the next end: each end is named. It never decides an audit and never
    raises: a warning about a file must not cost, or fail, a session."""
    try:
        if not ex_dates.load()[0]:
            raise ValueError("payout table unusable")
        for span in json.loads(ex_dates.CONFIG.read_text())["covered"]:
            span["symbols"], span["from"], span["through"], timestamp(span["admitted_at"])
        calendar, today = xcals.get_calendar("XNYS"), date.fromisoformat(session_date)
        ends, parts = payout_coverage.ends(session_date, now), []
        for end in sorted(set(ends.values())):
            if date.fromisoformat(end) > today + timedelta(days=40):
                continue  # far more than PAYOUT_NOTICE sessions, and possibly past the calendar's own end
            final = calendar.date_to_session(end, "previous")
            left = len(calendar.sessions_in_range(session_date, final)) - 1  # -1: it is over
            if left > PAYOUT_NOTICE:
                continue
            funds = {fund for fund in ends if ends[fund] == end}
            names = sorted(funds - ex_dates.SECTOR_FUNDS if ex_dates.SECTOR_FUNDS <= funds else funds)
            names += ["the eleven sector funds"] if ex_dates.SECTOR_FUNDS <= funds else []
            names = " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))
            when, after = date.fromisoformat(end), calendar.next_session(final)
            parts.append(f"{'ended' if left < 0 else 'end'} {when:%b} {when.day}, {when.year} for {names}: from "
                         f"{after:%b} {after.day} their payouts are unknown, and a missing payout note says nothing")
        if not parts:
            return None
        return (f"PAYOUT DATES / {session_date} / " + "; ".join(parts) + ". Enter the issuer's next schedule "
                "(docs/payout-schedule.md)")
    except Exception as exc:  # noqa: BLE001 - any at all
        return (f"PAYOUT DATES / {session_date} / not checked ({type(exc).__name__}): config/ex_dates.json could not "
                "be read, and then no page names a payout")


def upkeep_due(session_date, now):
    """The line above when it is due by email: on the first session of a week, so that it comes several times before
    the end, once a week after it, and never twice in one week. The workflow's `upkeep` job sends it."""
    line = payout_dates_line(session_date, now)
    if line is None:
        return None
    before = xcals.get_calendar("XNYS").previous_session(session_date).date()
    return line if before.isocalendar()[:2] != date.fromisoformat(session_date).isocalendar()[:2] else None


def credential_verdict(session_date, notes):
    """`(headline or None, line or None)` for `{credential name: what was noted of its end}`: a day (YYYY-MM-DD) when
    it is near, or `later`, `none` or `unread`. No note, no line. Names and days only: a token is never here."""
    today, earlier, parts, near = date.fromisoformat(session_date), previous_session(session_date), [], []
    for name, value in sorted(notes.items()):
        if not value:
            continue
        try:
            left = (date.fromisoformat(str(value)) - today).days
        except ValueError:
            parts.append(f"{name}: " + {"later": "ends more than 30 days from now", "none": "GitHub names no end"}.get(
                value, "its end could not be read"))
            continue
        said = (f"{name} {'ends' if left >= 0 else 'ended'} {value}, in {left} day{'s' if left != 1 else ''}: "
                f"{CREDENTIAL_COST.get(name, 'renew it')}")
        parts.append(said)
        before = left + (today - date.fromisoformat(earlier)).days if earlier else left + 1
        if left <= CREDENTIAL_LAST_DAYS or left <= CREDENTIAL_NOTICE_DAYS < before:
            near.append(said)
    return (f"CREDENTIAL EXPIRY / {session_date} / " + "; ".join(near) + ". Renew: docs/credentials.md"
            if near else None,
            f"CREDENTIALS / {session_date} / " + "; ".join(parts) if parts else None)


def list_artifacts(gh_json, repository, session_date, earliest=None):
    """This repository's artifacts, newest first, down to the day before the session (or before `earliest`, the
    previous session whose analyst opportunities are also read). A listing that hits MAX_PAGES before reaching that
    day is incomplete and raises: a partial list would report real receipts as missing."""
    floor = (datetime.fromisoformat(earliest or session_date) - timedelta(days=1)).date().isoformat()
    artifacts = []
    for page in range(1, MAX_PAGES + 1):
        listing = gh_json([f"repos/{repository}/actions/artifacts?per_page=100&page={page}"])
        if not isinstance(listing, dict) or not isinstance(listing.get("artifacts"), list):
            raise ValueError("artifact listing malformed")
        batch = listing["artifacts"]
        artifacts.extend(batch)
        if len(batch) < 100 or any(str(a.get("created_at", ""))[:10] < floor for a in batch if isinstance(a, dict)):
            return artifacts
    raise ValueError(f"artifact listing incomplete after {MAX_PAGES} pages")


def previous_session(session_date):
    """The session before `session_date` on the exchange calendar, or None when the calendar cannot say."""
    try:
        return xcals.get_calendar("XNYS").previous_session(session_date).date().isoformat()
    except Exception:  # noqa: BLE001 - out of the calendar's range: no previous session is read
        return None


def opportunity_state(payload):
    """One synthesis opportunity from its receipt: `accepted`, `failed` (the analyst's answer was not accepted:
    rejected, degraded to the refresh, or published as observations only) or `unknown` (no readable receipt, a SKIP,
    or a run that never asked: a refused stale-price collection is the collection's failure, not the analyst's)."""
    synthesis = payload.get("synthesis") if isinstance(payload, dict) else None
    status = synthesis.get("status") if isinstance(synthesis, dict) else None
    if status == "accepted":
        return "accepted"
    calls = synthesis.get("calls") if isinstance(synthesis, dict) else None
    # Only a run that sent the request asked the analyst: a refusal before any request (calls 0) is the collection's.
    if (status in ("rejected", "rejected_degraded") and payload.get("outcome") != "refused_stale_data"
            and isinstance(calls, int) and not isinstance(calls, bool) and calls >= 1):
        return "failed"
    return "unknown"


def read_chosen(checkpoint, found, kept, alternates, gh_bytes, repository, session_date):
    """`(run id, artifact, details, payload)` for the receipt that stands for `checkpoint`: the counted one, unless it
    is a SKIP (a duplicate dispatch that did no work), in which case the first older duplicate that did. A late
    duplicate never hides the run that published. Unreadable payloads are None, never an error."""
    candidates = [kept[checkpoint], *alternates.get(checkpoint, ())]
    first = None
    for artifact, details in candidates:
        run_id = (artifact.get("workflow_run") or {}).get("id")
        try:
            archive = gh_bytes([f"repos/{repository}/actions/artifacts/{artifact.get('id')}/zip"])
        except (ValueError, OSError):
            archive = None
        payload = receipt_payload(archive, session_date, checkpoint, run_id)
        picked = (run_id, artifact, details, payload)
        first = first or picked
        if payload is not None and payload.get("outcome") != "skipped":
            return picked
    return first


def synthesis_verdict(session_date, series, alarms):
    """`(failing, line)`. `series` is the chronological `(session, checkpoint, state)` of the analyst opportunities,
    the previous session's before this one's; `alarms` is `(session, checkpoint, run id, alarm)` for each receipt that
    carries one, in the same order. Failing when the latest opportunities, back to the last accepted analysis, number
    SYNTHESIS_RUN or more failed ones, or when a receipt after that accepted analysis carries an alarm (a spent
    allowance, a refused credential, a request the provider rejects). Unknown opportunities neither count nor reset
    the run (a missing receipt already fails the wake verdict). One accepted analysis clears it."""
    run, names, anchor = 0, [], None
    for index in range(len(series) - 1, -1, -1):
        session, checkpoint, state = series[index]
        if state == "accepted":
            anchor = index
            break
        if state == "failed":
            run += 1
            names.append(f"{session} {checkpoint}")
    cleared = {(session, checkpoint) for session, checkpoint, _ in series[:anchor + 1]} if anchor is not None else set()
    live = [(s, c, r, a) for s, c, r, a in alarms if (s, c) not in cleared]
    parts = []
    if run >= SYNTHESIS_RUN:
        parts.append(f"{run} consecutive analyst opportunities without an accepted analysis "
                     f"({', '.join(reversed(names))})")
    for _, checkpoint, run_id, alarm in live:
        parts.append(f"{alarm.get('kind')} at {checkpoint} run {run_id}: {alarm.get('action')}")
    if parts:
        return True, f"SYNTHESIS / {session_date} / FAILING: " + "; ".join(parts)
    known = [state for _, _, state in series if state != "unknown"]
    if not known:
        return False, f"SYNTHESIS / {session_date} / no analyst opportunity reported by these receipts"
    if run:
        return False, (f"SYNTHESIS / {session_date} / watch: the latest analyst opportunity ({names[0]}) was not "
                       f"accepted; {SYNTHESIS_RUN} in a row count as failing")
    recovered = any(state == "failed" for state in known)
    return False, f"SYNTHESIS / {session_date} / the latest analyst opportunity was accepted" + (
        " (recovered from an earlier failure)" if recovered else "")


def audit(now, gh_json, repository, session_date=None, branch="main", gh_bytes=None, credentials=None,
          archive_watch=False):
    """(exit code, report lines). 0: every expected checkpoint left a receipt, or nothing is due; 1: missing; 3: every
    wake was observed but a required source stayed down (a `SOURCE FAILURE /` headline then precedes the wake verdict).
    4: a sustained synthesis failure or an operational alarm (`SYNTHESIS FAILURE /`); 5: a run that concluded success
    and published no page (`PUBLICATION FAILURE /`); 6: every wake was observed and nothing above is failing, but a
    private-archive push failed (`ARCHIVE FAILURE /`) or, with `archive_watch`, the last receipt records none;
    7: nothing above, but the session is below complete (`INCOMPLETE SESSION /`);
    9: nothing above, and a token is about to end (`CREDENTIAL EXPIRY /`; `credentials` maps a name to what the
    scheduler noted of its end, and the archive's is read from the receipts; without a note nothing is said).
    Precedence: 1, 5, 4, 3, 6, 7, 9; every verdict line is reported whatever the code. A missed
    wake keeps exit 1 and no headline, whatever the sources did. The wake verdict comes next, then the separate
    publication verdict (`PUBLICATION / ...`), the session's completeness (`SESSION / ...`) and the source verdict
    (`SOURCES / ...`).

    The exit code answers only whether each wake happened. Each found checkpoint's line also reports its stage
    health from the receipt payload (`gh_bytes(request)` downloads the artifact; without it the payload is unread)
    and its run's conclusion: reported, never counted as publication health by the receipt's existence alone.

    Exit 0 is not always a pass (MI-FOUNDATION-02-R1). A legacy session (no receipt declares the benchmark record) whose
    only gap is the unknown benchmark fact exits 0 under a `LEGACY SESSION /` headline that says its completeness is
    not established: a non-zero code would turn every audit of a session from before the record into a red run and a
    failure email, and unknown is not a failure. It is never counted complete. A session audited before its close
    plus grace, and a call without `gh_bytes`, exit 0 under a `NOT AUDITED /` line: tests pin that code, so only the
    wording changed (review B6)."""
    if session_date is None:
        session_date, reason = audit_target(now)
        if session_date is None:
            return 0, [f"AUDIT / nothing to audit: {reason}"]
    infos, close = expected_checkpoints(session_date)
    if not infos:
        return 0, [f"AUDIT / {session_date} / not a trading session; no checkpoint expected"]
    if now < close + GRACE:
        return 0, [f"NOT AUDITED / {session_date} / not auditable before {(close + GRACE).isoformat()}: nothing was "
                   "checked; this exit 0 is not a pass"]
    earlier = previous_session(session_date) if gh_bytes is not None else None
    artifacts = list_artifacts(gh_json, repository, session_date, earliest=earlier)
    kept, alternates = {}, {}

    def lookup(run_id):
        return gh_json([f"repos/{repository}/actions/runs/{run_id}"])

    found, outside = found_receipts(artifacts, lookup, session_date, infos, branch, kept=kept, alternates=alternates)
    expected = [info["checkpoint"] for info in infos]
    missing = [checkpoint for checkpoint in expected if checkpoint not in found]
    lines = []
    published, data_only, silent = [], 0, []
    payloads, runs, chosen = {}, {}, {}
    facts, shortfalls = {}, {}
    # Read every payload first: whether the benchmark record is required depends on the whole session's receipts and
    # on the previous session's analyst receipts (prospective from the first receipt that declares the version).
    declared, prior = [], []
    if gh_bytes is not None:
        for checkpoint in expected:
            if checkpoint in found:
                runs[checkpoint], artifact, details, payloads[checkpoint] = read_chosen(
                    checkpoint, found, kept, alternates, gh_bytes, repository, session_date)
                chosen[checkpoint] = (artifact, details)
                declared.append(declares(payloads[checkpoint]))
        if earlier is not None:
            prior = previous_opportunities(artifacts, lookup, gh_bytes, repository, earlier, branch, declared)
    required = any(declared)
    bounds = (session_date, datetime.fromisoformat(infos[0]["exchange_open"]),
              datetime.fromisoformat(infos[0]["exchange_close"]))
    for checkpoint in expected:
        if checkpoint in found:
            artifact, details = kept[checkpoint]
            if gh_bytes is None:
                health, state = "receipt payload not read; stage health unknown", None
            else:
                artifact, details = chosen[checkpoint]
                health, state = receipt_health(payloads[checkpoint], details)
                if state is None and details.get("conclusion") == "success":
                    if payloads[checkpoint] is None:
                        silent.append(f"{checkpoint} (run {runs[checkpoint]}: unreadable receipt)")
                    elif payloads[checkpoint].get("outcome") not in NO_PAGE_BY_DESIGN:
                        silent.append(f"{checkpoint} (run {runs[checkpoint]}: {payloads[checkpoint].get('outcome')})")
                if payloads[checkpoint] is None:
                    shortfalls[checkpoint] = ["receipt unreadable (page, analysis, run and delivery unknown)"]
                else:
                    facts[checkpoint], shortfalls[checkpoint], detail = checkpoint_facts(
                        checkpoint, payloads[checkpoint], details, state, bounds, required)
                    health = f"{health} · {detail}"
            if state is not None:
                published.append(checkpoint)
            data_only += state == "published_data_only"
            lines.append(f"  {checkpoint}: run {runs.get(checkpoint, found[checkpoint])} · wake observed · run "
                         f"concluded {details.get('conclusion') or 'unknown'} · {health}")
        elif checkpoint in outside:
            lines.append(f"  {checkpoint}: NO WAKE (receipt only from run(s) outside the wake window: "
                         + ", ".join(str(r) for r in outside[checkpoint]) + ")")
        else:
            lines.append(f"  {checkpoint}: NO RECEIPT")
    # Two separate verdicts. The first (and the exit code) is the wake answer only; the second is publication, so an
    # all-wakes-observed line never reads as all pages published. A missed wake, a red or cancelled run, an unread or
    # unreadable payload, or a receipt that claims no page all count as failed or unverified, never as published.
    if gh_bytes is None:
        publication = f"PUBLICATION / {session_date} / UNVERIFIED: receipt payloads not read"
    else:
        unverified = [checkpoint for checkpoint in expected if checkpoint not in published]
        counted = (f"{len(published)} of {len(expected)} published by a successful run "
                   f"({data_only} data only, no analysis)")
        publication = (f"PUBLICATION / {session_date} / FAILED OR UNVERIFIED for {len(unverified)} of "
                       f"{len(expected)} checkpoints: {', '.join(unverified)}; {counted}" if unverified else
                       f"PUBLICATION / {session_date} / all {counted}")
    # Third verdict: the required data sources. A run that publishes while a source stays down is a green workflow,
    # so the receipts' own source records are judged here, with their own exit code and headline.
    failing, sources_line = ({}, f"SOURCES / {session_date} / UNVERIFIED: receipt payloads not read") \
        if gh_bytes is None else source_verdict(session_date, expected, payloads)
    # Fourth verdict (MI-BRIEF-HARDENING-03): the analyst. The previous session's two opportunities come first so a
    # failure that began yesterday afternoon and continues this morning is one run, not two.
    if gh_bytes is None:
        synthesis_failing = False
        synthesis_line = f"SYNTHESIS / {session_date} / UNVERIFIED: receipt payloads not read"
    else:
        series, alarms = list(prior), []
        for checkpoint in SYNTHESIS_CHECKPOINTS:
            if checkpoint in expected:
                series.append((session_date, checkpoint, opportunity_state(payloads.get(checkpoint))
                               if checkpoint in found else "unknown"))
        for session, checkpoint, state in series:
            payload = payloads.get(checkpoint) if session == session_date else None
            alarm = payload.get("alarm") if isinstance(payload, dict) else None
            if isinstance(alarm, dict) and alarm.get("fails_run"):
                alarms.append((session, checkpoint, runs.get(checkpoint), alarm))
        synthesis_failing, synthesis_line = synthesis_verdict(session_date, series, alarms)
        # Accepted, but not whole: said on the verdict's own line, so it never reads as a clean pass.
        withheld = {c: text for c in SYNTHESIS_CHECKPOINTS if (text := withheld_text(payloads.get(c)))}
        if withheld:
            single = not any(LISTED in text for text in withheld.values())
            synthesis_line += (f"; {len(withheld)} accepted with {'one record' if single else 'records'} withheld ("
                               + "; ".join(f"{c}: {text}" for c, text in withheld.items()) + ")")
    headline = []
    if silent:
        headline.append(f"PUBLICATION FAILURE / {session_date} / a run concluded success and published no page: "
                        + "; ".join(silent))
    if synthesis_failing:
        headline.append(synthesis_line.replace("SYNTHESIS / ", "SYNTHESIS FAILURE / ", 1))
    if failing:
        headline.append(f"SOURCE FAILURE / {session_date} / {len(failing)} required source"
                        f"{'s' if len(failing) != 1 else ''} failing: {', '.join(failing)}")
    # Fifth verdict, present only once the private archive is on: a push that failed without failing its run.
    unarchived, archive_line = archive_verdict(session_date, expected, payloads)
    if unarchived:
        headline.append(archive_failure_headline(session_date, expected, payloads))
    overdue = archive_custody(expected, payloads)[0]
    if overdue:
        headline.append(f"ARCHIVE FAILURE / {session_date} / {overdue}")
    unpushed = archive_unrecorded(expected, payloads) if archive_watch else None
    if unpushed:
        headline.append(f"ARCHIVE FAILURE / {session_date} / {unpushed}")
        archive_line = f"{archive_line} · {unpushed}" if archive_line else f"ARCHIVE / {session_date} / {unpushed}"
    # Report-only: a failed v2 run-archive write never changes the exit code (see `archive_write_verdict`).
    write_line = archive_write_verdict(session_date, expected, payloads)
    # Sixth verdict (MI-FOUNDATION-02 DB-02): the session's completeness, N of M, with every shortfall named. Always
    # reported, also beside a missed wake; it fails the audit on its own (exit 7) only when nothing above does.
    legacy = None
    if gh_bytes is None:
        incomplete = None
        session_line = (f"SESSION / {session_date} / NOT AUDITED: receipt payloads not read; {len(found)} of "
                        f"{len(expected)} checkpoints left a receipt; {DELIVERY_NOTE}")
        headline.append(f"NOT AUDITED / {session_date} / session completeness not audited: receipt payloads not read, "
                        "so pages, analyses, runs and benchmarks were not checked (wakes only); this exit 0 is not a "
                        "pass")
    else:
        incomplete, session_line, legacy = session_verdict(session_date, expected, found, outside, facts, shortfalls)
    if incomplete:
        headline.append(incomplete)
    if legacy:
        headline.append(legacy)
    payout_line = payout_dates_line(session_date, now)  # not about this session: it changes no code
    noted = {c: record.get("token") for c in expected
             if isinstance(record := (payloads.get(c) or {}).get("archive_push"), dict) and record.get("token")}
    expiry, credential_line = credential_verdict(session_date, dict(
        credentials or {}, **({"MB_ARCHIVE_TOKEN": [*noted.values()][-1]} if noted else {})))
    if expiry:
        headline.append(expiry)
    verdicts = [publication, session_line, sources_line, synthesis_line, *([archive_line] if archive_line else []),
                *([write_line] if write_line else []), *([payout_line] if payout_line else []),
                *([credential_line] if credential_line else [])]
    if missing:
        return 1, [f"MISSED / {session_date} / {len(missing)} of {len(expected)} checkpoints left no receipt from "
                   "their wake: " + ", ".join(missing), *([expiry] if expiry else []), *verdicts, *lines]
    code = (SILENT_FAILURE if silent else SYNTHESIS_FAILURE if synthesis_failing else SOURCE_FAILURE if failing
            else ARCHIVE_FAILURE if unarchived or overdue or unpushed else INCOMPLETE_SESSION if incomplete
            else CREDENTIAL_EXPIRY if expiry else 0)
    return code, [*headline, f"AUDIT / {session_date} / all {len(expected)} checkpoints left a receipt (all wakes "
                  "observed; wakes only, not publication)", *verdicts, *lines]


def declares(payload):
    """Whether a receipt declares the benchmark record's version (`receipts.BENCHMARK_DECLARATION`): any whole number
    from the current version on. A receipt from such a writer must carry the record on a regular-hours page."""
    value = payload.get(BENCHMARK_DECLARATION) if isinstance(payload, dict) else None
    return type(value) is int and value >= BENCHMARK_RECORD_VERSION


def previous_opportunities(artifacts, lookup, gh_bytes, repository, session_date, branch, declared=None):
    """The earlier session's analyst opportunities as `(session, checkpoint, state)`: the same receipts, run checks and
    SKIP handling as the audited session's, read only for PREMARKET and OPEN_30M. Anything unreadable is `unknown`,
    never an error: the earlier session is context for the audited one, not its own verdict. `declared`, when given,
    gains whether each receipt read declares the benchmark record's version."""
    infos = [info for info in expected_checkpoints(session_date)[0] if info["checkpoint"] in SYNTHESIS_CHECKPOINTS]
    kept, alternates = {}, {}
    try:
        found, _ = found_receipts(artifacts, lookup, session_date, infos, branch, kept=kept, alternates=alternates)
    except (ValueError, OSError):
        found = {}
    result = []
    for info in infos:
        checkpoint = info["checkpoint"]
        state = "unknown"
        if checkpoint in found:
            try:
                payload = read_chosen(checkpoint, found, kept, alternates, gh_bytes, repository, session_date)[3]
                state = opportunity_state(payload)
                if declared is not None:
                    declared.append(declares(payload))
            except (ValueError, OSError):
                state = "unknown"
        result.append((session_date, checkpoint, state))
    return result


# The punctual trigger (docs/receipt-audit-punctual-trigger.md): the Cloudflare scheduler dispatches this workflow at
# 23:30 UTC with the exchange date and `trigger: punctual`, and the run is named for that date. The GitHub schedule
# stays as a later backstop. Both run with `--once`: a run does not audit a session again only when an earlier
# punctual run of it shows positive evidence that the audit command ran and reached a verdict. That evidence is the
# workflow's VERDICT_STEP, which runs only when the audit step wrote a `verdict` output (`record_verdict`), read back
# from the run's jobs as a step that completed with success. A queued, running, cancelled or timed-out run, a setup
# failure before the audit, an audit error (exit 2) or an unreadable answer is not evidence: the audit is read-only,
# so a second audit is the safe direction; a session left unaudited is not.
AUDIT_WORKFLOW_PATH = ".github/workflows/receipt-audit.yml"
PUNCTUAL_TITLE = "Receipt audit {} (punctual)"
VERDICT_STEP = "Audit verdict reached"
# The exit codes `audit` returns with a verdict: a pass and every shortfall. Exit 2 (the audit could not verify) is not.
VERDICT_CODES = (0, 1, SOURCE_FAILURE, SYNTHESIS_FAILURE, SILENT_FAILURE, ARCHIVE_FAILURE, INCOMPLETE_SESSION,
                 CREDENTIAL_EXPIRY)
# Headlines that are not a verdict: an error, or nothing was checked.
NOT_A_VERDICT = ("AUDIT ERROR /", "NOT AUDITED /", "AUDIT / nothing to audit")
# Only runs on the ref the scheduler dispatches (`main`) count; a step of the same name on any other branch does not.
DISPATCH_BRANCH = "main"


def reached_verdict(code, lines):
    """Whether an `audit` result is a verdict (pass, shortfall or not a trading session): a recognised verdict exit
    code with a report whose headline is not an error or a run that checked nothing."""
    return (type(code) is int and code in VERDICT_CODES and isinstance(lines, list) and bool(lines)
            and isinstance(lines[0], str) and not lines[0].startswith(NOT_A_VERDICT))


def verdict_evidence(listing):
    """Whether a `GET .../actions/runs/{run_id}/jobs` answer shows VERDICT_STEP completed with conclusion success.
    Anything else, malformed included, is no evidence."""
    jobs = listing.get("jobs") if isinstance(listing, dict) else None
    for job in jobs if isinstance(jobs, list) else []:
        steps = job.get("steps") if isinstance(job, dict) else None
        for item in steps if isinstance(steps, list) else []:
            if (isinstance(item, dict) and item.get("name") == VERDICT_STEP and item.get("status") == "completed"
                    and item.get("conclusion") == "success"):
                return True
    return False


def earlier_punctual(runs, session_date, own_run_id, jobs_of):
    """The id of the earliest punctual audit run of `session_date` on `main` created before this run (`own_run_id`,
    GitHub's increasing run id) whose jobs (`jobs_of(run_id)`) show it reached a verdict; else None. A run's status and
    conclusion are never evidence: `failure` is both a genuine shortfall and a setup failure. A jobs answer that
    cannot be read is no evidence."""
    title = PUNCTUAL_TITLE.format(session_date)
    try:
        own = int(own_run_id)
    except (TypeError, ValueError):
        own = None
    candidates = []
    for run in runs if isinstance(runs, list) else []:
        if (not isinstance(run, dict) or run.get("display_title") != title or run.get("path") != AUDIT_WORKFLOW_PATH
                or run.get("head_branch") != DISPATCH_BRANCH):
            continue
        run_id = run.get("id")
        if type(run_id) is int and (own is None or run_id < own):
            candidates.append(run_id)
    for run_id in sorted(candidates):
        try:
            if verdict_evidence(jobs_of(run_id)):
                return run_id
        except (ValueError, OSError):
            continue
    return None


def already_audited(gh_json, repository, session_date, own_run_id):
    """`earlier_punctual` over this repository's dispatched receipt-audit runs created on or after the session date.
    Raises ValueError when the listing cannot be read: the caller then audits (a second read-only audit is harmless;
    a session left unaudited is not)."""
    listing = gh_json([f"repos/{repository}/actions/workflows/receipt-audit.yml/runs?event=workflow_dispatch"
                       f"&per_page=100&created=%3E%3D{session_date}"])
    if not isinstance(listing, dict) or not isinstance(listing.get("workflow_runs"), list):
        raise ValueError("audit run listing malformed")
    return earlier_punctual(listing["workflow_runs"], session_date, own_run_id,
                            lambda run_id: gh_json([f"repos/{repository}/actions/runs/{run_id}/jobs"]))


def utc_now():
    return datetime.now(timezone.utc)
