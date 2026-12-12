"""The market session timeline: where the clock is in the U.S. trading day, per venue, and what the Brief collects.

Pure functions. Input: a UTC instant, the optional timeline configuration, an optional last observation and the
current checkpoint. Output: a plain view for `_session_timeline.html.j2`. Nothing here reads the network, a clock or the
reader's zone: a viewer-local zone is only ever resolved in the reader's browser.

Calendars are not duplicated. Sessions, holidays and early closes come from `schedule.checkpoint_session` (the
exchange calendar behind the Brief's own checkpoints); `schedule.next_checkpoint`, `current_phase`,
`next_session_date` and `prior_session_date` supply the Brief's own schedule statements.

Three kinds of fact are kept apart on the page and in this module, and are never merged into one claim:

* venue windows (what the exchange, the Nasdaq night session and the ATS overnight lane are documented to do),
* measurement coverage and the last successful observation (what the Brief itself collects),
* the next scheduled publication (the Brief's own schedule).

The overnight lanes are documentation, not observation: the Nasdaq night session is a configured entry whose status
is a field (default: expected, pending SIP readiness; the page never says it has begun), and the ATS overnight lane
(Alpaca BOATS) is indicative and not collected by the Brief. Sources: mi-weekend-01/wp4/FACTS-PRIMARY.md.
"""

import json
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from . import experiments, schedule
from .schedule import CHECKPOINT_KINDS, CHECKPOINTS, ET

ROOT = Path(__file__).resolve().parents[2]
CONFIG_PATH = ROOT / "config" / "experiments.json"
FLAG = "session_timeline"
UTC = timezone.utc

VENUES = ("exchange", "ats")
# Hours after which a print belongs to the FOLLOWING calendar day's trade date. Exchange: Nasdaq "9:00 p.m. to
# Midnight: Trades will be reported with the next calendar day's trade date"; ATS (Alpaca): the overnight session
# "technically occurs on the evening before the trade date" and starts at 20:00 ET.
TRADE_DATE_CUTOFF = {"exchange": time(21, 0), "ats": time(20, 0)}
EXCHANGE_PAUSE = (time(20, 0), time(21, 0))  # "1-hour industry-wide trading pause from 8 p.m. to 9 p.m. ET"

DEFAULT_CONFIG = {
    "enabled": False,
    "night_session": {
        "label": "Nasdaq night session",
        "venue": "exchange",
        # A field, not a fact: the page never says the session has begun. Nasdaq's hub: "currently expected to occur
        # on Sunday, December 6, 2026, pending SIP readiness as well as any applicable SEC rule changes."
        "status": "expected, pending SIP readiness",
        "expected_start_date": "2026-12-06",
        "start_et": "21:00", "end_et": "04:00",
        # Evenings (Monday=0 ... Sunday=6) on which a window may start: Sunday through Friday. An evening whose next
        # calendar day is not an exchange session never runs (see `overnight_runs`), so Friday is inert.
        "start_weekdays": [6, 0, 1, 2, 3, 4],
    },
    "ats_overnight": {
        "label": "ATS overnight (Alpaca BOATS)",
        "venue": "ats",
        "status": "indicative; not collected by the Brief",
        "start_et": "20:00", "end_et": "04:00",
        "start_weekdays": [6, 0, 1, 2, 3, 4],
    },
    "extended": {"premarket_start_et": "04:00", "after_hours_end_et": "20:00",
                 "early_close_after_hours_end_et": "17:00"},
    "horizon_days": 9,
}

LABELS = {"PRE": "Pre-market", "REGULAR": "Regular session", "AFTER": "After-hours", "NIGHT": "Night session",
          "ATS": "ATS overnight", "CLOSED": "Closed"}
SHORT = {"PRE": "Pre", "REGULAR": "Regular", "AFTER": "After", "NIGHT": "Night", "ATS": "ATS"}
LANES = (("exchange", "Exchange sessions", "pre-market, regular, after-hours", ("PRE", "REGULAR", "AFTER")),
         ("night", None, None, ("NIGHT",)), ("ats", None, None, ("ATS",)))
KIND_WORDS = {"synthesis": "analysis written", "refresh": "prices refreshed", "close": "close snapshot"}


# --- configuration ------------------------------------------------------------------------------------------

