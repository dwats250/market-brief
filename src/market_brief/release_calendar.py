"""Economic releases by consequence, from the reviewed `releases` part of `config/event_calendar.json`
(MI-FOUNDATION-03, dated flag `economic_events`, off).

The collected calendars (BLS, BEA) name every scheduled release alike, in clock order, and the page showed the first
four: the census of fatal injuries stood where a payroll report would. This module ranks them by the file's stated
rule, adds what those two calendars do not carry (retail sales, Treasury auctions and refunding) and looks two weeks
ahead for the headline releases:

  tier 1   employment, consumer prices, income and output, and a Fed decision: first, and named up to AHEAD days early
  tier 2   other national releases, and Treasury refunding and the 2-, 10- and 30-year auctions
  tier 3   everything else on the BLS and BEA calendars: one line, after the others

On a release morning one line under the deck says what was scheduled, its time, and the values this run read from the
release page; or that the time has passed and the values are not collected here. A time that has passed is never called
a release, and there is never an expectation or a surprise: neither is observed.

A run's own calendar row always stands for its release (it has an evidence row); a reviewed date is used only for what
the run does not hold, with its official page and its retrieval date. The section is read strictly and by itself: a
defect in it costs these additions, never the Fed's meetings, and a defect in the meetings never costs it. An event of
another source (an issuer's call, Statistics Canada) keeps its place in tier 2."""

import json
import re
from datetime import date, datetime, timedelta
from urllib.parse import urlsplit

from . import event_calendar, experiments
from .event_calendar import _at, _day, _need, _text
from .evidence import ET, timestamp
from .schedule import session_relation

FLAG = "economic_events"
AHEAD = 14  # days
SHOWN = 3  # dates named ahead
RANKED = {"bls", "bea"}  # the collected calendars that hold everything their agency schedules
SOURCE_KEYS = {"name", "url", "retrieved_on", "says", "tentative"}
SERIES_KEYS = {"id", "title", "match", "tier", "source", "clock", "dates"}
HOSTS = {"www.bls.gov", "www.bea.gov", "www.census.gov", "home.treasury.gov"}


def parse(raw):
    """`[{id, title, match, tier, source, day, at, period}]` by day; ValueError on anything but the agreed form."""
    _need(isinstance(raw, dict) and set(raw) == {"tiers", "sources", "series"}, "not a release calendar")
    _need(set(raw["tiers"]) == {"1", "2", "3"} and all(map(_text, raw["tiers"].values())), "the tiers")
    sources = raw["sources"]
    for source in sources.values():
        _need(set(source) == SOURCE_KEYS and isinstance(source["tentative"], bool)
              and all(_text(source[k]) for k in SOURCE_KEYS - {"tentative"}), "a source")
        url = urlsplit(source["url"])
        _need(url.scheme == "https" and url.netloc in HOSTS, "a source's address")
        _day(source["retrieved_on"])
    found, names = [], set()
    for row in raw["series"]:
        _need(set(row) == SERIES_KEYS and _text(row["id"]) and _text(row["title"]), "a series' fields")
        _need(row["id"] not in names and row["tier"] in (1, 2) and row["source"] in sources, f"{row['id']}")
        _need(isinstance(row["match"], list) and all(map(_text, row["match"])), "a series' titles")
        names.add(row["id"])
        days = [_day(day) for day in row["dates"]]
        _need(days and days == sorted(set(days)) and all(day.weekday() < 5 for day in days), "a series' days")
        for day, period in zip(days, row["dates"].values()):
            _need(_text(period), "an empty period")
            found.append(dict(id=row["id"], title=row["title"], match=tuple(row["match"]), tier=row["tier"], day=day,
                              at=_at(day, row["clock"]), period=period, source=sources[row["source"]]))
    return sorted(found, key=lambda r: (r["day"], r["tier"], r["at"] or datetime.combine(r["day"], datetime.max.time(),
                                                                                         tzinfo=ET)))


