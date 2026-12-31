"""Read the forward trial of `with-stocks.v1` by the marks of `docs/RULE-WITH-STOCKS-2026-12.json`. Writes nothing.

    python tools/with_stocks_trial.py EVIDENCE.json [EVIDENCE.json ...]

EVIDENCE are the Brief's own closing runs (CLOSE_1M). The trial asks how often the rule would speak, and SPY alone
decides that, so today's collection is enough. A sentence is written down only when the other funds are collected. Each
run is read with the payout dates held when it ran. A session without a usable closing figure is unknown: it is named
and counted neither way.
"""

import argparse
import json
from pathlib import Path

import exchange_calendars as xcals

from market_brief import with_stocks
from market_brief.evidence import timestamp

FIRST = "2026-12-23"  # the first session after the statement was written
SESSIONS = 60         # sessions with a figure that decide
MOST = 12             # large days among them, one in five; one more drops the rule
LAST = "2027-04-30"   # with fewer than SESSIONS by then: undecided


def _one(packet):
    found = with_stocks.of(packet)
    if "spy" not in found:
        return dict(state="unknown", why=found["why"], close_feed=found.get("close_feed"))
    record = with_stocks.record(found)
    return dict(state="large" if abs(found["spy"]["size"]) >= with_stocks.LARGE else "ordinary",
                change_pct=found["spy"]["change_pct"], size=found["spy"]["size"], sentence=record.get("sentence"),
                why=found.get("why"), close_feed=found["close_feed"])


def read(packets):
    """One row for each session from FIRST to the last one held. The first closing run with a figure is the one read."""
    days = {}
    for packet in sorted(packets, key=lambda p: timestamp(p["run"]["target_time"])):
        run = packet["run"]
        day = run["session"]["date"]
        if run.get("mode") != "LIVE" or run["checkpoint"] != "CLOSE_1M" or day < FIRST:
            continue
        if days.get(day, dict(state="unknown"))["state"] == "unknown":
            days[day] = _one(packet)
    if not days:
        return []
    sessions = [day.date().isoformat() for day in xcals.get_calendar("XNYS").sessions_in_range(FIRST, max(days))]
    return [dict(session=day, **days.get(day, dict(state="unknown", why="no closing run is held"))) for day in sessions]


def result(rows):
    """`dropped` as soon as the thirteenth large day is there, `stands` after sixty sessions without it."""
    counted = [row for row in rows if row["session"] <= LAST and row["state"] != "unknown"][:SESSIONS]
    large = sum(row["state"] == "large" for row in counted)
    said = ("dropped" if large > MOST else "stands" if len(counted) == SESSIONS
            else "undecided" if rows and rows[-1]["session"] >= LAST else "running")
    feeds = [(row["session"], row["close_feed"]) for row in rows if row.get("close_feed")]
    return dict(result=said, large=large, measured=len(counted), needed=SESSIONS, most=MOST,
                # Noted beside, never counted: the sessions on which the closes began to come from another feed.
                other_close_from=[day for (_, was), (day, now) in zip(feeds, feeds[1:]) if was != now],
                unknown=sum(row["state"] == "unknown" for row in rows))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("evidence", type=Path, nargs="+")
    rows = read([json.loads(path.read_text()) for path in parser.parse_args(argv).evidence])
    for row in rows:
        print(row["session"], row["state"], *(f"{k}={row[k]}" for k in (
            "change_pct", "size", "close_feed", "sentence", "why") if row.get(k) is not None))
    print(json.dumps(result(rows)))


if __name__ == "__main__":
    main()
