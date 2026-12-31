"""Who moved with stocks, at the close: other markets on a large stock day (`with-stocks.v1`). Pure, wired to nothing.

On a session when SPY's whole move is at least `LARGE` times its own usual day, this gives every other market it can
read with its move and that market's own usual day, the largest first. It answers "was it only stocks?" with figures
and never with a word: how many markets "joined" depends on the limit one picks, so no limit is applied to them, none
is counted, and nothing here says that a move stayed in one market or passed to others. It is silent on every other
day, and before the close, because in the morning the answer often is not the one of the evening. It says nothing about
the days after, and every record prints that.

"Usual day" is `yardstick.for_day`: the spread (standard deviation) of the last twenty completed daily moves. Payouts
go through `payout_guard`; days of a bond fund's monthly payout are left out of its twenty and named beside the size.

"Largest" is said only of the markets that have a figure: the sentence counts them, and names in the same breath each
one that has none. A fund whose payout date is not held has none on every day the payout could fall on: the dollar
fund from December 10 to 31, until its issuer's date is entered. Afterwards those days stay out of its twenty, as one
named span.

The markets are the funds the page has (gold) or `beneath_prices` can ask for (long Treasuries, high-yield bonds, the
dollar, oil). A fund's price is not a yield, a credit spread, an exchange rate or a barrel. What is not collected is
named. With fewer than `FEWEST` markets there is no answer at all.

`LARGE` was chosen looking back over November 2025 to December 2026 (docs/with-stocks.md). After a violent week the
usual day itself is larger, so a further fall can stay under the limit: silence never means that stocks were quiet.
"""

from datetime import date, timedelta

import exchange_calendars as xcals

from . import experiments, own_prints, yardstick
from .beneath import NAMES, SAME_CLOCK, percent, sign, verb
from .evidence import timestamp
from .payout_guard import Guard

RULE, KEY = "with-stocks.v1", "markets"
LARGE = 1.5   # SPY's move over its usual day
FEWEST = 3    # other markets with a figure
MARKETS = ("TLT", "HYG", "UUP", "GLD", "USO")
NOT_COLLECTED = ("FXY",)  # no code asks for it: named on every record
SHORT = {"TLT": "Treasuries", "HYG": "high yield", "UUP": "dollar", "GLD": "gold", "USO": "oil", "FXY": "yen"}
FUND = {"TLT": "Treasury fund", "HYG": "high-yield fund", "UUP": "dollar fund", "GLD": "gold fund", "USO": "oil fund"}
PART = {"TLT": "bonds", "GLD": "gold", "USO": "oil"}  # the subjects of other rules that these rows repeat
COUNT = {3: "three", 4: "four", 5: "five"}
SENTENCE, LINE = 150, 120  # what the page base accepts (docs/amon-subjects.md); longer is refused, never cut
SAID = {  # why a market has no figure: in the sentence, and in the line under it
    "date": ("payout date", "Payout date unknown"),
    "possible": ("payout possible", "Payout possible"),
    "day": ("payout day", "Payout day"),
    "print": ("no print", "No closing print"),
    "history": ("no usual day", "Usual day not known"),
    "not_collected": ("not collected", "Not collected"),
}
LEFT_OUT = {"date": "payout date unknown", "possible": "payout possible", "day": "payout"}
CODES = {
    "clock": "not the closing edition of a trading day",
    "index": "no closing move of SPY",
    "payout": "SPY's payout is not known, or fell on this day, when the page's figure is the price without it",
    "history": "SPY's usual day is not known",
    "ordinary": "not a large day for stocks",
    "few": "too few other markets have a figure",
    "damaged": "the packet cannot be read",
}


def _silent(code, why=None):
    return dict(rule=RULE, silent=code, why=why or CODES[code])


def _closing(row, bell):
    """Whether a print stands for the whole day: at most five minutes before the bell, never after it."""
    return timedelta(0) <= bell - timestamp(row[1]) <= SAME_CLOCK


def _payout_kind(symbol, day, code, guard):
    """Which of a payout's three cases holds on `day`: known, a day the issuer only reserves, or no date held at all."""
    if code not in ("possible", "uncovered"):
        return "day"
    listed = (guard.calendar["payouts"].get(symbol) or {}).get("dates", {})
    return "possible" if code == "possible" and day in listed else "date"


