"""Fed decision days on the native page (MI-EDITORIAL-04, dated flag `event_day`, off by default).

Display only and deterministic: the reviewed calendar (`event_calendar`), this edition's own packet and the packets of
earlier editions. Nothing is fetched or estimated, no record or request changes, and no cause is named.

  ahead   at the head of What matters next, before the event: the decision's clocks (the previous session's close
          edition and the decision day until the statement), or on a derived minutes day the minutes' clock
  since   once this edition's own evidence holds the Fed's statement: SPY, QQQ and GLD at the last prints an earlier
          edition of that session recorded before it, beside this edition's prints; on the next session's premarket,
          beside the decision day's close edition, with the premarket prints on their own basis

A part whose inputs are not all there is left out whole. Any defect leaves the page as it was, with one log line.
"""

from datetime import datetime, timedelta

from . import event_calendar, experiments
from .curve import FOMC_STATEMENT, QUOTE_TIME, release_notes
from .evidence import ET, FED_STATEMENT, USABLE, timestamp
from .fed_decision import CHANGE, LOWER, UPPER

SYMBOLS = ("SPY", "QQQ", "GLD")
BASIS = "versus previous regular close"
PRESS_CONFERENCE = timedelta(hours=1)  # how long a print is said to fall during it: 2:30 to 3:30 PM New York
CONTIGUOUS = timedelta(days=4)  # adjacent fed funds dates: a weekend and a holiday apart at most


def view(packet, earlier=(), calendar=None):
    """What the page adds for a Fed event, `{ahead, since}`, or None: nothing to say, the flag off, or a defect."""
    try:
        if not experiments.dated("event_day", packet["run"]["session"]["date"]):
            return None
        meetings = event_calendar.load() if calendar is None else calendar
        if not meetings:
            return None
        found = dict(ahead=_ahead(packet, meetings), since=_since(packet, earlier, meetings))
        found["notice"] = _notice(found["ahead"], found["since"], packet, meetings)
        return found if any(found.values()) else None
    except Exception as exc:  # noqa: BLE001 - any at all: a display-only part never costs an edition
        print(f"Event day: left out ({type(exc).__name__})", flush=True)
        return None


# -- words -----------------------------------------------------------------------------------------------------------

def _clock(when, both=False):
    """`12:00 PM`, or with `both` the page's own pair: `12:00 PM Vancouver time (2:00 PM ET)`."""
    from .render import new_york, pacific_time  # render imports the modules this one stands beside
    label = pacific_time(when.isoformat())
    return f"{label} ({new_york(when, False)})" if both else label.removesuffix(" Vancouver time")


def _date(day):
    from .render import short_date
    return short_date(day.isoformat())


def _day(iso):
    from .render import short_date
    return short_date(iso)


def _dates(meeting):
    first, last = meeting["first_day"], meeting["decision_day"]
    if first == last:
        return f"{last:%B} {last.day}"
    return f"{first:%B} {first.day}–" + (f"{last.day}" if first.month == last.month else f"{last:%B} {last.day}")


def _range(low, high):
    return f"{low:.2f}–{high:.2f}%"


# -- under the deck ----------------------------------------------------------------------------------------------------

def _notice(ahead, since, packet, meetings):
    """One line under the deck that points at the part below: a decision ahead, or the statement behind. The words
    state clocks only; the template adds the clock of a carried read beside the statement's, and no order is claimed.
    The press conference is named while it is still ahead. A decision day's page after the statement's hour is never
    silent: without the statement in its evidence it says so by the calendar's hour, and without prints to set beside
    each other it gives the statement's clock and the decision, when the run read one."""
    now, today = timestamp(packet["run"]["target_time"]), packet["run"]["session"]["date"]
    due = next((m for m in meetings if m["statement"] and m["decision_day"].isoformat() == today
                and now >= m["statement"]), None)
    press = f" · press conference {_clock(due['press_conference'])}" if due and due["press_conference"] and \
        now < due["press_conference"] else ""
    if since:
        return dict(lead="Fed statement", when=since["clock"] + press, link="Prints before and after",
                    anchor="fed-statement", same_day=not since["morning"])
    if due:
        held = _statement(packet, due["decision_day"])
        decision = _decision(packet, held[0]) if held else None
        text = "This page was prepared before its sources held the statement." if not held else decision["text"] \
            if decision else "This page has no prints from both sides of the statement."
        when = _clock(held[0], True) if held else f"due {_clock(due['statement'], True)}"
        return dict(lead="Fed statement", when=when + press, link="", anchor="", text=text, same_day=True)
    if ahead and ahead["first"]:
        return dict(lead="Fed decision today" if ahead["today"] else "Fed decision", when=ahead["when"]
                    if not ahead["today"] else ahead["when"].split(" · ", 1)[1],
                    link="What this page holds", anchor="fed-ahead", same_day=False)
    return None


