"""Dates on which a fund begins trading without a payout to its holders (DB-01, disclosure only; MI-CHRISTMAS-01).

Every move the Brief shows is a price change. On its ex-date a fund's price drops by about the payout whatever the
market does, so that day's move holds both. This module only says so. It changes no number, fetches nothing, holds no
amount and is separate from the adjustment (`distribution_gate`, its switches and its admission file).

`config/ex_dates.json` lists the dates with their sources. `status` is what the source supports:

- `scheduled`: the fund issuer's own schedule lists the date;
- `possible`: the issuer's schedule lists it as a date that may be used;
- `unconfirmed`: data vendors list it and no issuer document is retained.

The table is not complete, and no consumer may say or imply that it is. A record is used only by a run that began after
its `admitted_at`, so a date added later cannot change an edition already published: add records, never edit them.

Two consumers, each behind its own switch in `config/experiments.json`, both off:
- `analysis.distribution_context`: `analyst()`, a `distributions` record in the analyst's saved context;
- `flags.distribution_note`: `reader()` and `GUIDE_ENTRY`, on the Amon Hen Brief only, for sessions from
  `distribution_note.from_session` on. Without a valid date there the switch does nothing.
"""

import json
from datetime import date

from . import experiments
from .evidence import ET, ROOT, USABLE, timestamp

CONFIG = ROOT / "config/ex_dates.json"
SCHEMA = "mb-ex-dates/1"
STATUSES = ("scheduled", "possible", "unconfirmed")
SECTOR_FUNDS = frozenset(("XLK", "XLF", "XLE", "XLI", "XLY", "XLP", "XLV", "XLU", "XLB", "XLRE", "XLC"))

# Stated as facts, not orders: the analyst's prompt treats everything supplied as data.
ANALYST_NOTE = (
    "Every return supplied is price-only. On its ex_date a fund starts trading without a payout to its holders, so its "
    "price drops by about the payout whatever the market does. For the funds listed, the print on ex_date, the daily "
    "return dated ex_date, any longer return spanning it and the distance from an average all include that drop. Part "
    "or all of such a fund's fall, of its lag against another instrument, or of a reversal of an earlier gain may be "
    "the payout, so that return alone is not evidence of selling or rotation. The amounts are not known and cannot be "
    "estimated from this input. `scheduled` dates are from the issuer's schedule; `possible` and `unconfirmed` dates "
    "may not have applied. The list is not complete: a fund absent from it is not known to be free of a payout.")

GUIDE_ENTRY = (
    "Payouts",
    "Every change on this page compares prices alone. When a fund or a share makes a payout, its price drops by about "
    "that amount on the day it begins trading without it. The page says so on the dates we hold, but we do not hold "
    "them for every fund or share, so a change on a day without that note may still be lowered by a payout.")


def _valid(row, sources):
    try:
        ex_date, admitted = date.fromisoformat(row["ex_date"]), timestamp(row["admitted_at"])
        return (row["status"] in STATUSES and row["source"] in sources and admitted.tzinfo is not None
                and ex_date.isoformat() == row["ex_date"] and bool(row["symbols"])
                and all(isinstance(symbol, str) and symbol for symbol in row["symbols"])
                # Only the issuer's own document can support more than `unconfirmed`.
                and (row["status"] == "unconfirmed") == (sources[row["source"]]["kind"] != "issuer_schedule"))
    except (AttributeError, KeyError, TypeError, ValueError):
        return False


def load(path=None):
    """`(records, sources)`. A table that cannot be read, has another schema or holds one malformed record gives none
    at all: an edition then says nothing about payouts, which is what it says today, and never fails."""
    try:
        table = json.loads((path or CONFIG).read_text())
        records, sources = table["records"], table["sources"]
        if table["schema"] != SCHEMA or not all(_valid(row, sources) for row in records):
            return [], {}
    except (OSError, ValueError, KeyError, TypeError):
        return [], {}
    return records, sources


def _adjusted(packet):
    """Funds whose print already has the payout removed (the adjustment, off today): nothing to disclose."""
    return {row.get("topic") for row in packet.get("observations", []) if row.get("adjustment")}


def _listed(records, day, as_of, symbols):
    """`{status: [symbols]}` for the records of `day` this run may use, restricted to `symbols`."""
    found = {}
    for row in records:
        if row["ex_date"] == day and timestamp(row["admitted_at"]) <= as_of:
            for symbol in row["symbols"]:
                if symbol in symbols and symbol not in found.setdefault(row["status"], []):
                    found[row["status"]].append(symbol)
    # A date the issuer schedules outranks a weaker record of the same fund and day.
    taken, out = set(), {}
    for status in STATUSES:
        kept = [symbol for symbol in found.get(status, []) if symbol not in taken]
        taken.update(kept)
        if kept:
            out[status] = kept
    return out


