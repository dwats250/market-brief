"""Explicit records, exchange clocks, and fail-closed factual normalization."""

import copy
import hashlib
import json
import math
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

import exchange_calendars as xcals

from .schedule import CHECKPOINT_TITLES, CHECKPOINTS, checkpoint_session, next_session_date, session_relation

ROOT = Path(__file__).resolve().parents[2]
ET = ZoneInfo("America/New_York")
USABLE = {"AVAILABLE", "DELAYED", "BACKGROUND", "PROVISIONAL"}
FRESHNESS = {"LIVE", "DELAYED", "NEAR_CLOSE", "PRIOR_CLOSE", "DATED", "STALE", "UNAVAILABLE", "INVALID"}
SCHEMA = "market-brief.evidence.v0"
# A numeric placeholder in narrative prose: `{{evidence-id}}` or `{{anchor:evidence-id}}`.
PLACEHOLDER = re.compile(r"\{\{([a-zA-Z][\w-]*(?::[a-zA-Z][\w-]*)?)\}\}")
# A post-close run may admit one labeled session-ending print per instrument: an intraday trade
# from the final minutes before the exchange close, collected within a bounded grace period.
# It is never an official closing bar; the provider's completed daily bar arrives the next day.
NEAR_CLOSE_WINDOW = timedelta(minutes=15)
NEAR_CLOSE_GRACE = timedelta(minutes=90)
# An official release value (`actuals.py`) also names the month it measures, and a payroll revision the month it revises
# and that month's previous and revised estimates. Only release rows carry these fields.
# (`prior_value`, `prior_period`): what the same source states for the period before, on the readers that read it.
RELEASE_FIELDS = ("reference_period", "revised_month", "revised_period", "revised_from", "revised_to", "prior_value",
                  "prior_period")
FED_STATEMENT = "fed-statement"  # `fed_decision.py`: the one release source current for the two-day context window
REFERENCE_PERIOD = re.compile(r"\d{4}-(?:(?:0[1-9]|1[0-2])|Q[1-4])")
# An issuer's reported result (`issuer.py`) names its fiscal quarter and accounting basis instead of a reference month,
# and the context item (the official release) it was read from. Only issuer result rows carry these fields.
ISSUER_FIELDS = ("fiscal_period", "basis", "release_id")
FISCAL_PERIOD = re.compile(r"FY\d{4}-Q[1-4]")
BASES = ("GAAP", "non-GAAP")
# Dated context (Fed releases, issuer releases) and an issuer's reported results stay current for two days.
CONTEXT_WINDOW = timedelta(days=2)
# A context item is a short dated record, never an article: bounded fields and a bounded count per run.
CONTEXT_TITLE_LIMIT = 400
CONTEXT_SUMMARY_LIMIT = 400
CONTEXT_URL_LIMIT = 300
CONTEXT_ATTRIBUTION_LIMIT = 80
CONTEXT_ITEM_LIMIT = 12
# A calendar event is SCHEDULED until its official page is admitted as that release (`collect.release_actuals`); its
# time passing alone never changes it. Both states are citable evidence.
EVENT_STATES = USABLE | {"SCHEDULED", "RELEASED"}
# Optional fields of an issuer-announced event and their bounds (`event_extras`).
EVENT_EXTRAS = {"url": CONTEXT_URL_LIMIT, "stated_time": 40, "note": 240, "announced_on": 10}
SECTOR_ETFS = frozenset({"XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY"})
SECTOR_FLOOR = 9  # of the eleven: with fewer, nothing is said of the sectors as a group


def timestamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        raise ValueError("timezone required")
    return dt.astimezone(timezone.utc)


def finite(value):
    return type(value) in (int, float) and math.isfinite(value)


RANGE_FIELDS = ("opens", "highs", "lows")


def ohlc_ranges(history):
    """The history's `opens`, `highs` and `lows`, or None. For the chart's prior-session range only: never an
    observation, a derived row or a word the analyst reads (`model_packet` drops the whole history).

    Fail closed on presentation only. Every bar must be a coherent range aligned with the closes: the three arrays
    as long as the dates and closes, every member finite, `low <= min(open, close)`, `high >= max(open, close)`
    and `high >= low`. One bar that is not costs the symbol its whole range, never a close, and never leaves a
    partial array behind."""
    arrays = [history.get(key) for key in RANGE_FIELDS]
    closes, dates = history.get("closes"), history.get("dates")
    if not all(isinstance(array, list) for array in (*arrays, closes, dates)):
        return None
    if not closes or len({len(array) for array in (*arrays, closes, dates)}) != 1:
        return None
    for opened, high, low, close in zip(*arrays, closes):
        if not all(finite(value) for value in (opened, high, low, close)):
            return None
        if not (low <= min(opened, close) and high >= max(opened, close) and high >= low):
            return None
    return {key: list(array) for key, array in zip(RANGE_FIELDS, arrays)}


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def read_json(path):
    if Path(path).stat().st_size > 2_000_000:
        raise ValueError("input exceeds two megabytes")
    return json.loads(Path(path).read_text(), parse_constant=lambda _: None)