def load_config(path=None):
    """The `session_timeline` section of config/experiments.json merged over the defaults (flag default OFF).

    Fails off: with the registry flag off (no explicit path) nothing else is read; a file that is missing, is not
    valid JSON, or whose root (or section) is not an object yields the defaults, which are off."""
    config = json.loads(json.dumps(DEFAULT_CONFIG))
    if path is None and not experiments.enabled(FLAG):
        return config
    try:
        document = json.loads(Path(path or CONFIG_PATH).read_text())
    except (OSError, ValueError):
        return config
    if not isinstance(document, dict):
        return config
    stored = document.get(FLAG, {})
    if not isinstance(stored, dict):
        stored = {}
    for key, value in stored.items():
        if isinstance(value, dict) and isinstance(config.get(key), dict):
            config[key].update(value)
        else:
            config[key] = value
    if path is None:
        # one registry: flags.session_timeline in config/experiments.json (experiments.py), read where every flag is;
        # an explicit path keeps that file's own section `enabled`
        config["enabled"] = experiments.enabled(FLAG)
    return config


def enabled(config=None):
    return bool((config if config is not None else load_config()).get("enabled"))


# --- calendar helpers (thin wrappers over schedule.py) -------------------------------------------------------

def _hm(text):
    hour, minute = text.split(":")
    return int(hour), int(minute)


def _at(day, hhmm):
    hour, minute = _hm(hhmm)
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=ET).astimezone(UTC)


def _noon(day):
    return datetime(day.year, day.month, day.day, 12, 0, tzinfo=ET).astimezone(UTC)


def day_info(day):
    """The exchange calendar's facts for one Eastern date: session or not, and the regular open and close (UTC)."""
    info = schedule.checkpoint_session(_noon(day), "PREMARKET")
    if not info["trading_day"]:
        return dict(date=day, trading=False, open=None, close=None, early=False)
    close = datetime.fromisoformat(info["exchange_close"])
    return dict(date=day, trading=True, open=datetime.fromisoformat(info["exchange_open"]), close=close,
                early=close.astimezone(ET).time() != time(16, 0))


def is_session(day):
    return day_info(day)["trading"]


def next_session_on_or_after(day):
    """The first exchange session on or after an Eastern date (holidays and weekends skipped)."""
    return date.fromisoformat(schedule.checkpoint_session(_noon(day), "PREMARKET")["session_date"])


def trade_date(when, venue):
    """The trade date of a print, applied once, here: `(timestamp, venue) -> ISO date`, or None.

    A print at or after the venue's evening cutoff belongs to the FOLLOWING calendar day's trade date: 21:00 ET for the
    exchange (Nasdaq: "9:00 p.m. to Midnight: Trades will be reported with the next calendar day's trade date"),
    20:00 ET for the ATS overnight lane (Alpaca: it "technically occurs on the evening before the trade date").
    Midnight to the cutoff carries the current day's. The result then rolls forward to the next exchange session, so
    weekends and NYSE holidays are skipped. The exchange has no session between 20:00 and 21:00 ET (a pause): there
    is no trade date for a print there, so the answer is None, never a guess. Eastern time is the only clock used,
    so DST changes need no special case.
    """
    if venue not in VENUES:
        raise ValueError("venue must be 'exchange' or 'ats'")
    if when.tzinfo is None:
        raise ValueError("an aware timestamp is required")
    local = when.astimezone(ET)
    clock = local.time()
    if venue == "exchange" and EXCHANGE_PAUSE[0] <= clock < EXCHANGE_PAUSE[1]:
        return None
    day = local.date() + timedelta(days=1) if clock >= TRADE_DATE_CUTOFF[venue] else local.date()
    return next_session_on_or_after(day).isoformat()


def overnight_runs(evening):
    """Whether an overnight window that would start on this Eastern evening runs: its trade date (the next calendar
    day) must be an exchange session. This is Alpaca's "the whole overnight session immediately preceding a full
    holiday does not run", read from the calendar rather than inferred from the weekday. Early-close days run their
    full overnight window."""
    return is_session(evening + timedelta(days=1))


# --- windows -------------------------------------------------------------------------------------------------