# -- before ----------------------------------------------------------------------------------------------------------

def _ahead(packet, meetings):
    run, session = packet["run"], packet["run"]["session"]
    now, today = timestamp(run["target_time"]), session["date"]
    for m in meetings:
        day, at = m["decision_day"].isoformat(), m["statement"]
        eve = run["checkpoint"] == "CLOSE_1M" and session.get("next_session") == day and today < day
        if at and now < at and (day == today or eve):
            press = f" · press conference {_clock(m['press_conference'])}" if m["press_conference"] else ""
            return dict(first=True, title="Fed decision", today=day == today,
                        when=f"{_date(m['decision_day'])} · statement {_clock(at, True)}{press}",
                        text=" ".join(filter(None, (
                            _standing_range(packet, meetings), "What the market expects is not observed here.",
                            "New economic projections are published with the statement." if m["projections"] else ""))))
        if m["minutes"] and m["minutes"].date().isoformat() == today and now < m["minutes"]:
            return dict(first=False, title="Fed minutes",
                        when=f"{_dates(m)} meeting · {_clock(m['minutes'], True)}",
                        text="The date follows the Fed's three-week rule; it is not from a release calendar.")
    return None


def _effr(packet):
    """`(date, [low, high])` the page's Overnight funding shows with the fed funds rate, or None."""
    effr = ((packet.get("rates") or {}).get("funding") or {}).get("effr") or {}
    target = effr.get("target")
    return (effr["date"], target) if effr.get("date") and target and len(target) == 2 else None


def _standing_range(packet, meetings):
    """The target range the page already holds and the day it is for, with the day it began only when the page's own
    history shows the change. "" when there is none, or when a meeting has ended since the day the rate describes. The
    sentence stays true when a change is one the calendar does not have."""
    held = _effr(packet)
    today = packet["run"]["session"]["date"]
    if not held or any(held[0] <= m["decision_day"].isoformat() < today for m in meetings):
        return ""
    series = ((packet.get("rates_history") or {}).get("nyfed-effr") or {}).get("series") or []
    began = None
    for a, b in zip(series, series[1:]):
        if a.get("target") and b.get("target") and a["target"] != b["target"]:
            days = [datetime.fromisoformat(r["date"]).date() for r in (a, b)]
            began = days[1] if b["target"] == held[1] and days[1] - days[0] <= CONTIGUOUS else None
    if began:
        return f"The target range was {_range(*held[1])} on {_day(held[0])}, in force since {_date(began)}."
    return f"The target range was {_range(*held[1])} on {_day(held[0])}."


# -- after -----------------------------------------------------------------------------------------------------------

def _statement(packet, day):
    """The Fed's own statement item dated `day` in this run's evidence, as `(instant, row)`, or None."""
    now = timestamp(packet["run"]["target_time"])
    found = [(timestamp(row["published_at"]), row) for row in packet.get("context_items") or []
             if row.get("published_at") and FOMC_STATEMENT.search(row.get("title") or "")]
    found = [(at, row) for at, row in found if at <= now and at.astimezone(ET).date() == day]
    return min(found, key=lambda item: item[0]) if found else None