def load(path=None):
    """Every reviewed release, or [] with one line in the log on any defect of the section."""
    try:
        return parse(json.loads((path or event_calendar.CONFIG).read_text(encoding="utf-8"))["releases"])
    except Exception as exc:  # noqa: BLE001 - any at all: a display-only file never costs an edition
        print(f"Release calendar: not used ({type(exc).__name__})", flush=True)
        return []


def _named(title, row):
    return any(re.match(re.escape(m) + r"(?!\w)", title or "") for m in row["match"])


def tier(event, releases):
    """1, 2 or 3 for a run's own event, by its release's name and not its date."""
    row = next((r for r in releases if _named(event.get("title"), r)), None)
    return row["tier"] if row else 3 if event.get("source_id") in RANKED else 2


def _when(day, at):
    from .render import pacific_time, short_date
    return pacific_time(at.isoformat(), True) if at else short_date(day.isoformat())


def _entry(row, run, now):
    """A reviewed release in the shape of the page's own events."""
    from .render import NOT_COLLECTED, short_date
    session, at, source = run["session"], row["at"], row["source"]
    today = row["day"].isoformat() == session["date"]
    relation = (session_relation(at, timestamp(session["open"]), timestamp(session["close"])).lower()
                if at and today and session.get("open") else "today" if today else "next session")
    return dict(id=f"reviewed-{row['id']}", title=f"{row['title']}, {row['period']}", tier=row["tier"], refs=None,
                scheduled_label=_when(row["day"], at) + ("" if at else ", no time given"), relation_label=relation,
                passed=f"scheduled time passed · values {NOT_COLLECTED}" if at and at <= now else "",
                url=source["url"], source_line=f"{source['name']}, read {short_date(source['retrieved_on'])}",
                local_label="Tentative schedule" if source["tentative"] else "From the published schedule", note="")


def _coming(run, releases, today, eve, now):
    """The headline releases of the next AHEAD days that are not on the page's own list yet, and the Fed's decision."""
    from .render import pacific_time, short_date
    start, listed = date.fromisoformat(today), {today, eve}
    rows = [(r["day"], r["at"], r["title"].split(" (")[0], r["period"]) for r in releases
            if r["tier"] == 1 and start < r["day"] <= start + timedelta(days=AHEAD)
            and r["day"].isoformat() not in listed]
    own = experiments.dated("event_day", today)  # it leads the section itself on the day and the evening before
    rows += [(m["decision_day"], m["statement"], "Fed decision", "") for m in event_calendar.load()
             if m["statement"] and m["statement"] > now
             and start <= m["decision_day"] <= start + timedelta(days=AHEAD)
             and not (own and m["decision_day"].isoformat() in listed)]
    rows.sort(key=lambda r: r[:2])
    found = {}  # two releases of one minute share their clock
    for day, at, title, period in rows:
        when = f"{short_date(day.isoformat())}, {pacific_time(at.isoformat()).removesuffix(' Vancouver time')}"
        found.setdefault(when, []).append(title + (f" ({period})" if period else ""))
    return [dict(titles=titles, when=when) for when, titles in list(found.items())[:SHOWN]]


def _notice(run, events, cards, releases, today, now):
    """The headline releases of this day, for the line under the deck: read, passed without values, or still due."""
    from .render import NOT_COLLECTED, pacific_time
    lines, names = [], [r for r in releases if r["tier"] == 1]
    for card in cards:
        released = timestamp(card["released"])
        if released.astimezone(ET).date().isoformat() == today and any(_named(card["title"], r) for r in names):
            lines.append(dict(title=card["title"], period=card["period"], anchor=f"evidence-{card['ids'][0]}",
                              state=f"released {pacific_time(card['released']).removesuffix(' Vancouver time')}",
                              values=[f"{line['label']} {' · '.join(line['values'])}" for line in card["lines"][:2]]))
    for event in events:
        if event["tier"] == 1 and event["day"] == today:
            clock = pacific_time(event["at"].isoformat()).removesuffix(" Vancouver time")
            row = next((r for r in names if _named(event["title"], r) and r["day"].isoformat() == today), None)
            title, period = (row["title"].split(" (")[0], row["period"]) if row else (event["title"], "")
            lines.append(dict(title=title, period=period, values=[], anchor=event["anchor"], event=event["id"],
                              state=f"scheduled {clock}, time passed; values {NOT_COLLECTED} here"
                              if event["at"] <= now else f"scheduled {clock}"))
    return lines


