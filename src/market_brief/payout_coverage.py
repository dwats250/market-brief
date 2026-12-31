"""What is known of each instrument's payout dates: covered until a day, never pays, or unknown (DB-01).

A price falls by about the payout on the day an instrument starts trading without it. Whoever compares prices must know
whether that can have happened, and "no date is listed" is not an answer: it can mean that none is due or that nobody
looked. `standing` gives the one answer for any instrument and window:

- `covered`: every payout date of the window is kept here, from the issuer's own document; `through` is the last day;
- `never`: it makes no regular payouts (`verdict_check.NO_PAYOUTS`, or `never` in `config/beneath.json`);
- `unknown`: neither, with `why`. Outside a period, after its end, by a vendor's word alone, or never looked up.

It holds no date of its own. `config/ex_dates.json` answers for the instruments its `covered` periods name;
`config/beneath.json` for the others (iShares funds, the country funds among them), and only where the issuer's own
document is its source: a schedule (`issuer_schedule`), or its list of what it paid (`issuer_record`), which covers the
days up to its reading and none after. A run knows only what was entered before it began (`as_of`). A
file that cannot be read makes what it holds unknown.

Consumers: the watch outcomes and `verdict_check` ask `config/ex_dates.json` themselves (`_kept`) and already leave a
test open for an instrument outside its period; `test_payout_coverage` holds the two to the same answer. The audit warns
of the end of a period (`ends`). Two more, each behind a switch that is off:
- `analysis.payout_coverage`: `analyst()`, a `payout_dates` record in the analyst's context. Without it the analyst
  hears of payouts only on a day some fund is listed for (`ex_dates.analyst`), so after the last covered day it hears
  nothing. `agree` words it and `distributions` together, with or without the `payouts` table beside them;
- `flags.payout_coverage`, from its section's `from_session` on: `reader()`, on the Amon Hen Brief. A guide entry says
  how far the dates reach and for what they are not held, and the payout note names a fund the page shows whose
  issuer's schedule has run out.
"""

import json
from datetime import date, timedelta

import exchange_calendars as xcals

from . import beneath, ex_dates, experiments, verdict_check
from .evidence import timestamp

STATES = COVERED, NEVER, UNKNOWN = "covered", "never", "unknown"
# The funds the pages show whose issuers publish a year of dates or more ahead: these can run out. QQQ is in no period
# (vendors only), and companies announce one quarter at a time, so their periods always end soon.
YEAR_AHEAD = ex_dates.SECTOR_FUNDS | {"SPY", "GDX", "EWY", "EWJ", "EWT", "EWH", "EWG"}

ANALYST_NOTE = (
    "Payout dates held for `sessions`, no others. `covered`: every payout date is held to the day given, and `due` "
    "lists those that fall in `sessions`; if it is empty, none of theirs did. A listed date does not show that the "
    "payout was made. `unknown`: not known to be free of a payout then. Part of a fall, or of a lag against another "
    "instrument, may be one, and nothing supplied can settle it{counted}. `no_payouts`: funds that make no regular "
    "payouts.")


def compared():
    """Every instrument whose price the publication compares with another's or with its own past."""
    from .collect import ALPACA_UNIVERSE  # these import the modules that import this one
    from .glance import CODES
    return tuple(dict.fromkeys((*ALPACA_UNIVERSE, *CODES, *beneath.NAMES)))


def _periods():
    """The periods of `config/ex_dates.json` as `[(symbols, from, through, admitted)]`, or None when it is unusable."""
    try:
        if not ex_dates.load()[0]:
            raise ValueError("payout table unusable")
        return [(span["symbols"], span["from"], span["through"], timestamp(span["admitted_at"]))
                for span in json.loads(ex_dates.CONFIG.read_text())["covered"]]
    except Exception:  # noqa: BLE001 - any at all: what it holds is then unknown
        return None


def _spans(symbol, as_of):
    """`(sorted [(from, through)], why there are none)` for one instrument, from the file that answers for it."""
    periods = _periods()
    unread = periods is None
    periods = periods or []
    if any(symbol in symbols for symbols, *_ in periods):
        found = sorted((start, end) for symbols, start, end, added in periods if symbol in symbols and added <= as_of)
        return found, "its dates had not been entered yet"
    table = beneath.load()
    fund = table["payouts"].get(symbol)
    if isinstance(fund, dict) and fund.get("covered"):
        source = (table.get("sources") or {}).get(fund.get("source")) or {}
        added = fund.get("admitted_at") or source.get("retrieved_at")
        if source.get("kind") not in ("issuer_schedule", "issuer_record"):
            return [], "its dates are known from a vendor's prices only, not from its issuer"
        if added:
            return ([tuple(fund["covered"])] if timestamp(added) <= as_of else []), "its dates had not been entered yet"
    return [], "the table of payout dates could not be read" if unread else "its issuer's dates are not held"