def _market(symbol, held, missing, session, bell, guard):
    """`(row, None)`, or `(None, why it has none)`."""
    if symbol not in held:
        kind = "print" if symbol in missing else "not_collected"
        return None, dict(kind=kind, said=kind, why=missing.get(symbol, "not collected"))
    change, at = held[symbol]
    if not _closing(held[symbol], bell):
        return None, dict(kind="print", said="print", why="its last print is more than five minutes from the bell")
    paid = guard.payout(symbol, own_prints.previous(session), session)
    if "silent" in paid or paid["ex_dates"]:
        return None, dict(kind="payout", said=_payout_kind(symbol, session, paid.get("silent"), guard),
                          why=paid.get("why", "it began trading without a payout"))
    found = yardstick.for_day(symbol, session, change, guard, leave_out=True)
    if "unknown" in found:
        return None, dict(kind="history", said="history", why=found["unknown"])
    if left := found.get("left_out"):
        found["left_why"] = {day: _payout_kind(symbol, day, guard.payout(symbol, own_prints.previous(day), day)
                                               .get("silent"), guard) for day in left}
    return dict(symbol=symbol, name=NAMES[symbol], at=at,
                **{k: found[k] for k in ("change_pct", "typical_pct", "size", "larger_than", "of", "left_out",
                                        "left_why") if k in found}), None


def measure(held, missing, session, guard):
    """The answer from `{symbol: [percent, clock]}` and `{symbol: why it has no print}` of one closing edition."""
    bell = xcals.get_calendar("XNYS").session_close(session).to_pydatetime()
    spy, why = _market("SPY", held, missing, session, bell, guard)
    if why:
        return _silent(why["kind"] if why["kind"] in ("payout", "history") else "index",
                       f"SPY: {why['why']}") | guard.hindsight
    if abs(spy["size"]) < LARGE:
        return dict(_silent("ordinary"), spy=spy) | guard.hindsight
    rows, absent = [], {}
    for symbol in MARKETS:
        row, why = _market(symbol, held, missing, session, bell, guard)
        if why:
            absent[symbol] = why
        else:
            rows.append(row)
    if len(rows) < FEWEST:
        gone = "; ".join(f"{SHORT[s]}: {row['why']}" for s, row in absent.items())
        return dict(_silent("few", f"{CODES['few']} ({gone})"), spy=spy, absent=absent) | guard.hindsight
    return dict(rule=RULE, session=session, previous_session=own_prints.previous(session), spy=spy,
                markets=sorted(rows, key=lambda row: -abs(row["size"])), absent=absent,
                not_collected=list(NOT_COLLECTED)) | guard.hindsight


def of(packet, extra=None, as_of=None):
    """The answer for one packet, or `dict(silent, why)`. Never raises and never changes the packet. `extra`:
    `beneath._held_rows`'s answer, `({symbol: observation}, {symbol: series}, ...)`, for the funds that are not in the
    packet. `as_of`: a study's later knowledge of payouts; the answer then carries `hindsight`."""
    try:
        run = packet["run"]
        if run["checkpoint"] != "CLOSE_1M" or not run["session"]["trading_day"]:
            return _silent("clock")
        prints, series = (extra or ({}, {}))[:2]
        whole = dict(packet, observations=[*packet["observations"], *prints.values()],
                     history=[*packet["history"], *series.values()])
        held, missing = own_prints.prints(whole)
        return dict(measure(held, missing, run["session"]["date"], Guard.of(whole, as_of)),
                    close_feed=own_prints.close_feed(whole["history"]))
    except Exception as exc:  # noqa: BLE001 - an optional subject never costs a page
        return _silent("damaged", f"{CODES['damaged']} ({type(exc).__name__})")


# --- the record a page may draw (`subject.v1`, docs/amon-subjects.md) -------------------------------------------------

def _times(row):
    return f"{abs(row['size']):.1f} times"


def _signed(value):
    return f"{'+' if value > 0 else '−' if value < 0 else ''}{percent(value)}"


def _spans(days):
    """`Dec 1 and Dec 18`, and three or more sessions in a row as `Dec 10 to Dec 31`."""
    runs = []
    for day in days:
        if runs and own_prints.previous(day) == runs[-1][-1]:
            runs[-1].append(day)
        else:
            runs.append([day])
    said = []
    for run in runs:
        named = [f"{date.fromisoformat(day):%b %-d}" for day in run]
        said += [f"{named[0]} to {named[-1]}"] if len(run) > 2 else named
    return " and ".join(said)


