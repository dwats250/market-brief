"""One payout guard: a fund's move with its payouts counted, or silence with the reason (`payout-guard.v1`).

On its ex-date a fund's price drops by about its payout, so a comparison between funds can show a split that never
happened. On Dec 18 2026 SPY, and on Dec 21 the eleven sector funds, began trading without a payout: price alone set
eight sectors against the other three on both days, and the payouts explain it. Any rule that compares moves asks here
first. This module holds no date, no amount and no limit of its own; it reads the tables that exist:

- whether the dates of a window are held at all: `payout_coverage.standing`, the one answer for every instrument, so a
  fund whose dates have ended is unknown here from that day on, as everywhere;
- whether a payout falls in it: `config/ex_dates.json`; for a fund it does not name, the calendar in
  `config/beneath.json` (`beneath.payout`);
- how much it was: `config/payouts.json`, through `payouts._Known`, which also refuses an amount after a share split and
  measures it against the close the window starts from. That close comes from the run's own `history`.

One exception, for figures that are shown and never for a test that is judged: a fund whose issuer publishes no dates
ahead and that has a season in `config/beneath.json` (`window`: the equal-weight and the dollar fund) is open only in
the months it has paid in. A payout at another time would not be seen. The issuer's own list of what it paid
(`issuer_record`) settles the days it covers, for whoever asks after it was read.

A window runs from the close of `after` to `through`, both sessions: `(after, through]`. The answers are:

    dict(change_pct, price_pct, payout_pct, ex_dates)    the move, corrected where `ex_dates` is not empty
    dict(price_pct, silent, why)                         no answer; `silent` is a code from `CODES`

`run_at` is the moment asked about, and by default only what the tables held by then counts, so a run from before
Dec 22 2026 mostly gets silence. A study passes a later `as_of`, and every answer then carries `hindsight`. `payouts`
alone cannot say this: its calendar has no date on which it was entered, so for a morning before that it answers "no
payout" on a day that had one. Here such a day is `uncovered`.
"""

import json
from datetime import date

import exchange_calendars as xcals

from . import beneath, ex_dates, payout_coverage, payouts
from .evidence import timestamp

RULE = "payout-guard.v1"
CODES = {
    "uncovered": "its payout dates are not held for this period, as far as was known then",
    "amount": "it was due to begin trading without a payout and the amount is not held",
    "possible": "a payout was possible and whether one was made is not known",
    "shares": "its share count may have changed, so the payout cannot be counted",
    "price": "the close it is measured from is not held",
}


def _moment(value):
    return timestamp(value) if isinstance(value, str) else value