def windows(first_day, last_day, config=None):
    """Every venue window that starts on an Eastern date in [first_day, last_day], as dicts sorted by start.

    code, lane, venue, start/end (UTC), trade_date (from `trade_date`, the only place trade dates are decided),
    early_close and the configured status."""
    config = config or DEFAULT_CONFIG
    ext = config["extended"]
    out = []
    day = first_day
    while day <= last_day:
        info = day_info(day)
        if info["trading"]:
            after_end = _at(day, ext["early_close_after_hours_end_et"] if info["early"] else ext["after_hours_end_et"])
            parts = (("PRE", _at(day, ext["premarket_start_et"]), info["open"]),
                     ("REGULAR", info["open"], info["close"]), ("AFTER", info["close"], after_end))
            for code, start, end in parts:
                out.append(dict(code=code, lane="exchange", venue="exchange", start=start, end=end,
                                trade_date=trade_date(start, "exchange"), early=info["early"], status=""))
        for key, code in (("night_session", "NIGHT"), ("ats_overnight", "ATS")):
            entry = config[key]
            if day.weekday() not in entry["start_weekdays"] or not overnight_runs(day):
                continue
            expected = entry.get("expected_start_date")
            if expected and day < date.fromisoformat(expected):
                continue
            start = _at(day, entry["start_et"])
            end = _at(day + timedelta(days=1), entry["end_et"])
            out.append(dict(code=code, lane="night" if code == "NIGHT" else "ats", venue=entry["venue"], start=start,
                            end=end, trade_date=trade_date(start, entry["venue"]), early=False,
                            status=entry["status"]))
        day += timedelta(days=1)
    return sorted(out, key=lambda w: (w["start"], w["end"]))


def lane_state(lane_windows, now):
    """The lane at `now`: the window it is inside (start <= now < end, so a boundary instant belongs to the window
    that begins there) and the next boundary strictly after `now`, with the window that begins at it (None: the lane
    goes quiet). Mirrored, line for line in meaning, by the page script; a test compares the two."""
    inside = next((w for w in lane_windows if w["start"] <= now < w["end"]), None)
    if inside:
        at = inside["end"]
        following = next((w for w in lane_windows if w["start"] == at), None)
        return dict(inside=inside, next_at=at, next_window=following)
    upcoming = next((w for w in lane_windows if w["start"] > now), None)
    if upcoming:
        return dict(inside=None, next_at=upcoming["start"], next_window=upcoming)
    return dict(inside=None, next_at=None, next_window=None)


# --- text -----------------------------------------------------------------------------------------------------

def clock_text(moment):
    """An instant with its clocks and nothing else: Eastern (offset in force) and UTC."""
    et = moment.astimezone(ET)
    utc = moment.astimezone(UTC)
    return dict(et=f"{et:%a %b} {et.day} {et:%H:%M} {et.tzname()}", utc=f"{utc:%b} {utc.day} {utc:%H:%M} UTC",
                et_short=f"{et:%H:%M} {et.tzname()}", utc_short=f"{utc:%H:%M} UTC", iso=utc.isoformat())


def window_span(start, end):
    """A window's Eastern hours; the weekday is added when it ends on another Eastern date (overnight windows)."""
    a, b = start.astimezone(ET), end.astimezone(ET)
    if a.date() == b.date():
        return f"{a:%H:%M}–{b:%H:%M} ET"
    return f"{a:%a %H:%M}–{b:%a %H:%M} ET"