def safe_url(value):
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username
            or parsed.password or parsed.query or parsed.fragment):
        raise ValueError("source URL must be plain HTTPS without credentials/query/fragment")
    return value


def session_info(now, checkpoint="PREMARKET"):
    local = now.astimezone(ET)
    cal = xcals.get_calendar("XNYS")
    day = local.date().isoformat()
    trading = cal.is_session(day)
    session = cal.date_to_session(day, direction="next")
    previous = cal.previous_session(session)
    if trading and now >= cal.session_close(session).to_pydatetime():
        previous = session
    opening = cal.session_open(session).to_pydatetime()
    closing = cal.session_close(session).to_pydatetime()
    checkpoint_data = checkpoint_session(now, checkpoint)
    return dict(date=day, trading_day=bool(trading),
                previous_session=previous.date().isoformat(),
                next_session=next_session_date(now),
                open=opening.isoformat(), close=closing.isoformat(),
                meaningful_premarket=bool(trading and local.hour >= 7 and now < opening),
                session_gap=not trading,
                checkpoint=checkpoint,
                scheduled_checkpoint_at=checkpoint_data["scheduled_at"])


def dated_release(raw, now):
    """A release row published in this session, no later than now, that names its reference month."""
    try:
        observed = timestamp(raw["observed_at"])
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
    return (observed <= now and observed.astimezone(ET).date() == now.astimezone(ET).date()
            and bool(REFERENCE_PERIOD.fullmatch(str(raw.get("reference_period", "")))))


DISTRIBUTION_PROSE = re.compile(r" less a \$[\d.]+ cash distribution")


def distribution_problem(raw):
    """Why a row's distribution adjustment is not carried as consistent structure, or None (MI-FOUNDATION-02-R1).

    A removed distribution travels as `distribution` {removed, components, verified, record} with the label
    `adjustment` = `split_dividend`, set from that structure (`distribution_gate.adjustment_label`); the baseline's
    "less a ..." words are generated from it for readers. So prose without the structure, a label without it, a label
    that disagrees with it, or a removal that is not verified or whose components do not add up, is refused: an adjusted
    row can never be read as split only, nor a price-only row as adjusted."""
    from .distribution_gate import ADJUSTED, CHECK_SCHEMA, COMPONENTS, TOLERANCE, adjustment_label

    dist, label = raw.get("distribution"), raw.get("adjustment")
    prose = bool(DISTRIBUTION_PROSE.search(str(raw.get("baseline") or "")))
    if dist is None:
        return "distribution adjustment without its structure" if prose or label is not None else None
    if not (isinstance(dist, dict) and set(dist) == {"removed", "components", "verified", "record"}
            and isinstance(dist["record"], dict) and dist["record"].get("schema") == CHECK_SCHEMA):
        return "distribution structure malformed"
    expected = adjustment_label(dist)
    if label != expected or prose != (expected == ADJUSTED):
        return "distribution adjustment label disagrees with its structure"
    if expected:
        parts = dist["components"]
        if not (isinstance(parts, dict) and set(parts) == set(COMPONENTS)
                and all(finite(parts[k]) and parts[k] >= 0 for k in COMPONENTS)
                and abs(sum(parts.values()) - dist["removed"]) <= TOLERANCE):
            return "distribution components do not add up to the amount removed"
    elif dist["removed"] != 0 or dist["verified"] is not False:
        return "distribution removed without verification"
    return None