def _note(row):
    why = row.get("left_why", {})
    left = [f"{_spans([day for day in why if why[day] == kind])} ({LEFT_OUT[kind]})"
            for kind in dict.fromkeys(why.values())]
    return (f"{_times(row)} its usual {percent(row['typical_pct'])}"
            + (f", without {' and '.join(left)}" if left else ""))


def _unknown(found):
    """`{reason: [markets]}` for those without a figure, the unheld payout date first."""
    out = {}
    for kind in SAID:
        if names := [SHORT[s] for s in MARKETS if (found["absent"].get(s) or {}).get("said") == kind]:
            out[kind] = names
    return out


def _reasons(unknown):
    return ", ".join(f"{', '.join(names)} ({SAID[kind][0]})" for kind, names in unknown.items())


def _words(found):
    """The sentence, and whether it gives the reasons for the markets without a figure. When all have one, it names the
    two furthest; when one is missing, the furthest and the missing one."""
    spy, others, unknown = found["spy"], found["markets"], _unknown(found)
    start = (f"The index {verb(spy['change_pct'])} {percent(spy['change_pct'])}, {_times(spy)} its usual day. "
             f"Largest of {COUNT[len(others)]} by that measure: ")
    named = [f"{FUND[row['symbol']]} {_signed(row['change_pct'])} ({_times(row)})" for row in others[:2]]
    if not unknown:
        both = f"{start}{', '.join(named)}."
        return (both if len(both) <= SENTENCE else f"{start}{named[0]}."), True
    full = f"{start}{named[0]}; unknown: {_reasons(unknown)}."
    if len(full) <= SENTENCE:
        return full, True
    names = [SHORT[s] for s in MARKETS if s in found["absent"]]
    return f"{start}{named[0]}; unknown: {', '.join(names)}.", False


def _limit(found, reasons_told):
    lacking = [s for s in MARKETS if (found["absent"].get(s) or {}).get("kind") == "not_collected"]
    out = ["Usual: its last 20 days.",
           f"Not collected: {', '.join(SHORT[s] for s in (*lacking, *found['not_collected']))}."]
    last = "This says nothing about tomorrow."
    if not reasons_told:
        for kind, names in _unknown(found).items():
            more = f"{SAID[kind][1]}: {', '.join(names)}."
            if kind != "not_collected" and len(" ".join([*out, more, last])) <= LINE:
                out.append(more)
    return " ".join([*out, last])


def record(found):
    """`subject.v1` for one answer. An ordinary day is `none`; anything that could not be measured is `unavailable`."""
    head = dict(schema="subject.v1", rule=RULE, key=KEY)
    if "silent" in found:
        return dict(head, status="none" if found["silent"] in ("ordinary", "clock") else "unavailable",
                    why=found["why"])
    spy, others = found["spy"], found["markets"]
    rows = [dict(symbol=row["symbol"], label=row["name"], value=row["change_pct"], unit="%", at=row["at"],
                 horizon="today", basis="measured", note=_note(row)) for row in (spy, *others)]
    drawn = "; ".join(f"{row['label']} "
                      + (f"{'up' if row['value'] > 0 else 'down'} {abs(row['value']):.2f} percent" if row["value"]
                         else "unchanged, 0.00 percent") + f", {row['note']}" for row in rows)
    sentence, reasons_told = _words(found)
    unknown = f" Unknown: {_reasons(_unknown(found))}." if found["absent"] else ""
    return dict(
        head, status="qualified", bar="ordinary", as_of=max((row["at"] for row in rows), key=timestamp),
        kind="intraday", baseline=f"{found['previous_session']} close",
        source=dict(id="alpaca-iex", rights=experiments.section("beneath").get("rights", "private")),
        links=dict(instrument="SPY", sign=sign(spy["change_pct"]),
                   contains=sorted(PART[row["symbol"]] for row in others if row["symbol"] in PART), why=[],
                   release_id=None),
        title="Other markets at the close",
        sentence=sentence, limit=_limit(found, reasons_told), basis=dict(figures="measured", sentence="measured"),
        figure=dict(type="signed_rows", rows=rows, alt=f"At the close, from the close before: {drawn}.{unknown}"),
        estimate=None, measures=found,
        detail=dict(slug=f"with-stocks-{found['session']}", exists=False), library=dict(slug=None, exists=False))