def span_text(delta):
    minutes = int(delta.total_seconds() // 60)
    days, rest = divmod(minutes, 1440)
    hours, mins = divmod(rest, 60)
    if days:
        return f"{days} d {hours} h"
    return f"{hours} h {mins:02d} m" if hours else f"{mins} m"


def _day_kind(info):
    if info["trading"]:
        return "early close: regular session ends 13:00 ET" if info["early"] else "regular trading day"
    return "weekend: no exchange session" if info["date"].weekday() >= 5 else "exchange holiday: no session"


# --- the view --------------------------------------------------------------------------------------------------

def last_observation_from_packet(packet):
    """The latest successful source retrieval the run itself recorded; None when the evidence carries none."""
    stamps = []
    for source in packet.get("sources", []):
        if source.get("status") == "AVAILABLE" and source.get("retrieved_at"):
            try:
                stamps.append(datetime.fromisoformat(source["retrieved_at"]))
            except ValueError:
                continue
    if not stamps:
        return None
    return dict(at=max(stamps).astimezone(UTC).isoformat(),
                basis="latest source retrieval recorded in this run's own evidence")


def generated_at(packet):
    """The page's own generation instant: the run's own start, in UTC. Never the wall clock."""
    run = packet["run"]
    return datetime.fromisoformat(run.get("actual_started_at") or run["target_time"]).astimezone(UTC)


def for_packet(packet, config=None):
    """The view for one render, or None when the `session_timeline` flag is off (the page is then unchanged)."""
    config = config if config is not None else load_config()
    if not enabled(config):
        return None
    current = None if packet["run"].get("commissioning") else packet["run"]["checkpoint"]
    return build(generated_at(packet), config, current_checkpoint=current,
                 last_observation=last_observation_from_packet(packet))


def _pct(moment, start, end):
    return max(0.0, min(100.0, (moment - start) / (end - start) * 100))


def build(now, config=None, current_checkpoint=None, last_observation=None):
    """The timeline view for `now` (aware, any zone). Pure."""
    config = config or load_config()
    now = now.astimezone(UTC)
    today = now.astimezone(ET).date()
    axis_start = datetime(today.year, today.month, today.day, tzinfo=ET).astimezone(UTC)
    nxt = today + timedelta(days=1)
    axis_end = datetime(nxt.year, nxt.month, nxt.day, tzinfo=ET).astimezone(UTC)
    horizon = int(config.get("horizon_days", 9))
    all_windows = windows(today - timedelta(days=1), today + timedelta(days=horizon), config)
    by_lane = {lane: [w for w in all_windows if w["lane"] == lane] for lane, *_ in LANES}
    info = day_info(today)

    # Lanes: the segments that touch the Eastern day on the axis.
    lanes = []
    for lane, title, sub, _codes in LANES:
        entry = {"night": config["night_session"], "ats": config["ats_overnight"]}.get(lane, {})
        segments = []
        for w in by_lane[lane]:
            if w["end"] <= axis_start or w["start"] >= axis_end:
                continue
            left, right = _pct(w["start"], axis_start, axis_end), _pct(w["end"], axis_start, axis_end)
            width = right - left
            segments.append(dict(
                code=w["code"], label=LABELS[w["code"]], short=SHORT[w["code"]], left=round(left, 3),
                width=round(width, 3), mid=round(left + width / 2, 3),
                long_label=width >= 14, short_label=width >= 14,
                from_before=w["start"] < axis_start, runs_after=w["end"] > axis_end,
                start=clock_text(w["start"]), end=clock_text(w["end"]),
                span=window_span(w["start"], w["end"]),
                trade_date=w["trade_date"], venue=w["venue"], status=w["status"]))
        lanes.append(dict(id=lane, title=title or entry["label"], sub=sub or entry["status"],
                          status=entry.get("status", ""), venue_word="exchange" if lane != "ats" else "ATS",
                          segments=segments))

    # The Brief's own schedule for this Eastern day (statement a). A checkpoint is a point observation.
    today_cps = []
    for cp in CHECKPOINTS:
        item = schedule.checkpoint_session(_noon(today), cp)
        if item["session_date"] != today.isoformat():
            continue
        at = datetime.fromisoformat(item["scheduled_at"])
        today_cps.append(dict(checkpoint=cp, kind=CHECKPOINT_KINDS[cp], title=item["title"],
                              applicable=item["applicable"], at=clock_text(at),
                              pct=round(_pct(at, axis_start, axis_end), 3), when=at))
    live = [c for c in today_cps if c["applicable"]]
    coverage_rows = []
    for w in all_windows:
        if w["end"] <= axis_start or w["start"] >= axis_end:
            continue
        # The close checkpoint is a close-cut retrieval (regular-session prints through the close, after-hours trades
        # excluded): it is never counted as after-hours coverage, even though its time falls after 16:00.
        inside = [c for c in live if w["start"] <= c["when"] < w["end"]
                  and not (c["kind"] == "close" and w["code"] == "AFTER")]
        coverage_rows.append(dict(code=w["code"], label=LABELS[w["code"]], span=window_span(w["start"], w["end"]),
                                  count=len(inside),
                                  last=inside[-1]["at"]["et_short"] if inside else "",
                                  ends_before=bool(inside) and inside[-1]["when"] < w["end"] - timedelta(minutes=1)))
    skipped = [c for c in today_cps if not c["applicable"]]

    # Statement (c): the schedule's own next publication. Statement (b): the run's own evidence, or unknown.
    upcoming = schedule.next_checkpoint(now, current_checkpoint)
    upcoming_at = datetime.fromisoformat(upcoming["scheduled_at"])
    observation = None
    if last_observation and last_observation.get("at"):
        seen = datetime.fromisoformat(last_observation["at"]).astimezone(UTC)
        observation = dict(at=clock_text(seen), basis=last_observation.get("basis", ""))

    states = {lane: lane_state(by_lane[lane], now) for lane, *_ in LANES}

    def describe(state):
        inside, following = state["inside"], state["next_window"]
        return dict(code=inside["code"] if inside else "CLOSED", label=LABELS[inside["code"] if inside else "CLOSED"],
                    trade_date=inside["trade_date"] if inside else None,
                    next=None if state["next_at"] is None else dict(
                        at=clock_text(state["next_at"]), after=span_text(state["next_at"] - now),
                        to=following["code"] if following else "CLOSED",
                        to_label=LABELS[following["code"]] if following else "Closed",
                        trade_date=following["trade_date"] if following else None))
    now_state = {lane: describe(state) for lane, state in states.items()}

    # The embedded data the page script recomputes from (UTC instants only; the viewer's zone is never guessed).
    checkpoints = []
    for offset in range(horizon + 1):
        day = today + timedelta(days=offset)
        for cp in CHECKPOINTS:
            item = schedule.checkpoint_session(_noon(day), cp)
            if item["session_date"] == day.isoformat() and item["applicable"]:
                checkpoints.append([item["scheduled_at"], item["title"], item["kind"]])
    days = {}
    for offset in range(-1, horizon + 1):
        day = today + timedelta(days=offset)
        di = day_info(day)
        days[day.isoformat()] = _day_kind(di)
    data = dict(
        generated=now.isoformat(), axis=[axis_start.isoformat(), axis_end.isoformat()],
        labels=LABELS, short=SHORT,
        lanes={lane: [dict(code=w["code"], start=w["start"].isoformat(), end=w["end"].isoformat(),
                           trade_date=w["trade_date"]) for w in ws] for lane, ws in by_lane.items()},
        checkpoints=checkpoints, days=days,
        night_status=config["night_session"]["status"], ats_status=config["ats_overnight"]["status"],
        horizon_end=windows_end(all_windows, today, horizon).isoformat())

    ticks = []
    for hour in range(0, 25, 4):
        day = today + timedelta(days=1) if hour == 24 else today
        moment = datetime(day.year, day.month, day.day, hour % 24, tzinfo=ET).astimezone(UTC)
        ticks.append(dict(pct=round(_pct(moment, axis_start, axis_end), 3), label="24" if hour == 24 else f"{hour:02d}",
                          edge="start" if hour == 0 else "end" if hour == 24 else "mid"))
    return dict(
        generated=clock_text(now), generated_iso=now.isoformat(), today=today, day_kind=_day_kind(info),
        close_text=f"{info['close'].astimezone(ET):%H:%M} ET" if info["trading"] else "",
        day_text=f"{today:%A %B} {today.day}, {today.year}", axis_hours=round((axis_end - axis_start).total_seconds()
                                                                              / 3600, 2),
        ticks=ticks, lanes=lanes, now_pct=round(_pct(now, axis_start, axis_end), 3),
        checkpoints=[{k: v for k, v in c.items() if k != "when"} for c in today_cps],
        coverage=dict(rows=coverage_rows, live=len(live), skipped=[c["title"] for c in skipped],
                      close_cut=[c["at"]["et_short"] for c in live if c["kind"] == "close"],
                      first=live[0]["at"] if live else None, last=live[-1]["at"] if live else None,
                      brief_phase=schedule.CHECKPOINT_TITLES[schedule.current_phase(now)]),
        observation=observation,
        publication=dict(title=upcoming["title"], kind=upcoming["kind"], at=clock_text(upcoming_at),
                         after=span_text(upcoming_at - now), session_date=upcoming["session_date"]),
        state=now_state, night_status=config["night_session"]["status"], ats_status=config["ats_overnight"]["status"],
        table=[dict(lane=lane["title"], **seg) for lane in lanes for seg in lane["segments"]],
        data=data, labels=LABELS, kind_words=KIND_WORDS)


def windows_end(all_windows, today, horizon):
    """The last instant the embedded schedule is complete for: end of the final Eastern day it covers."""
    last = today + timedelta(days=horizon + 1)
    return datetime(last.year, last.month, last.day, tzinfo=ET).astimezone(UTC)