def arrange(events, packet, cards, releases=None):
    """`(events, extra)` for the page: the events of today and, at the close, of the next session, headline releases
    first; `extra` holds the folded tier, what is coming and the line under the deck. None on any defect: the page
    then keeps its former list."""
    try:
        run, session = packet["run"], packet["run"]["session"]
        today = session["date"]
        if not experiments.dated(FLAG, today):
            return None
        releases = load() if releases is None else releases
        if not releases:
            return None
        now = timestamp(run["target_time"])
        closing = run["checkpoint"] == "CLOSE_1M"
        eve = session.get("next_session") if closing else None
        rows, held = [], set()
        for event in events:
            at = timestamp(event["scheduled_at"]) if event.get("scheduled_at") else None
            day = at.astimezone(ET).date().isoformat() if at else ""
            rows.append(dict(event, tier=tier(event, releases), at=at, day=day, anchor=f"evidence-{event['id']}"))
        # a release this run holds, listed or already read into a card, is never listed a second time
        for event in packet.get("events") or []:
            if event.get("scheduled_at"):
                day = timestamp(event["scheduled_at"]).astimezone(ET).date().isoformat()
                held |= {(r["id"], day) for r in releases if _named(event.get("title"), r)}
        for r in releases:
            day = r["day"].isoformat()
            if (day == today and not (closing and r["at"] is None) or day == eve) and (r["id"], day) not in held:
                rows.append(dict(_entry(r, run, now), at=r["at"], day=day, anchor="next"))
        last = datetime.max.replace(tzinfo=ET)
        rows.sort(key=lambda e: (e["tier"], e["at"] or last))
        notice = _notice(run, rows, cards, releases, today, now)
        stated = {line.get("event") for line in notice}  # a passed one is said once, under the deck
        folded = [e for e in rows if e["tier"] == 3 and not e.get("passed")]
        extra = dict(folded=folded, coming=_coming(run, releases, today, eve, now), notice=notice)
        return [e for e in rows if e["tier"] < 3 and not (e.get("passed") and e["id"] in stated)], extra
    except Exception as exc:  # noqa: BLE001 - any at all: a display-only part never costs an edition
        print(f"Economic events: the former list is kept ({type(exc).__name__})", flush=True)
        return None


def with_curve_note(packet):
    """The packet with the curve's stored "Curve predates …" note naming only what could bear on it: a Fed statement
    or a release above tier 3. The same packet when nothing changes, with the flag off, or on any defect."""
    try:
        record, run = packet.get("curve") or {}, packet["run"]
        if not record.get("releases") or not experiments.dated(FLAG, run["session"]["date"]):
            return packet
        sources = {event["id"]: event for event in packet.get("events") or []}
        releases = load()
        kept = [r for r in record["releases"] if r["kind"] != "release"
                or tier(sources.get(r["id"], dict(source_id="bls", title=r["title"])), releases) < 3]
        if not releases or len(kept) == len(record["releases"]):
            return packet
        from .curve import release_notes
        note = release_notes(date.fromisoformat(record["observed_at"]), timestamp(run["target_time"]),
                             [dict(id=r["id"], title=r["title"], scheduled_at=r["at"]) for r in kept
                              if r["kind"] == "release"],
                             [dict(id=r["id"], title=r["title"], published_at=r["at"]) for r in kept
                              if r["kind"] == "fomc"])
        return dict(packet, curve=dict(record, releases=note["releases"], release_note=note["text"]))
    except Exception as exc:  # noqa: BLE001 - any at all: the stored note is kept
        print(f"Economic events: the curve's note is kept ({type(exc).__name__})", flush=True)
        return packet
