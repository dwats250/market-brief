"""Dates on which a fund is listed to begin trading without a payout to its holders (DB-01, disclosure only).

Every move the Brief shows is a price change. On its ex-date a fund's price drops by about the payout whatever the
market does, so that day's move holds both. This module only says so. It changes no number, fetches nothing, holds no
amount and is separate from the adjustment (`distribution_gate`, its switches and its admission file).

`config/ex_dates.json` lists the dates with their sources. `status` is what the source supports,
and none of them shows that the payout took place:

- `scheduled`: the fund issuer's own schedule lists the date;
- `possible`: the issuer's schedule lists it as a date that may be used;
- `unconfirmed`: data vendors list it and no issuer document is retained.

The table is not complete, and no consumer may say or imply that it is. A record is used only by a run that began after
its `admitted_at`, so a date added later cannot change an edition already published: add records, never edit them.

Two consumers, each behind its own switch in `config/experiments.json` (the first on, the second off):
- `analysis.distribution_context`: `analyst()`, a `distributions` record in the analyst's saved context;
- `flags.distribution_note`: `reader()` and `GUIDE_ENTRY`, on the Amon Hen Brief only, for sessions from
  `distribution_note.from_session` on. Without a valid date there the switch does nothing. Its pages carry no
  country-fund line, and Brief's own page labels that line itself, so the table does not list those funds.
"""

import json
from datetime import date

from . import experiments
from .evidence import ET, ROOT, USABLE, timestamp

CONFIG = ROOT / "config/ex_dates.json"
SCHEMA = "mb-ex-dates/1"
KINDS = ("issuer_schedule", "vendor")
STATUSES = ("scheduled", "possible", "unconfirmed")
SECTOR_FUNDS = frozenset(("XLK", "XLF", "XLE", "XLI", "XLY", "XLP", "XLV", "XLU", "XLB", "XLRE", "XLC"))

# Stated as facts, not orders: the analyst's prompt treats everything supplied as data. A listed date shows that a
# payout was due, or may have been; nothing here shows that it took place, and no wording below may say that it did.
INCOMPLETE = "The list is not complete: a fund absent from it is not known to be free of a payout."
ANALYST_NOTE = (  # `payout_coverage.agree` words its end anew when another record of payouts is sent beside it
    "Every return supplied is price-only. On the day a fund starts trading without a payout to its holders, its price "
    "drops by about the payout whatever the market does. The funds listed were due, or may have been due, to do so on "
    "ex_date: a `scheduled` date is on the issuer's schedule, a `possible` date is one the issuer says may be used and "
    "an `unconfirmed` date comes from data vendors only. None of them shows that it happened. If it did, the print on "
    "ex_date, the daily return dated ex_date, any longer return spanning it and the distance from an average all "
    "include that drop, and part or all of such a fund's fall, of its lag against another instrument, or of a reversal "
    "of an earlier gain may be the payout. So that return alone is not evidence of selling or rotation, and this list "
    "alone is not evidence that a payout caused it. The amounts are not supplied and must not be inferred from this "
    "input. " + INCOMPLETE)

GUIDE_ENTRY = (
    "Payouts",
    "Every change on this page compares prices alone. When a fund or a share makes a payout, its price drops by about "
    "that amount on the day it begins trading without it. The page names the dates we hold on which a payout was due "
    "or possible, but we do not hold them for every fund or share, so a change on a day without that note may still "
    "be lowered by a payout.")
# The same entry on a page that also gives returns with payouts counted (`payouts`): its first sentence would be untrue.
GUIDE_ENTRY_COUNTED = (GUIDE_ENTRY[0], GUIDE_ENTRY[1].replace(
    "Every change on this page compares prices alone.",
    "The main figures on this page compare prices alone; a value that counts a payout is marked where it stands."))


def _valid(row, sources):
    """Whether one record is well formed. It may raise on a malformed one; `load` treats that as invalid."""
    timestamp(row["admitted_at"])  # raises without a time zone, or outside the range a UTC time can hold
    kind, symbols = sources[row["source"]]["kind"], row["symbols"]
    return (row["status"] in STATUSES and kind in KINDS
            and date.fromisoformat(row["ex_date"]).isoformat() == row["ex_date"]
            and isinstance(symbols, list) and bool(symbols)
            and all(isinstance(symbol, str) and symbol for symbol in symbols)
            # Only the issuer's own document can support more than `unconfirmed`.
            and (row["status"] == "unconfirmed") == (kind != "issuer_schedule"))


def load(path=None):
    """`(records, sources)`. A table that cannot be read, has another schema or holds one malformed record gives none
    at all: an edition then says nothing about payouts, which is what it says today, and never fails."""
    try:
        table = json.loads((path or CONFIG).read_text())
        records, sources = table["records"], table["sources"]
        if (table["schema"] == SCHEMA and isinstance(records, list) and isinstance(sources, dict)
                and all(_valid(row, sources) for row in records)):
            return records, sources
    except Exception:  # any at all: a disclosure table must never cost an edition
        pass
    return [], {}