def normalize_observation(raw, now, near_close=None, session_close=None):
    """`near_close` is the exchange close for a post-close checkpoint; otherwise None. `session_close` is this
    run's regular-session close: an intraday trade stamped after it is after-hours, not session evidence."""
    keys = ("id", "topic", "metric", "value", "unit", "baseline", "frequency",
            "observed_at", "retrieved_at", "source_id", "status", "reason")
    row = {key: raw.get(key) for key in keys}
    if raw.get("page_only") is True:
        row["page_only"] = True  # page and ledger evidence; never in the synthesis input (`model_packet`)
    row["reason"] = row["reason"] or ""
    row["freshness"] = "UNAVAILABLE"

    def reject(status, reason):
        row.update(status=status, reason=reason, value=None,
                   freshness=status if status in FRESHNESS else "UNAVAILABLE")
        return row

    if not all(isinstance(row[k], str) and row[k] for k in
               ("id", "topic", "metric", "unit", "baseline", "source_id")):
        return reject("INVALID", "missing identity, unit, or baseline")
    problem = distribution_problem(raw)
    if problem:
        return reject("INVALID", problem)
    for key in ("adjustment", "distribution"):  # only on a row the distribution gate examined (switch on)
        if raw.get(key) is not None:
            row[key] = raw[key]
    if raw.get("close_feed") == ALL_EXCHANGES:
        row["close_feed"] = ALL_EXCHANGES
    if row["value"] is None:
        reject("UNAVAILABLE", row["reason"] or "no observation supplied")
        if row["frequency"] == "release" and row["source_id"] == "bls-cpi" and dated_release(raw, now):
            # A measure the official release itself leaves unpublished keeps the month it was due for.
            row["reference_period"] = raw["reference_period"]
        return row
    if not finite(row["value"]):
        return reject("INVALID", "nonfinite or nonnumeric value")
    if not row["observed_at"]:
        return reject("UNKNOWN", "observation time absent")
    try:
        retrieved = timestamp(row["retrieved_at"])
        if retrieved > now + timedelta(minutes=5):
            return reject("INVALID", "retrieval time after collection window")
        if row["frequency"] == "daily":
            observed = date.fromisoformat(row["observed_at"])
            if observed > min(now.astimezone(ET).date(), retrieved.astimezone(ET).date()):
                return reject("INVALID", "future daily observation")
            if (now.astimezone(ET).date() - observed).days > 7:
                return reject("STALE", "daily background older than seven calendar days")
            row["status"] = "BACKGROUND"
            row["freshness"] = "PRIOR_CLOSE"
        elif row["frequency"] == "intraday":
            observed = timestamp(row["observed_at"])
            if observed > now or observed > retrieved:
                return reject("INVALID", "future observation")
            # The evidence cutoff bounds a print in time; the session bounds what it can stand for. A trade after the
            # regular-session close (a 4:00:30 PM IEX trade at the 4:01 PM close snapshot) is after-hours, so it never
            # becomes a closing print, a near-close print, a closing comparison or the close handoff's snapshot.
            if session_close is not None and observed > session_close:
                return reject("UNAVAILABLE", "after-hours trade, after the regular-session close")
            age = (now - observed).total_seconds()
            if age > 1200:
                if (near_close is not None and near_close - NEAR_CLOSE_WINDOW <= observed <= near_close
                        and now - near_close <= NEAR_CLOSE_GRACE):
                    row["status"], row["freshness"] = "PROVISIONAL", "NEAR_CLOSE"
                    row["reason"] = ("session-ending print from the final minutes before the close; "
                                     "provisional, not an official closing bar")
                    return row
                return reject("STALE", "intraday observation older than twenty minutes")
            row["status"] = "DELAYED" if age > 60 else "AVAILABLE"
            row["freshness"] = "DELAYED" if age > 60 else "LIVE"
        elif row["frequency"] == "release" and raw.get("fiscal_period") is not None:
            # An issuer's reported result, as its official release states it: dated by the release's publication time
            # (or its date alone, when the source gives no clock; never midnight) and current for the two-day context
            # window, so a result published after one close reaches the next morning's editions. Never a consensus
            # comparison or a derived return.
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(row["observed_at"])):
                day = date.fromisoformat(row["observed_at"])
                if day > min(now.astimezone(ET).date(), retrieved.astimezone(ET).date()):
                    return reject("INVALID", "release published after collection")
                if day < (now - CONTEXT_WINDOW).astimezone(ET).date():
                    return reject("STALE", "issuer release older than the two-day context window")
            else:
                observed = timestamp(row["observed_at"])
                if observed > now or observed > retrieved:
                    return reject("INVALID", "release published after collection")
                if now - observed > CONTEXT_WINDOW:
                    return reject("STALE", "issuer release older than the two-day context window")
            fields = {key: raw.get(key) for key in ISSUER_FIELDS}
            if (not FISCAL_PERIOD.fullmatch(str(fields["fiscal_period"])) or fields["basis"] not in BASES
                    or not isinstance(fields["release_id"], str) or not fields["release_id"]
                    or any(raw.get(key) is not None for key in RELEASE_FIELDS)):
                return reject("INVALID", "issuer result without a fiscal period, basis and release")
            row.update(fields, status="AVAILABLE", freshness="DATED")
        elif row["frequency"] == "release":
            # Dated by its official publication time and current only in the session that published it, so no earlier
            # release can ever read as today's.
            observed = timestamp(row["observed_at"])
            if observed > now or observed > retrieved:
                return reject("INVALID", "release published after collection")
            if row["source_id"] == FED_STATEMENT:
                # An afternoon decision first reaches the analyst the next morning, dated by its own clock, for as long
                # as the statement itself is carried as context.
                if now - observed > CONTEXT_WINDOW:
                    return reject("STALE", "FOMC decision older than the two-day context window")
            elif observed.astimezone(ET).date() != now.astimezone(ET).date():
                return reject("STALE", "release published in an earlier session")
            fields = {key: raw[key] for key in RELEASE_FIELDS if raw.get(key) is not None}
            if not REFERENCE_PERIOD.fullmatch(str(fields.get("reference_period", ""))):
                return reject("INVALID", "release without a reference month")
            if (not all(finite(fields[key]) for key in ("revised_from", "revised_to", "prior_value")
                        if key in fields)
                    or (fields.get("prior_period") and not REFERENCE_PERIOD.fullmatch(str(fields["prior_period"])))
                    or (fields.get("revised_month") and not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])",
                                                                          str(fields["revised_month"])))
                    or (fields.get("revised_period") and not REFERENCE_PERIOD.fullmatch(
                        str(fields["revised_period"]))
                        or (fields.get("revised_month") and fields.get("revised_period")))):
                return reject("INVALID", "malformed release revision")
            row.update(fields, status="AVAILABLE", freshness="DATED")
        else:
            return reject("INVALID", "unsupported frequency")
    except (TypeError, ValueError):
        return reject("INVALID", "malformed observation/retrieval clock")
    return row