def _decision(packet, at):
    """The decision's own values when this run read them (`fed_decision`), all three and for this statement."""
    rows = {row.get("metric"): row for row in packet.get("observations") or []
            if row.get("source_id") == FED_STATEMENT and row.get("status") in USABLE
            and isinstance(row.get("value"), (int, float)) and timestamp(row["observed_at"]) == at}
    if not {LOWER, UPPER, CHANGE} <= set(rows):
        return None
    low, high, change = rows[LOWER], rows[UPPER], rows[CHANGE]["value"]
    text = f"The target range is {_range(low['value'], high['value'])}"
    if change:
        text += f", {'raised' if change > 0 else 'lowered'} {abs(change):g} bp"
        if all(isinstance(r.get("prior_value"), (int, float)) for r in (low, high)):
            text += f" from {_range(low['prior_value'], high['prior_value'])}"
    else:
        text += ", unchanged"
    return dict(text=text + ".", anchor=f"evidence-{high['id']}")


def _prints(packet, since=None, before=None):
    """`{symbol: row}` of the usable current prints on the page's one basis, observed in [since, before)."""
    from .render import current_print
    out = {}
    for row in packet.get("observations") or []:
        if (row.get("topic") in SYMBOLS and current_print(row) and row.get("status") in USABLE
                and isinstance(row.get("value"), (int, float)) and row.get("unit") == "%"
                and str(row.get("baseline") or "").endswith(BASIS) and row.get("observed_at")):
            at = timestamp(row["observed_at"])
            if (since is None or at >= since) and (before is None or at < before):
                out[row["topic"]] = dict(row, at=at)
    return out


def _since(packet, earlier, meetings):
    run, session = packet["run"], packet["run"]["session"]
    now, today = timestamp(run["target_time"]), session["date"]
    past = sorted((p for p in earlier if timestamp(p["run"]["target_time"]) < now),
                  key=lambda p: timestamp(p["run"]["target_time"]))
    for m in meetings:
        day = m["decision_day"].isoformat()
        morning = run["checkpoint"] == "PREMARKET" and session.get("previous_session") == day
        if day != today and not morning:
            continue
        found = _statement(packet, m["decision_day"])
        if not found:
            return None
        at, item = found
        same = [p for p in past if p["run"]["session"]["date"] == day]
        after = [p for p in (*same, *(() if morning else (packet,))) if timestamp(p["run"]["target_time"]) >= at]
        shown = next((p for p in same if p["run"]["checkpoint"] == "CLOSE_1M"), None) if morning else packet
        opened = shown and timestamp(shown["run"]["session"]["open"])
        base = next((p for p in reversed(same) if timestamp(p["run"]["target_time"]) < at
                     and _prints(p, opened, at)), None) if shown else None
        if not base:
            return None
        rows = _pairs(_prints(base, opened, at), _prints(shown, at), None if morning else "evidence-{}")
        if not rows:
            return None
        decision = _decision(packet, at)
        # The close both prints are measured against, as the edition before the statement names it: a close edition
        # already counts its own session as the previous one.
        close = datetime.fromisoformat(base["run"]["session"]["previous_session"]).date()
        if close >= m["decision_day"]:
            return None
        return dict(_figure(rows, m["decision_day"], close, morning), morning=morning,
                    clock=(f"{_date(m['decision_day'])} · " if morning else "") + _clock(at, True),
                    decision=decision,
                    item=dict(title=item["title"].strip(), anchor=f"evidence-{item['id']}"),
                    note=_note(m, at, after[0], rows, morning),
                    premarket=_premarket(packet, day) if morning else "",
                    rates=_rates(packet, item, at, m, decision))
    return None


def _pairs(before, now, anchor):
    """The instruments both editions hold, on one source and baseline, in SYMBOLS order."""
    return [dict(topic=s, then=before[s]["value"], now=now[s]["value"], then_at=before[s]["at"], at=now[s]["at"],
                 delayed=now[s].get("status") == "DELAYED", row=now[s], then_row=before[s],
                 anchor_id=anchor.format(now[s]["id"]) if anchor else None)
            for s in SYMBOLS if s in before and s in now
            and all(before[s].get(k) == now[s].get(k) for k in ("source_id", "baseline"))]