def _joined(spans, start):
    """The last day covered without a gap from `start` on, or None. A period joins the one before it when no session
    lies between them."""
    held = None
    for first, last in spans:
        reached = start if held is None else (date.fromisoformat(held) + timedelta(days=1)).isoformat()
        if first > reached and held is not None:  # asked only for a real gap: the exchange's calendar ends a year ahead
            reached = xcals.get_calendar("XNYS").date_to_session(reached, "next").date().isoformat()
        if first <= reached and last >= start:
            held = max(last, held or last)
    return held


def _never(symbol):
    return symbol in verdict_check.NO_PAYOUTS or bool((beneath.load()["payouts"].get(symbol) or {}).get("never"))


def standing(symbol, day, as_of, since=None):
    """What is known of `symbol`'s payouts from `since` (default `day`) to `day`: `dict(state, ...)`, see above."""
    if _never(symbol):
        return dict(state=NEVER)
    spans, why = _spans(symbol, as_of)
    start = since or day
    through = _joined(spans, start)
    if through is not None and through >= day:
        return dict(state=COVERED, through=through)
    ended = max((last for _, last in spans), default=None)
    if ended is not None and ended < day:
        return dict(state=UNKNOWN, why=f"its dates ended {ended}", ended=ended)
    if spans:
        why = "its dates do not cover the whole period"
    return dict(state=UNKNOWN, why=why)


def ends(day, as_of):
    """`{fund: last covered day}` for YEAR_AHEAD: the end of the unbroken cover from `day` on or, where that is over,
    the day it ended. A fund whose periods all begin later is left out: nothing of it can run out yet."""
    found = {}
    for fund in sorted(YEAR_AHEAD):
        row = standing(fund, day, as_of)
        if end := row.get("through") or row.get("ended"):
            found[fund] = end
    return found


def contradictions():
    """Days that two of the calendars cover and on which they list different payouts of one fund, as sentences."""
    out, records = [], ex_dates.load()[0]
    table = beneath.load()
    periods = json.loads(ex_dates.CONFIG.read_text())["covered"]
    for symbol, fund in sorted(table["payouts"].items()):
        if not fund.get("covered"):
            continue
        listed = {row["ex_date"]: row["status"] for row in records if symbol in row["symbols"]}
        spans = [(span["from"], span["through"]) for span in periods if symbol in span["symbols"]]
        first, last = fund["covered"]
        for day in sorted(set(listed) | set(fund.get("dates", {}))):
            if first <= day <= last and any(start <= day <= end for start, end in spans):
                one, two = listed.get(day), fund.get("dates", {}).get(day)
                if one != two:
                    out.append(f"{symbol} {day}: {one or 'not listed'} in config/ex_dates.json, "
                               f"{two or 'not listed'} in config/beneath.json")
    return out


def _window(packet):
    """`(first day, last day)` of the returns an edition compares: from the session before to its own."""
    session = packet["run"]["session"]
    return session.get("previous_session") or session["date"], session["date"]


def _by_state(symbols, since, day, as_of):
    rows = {symbol: standing(symbol, day, as_of, since) for symbol in symbols}
    covered = {}
    for symbol, row in rows.items():
        if row["state"] == COVERED:
            covered.setdefault(row["through"], []).append(symbol)
    return (dict(sorted(covered.items())), [s for s, row in rows.items() if row["state"] == NEVER],
            {s: row for s, row in rows.items() if row["state"] == UNKNOWN})


def _due(symbols, since, day, as_of):
    """The payout dates of covered instruments from `since` to `day`, as `ex_dates.analyst` writes them: each from the
    file that answers for the instrument (`_spans`)."""
    named = {symbol for symbols, *_ in _periods() or [] for symbol in symbols}
    table, found = beneath.load()["payouts"], {}
    for on in dict.fromkeys((since, day)):
        listed = ex_dates.listed(on, as_of, set(symbols) & named)
        listed |= {symbol: table[symbol]["dates"][on] for symbol in symbols
                   if symbol not in named and on in table[symbol].get("dates", {})}
        for symbol, status in sorted(listed.items()):
            found.setdefault((on, status), []).append(symbol)
    return [dict(symbols=names, ex_date=on, status=status) for (on, status), names in found.items()]


