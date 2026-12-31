"""What the Brief's own editions showed, by clock: a dated record rebuilt from kept analyst packets (`mb-own-prints/2`).

One entry an edition: the session, the edition clock, when the packet was complete (`known_at`), whose previous close
its prints are measured from (`close_feed`: `iex`, IEX's own last trade, or `sip`, all US exchanges) and, for each
symbol, the percentage change since that close with the time of its last trade. Percentages only: no price level, and
nothing a level could be read from. The record is private data all the same, so `save` refuses any place inside a
repository; the repository holds this code and invented fixtures.

`earlier` answers one question: what did this symbol show at this clock on the last N sessions before a day, by what was
known then? The sessions are the exchange calendar's, so a session without a usable print stays in the answer as
`unknown` with its reason; it is never skipped, filled or taken from another clock. A short session has no afternoon
edition at all: it is passed over, because nothing is missing there.

A print belongs to a clock when it was traded within `NEAR` of the edition's scheduled time. When two editions of one
clock are kept, the one known first answers, and a later one only fills what the first lacked: a rerun or a recovery
never changes an answer already given. A payout is still in these figures; `payout_guard` corrects it or is silent.

Pure functions apart from `load` and `save`; nothing in the Brief reads this module yet.
"""

import json
import os
from datetime import datetime, time, timedelta
from pathlib import Path

import exchange_calendars as xcals

from .evidence import ALL_EXCHANGES, ET, ROOT, USABLE, digest, finite, timestamp
from .payouts import _print_window
from .schedule import CHECKPOINTS, checkpoint_session

SCHEMA = "mb-own-prints/2"
SESSIONS = 20
# Chosen looking back at Nov 3 to Dec 22 2026: an edition's prints lie within four minutes of its clock almost always.
# Ten lets the slow ones through and keeps out the 11:00 edition of Nov 4, which ran at 11:20.
NEAR = timedelta(minutes=10)
FIELDS = {"run", "session", "previous_session", "clock", "scheduled_at", "known_at", "packet", "prints", "absent",
          "close_feed"}
IEX = "iex"  # a row or a history without a mark, as all of them before `official_prior_close`; kept data says it aloud
FEEDS = (IEX, ALL_EXCHANGES)


# --- building ---------------------------------------------------------------------------------------------------------

def _iso(moment):
    return moment.replace(microsecond=0).isoformat()


def previous(session):
    """The exchange session before `session`: the close every print of that day is measured from."""
    return xcals.get_calendar("XNYS").previous_session(session).date().isoformat()


def close_feed(histories, rows=()):
    """The one feed the closes of these histories, and of the prints measured from them, come from. One run never
    mixes two; what does is refused, because its figures cannot be compared with each other."""
    marks = {row.get("feed") or IEX for row in histories} | {row.get("close_feed") or IEX for row in rows}
    if len(marks) > 1:
        raise ValueError("measured from two closes, IEX's own and that of all US exchanges")
    return next(iter(marks), IEX)


def _known(run):
    """When the packet was complete: the latest moment anything in it can be from."""
    target = timestamp(run["target_time"])
    return max(target, timestamp(run.get("collection_completed_at") or run["target_time"]))


def _refused(row, day, before, known):
    """Why a row is not this session's move since the previous close, or None."""
    if row.get("status") not in USABLE:
        return row.get("reason") or "not usable"
    if row.get("unit") != "%" or not finite(row.get("value")) or not row.get("observed_at"):
        return "no usable number"
    if row.get("adjustment"):
        return "a payout is already removed from it"
    at, window = timestamp(row["observed_at"]), _print_window(row)
    if at.astimezone(ET).date().isoformat() != day:
        return "a trade of another day"
    if at > known:
        return "a trade from after the edition"
    if window != (before, day):
        return "measured from another close"
    return None


def prints(packet):
    """`({symbol: [percent, clock]}, {symbol: reason})` of one packet: this session's prints, and those it lacks."""
    run = packet["run"]
    day, known, held, absent = run["session"]["date"], _known(run), {}, {}
    before = previous(day)
    for row in packet.get("observations", []):
        symbol = row.get("topic")
        if row.get("frequency") != "intraday" or row.get("id") != f"{symbol}-intraday":
            continue
        if why := _refused(row, day, before, known):
            absent[symbol] = why
        else:
            held[symbol] = [round(row["value"], 4), _iso(timestamp(row["observed_at"]))]
    return held, absent


def edition(packet):
    """One packet as one entry. Raises ValueError with the reason when it is no live edition of its own session."""
    run = packet["run"]
    session, clock = run.get("session") or {}, run.get("checkpoint")
    if run.get("mode") != "LIVE" or not run.get("run_id"):
        raise ValueError("not a live run with a name")
    if clock not in CHECKPOINTS or not session.get("trading_day"):
        raise ValueError("not an edition of a trading day")
    known = _known(run)
    if known.astimezone(ET).date().isoformat() != session["date"]:
        raise ValueError("not made on its own session's day")
    held, absent = prints(packet)
    feed = close_feed(packet.get("history", []), [row for row in packet.get("observations", [])
                                                  if row.get("id") in {f"{symbol}-intraday" for symbol in held}])
    return dict(run=run["run_id"], session=session["date"], previous_session=previous(session["date"]), clock=clock,
                scheduled_at=checkpoint_session(known, clock)["scheduled_at"], known_at=_iso(known),
                packet=digest(packet), prints=held, absent=absent, close_feed=feed)