class Guard:
    """The payout tables as they stood at one moment, with the closes of one run."""

    def __init__(self, run_at, history=(), as_of=None):
        self.run_at, self.history = _moment(run_at), list(history)
        self.as_of = _moment(as_of) if as_of else self.run_at
        self.hindsight = dict(hindsight=self.as_of.isoformat()) if self.as_of > self.run_at else {}
        table = payouts.load()
        self.known = payouts._Known(table, self.as_of, self.history) if table else None
        calendar = beneath.load()
        # An entry counts from the moment it was added or, where that is not kept, its source was read; without either,
        # from the newest reading of the file.
        sources = calendar.get("sources") or {}
        read = [s["retrieved_at"] for s in sources.values() if s.get("retrieved_at")]
        newest = max(read, key=timestamp) if read else None

        def added(fund):
            return fund.get("admitted_at") or (sources.get(fund.get("source")) or {}).get("retrieved_at") or newest

        def then(fund):
            """The entry as it stood, or None. The months a fund has paid in were held before its issuer's list of what
            it paid was read; until that reading they are all that was known."""
            if not isinstance(fund, dict):
                return None
            if added(fund) and timestamp(added(fund)) <= self.as_of:
                return fund
            months = fund.get("window_admitted_at")
            return dict(window=fund["window"]) if months and timestamp(months) <= self.as_of else None
        self.calendar = dict(calendar, payouts={
            symbol: known for symbol, fund in calendar["payouts"].items() if (known := then(fund))})
        self.seasonal = {symbol for symbol, fund in self.calendar["payouts"].items() if fund.get("window")
                         and (sources.get(fund.get("source")) or {}).get("kind") != "issuer_schedule"}
        try:
            self.listed = {symbol for span in json.loads(ex_dates.CONFIG.read_text())["covered"]
                           for symbol in span["symbols"]}
        except Exception:  # noqa: BLE001 - no usable table names no fund
            self.listed = set()

    @classmethod
    def of(cls, packet, as_of=None):
        return cls(packet["run"]["target_time"], packet.get("history", []), as_of)

    def held_through(self, symbols, day):
        """The last day up to which the payout dates of all `symbols` are held without a gap from `day` on, as far as
        known at `as_of`; None when not even for `day`. After it every answer about them is `uncovered`."""
        held = [row for symbol in symbols if (row := payout_coverage.standing(symbol, day, self.as_of))["state"]
                != payout_coverage.NEVER]
        return min((row["through"] for row in held), default=None) if all(
            row["state"] == payout_coverage.COVERED for row in held) else None

    def payout(self, symbol, after, through):
        """`dict(payout_pct, ex_dates)` in percent of the close of `after` (0 when none), or `dict(silent, why)`."""
        if date.fromisoformat(after) >= date.fromisoformat(through):
            raise ValueError("a window runs from one session's close to a later session")
        days = [day.date().isoformat() for day in xcals.get_calendar("XNYS").sessions_in_range(after, through)]
        days = [day for day in days if day > after]
        if not days:
            raise ValueError("no session in this window")
        found = self._payout(symbol, after, through, days)
        if isinstance(found, str):
            found = dict(silent=found, why=f"{symbol}: {CODES[found]}")
        return found | self.hindsight

    def _payout(self, symbol, after, through, days):
        none = dict(payout_pct=0.0, ex_dates=[])
        known = payout_coverage.standing(symbol, days[-1], self.as_of, days[0])["state"]
        if known == payout_coverage.NEVER:
            return none
        if known == payout_coverage.UNKNOWN and symbol not in self.seasonal:
            return "uncovered"
        if symbol not in self.listed:
            for day in days:
                if beneath.payout(symbol, day, self.calendar):
                    status = self.calendar["payouts"][symbol].get("dates", {}).get(day)
                    return "amount" if status in ("scheduled", "unconfirmed") else "possible"
            return none
        listed = {day: status for day in days
                  if (status := ex_dates.listed(day, self.as_of, {symbol}).get(symbol))}
        amounts = {day: float(row["amount"]) for (fund, day), row in (self.known.records if self.known else {}).items()
                   if fund == symbol and day in days}
        if not listed and not amounts:
            return none
        if unpaid := [listed[day] for day in listed if day not in amounts]:
            return "possible" if set(unpaid) == {"possible"} else "amount"
        percent = self.known.percent(symbol, after, through)
        if isinstance(percent, str):
            return {payouts.NO_AMOUNT: "amount", payouts.NEW_SHARES: "shares"}.get(percent, "price")
        return dict(payout_pct=percent, ex_dates=sorted(day for day, dollars in amounts.items() if dollars))

    def correct(self, symbol, change, after, through):
        """`change`, the percent move from the close of `after` to `through`, with the payouts in between counted."""
        found = self.payout(symbol, after, through)
        if "silent" in found:
            return dict(price_pct=change, **found)
        return dict(change_pct=change + found["payout_pct"], price_pct=change, **found)

    def together(self, changes, after, through):
        """One comparison, `{symbol: percent}`: every move corrected, or silence for all, naming the funds at fault.
        Moves with and without their payouts are never compared."""
        rows = {symbol: self.correct(symbol, change, after, through) for symbol, change in changes.items()}
        if failed := {symbol: row for symbol, row in rows.items() if "silent" in row}:
            first = next(iter(failed.values()))
            return dict(silent=first["silent"], why=first["why"],
                        funds={symbol: row["silent"] for symbol, row in failed.items()}) | self.hindsight
        return dict(changes={symbol: row["change_pct"] for symbol, row in rows.items()},
                    corrected=sorted(symbol for symbol, row in rows.items() if row["ex_dates"])) | self.hindsight
