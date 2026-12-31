"""One yardstick for "how large is this move against its own habit" (`yardstick.v2`), for a day and for a clock.

The definition is the accepted one of `beneath.v2`: the move over the sample standard deviation of the instrument's own
last twenty moves of the same kind (`beneath.deviation`), rounded as there, with how many of the twenty it exceeds.
`for_day` compares a session's whole move with whole days. `for_clock` compares a move at an edition's clock with the
same clock's moves on earlier sessions (`own_prints.earlier`). A morning's move held against whole days looks small
because the day is not over; that comparison is not offered here.

"Unknown" is an answer. Fewer than twenty sessions, one session without a move, or a payout that cannot be counted, on
the day itself or among the twenty, gives `dict(unknown=reason)` and no number. There are two exceptions, and both are
named in the answer:

- `for_clock` passes over at most one session on which the Brief had no prices at all at that clock, takes one session
  more from before it, and gives its date in `passed_over`. Such a session says nothing about any instrument. One in
  which other instruments had a print and this one had none may say something about this one: that stays unknown, and
  so does a session whose edition is not kept, or a second one without prices.
- `for_day(..., leave_out=True)` is for funds that pay each month and would otherwise never be measured: days with a
  listed payout are left out, the window reaches as many sessions further back, and `left_out` names them. That is
  what `beneath` does.

At a clock, only moves measured from the same close are compared: IEX's own last trade, or the close of all US exchanges
(`official_prior_close`). A session measured from the other one is unknown, so the answer is silent for twenty sessions
after that switch, and for as long after a day whose request was refused. A whole day's window comes from the run's own
closes, which never mix.

It does not agree with the Brief's other two scales, and does not replace them. `config/magnitude.json` calls 1% LARGE
for every instrument in every market. Median-size scales (used in two studies of this autumn) ignore the largest
moves of the window, so after a violent week they give higher multiples than this one: a limit chosen on one does not
carry over to another. No word for a size is given here, and none for its absence: a small multiple says nothing about
the rest of the day.
"""

from . import own_prints
from .beneath import SESSIONS, deviation
from .evidence import finite

RULE = "yardstick.v2"
BLANK = 1  # how many sessions without any prices a clock's window may pass over


def against(change, past):
    """`change` against the last twenty of `past`: rows of `session` with `change_pct`, or without it and `unknown`."""
    if not finite(change):
        return dict(unknown="no move to measure")
    past = list(past)[-SESSIONS:]
    if len(past) < SESSIONS:
        return dict(unknown=f"{len(past)} earlier sessions are held; {SESSIONS} are needed")
    if gone := [row for row in past if "unknown" in row or not finite(row.get("change_pct"))]:
        first = gone[0]
        return dict(unknown=f"no move is held for {len(gone)} of the last {SESSIONS} sessions, the first "
                            f"{first['session']}: {first.get('unknown', 'no usable number')}",
                    missing=[row["session"] for row in gone])
    values = [row["change_pct"] for row in past]
    typical, change = deviation(values), round(change, 2)
    if round(typical, 2) == 0:
        return dict(unknown="the earlier moves do not differ")
    return dict(rule=RULE, change_pct=change, typical_pct=round(typical, 2), size=round(change / typical, 2),
                larger_than=sum(abs(change) > abs(value) for value in values), of=SESSIONS,
                sessions=[past[0]["session"], past[-1]["session"]])


def _corrected(row, symbol, guard):
    """One earlier move with its payout counted, or unknown."""
    if "unknown" in row:
        return row
    fixed = guard.correct(symbol, row["change_pct"], row["previous_session"], row["session"])
    if "silent" in fixed:
        return dict(session=row["session"], unknown=f"payout, {fixed['why']}", silent=fixed["silent"])
    return dict(session=row["session"], change_pct=fixed["change_pct"])


def _measured(symbol, session, change, past, guard, **told):
    """The day's own move, corrected, against `past`."""
    if not finite(change):
        return dict(unknown="no move to measure")
    fixed = guard.correct(symbol, change, own_prints.previous(session), session)
    if "silent" in fixed:
        return dict(unknown=f"payout, {fixed['why']}") | guard.hindsight
    paid = dict(price_pct=round(change, 2), payout_pct=round(fixed["payout_pct"], 2)) if fixed["ex_dates"] else {}
    found = against(fixed["change_pct"], past)
    return found | ({} if "unknown" in found else told | paid) | guard.hindsight


def for_day(symbol, session, change, guard, leave_out=False):
    """The whole move of `session`, in percent, against the twenty completed daily moves before it, from the closes in
    the guard's history."""
    own = next((row for row in guard.history if row["symbol"] == symbol and row.get("adjustment") == "split"), None)
    closes = dict(zip(own["dates"], own["closes"])) if own else {}
    past, left, day = [], [], own_prints.previous(session)
    while closes and len(past) < SESSIONS and day > min(closes):
        label, before = day, own_prints.previous(day)
        new, old, day = closes.get(label), closes.get(before), before
        if not (finite(new) and finite(old) and old > 0):
            row = dict(session=label, unknown="no close is held for it or for the session before")
        else:
            row = _corrected(dict(session=label, previous_session=before, change_pct=100 * (new / old - 1)), symbol,
                             guard)
        if leave_out and row.get("silent") in ("amount", "possible"):
            left.append(label)
        else:
            past.append(row)
    return _measured(symbol, session, change, past[::-1], guard, **(dict(left_out=left[::-1]) if left else {}))


def for_clock(symbol, session, clock, change, record, guard, close_feed=own_prints.IEX):
    """The move shown at `clock` on `session` against the same clock on the twenty sessions before, from the record of
    the Brief's own prints as it was known when the guard's run began. `close_feed`: whose previous close `change` is
    measured from (`own_prints.close_feed` of its packet)."""
    past = own_prints.earlier(record, symbol, clock, session, SESSIONS + BLANK, guard.run_at)
    blank = [row["session"] for row in past[-SESSIONS:] if row.get("no_prices")][:BLANK]
    past = [row if not row.get("no_prices") else dict(row, unknown="the Brief had no prices at all then")
            for row in past if row["session"] not in blank]
    past = [row if row.get("close_feed", close_feed) == close_feed else
            dict(session=row["session"], unknown=f"its move is measured from another close ({row['close_feed']})")
            for row in past]
    return _measured(symbol, session, change, [_corrected(row, symbol, guard) for row in past], guard, clock=clock,
                     close_feed=close_feed, **(dict(passed_over=blank) if blank else {}))