def agree(distributions, held, counted):
    """The two notes on payout dates, worded for the records that are sent together; the records themselves stay. Each
    was written to stand alone: "a fund absent from it is not known to be free of a payout" beside `covered`, and
    "a payout is due only where `distributions` lists it" beside a table whose funds that list leaves out. With neither
    `held` (`payout_dates`) nor `counted` (`payouts`) nothing changes."""
    if held:
        held = dict(held, note=held["note"].replace("{counted}", " unless `payouts` counts it" if counted else ""))
    if distributions and (held or counted):
        end = []
        if counted:
            end.append("Where `payouts` gives a return with the payout counted, the issuer confirmed that payout, and "
                       "this list may leave it out: its date is in `payouts.ex_dates`.")
        end.append("A fund absent from this list was free of a payout only if `payout_dates` shows it for its "
                   "`sessions`: in `covered` and not in `due`, or in `no_payouts`." if held else
                   "The list is not complete: a fund absent from both is not known to be free of a payout.")
        distributions = dict(distributions, note=distributions["note"].removesuffix(ex_dates.INCOMPLETE)
                             + " ".join(end))
    return distributions, held


def analyst(packet, topics):
    """The `payout_dates` record for the analyst's context, or None with the switch off or no instrument supplied.
    `agree` finishes its note."""
    if not experiments.analysis_enabled("payout_coverage"):
        return None
    try:
        since, day = _window(packet)
        covered, never, unknown = _by_state(sorted(set(topics) & set(compared())), since, day,
                                            timestamp(packet["run"]["target_time"]))
        due = _due([symbol for names in covered.values() for symbol in names], since, day,
                   timestamp(packet["run"]["target_time"]))
    except Exception as exc:  # noqa: BLE001 - a note must not cost an edition
        print(f"No record of the payout dates held: {type(exc).__name__}: {exc}", flush=True)
        return None
    if not (covered or never or unknown):
        return None
    return dict(sessions=list(dict.fromkeys((since, day))), unknown=list(unknown), covered=covered, due=due,
                no_payouts=never, note=ANALYST_NOTE)


def _day(value):
    return f"{date.fromisoformat(value):%b} {date.fromisoformat(value).day}, {value[:4]}"


def reader(packet):
    """For one Amon Hen page: `text`, a sentence naming the funds it shows whose dates have run out, or None;
    `sectors`, whether one of them is a sector fund; and `guide`, the entry on how far the dates reach. None with the
    switch off, before its first session, or with no price of this session on the page."""
    session = packet["run"]["session"]
    if not experiments.dated("payout_coverage", session.get("date")) or not session.get("trading_day"):
        return None
    try:
        shown = ex_dates._printed(packet, session["date"]) & set(compared())
        order = [symbol for symbol in compared() if symbol in shown]
        covered, never, unknown = _by_state(order, session["date"], session["date"],
                                            timestamp(packet["run"]["target_time"]))
    except Exception as exc:  # noqa: BLE001
        print(f"No note on the payout dates held: {type(exc).__name__}: {exc}", flush=True)
        return None
    if not order:
        return None
    over = {symbol: row["ended"] for symbol, row in unknown.items() if symbol in YEAR_AHEAD and row.get("ended")}
    text = None
    if over:
        last = {_day(day) for day in over.values()}
        text = (f"We hold no payout dates for this session for {ex_dates._names(list(over))}: our dates for "
                f"{'it' if len(over) == 1 else 'them'} ended {' and '.join(sorted(last))}. A fall shown here may "
                "include a payout.")
    parts = []
    if covered:
        parts.append("From the issuers’ own documents we hold every payout date of " + "; of ".join(
            f"{ex_dates._names(symbols)} to {_day(through)}" for through, symbols in covered.items()) + ".")
    if unknown:
        parts.append(f"Not held, so a payout on any day is unknown to us: {ex_dates._names(list(unknown))}.")
    if never:
        names = ex_dates._names(never)
        parts.append(f"{names[0].upper()}{names[1:]} {'makes' if len(never) == 1 else 'make'} no regular payouts.")
    return dict(text=text, sectors=bool(set(over) & ex_dates.SECTOR_FUNDS), guide=("Payout dates we hold",
                                                                                  " ".join(parts)))