def _adjusted(packet):
    """Funds whose print already has the payout removed (the adjustment, off today): nothing to disclose."""
    return {row.get("topic") for row in packet.get("observations", []) if row.get("adjustment")}


def _listed(records, day, as_of, symbols):
    """`{status: {symbol: source}}` for the records of `day` this run may use, restricted to `symbols`."""
    found = {}
    for row in records:
        if row["ex_date"] == day and timestamp(row["admitted_at"]) <= as_of:
            for symbol in row["symbols"]:
                if symbol in symbols:
                    found.setdefault(row["status"], {}).setdefault(symbol, row["source"])
    # A date the issuer schedules outranks a weaker record of the same fund and day.
    taken, out = set(), {}
    for status in STATUSES:
        kept = {symbol: source for symbol, source in found.get(status, {}).items() if symbol not in taken}
        taken.update(kept)
        if kept:
            out[status] = kept
    return out


def listed(day, as_of, symbols, path=None):
    """`{symbol: status}` for those of `symbols` that a record admitted by `as_of` lists for `day`. An absent symbol is
    not known to be free of a payout: the table is not complete."""
    found = _listed(load(path)[0], day, as_of, symbols)
    return {symbol: status for status, names in found.items() for symbol in names}


def _saved(prior):
    """Funds with a saved print of an earlier session. A carried watch is judged on those prints, which reach the
    analyst even when that session's daily rows do not. A malformed record names no fund and never raises."""
    snapshots = prior.get("snapshots") if isinstance(prior, dict) else None
    rows = [row for saved in (snapshots.values() if isinstance(snapshots, dict) else ()) if isinstance(saved, dict)
            for row in saved.values() if isinstance(row, dict)]
    return {row["topic"] for row in rows if isinstance(row.get("topic"), str)}


def _counted(packet):
    """`{(fund, ex-date)}` whose amount this run knew and counted (`payouts`); empty with its switch off."""
    return {(row["symbol"], row["ex_date"]) for row in (packet.get("payouts") or {}).get("amounts", [])}


def _bracketed(packet, kind):
    """Funds whose print or daily change is also given with its payout counted."""
    rows = (packet.get("payouts") or {}).get("rows") or {}
    return {ident.removesuffix(f"-{kind}") for ident in rows if ident.endswith(f"-{kind}")}