def source_record(raw):
    result = {key: raw.get(key) for key in (
        "id", "name", "kind", "url", "retrieved_at", "status", "reason",
        "llm_allowed", "retention_allowed", "coverage_date", "expected_freshness",
        "provider", "feed", "plan", "data_delay", "coverage_symbols")}
    if not all(isinstance(result[k], str) and result[k] for k in
               ("id", "name", "kind", "url", "retrieved_at", "status")):
        raise ValueError("malformed source record")
    safe_url(result["url"])
    timestamp(result["retrieved_at"])
    if result["expected_freshness"] is None:
        result["expected_freshness"] = {
            "economic_series": "PRIOR_CLOSE", "calendar": "DATED", "news": "DATED",
            "price": "PRIOR_CLOSE", "quote": "LIVE"
        }.get(result["kind"], "DATED")
    if result["expected_freshness"] not in FRESHNESS:
        raise ValueError("unsupported expected freshness")
    return result


def bounded_text(value, limit):
    return isinstance(value, str) and bool(value.strip()) and len(value) <= limit


def context_record(item, now, admitted):
    """One dated context item (a Fed or issuer release) as its own compact record, or None when it is not admitted.

    Its publication is either an instant with a time zone (`published_at`) or, when the source gives only a day, a date
    (`published_on`); a date never becomes midnight. Missing, ambiguous, malformed, future and stale publications, an
    unsafe or repeated item URL, oversized fields and items past the per-run limit are all not admitted."""
    if len(admitted) >= CONTEXT_ITEM_LIMIT or not bounded_text(item["title"], CONTEXT_TITLE_LIMIT):
        return None
    record = {key: item.get(key) for key in ("id", "title", "source_id", "published_at", "checked_at",
                                             "scheduled_at", "status")}
    published_at, published_on = item.get("published_at"), item.get("published_on")
    try:
        if published_at and not published_on:
            when = timestamp(published_at)
            if when > now or now - when > CONTEXT_WINDOW:
                return None
        elif published_on and not published_at:
            day = date.fromisoformat(published_on) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", published_on) else None
            today = now.astimezone(ET).date()
            if day is None or day > today or day < (now - CONTEXT_WINDOW).astimezone(ET).date():
                return None
            record["published_on"] = published_on
        else:
            return None
    except (TypeError, ValueError, AttributeError):
        return None
    for key, limit in (("summary", CONTEXT_SUMMARY_LIMIT), ("attribution", CONTEXT_ATTRIBUTION_LIMIT),
                       ("url", CONTEXT_URL_LIMIT)):
        if item.get(key) is None:
            continue
        if not bounded_text(item[key], limit):
            return None
        record[key] = item[key]
    if "url" in record:
        try:
            safe_url(record["url"])
        except ValueError:
            return None
        if re.search(r"[\s<>\"'`\\]", record["url"]):
            return None  # a link must read the same in the page and in its Markdown copy
        if any(other.get("url") == record["url"] for other in admitted):
            return None
    return record