def analyst(packet, topics, path=None):
    """The `distributions` record for the analyst, or None when the switch is off or no fund in `topics` has a listed
    ex-date this session or the one before it (whose daily returns a premarket edition reads). None leaves the context,
    and so the request, exactly as it is without the switch."""
    if not experiments.analysis_enabled("distribution_context"):
        return None
    records, _ = load(path)
    session, as_of = packet["run"].get("session", {}), timestamp(packet["run"]["target_time"])
    days = [session.get("previous_session"), session.get("date") if session.get("trading_day") else None]
    funds = []
    for day in dict.fromkeys(day for day in days if day):
        supplied = set(topics) - (_adjusted(packet) if day == session.get("date") else set())
        funds += [dict(symbols=symbols, ex_date=day, status=status)
                  for status, symbols in _listed(records, day, as_of, supplied).items()]
    return dict(funds=funds, note=ANALYST_NOTE) if funds else None


def reader_from():
    """The first session whose Amon Hen pages may carry the note, or None (nothing is added)."""
    if not experiments.enabled("distribution_note"):
        return None
    start = experiments.section("distribution_note").get("from_session")
    try:
        return start if date.fromisoformat(start).isoformat() == start else None
    except (TypeError, ValueError):
        return None


def reader_applies(packet):
    start = reader_from()
    return start is not None and packet["run"]["session"]["date"] >= start


def _names(symbols):
    """The funds as a reader is told them: the eleven sector funds as a group only when every one is meant."""
    from .render import TICKER_NAMES  # render imports this module
    symbols, names = list(symbols), []
    if SECTOR_FUNDS <= set(symbols):
        symbols = [symbol for symbol in symbols if symbol not in SECTOR_FUNDS]
        names = ["all eleven sector funds"]
    names = [f"the {TICKER_NAMES[symbol]} {symbol}" if symbol in TICKER_NAMES else symbol
             for symbol in symbols] + names
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def reader(packet, path=None):
    """The note for one Amon Hen page: `text`, and `sectors` ("are", "may be" or None) for the pointer under
    the sector table. None unless the switch and its start date allow it, the session is a trading day with a listed
    ex-date, and the page shows a print from that session for the fund. Without such a print (a premarket page) the
    moves shown are an earlier day's and hold no payout of today's."""
    if not reader_applies(packet):
        return None
    session = packet["run"]["session"]
    if not session.get("trading_day"):
        return None
    day = session["date"]
    shown = {row["topic"] for row in packet.get("observations", [])
             if row.get("frequency") == "intraday" and row.get("status") in USABLE and row.get("observed_at")
             and timestamp(row["observed_at"]).astimezone(ET).date().isoformat() == day} - _adjusted(packet)
    records, _ = load(path)
    listed = _listed(records, day, timestamp(packet["run"]["target_time"]), shown)
    if not listed:
        return None
    on = f"{date.fromisoformat(day):%b} {date.fromisoformat(day).day}"
    parts = []
    if sure := listed.get("scheduled"):
        one = len(sure) == 1
        parts.append(f"On {on}, by the issuer’s schedule, {_names(sure)} began trading without a payout due to "
                     f"{'its' if one else 'their'} holders, which lowers {'its price' if one else 'their prices'} "
                     f"whatever the market does; the {'change' if one else 'changes'} shown here "
                     f"{'is' if one else 'are'} not adjusted for it, and we do not have its size.")
    for status, why in (("possible", "the issuer lists the date only as possible"),
                        ("unconfirmed", "data vendors list the date, but we have not confirmed it with the issuer")):
        if maybe := listed.get(status):
            names = _names(maybe)
            names = names[0].upper() + names[1:]
            parts.append(f"{names} may have done the same: {why}." if parts else
                         f"{names} may have begun trading without a payout on {on}, which would lower "
                         f"{'its price' if len(maybe) == 1 else 'their prices'} whatever the market does: {why}, and "
                         f"the {'change' if len(maybe) == 1 else 'changes'} shown here "
                         f"{'is' if len(maybe) == 1 else 'are'} not adjusted for it.")
    sectors = ("are" if SECTOR_FUNDS & set(sure or ()) else
               "may be" if SECTOR_FUNDS & {s for v in listed.values() for s in v} else None)
    return dict(text=" ".join(parts), sectors=sectors)
