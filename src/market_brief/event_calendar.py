"""The Federal Reserve's meeting dates, from the reviewed file `config/event_calendar.json` (MI-EDITORIAL-04).

Reading only: no network and no collector. The file is checked as a whole and strictly, and a file with any defect gives
no meetings at all (`load` returns `()`), because a wrong date on a page is worse than none and a defect here must
never cost an edition. Clocks are New York's, as the Committee keeps them; the page converts them for display.

The minutes date is not in the file. It is derived here from the rule the Fed's page states (three weeks after the
date of the policy decision) and is marked so. A meeting whose statement is not assumed (`statement` null) has
neither a statement time nor derived minutes.
"""

import json
import re
from datetime import date, datetime, time, timedelta
from urllib.parse import urlsplit

from .evidence import ET, ROOT

CONFIG = ROOT / "config/event_calendar.json"
SCHEMA = "event-calendar.v1"
KEYS = {"schema", "timezone", "source", "note", "clocks", "meetings"}
SOURCE_KEYS = {"name", "url", "retrieved_on", "page_last_update"}
MEETING_KEYS = {"first_day", "decision_day", "statement", "press_conference", "projections"}
MINUTES_AFTER = timedelta(days=21)
MINUTES_CLOCK = time(14, 0)
CLOCK = re.compile(r"([01]\d|2[0-3]):[0-5]\d")


def _need(condition, problem):
    if not condition:
        raise ValueError(problem)


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _day(value):
    _need(isinstance(value, str) and date.fromisoformat(value).isoformat() == value, "a date is not YYYY-MM-DD")
    return date.fromisoformat(value)


def _at(day, value):
    """The New York instant `value` ("14:00") on `day`; None for a time that is not given."""
    if value is None:
        return None
    _need(isinstance(value, str) and CLOCK.fullmatch(value), "a time is not HH:MM")
    return datetime.combine(day, time.fromisoformat(value), tzinfo=ET)


def _meeting(row):
    _need(isinstance(row, dict) and MEETING_KEYS <= set(row) <= MEETING_KEYS | {"label"}, "a meeting's fields")
    first, decision = _day(row["first_day"]), _day(row["decision_day"])
    _need(timedelta(0) <= decision - first <= timedelta(days=3), "a meeting's days")
    _need(decision.weekday() < 5, "a decision on a weekend")
    _need(isinstance(row["projections"], bool), "projections is not true or false")
    _need("label" not in row or _text(row["label"]), "an empty label")
    statement, press = _at(decision, row["statement"]), _at(decision, row["press_conference"])
    _need(press is None or statement is not None and statement < press, "a press conference before its statement")
    minutes = datetime.combine(decision + MINUTES_AFTER, MINUTES_CLOCK, tzinfo=ET) if statement else None
    return dict(first_day=first, decision_day=decision, statement=statement, press_conference=press,
                projections=row["projections"], label=row.get("label"), minutes=minutes,
                minutes_basis="derived" if minutes else None)


def parse(raw):
    """The meetings of a decoded file, oldest first; ValueError on anything that is not exactly the agreed form."""
    raw = {k: v for k, v in raw.items() if k != "releases"} if isinstance(raw, dict) else raw  # `release_calendar`
    _need(isinstance(raw, dict) and set(raw) == KEYS and raw["schema"] == SCHEMA, "not an event calendar")
    _need(raw["timezone"] == "America/New_York", "another timezone")
    source = raw["source"]
    _need(isinstance(source, dict) and set(source) == SOURCE_KEYS and all(map(_text, source.values())), "the source")
    url = urlsplit(source["url"])
    _need(url.scheme == "https" and url.netloc == "www.federalreserve.gov", "the source's address")
    _day(source["retrieved_on"])
    _need(isinstance(raw["note"], list) and raw["note"] and all(map(_text, raw["note"])), "the page's notes")
    _need(_text(raw["clocks"]), "the basis of the clocks")
    _need(isinstance(raw["meetings"], list) and raw["meetings"], "no meetings")
    meetings = tuple(_meeting(row) for row in raw["meetings"])
    _need(all(a["decision_day"] < b["first_day"] for a, b in zip(meetings, meetings[1:])), "meetings out of order")
    return meetings


def load(path=None):
    """Every meeting of the file, or `()` with one line in the log when the file has any defect."""
    try:
        return parse(json.loads((path or CONFIG).read_text(encoding="utf-8")))
    except Exception as exc:  # noqa: BLE001 - any at all: a display-only file never costs an edition
        print(f"Event calendar: not used ({type(exc).__name__})", flush=True)
        return ()