def following_session(now):
    """The exchange session after today's date (today's own session excluded), as an ISO date."""
    cal = xcals.get_calendar("XNYS")
    day = now.astimezone(ET).date().isoformat()
    session = cal.date_to_session(day, direction="next")
    if cal.is_session(day):
        session = cal.next_session(session)
    return session.date().isoformat()


def event_extras(item):
    """An issuer-announced event's optional presentation fields (`issuer.conference_calls`): the notice's exact URL,
    the clock as the source states it, a short note and the notice's date. Only the NVIDIA issuer source may carry
    them, and its URL must be an exact newsroom release URL (`issuer.ARTICLE`: HTTPS, the one host, `/news/` and one
    bounded lowercase slug); anything else fails the run closed. A calendar event without them is unchanged. None
    reaches the analyst (`MODEL_EVENT_FIELDS`)."""
    from .issuer import ARTICLE
    from .issuer import SOURCE_ID as ISSUER_SOURCE  # issuer.py imports this module

    present = [key for key in EVENT_EXTRAS if item.get(key) is not None]
    if present and item.get("source_id") != ISSUER_SOURCE:
        raise ValueError(f"malformed event {present[0]}: only the {ISSUER_SOURCE} source carries it")
    extras = {}
    for key, limit in EVENT_EXTRAS.items():
        value = item.get(key)
        if value is None:
            continue
        if not isinstance(value, str) or not value or len(value) > limit:
            raise ValueError(f"malformed event {key}")
        try:
            if key == "url":
                safe_url(value)
                if not ARTICLE.fullmatch(value):
                    raise ValueError
            if key == "announced_on":
                date.fromisoformat(value)
        except ValueError:
            raise ValueError(f"malformed event {key}") from None
        extras[key] = value
    return extras


def normalize_packet(raw, now, mode, checkpoint="PREMARKET"):
    if raw.get("mode") != mode or mode not in {"LIVE", "SAMPLE"}:
        raise ValueError("sample/live input mode mismatch")
    if checkpoint not in CHECKPOINTS:
        raise ValueError("unsupported checkpoint")
    sources = [source_record(s) for s in raw.get("sources", [])]
    by_source = {s["id"]: s for s in sources}
    if len(by_source) != len(sources):
        raise ValueError("duplicate source ID")
    packet = dict(schema_version=SCHEMA, run=dict(mode=mode, checkpoint=checkpoint,
                  target_time=now.isoformat(), session=session_info(now, checkpoint)), sources=sources,
                  observations=[], history=[], derived=[], events=[], context_items=[],
                  attention=[], previous=None, cuttingboard=raw.get("cuttingboard", {
                      "status": "UNAVAILABLE", "reason": "not requested"}))
    session_close = timestamp(packet["run"]["session"]["close"])
    near_close = session_close if checkpoint == "CLOSE_1M" else None
    for raw_row in raw.get("observations", []):
        row = normalize_observation(raw_row, now, near_close, session_close)
        source = by_source.get(row["source_id"])
        if not source:
            raise ValueError("observation references unknown source")
        if source["retention_allowed"] is not True:
            row.update(value=None, status="UNAVAILABLE", reason="retention not admitted")
            row["freshness"] = "UNAVAILABLE"
        row["expected_freshness"] = source["expected_freshness"]
        packet["observations"].append(row)
    for h in raw.get("history", []):
        source = by_source.get(h.get("source_id"))
        if not source:
            raise ValueError("history references unknown source")
        if source["retention_allowed"] is not True:
            continue
        record = {key: h.get(key) for key in (
            "id", "symbol", "dates", "closes", "adjustment", "session",
            "source_id", "retrieved_at")}
        record.update(ohlc_ranges(h) or {})
        if h.get("feed") == ALL_EXCHANGES:
            record["feed"] = ALL_EXCHANGES
        packet["history"].append(record)
    packet["rates_history"] = rates_history_record(raw.get("rates_history"), by_source, now)
    for field in ("events", "context_items"):
        for item in raw.get(field, []):
            source = by_source.get(item.get("source_id"))
            if not source:
                raise ValueError("item references unknown source")
            if source["retention_allowed"] is not True:
                continue
            required = ("id", "title", "source_id")
            if not all(isinstance(item.get(k), str) and item[k] for k in required):
                raise ValueError("malformed event/context item")
            if field == "context_items":
                record = context_record(item, now, packet["context_items"])
                if record is not None:
                    record["freshness"] = "DATED"
                    record["expected_freshness"] = source["expected_freshness"]
                    packet[field].append(record)
                continue
            if item.get("published_at") and timestamp(item["published_at"]) > now:
                continue
            record = {k: item.get(k) for k in (*required, "published_at", "checked_at",
                                               "scheduled_at", "status")}
            if field == "events":
                record.update(event_extras(item))
                when = timestamp(record["scheduled_at"])
                checked = timestamp(record["checked_at"] or source["retrieved_at"])
                if not now - timedelta(hours=24) <= checked <= now + timedelta(minutes=5):
                    continue
                session = packet["run"]["session"]
                event_date = when.astimezone(ET).date().isoformat()
                days = {now.astimezone(ET).date().isoformat(), session["next_session"]}
                if record.get("stated_time"):
                    # An issuer-announced event (a results call) is also upcoming during today's session when it falls
                    # in the exchange session after today: Nov 16's opening page lists Nov 17's call. Calendar events
                    # keep the shared horizon unchanged.
                    days.add(following_session(now))
                if event_date not in days:
                    continue
                record["freshness"] = "DATED"
                record["expected_freshness"] = source["expected_freshness"]
                record["scheduled_at_et"] = when.astimezone(ET).isoformat()
                record["session_date"] = event_date
                # Next-session items are carried for continuity; they are never "today".
                record["session_relation"] = ("NEXT SESSION" if event_date != now.astimezone(ET).date().isoformat()
                                              else session_relation(when, timestamp(session["open"]),
                                                                    timestamp(session["close"])))
            packet[field].append(record)
    identities = [row.get("id") for key in ("observations", "history", "events", "context_items")
                  for row in packet[key]]
    if (len(set(identities)) != len(identities)
            or any(not isinstance(i, str) or not re.fullmatch(r"[a-zA-Z][\w-]{0,79}", i)
                   for i in identities)):
        raise ValueError("invalid or duplicate evidence ID")
    return packet