def _figure(rows, day, close, morning):
    """The since-the-read figure's own geometry: one signed scale, a common zero, the earlier print as a tick."""
    from .render import SHARED_CLOCK_TOLERANCE, formatted
    values = [v for r in rows for v in (r["then"], r["now"])]
    low, high = min(0, *values), max(0, *values)
    span = (high - low) or 1
    zero = 100 * -low / span
    latest, before = max(r["at"] for r in rows), max(r["then_at"] for r in rows)
    drawn = []
    for r in rows:
        own = [_clock(r["at"])] if latest - r["at"] > SHARED_CLOCK_TOLERANCE else []
        own += [f"earlier print {_clock(r['then_at'])}"] if before - r["then_at"] > SHARED_CLOCK_TOLERANCE else []
        drawn.append(dict(
            topic=r["topic"], anchor_id=r["anchor_id"], note=" · ".join(own), now_display=formatted(r["row"]),
            then_display=formatted(r["then_row"]), start=zero + 100 * min(r["now"], 0) / span,
            length=100 * abs(r["now"]) / span, tick=zero + 100 * r["then"] / span,
            tone="below" if r["now"] < 0 else "above",
            direction=("negative" if round(r["now"], 2) < 0 else "positive" if round(r["now"], 2) > 0 else "neutral")))
    title = f"{_date(day)}, near the close · {_clock(latest)}" if morning else f"Latest prints · {_clock(latest)}"
    said = "; ".join(f"{r['topic']} {r['now_display']}, {r['then_display']} before the statement"
                     + (f" ({r['note'].replace(' · ', ', ')})" if r["note"] else "") for r in drawn)
    return dict(rows=drawn, zero=zero, title=title,
                basis=" · ".join((*(("delayed",) if all(r["delayed"] for r in rows) else ()),
                                  f"change vs the {_date(close)} close",
                                  f"tick and small figure at {_clock(before)}, before the statement")),
                summary=f"{title}, change vs the {_date(close)} close: {said}")


def _note(meeting, at, first, rows, morning):
    text = (f"Prints either side of the {_clock(at)} statement; the first edition after it was prepared at "
            f"{_clock(timestamp(first['run']['target_time']))}. Not a measurement of the first minutes, and no cause "
            "is implied.")
    press = meeting["press_conference"]
    if press and not morning and press <= max(r["at"] for r in rows) < press + PRESS_CONFERENCE:
        text += " This print falls during the press conference."
    return text


def _premarket(packet, day):
    """The next morning's prints, on their own basis (the decision day's close) and never added to the figure's."""
    from .render import formatted
    session = packet["run"]["session"]
    start = datetime.fromisoformat(session["date"]).replace(tzinfo=ET)
    found = _prints(packet, start, timestamp(session["open"]))
    said = [f"{s} {formatted(found[s])} at {_clock(found[s]['at'])}" for s in SYMBOLS if s in found]
    if not said:
        return ""
    return f"Premarket: {', '.join(said)}, vs the {_date(datetime.fromisoformat(day).date())} close."


def _rates(packet, item, at, meeting, decision):
    """Which official rates the page shows and on which side of the statement they fall, by the curve's own rule
    (`curve.release_notes`): Treasury's quotes are taken near 3:30 PM New York on the curve's date.
    A page that holds the decision already words its older target range itself (Overnight funding)."""
    parts = []
    dated = (packet.get("curve") or {}).get("observed_at")
    if dated:
        day = datetime.fromisoformat(dated).date()
        if release_notes(day, timestamp(packet["run"]["target_time"]), (), (item,))["releases"]:
            parts.append(f"The Treasury curve this page shows is dated {_date(day)} and predates the statement.")
        elif datetime.combine(day, QUOTE_TIME, tzinfo=ET) > at:
            parts.append(f"The Treasury curve this page shows is dated {_date(day)} and follows the statement.")
    held = _effr(packet)
    if held and held[0] <= meeting["decision_day"].isoformat() and not decision:
        parts.append(f"The target range this page shows, {_range(*held[1])}, is the one before it.")
    return " ".join(parts)