def analyst(packet, topics, prior=None, path=None, counted=None):
    """The `distributions` record for the analyst, or None when the switch is off or no fund in `topics` or in
    the prior state's saved prints has a listed ex-date this session or the one before it (whose returns a premarket
    edition reads). None leaves the context,
    and so the request, exactly as it is without the switch. `counted` is the analyst's table of returns with payouts
    counted: its funds' payouts are in it and its note says what the price rows include, so this record leaves them out,
    unless a comparison there was withheld for a payout that is not known: then every fund stays listed here too."""
    if not experiments.analysis_enabled("distribution_context"):
        return None
    records, _ = load(path)
    session, as_of = packet["run"].get("session", {}), timestamp(packet["run"]["target_time"])
    counted = counted or {}
    given = set() if counted.get("on_price") else {row[0] for row in counted.get("rows", [])}
    known = {key for key in _counted(packet) if key[0] in given}
    days = [session.get("previous_session"), session.get("date") if session.get("trading_day") else None]
    funds = []
    for day in dict.fromkeys(day for day in days if day):
        supplied = (set(topics) | _saved(prior)) - (_adjusted(packet) if day == session.get("date") else set())
        supplied -= {symbol for symbol, paid_on in known if paid_on == day}
        funds += [dict(symbols=list(symbols), ex_date=day, status=status)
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


def _share(symbol):
    """A company's share, which `render.TICKER_NAMES` calls by the company's name; every fund is called a fund there."""
    from .render import TICKER_NAMES
    return not TICKER_NAMES.get(symbol, "fund").endswith("fund")


def _names(symbols):
    """The funds as a reader is told them: the eleven sector funds as a group only when every one is meant."""
    from .render import TICKER_NAMES  # render imports this module
    symbols, names = list(symbols), []
    if SECTOR_FUNDS <= set(symbols):
        symbols = [symbol for symbol in symbols if symbol not in SECTOR_FUNDS]
        names = ["all eleven sector funds"]
    names = [f"{'' if _share(symbol) else 'the '}{TICKER_NAMES[symbol]} {symbol}" if symbol in TICKER_NAMES else symbol
             for symbol in symbols] + names
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _printed(packet, day):
    """Funds with a usable print of this session, `day`."""
    return {row["topic"] for row in packet.get("observations", [])
            if row.get("frequency") == "intraday" and row.get("status") in USABLE and row.get("observed_at")
            and timestamp(row["observed_at"]).astimezone(ET).date().isoformat() == day} - _adjusted(packet)


def _daily_shown(view, day):
    """Funds whose daily change of `day` the page shows: in a table's Change column, a figure, or cited by its text. A
    table's `daily` cell, its exact-value list (`proof`) and the evidence ledgers hold every fund and do not count."""
    found, stack = set(), [value for key, value in view.items() if not key.startswith(("evidence", "interpretation"))]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            ident = str(item.get("id") or "")
            if ident.endswith("-daily") and str(item.get("observed_at") or "")[:10] == day:
                found.add(ident.removesuffix("-daily"))
            stack += [value for key, value in item.items() if key not in ("daily", "proof")]
        elif isinstance(item, (list, tuple)):
            stack += item
    return found


def _sentences(listed, day, changes, counted=frozenset()):
    """The note for one ex-date. `counted` are the funds whose moves the page also shows with the payout counted, so
    only the others are said to have no size given. `changes` is how the page's own moves of that day are called:
    "changes", or the dated form on the next morning's page."""
    on, parts = f"{date.fromisoformat(day):%b} {date.fromisoformat(day).day}", []
    if paid := {symbol for symbol in listed.get("scheduled", {}) if symbol in counted}:
        one = len(paid) == 1
        names = _names([symbol for symbol in listed["scheduled"] if symbol in paid])
        parts.append(f"On {on}, {names} began trading without a payout to {'its' if one else 'their'} holders, by the "
                     f"issuer’s own record; the {changes(on, one)} {'is' if one else 'are'} price alone, and the value "
                     f"with the payout counted is given with {'it' if one else 'them'}.")
    if sure := {symbol: source for symbol, source in listed.get("scheduled", {}).items() if symbol not in counted}:
        one, issuers, shares = len(sure) == 1, len(set(sure.values())), {_share(symbol) for symbol in sure}
        source = ("issuers’ schedules and announcements" if len(shares) > 1
                  else ("company’s announcement" if one else "companies’ announcements") if True in shares
                  else "issuer’s schedule" if issuers == 1 else "issuers’ schedules")
        parts.append(f"On {on}, by the {source}, {_names(sure)} "
                     f"{'was' if one else 'were'} due to begin trading without a payout to {'its' if one else 'their'} "
                     f"holders, which would lower {'its price' if one else 'their prices'} whatever the market does; "
                     f"the {changes(on, one)} shown here {'is' if one else 'are'} not adjusted for it, and its size is "
                     "not given here.")
    for status, why in (("possible", "the issuer lists the date only as possible"),
                        ("unconfirmed", "data vendors list the date, but we have not confirmed it with the issuer")):
        if maybe := listed.get(status):
            one, names = len(maybe) == 1, _names(maybe)
            names = names[0].upper() + names[1:]
            parts.append(f"{names} may also have been due to begin trading without a payout that day: {why}."
                         if parts else
                         f"{names} may have begun trading without a payout on {on}, which would lower "
                         f"{'its price' if one else 'their prices'} whatever the market does: {why}, and the "
                         f"{changes(on, one)} shown here {'is' if one else 'are'} not adjusted for it.")
    return parts


def reader(packet, view, path=None):
    """The note for one Amon Hen page: `text`, and `sectors`, whether the pointer belongs under the sector
    table. None unless the switch and its start date allow it, the session is a trading day and the page shows a move
    that a listed ex-date may have lowered: a print of this session on its ex-date, or, on the premarket page of the
    session after, the ex-date's own daily change. `view` is the page's template view."""
    if not reader_applies(packet):
        return None
    session = packet["run"]["session"]
    if not session.get("trading_day"):
        return None
    records, _ = load(path)
    as_of, today, before = timestamp(packet["run"]["target_time"]), session["date"], session.get("previous_session")
    now, then = _listed(records, today, as_of, _printed(packet, today)), {}
    parts = _sentences(now, today, lambda on, one: "change" if one else "changes", _bracketed(packet, "intraday"))
    if packet["run"].get("checkpoint") == "PREMARKET" and before and before != today:
        then = _listed(records, before, as_of, _daily_shown(view, before))
        parts += _sentences(then, before, lambda on, one: f"{on} change" if one else f"{on} changes",
                            _bracketed(packet, "daily"))
    if not parts:
        return None
    # The pointer belongs there when at least one row's own Change, whichever day it shows, is of a fund listed for it.
    # Its wording ("some", "may") holds however many rows that is and whatever the status of their dates.
    named = {kind: {symbol for symbols in listed.values() for symbol in symbols}
             for kind, listed in (("intraday", now), ("daily", then))}
    sectors = any(row["symbol"] in named.get(str((row.get("today") or {}).get("id") or "").rpartition("-")[2], ())
                  for row in (view.get("sectors") or {}).get("rows") or [])
    return dict(text=" ".join(parts), sectors=sectors)