def build(packets):
    """`(record, [(run, reason)])`: every packet as an entry, and those refused. One run with two contents raises."""
    kept, refused = {}, []
    for packet in packets:
        try:
            entry = edition(packet)
        except (ValueError, KeyError, TypeError) as exc:
            refused.append((str((packet.get("run") or {}).get("run_id")), str(exc) or type(exc).__name__))
            continue
        if kept.setdefault(entry["run"], entry)["packet"] != entry["packet"]:
            raise ValueError(f"two versions of {entry['run']}")
    return dict(schema=SCHEMA, editions=sorted(kept.values(), key=lambda e: (e["known_at"], e["run"]))), refused


def _repository(folder):
    """Whether `folder` is the top of one. In a worktree `.git` is a file; an empty directory of that name is none."""
    return (folder / ".git").is_file() or (folder / ".git/HEAD").exists()


def save(path, record):
    """Write the record, readable by its owner only, and never inside a repository."""
    path = Path(path).resolve()
    if path.is_relative_to(ROOT) or any(map(_repository, path.parents)):
        raise ValueError("the record is private data: keep it outside every repository")
    path.parent.mkdir(parents=True, exist_ok=True)
    new = path.with_name(path.name + ".new")
    with open(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as out:
        json.dump(record, out, ensure_ascii=False, allow_nan=False)
    os.replace(new, path)


# --- reading ----------------------------------------------------------------------------------------------------------

def _valid(entry):
    for name in ("scheduled_at", "known_at"):
        timestamp(entry[name])
    return (set(entry) == FIELDS and entry["clock"] in CHECKPOINTS and entry["close_feed"] in FEEDS
            and all(len(row) == 2 and finite(row[0]) and timestamp(row[1]) for row in entry["prints"].values()))


def load(path):
    """The record, or None when it cannot be read or one entry is malformed; every answer is then unknown."""
    try:
        record = json.loads(Path(path).read_text())
        if record["schema"] == SCHEMA and all(_valid(entry) for entry in record["editions"]):
            return record
    except Exception:  # noqa: BLE001 - a record beside the page must never cost it
        pass
    return None


def _clock(day, clock):
    noon = datetime.combine(datetime.fromisoformat(day).date(), time(12), ET)
    return checkpoint_session(noon, clock)


def at_clock(record, symbol, clock, session, as_of):
    """What `symbol` showed at `clock` on `session`, by what was known at `as_of`: `dict(session, previous_session,
    change_pct, at, known_at, close_feed)`, or `unknown` with the reason in place of the last four. `no_prices` is added
    when an edition of this clock is kept and none of them holds a print of anything: the Brief had no prices then."""
    known, info = timestamp(as_of) if isinstance(as_of, str) else as_of, _clock(session, clock)
    found = dict(session=session, previous_session=previous(session))
    if record is None:
        return dict(found, unknown="no record is held")
    if not info["applicable"]:
        return dict(found, unknown="no edition at this clock on a short session")
    why = "no edition of this clock is kept"
    own = [entry for entry in record["editions"] if (entry["session"], entry["clock"]) == (session, clock)
           and timestamp(entry["known_at"]) <= known]
    for entry in sorted(own, key=lambda e: (timestamp(e["known_at"]), e["run"])):
        if not (row := entry["prints"].get(symbol)):
            why = entry["absent"].get(symbol, "the edition holds no print of it")
            continue
        away = abs(timestamp(row[1]) - timestamp(info["scheduled_at"]))
        if away <= NEAR:
            return dict(found, change_pct=row[0], at=row[1], known_at=entry["known_at"],
                        close_feed=entry["close_feed"])
        why = f"its print is {round(away.total_seconds() / 60)} minutes from the clock"
    blank = own and not any(entry["prints"] for entry in own)
    return dict(found, unknown=why) | (dict(no_prices=True) if blank else {})


def earlier(record, symbol, clock, before, sessions=SESSIONS, as_of=None):
    """`at_clock` for the last `sessions` sessions before the day `before` that have an edition at `clock`, oldest
    first. `as_of` is when the question is asked; without it, the start of that day in New York."""
    if as_of is None:
        as_of = datetime.combine(datetime.fromisoformat(before).date(), time(0), ET)
    day, found = xcals.get_calendar("XNYS").date_to_session(before, direction="next").date().isoformat(), []
    while len(found) < sessions:
        day = previous(day)
        if _clock(day, clock)["applicable"]:
            found.append(at_clock(record, symbol, clock, day, as_of))
    return found[::-1]