RATES_HISTORY_KEYS = {"treasury", "treasury-real", "nyfed-sofr", "nyfed-effr"}


def _real_date(text):
    try:
        date.fromisoformat(text)
    except ValueError:
        return False
    return True


def _finite(value):
    return (not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value))


def rates_history_record(raw, by_source, now):
    """The dated official rates history (`collect.treasury_series`, `collect.funding_series`), admitted fail-closed.

    Each series must come from its own AVAILABLE or DEGRADED source with retention allowed; every entry is a strictly
    increasing ISO date before today (ET) with finite values. A malformed series is dropped whole, never repaired, and
    its absence is the rates module's to state. The record is not evidence: the rows `rates.py` derives from it are."""
    result = {}
    today = now.astimezone(ET).date().isoformat()
    for key, record in (raw or {}).items() if isinstance(raw, dict) else ():
        source = by_source.get(key)
        if (key not in RATES_HISTORY_KEYS or not isinstance(record, dict) or record.get("source_id") != key
                or not source or source["retention_allowed"] is not True
                or source["status"] not in ("AVAILABLE", "DEGRADED")):
            continue
        series, previous, ok = [], "", isinstance(record.get("series"), list)
        for entry in record.get("series") or [] if ok else []:
            day = entry.get("date") if isinstance(entry, dict) else None
            if not (isinstance(day, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and _real_date(day)
                    and previous < day < today):
                ok = False
                break
            previous = day
            if key.startswith("treasury"):
                values = entry.get("values")
                if not (isinstance(values, dict) and values and all(
                        isinstance(k, str) and _finite(v) for k, v in values.items())):
                    ok = False
                    break
                series.append(dict(date=day, values=dict(values)))
            else:
                if not _finite(entry.get("rate")):
                    ok = False
                    break
                series.append({k: entry[k] for k in ("date", "rate", "revised", "volume_bn", "target") if k in entry})
        if ok and series:
            result[key] = dict(source_id=key, retrieved_at=record.get("retrieved_at"), series=series,
                               note=str(record.get("note") or ""))
    return result


WINDOWS = {"daily return": "1s", "twenty-session return": "20s", "fifty-session average": "50s",
           "distance from 50DMA": "50s", "regular close": "1s", "daily par yield": "1d",
           "daily yield change": "1d", "curve spread": "1d", "daily spread change": "1d",
           "premarket return": "intraday", "intraday return": "intraday",
           "five-session yield change": "5s", "twenty-session yield change": "20s",
           "five-session real yield change": "5s", "twenty-session real yield change": "20s",
           "five-session inflation compensation change": "5s", "twenty-session inflation compensation change": "20s",
           "twenty-session yield volatility": "20s", "volatility percentile, 252 sessions": "252s",
           "overnight reference rate": "1d", "daily rate change": "1d", "funding spread": "1d"}


# `close_feed` on a row, `feed` on a history: its closes are those of all US exchanges (`official_prior_close`). A row
# measured from IEX's own closes carries no mark, as every row before December 2026.
ALL_EXCHANGES = "sip"


def metric_identity(row):
    """Stable identity for comparisons across runs: instrument, metric, window, benchmark, basis.

    Evidence IDs such as `SPY-daily` are unique only within a run; this identity is what
    makes a later observation of the same measurement mathematically comparable.
    """
    metric = row.get("metric") or ""
    benchmark = metric.removeprefix("relative to ") if metric.startswith("relative to ") else None
    window = "20s" if benchmark else WINDOWS.get(metric, row.get("frequency") or "unknown")
    if row.get("revised_month"):
        window = row["revised_month"]  # each revised month is its own measurement
    basis = (f"{row['adjustment']}/regular_close" if row.get("adjustment")
             else row.get("baseline") or "unspecified")
    if row.get("close_feed") == ALL_EXCHANGES:
        basis += "/all US exchanges"  # the same share, another close: never one measurement with a row of IEX's
    identity = dict(instrument=row.get("topic"), metric=metric, window=window,
                    benchmark=benchmark, basis=basis)
    identity["key"] = "|".join(str(identity[k] or "-")
                               for k in ("instrument", "metric", "window", "benchmark", "basis"))
    return identity


def annotate_identity(packet):
    for field in ("observations", "derived"):
        for row in packet[field]:
            row["identity"] = metric_identity(row)
    return packet


def finalize_coverage(packet):
    annotate_identity(packet)
    anchors = {r["topic"] for r in packet["derived"] if r["metric"] == "daily return"}
    calendars = [s for s in packet["sources"] if s["kind"] == "calendar"]
    missing = [f"{s} prior-close history unavailable" for s in ("SPY", "QQQ") if s not in anchors]
    missing += [f"{s['name']}: {s['reason'] or s['status']}" for s in packet["sources"]
                if s["status"] != "AVAILABLE"]
    missing += [f"{r['topic']}: {r['reason']}" for r in packet["observations"]
                if r["status"] not in USABLE]
    missing += packet.get("history_errors", [])
    if packet.get("history_lag"):
        lag = packet["history_lag"]
        missing.append(f"Daily history through {lag['history_through']}: the completed "
                       f"{lag['completed_session']} daily bar was not yet published, so 20D, "
                       "relative, and 50D context lag one session")
    intraday = [r for r in packet["observations"] if r["frequency"] == "intraday" and r["status"] in USABLE]
    has_current = bool(intraday)
    provisional = bool(intraday) and all(r["status"] == "PROVISIONAL" for r in intraday)
    if provisional:
        missing.append(f"Session-ending prints are provisional trades from the final "
                       f"{NEAR_CLOSE_WINDOW.seconds // 60} minutes before the close, not official closing bars")
    calendar_complete = {s["id"] for s in calendars if s["status"] == "AVAILABLE"
                         and s["coverage_date"] == packet["run"]["session"]["date"]}
    # CPI coverage is partial when the CPI source failed or any of its measures is unavailable. Keep this scoped to the
    # contract being repaired; it does not change readiness semantics for the other release families.
    incomplete_cpi = (any(s["id"] == "bls-cpi" and s["status"] not in USABLE for s in packet["sources"])
                      or any(r["source_id"] == "bls-cpi" and r["frequency"] == "release"
                             and r["status"] not in USABLE for r in packet["observations"]))
    ready = ({"SPY", "QQQ"} <= anchors and {"bls", "bea"} <= calendar_complete
             and not incomplete_cpi)
    usable = bool(packet["derived"] or packet["events"] or packet["context_items"]
                  or any(r["status"] in USABLE for r in packet["observations"]))
    status = "READY" if ready else "PARTIAL" if usable else "INSUFFICIENT"
    core_present = {"SPY", "QQQ"} <= anchors
    bootstrap = ("BASELINE" if not packet.get("previous") else
                 "FULL" if core_present else "PARTIAL")
    missing_domains = []
    if not core_present:
        missing_domains.append("equity prior-close history")
    if not has_current:
        missing_domains.append("current prints unavailable")
    if not any(r["metric"] == "daily yield change" for r in packet["observations"]):
        missing_domains.append("current Treasury change")
    packet["coverage"] = dict(status=status, bootstrap=bootstrap, current_premarket=has_current,
        limitations=list(dict.fromkeys(missing)), missing_domains=missing_domains,
        horizon=("Provisional session-ending prints available; not official closing bars."
                 if provisional else "Timestamped intraday observations available; see individual clocks."
                 if has_current else "Previous-close / dated context only; no timestamped current prints."))
    checkpoint = packet["run"]["checkpoint"]
    basis = [CHECKPOINT_TITLES.get(checkpoint, checkpoint.replace("_", " ").title()),
             "prior close", "Treasury prior-close/current as available",
             "provisional session-ending prints" if provisional
             else "current prints available" if has_current else "current prints unavailable",
             ("sector ETF proxies present; constituent breadth unavailable"
              if any(r.get("topic") in SECTOR_ETFS for r in packet["derived"])
              else "no sector ETF proxies; constituent breadth unavailable")]
    has_credit = any(
        any(tok in (row.get(k) or "").lower() for tok in ("oas", "credit"))
        for row in (*packet["observations"], *packet["derived"])
        for k in ("topic", "metric", "source_id")
    )
    if not has_credit:
        basis.append("credit spreads / HYG / LQD unmeasured")
    if packet["run"]["session"].get("session_gap"):
        basis.append("session gap / holiday")
    packet["coverage"]["basis"] = "Basis: " + " · ".join(basis)
    # Integration state is retained for the ledger, not the reading line.
    packet["coverage"]["calendar"] = ("checked" if any(s["status"] == "AVAILABLE" for s in calendars)
                                      else "unavailable")
    return packet


def evidence_catalog(packet):
    return {r["id"]: r for key in ("observations", "derived", "events", "context_items")
            for r in packet[key] if r.get("status", "AVAILABLE") in EVENT_STATES}


MODEL_RECORD_FIELDS = ("id", "topic", "metric", "value", "unit", "baseline", "observed_at",
                       "source_id", "status", "reason", "frequency", "freshness",
                       "expected_freshness", "magnitude", "identity", "window_start", *RELEASE_FIELDS, *ISSUER_FIELDS)


# A scheduled release is not a measurement: the analyst needs what it is, when it is and where it falls in the
# session (to read it, or to time a watch to it with EVENT(<id>)), and none of its collection plumbing.
MODEL_EVENT_FIELDS = ("id", "title", "scheduled_at", "session_relation", "source_id", "status")


# A dated context item is not a measurement either: what it says (title, bounded summary, attribution), when it was
# published (an instant, or only a date), where it is (its exact URL) and its source. Never its article body.
MODEL_CONTEXT_FIELDS = ("id", "title", "summary", "attribution", "published_at", "published_on", "source_id", "url",
                        "status")


def compact_model_record(row):
    """Keep editorial facts and freshness while dropping repeated collection plumbing."""
    return {key: row[key] for key in MODEL_RECORD_FIELDS if key in row}


def compact_model_event(row):
    return {key: row[key] for key in MODEL_EVENT_FIELDS if key in row}


def compact_model_context(row):
    return {key: row[key] for key in MODEL_CONTEXT_FIELDS if row.get(key) is not None}


def model_packet(packet):
    from .curve import stale_movement  # the curve owns its freshness rule and imports this module
    result = copy.deepcopy(packet)
    allowed = {s["id"] for s in packet["sources"] if s["llm_allowed"] is True}
    result.pop("history", None)
    result.pop("rates_history", None)
    result.pop("rates", None)
    for field in ("observations", "derived", "events", "context_items"):
        compact = (compact_model_event if field == "events" else
                   compact_model_context if field == "context_items" else compact_model_record)
        result[field] = [compact(r) for r in result[field]
                         if r.get("source_id") in allowed and r.get("status") in EVENT_STATES
                         and not stale_movement(packet, r) and not r.get("page_only")]
    result["sector_leadership"] = dict(
        top=[compact_model_record(r) for r in result.get("sector_leadership", {}).get("top", [])
             if r.get("source_id") in allowed and r.get("status") in EVENT_STATES],
        bottom=[compact_model_record(r) for r in result.get("sector_leadership", {}).get("bottom", [])
                if r.get("source_id") in allowed and r.get("status") in EVENT_STATES])
    permitted_ids = set(evidence_catalog(result))
    result["attention"] = [{key: a[key] for key in
                             ("id", "symbol", "reason", "evidence_ids", "horizon", "date")
                             if key in a} for a in result["attention"]
                           if set(a["evidence_ids"]) <= permitted_ids]
    result["sources"] = [{key: s[key] for key in
                           ("id", "name", "kind", "status", "reason", "expected_freshness",
                            "provider", "feed", "plan", "data_delay", "coverage_date",
                            "coverage_symbols") if key in s}
                          for s in result["sources"] if s["id"] in allowed]
    result["run"] = {key: result["run"][key] for key in
                      ("mode", "checkpoint", "target_time", "session") if key in result["run"]}
    result["coverage"] = {key: result["coverage"][key] for key in
                           ("status", "bootstrap", "current_premarket", "basis", "missing_domains",
                            "horizon") if key in result["coverage"]}
    result["cuttingboard"] = {"status": "QUOTED_SEPARATELY_BY_RENDERER"}
    return result
