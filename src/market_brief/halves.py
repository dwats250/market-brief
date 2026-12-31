"""The index in two halves: an estimate of where SPY's move came from (`halves.v2`). Not drawn or read by any page.

    eight sectors = sum of (sector fund's move x that sector's weight in SPY's own filing)
    the rest      = SPY's move less the eight: technology, communication and consumer discretionary

It is an ESTIMATE and always says so. A sector fund stands in for the sector's companies inside SPY, which works for
these eight and not for the other three: caps on their largest holdings make those funds differ from the sector, so
they are never split. The rest also takes up whatever the estimate misses. No cause is meant by "came from".

The weights are the filing's (`config/sector_weights.json`, built by tools/sector_weights.py), carried to the previous
close by each fund's growth against SPY's since the filing's day. That needs each fund's close of that day: from the
run's own closes, which reach back 65 sessions, or from a private reference (`reference`, tools/closing_reference.py)
that the caller hands in. The reference names the feed its closes come from, and a run with the other one does not use
it. Weights that cannot be carried are silence. They are never used as filed: they age, and that error passed the limit
set for this rule (more than 0.10 points on 1 session in 16, Nov 24 to Dec 17 2026). Older
than `max_age_days`, or not yet public: silence too.

Payouts decide first. SPY and the sector funds pay on different days, and price alone then invents a split, so every
move goes through `payout_guard.Guard.together`: all nine corrected, or nothing said. The other three funds are not
used, so their payouts do not matter. The dates are entered by hand, a year at a time: `payout_dates_through` is the
last day they are held for, and from the next session on the rule is silent until more are entered. A missing print,
or one more than five minutes from SPY's, is silence too.

Each half has its own error: `eight_error_pct` and `rest_error_pct`, the second three times the first. A half no larger
than its own error cannot be told from nothing. `within_error` names it, and no page may present its sign or its size
as a finding: say "close to nothing, within our error". On Dec 10 2026 the rest was +0.02 by this rule at 10:02, while
the companies themselves gave +0.17 at 10:00.

`opposite` is True when the halves pull different ways by at least `LIMIT` points each, on the figures as printed.
It is None, not False, when a half is inside its own error, because its direction is then unknown. The limit was chosen
looking back at autumn 2026. It is five times the usual error of the eight, but only one and a half times that of the
rest.
"""

import json
from datetime import date
from pathlib import Path

from . import own_prints
from .beneath import filed_closes, near
from .evidence import ROOT, SECTOR_ETFS, finite
from .payout_guard import Guard

RULE = "halves.v2"
SCHEMA = "mb-sector-weights/1"
REFERENCE = "mb-closing-reference/2"
CONFIG = ROOT / "config/sector_weights.json"
SAME = 0.0005  # how far one day's close may differ between the reference and the run, as a share of it
THREE = ("XLC", "XLK", "XLY")
EIGHT = tuple(sorted(SECTOR_ETFS - set(THREE)))
FUNDS = ("SPY", *EIGHT)
LIMIT = 0.15
# The usual miss against a rebuild from every company, in points of SPY (standard deviation, rounded up): own 10:02
# prints against the companies at 10:00, 16 mornings, Nov 24 to Dec 17 2026, weights carried. Worst: 0.07 for the
# eight, 0.16 for the rest, which was over 0.10 on 6 of the 16; that includes two minutes and a second price feed.
EIGHT_ERROR, REST_ERROR = 0.03, 0.10


def load(path=None):
    """The weights, or None when the file cannot be read or is not whole."""
    try:
        table = json.loads((path or CONFIG).read_text())
        date.fromisoformat(table["as_of"]), date.fromisoformat(table["filed"])
        if (table["schema"] == SCHEMA and finite(table["max_age_days"]) and set(table["sectors"]) == SECTOR_ETFS
                and all(finite(weight) and weight > 0 for weight in table["sectors"].values())):
            return table
    except Exception:  # noqa: BLE001 - an estimate must never cost a page
        pass
    return None


def _closes(history):
    """`{fund: {day: close}}` of the nine funds, from a run's split-adjusted closes."""
    return {row["symbol"]: dict(zip(row["dates"], row["closes"])) for row in history
            if row["symbol"] in FUNDS and row.get("adjustment") == "split"}


def _filed(closes, table):
    """`(day, {fund: close})` of the filing's own day, or None when one fund lacks it."""
    found = filed_closes({symbol: [dict(t=day, c=close) for day, close in rows.items()]
                          for symbol, rows in closes.items()}, table["as_of"])
    if set(found) != set(FUNDS) or len({day for day, _ in found.values()}) != 1:
        return None
    return found["SPY"][0], {symbol: found[symbol][1] for symbol in FUNDS}


def _positive(closes):
    return set(closes) == set(FUNDS) and all(finite(close) and close > 0 for close in closes.values())


def reference(history, table=None):
    """The nine closes of the filing's day, for runs that no longer reach it, from the closes of one that does. `joint`
    is the last day of those closes. A later run must hold the same closes for it, or a share split or a restatement
    lies between. It holds prices: keep it outside every repository (`own_prints.save` refuses one)."""
    table = load() if table is None else table
    closes = _closes(history)
    if not table or not (filed := _filed(closes, table)):
        raise ValueError("these closes do not reach the day of the filing for all nine funds")
    last = max(closes["SPY"])
    joint = {symbol: closes[symbol].get(last) for symbol in FUNDS}
    if not _positive(joint):
        raise ValueError(f"not all nine funds have a close of {last}")
    return dict(schema=REFERENCE, as_of=table["as_of"], session=filed[0], closes=filed[1],
                close_feed=own_prints.close_feed(row for row in history if row["symbol"] in FUNDS),
                joint=dict(session=last, closes=joint))


def load_reference(path):
    """The reference, or None when it cannot be read or is not whole."""
    try:
        kept = json.loads(Path(path).read_text())
        date.fromisoformat(kept["as_of"]), date.fromisoformat(kept["session"])
        date.fromisoformat(kept["joint"]["session"])
        if (kept["schema"] == REFERENCE and kept["close_feed"] in own_prints.FEEDS and _positive(kept["closes"])
                and _positive(kept["joint"]["closes"])):
            return kept
    except Exception:  # noqa: BLE001 - as above
        pass
    return None


def _weights(table, history, after, kept):
    """`(where the filing's closes came from, {fund: percent of SPY at the close of `after`})`, or `(None, why)`."""
    closes = _closes(history)
    now = {symbol: closes.get(symbol, {}).get(after) for symbol in FUNDS}
    if gone := [symbol for symbol, close in now.items() if not finite(close) or close <= 0]:
        return None, f"no close of {after} is held for {', '.join(gone)}"
    if filed := _filed(closes, table):
        source, start = "run", filed[1]
    elif kept is None or kept["as_of"] != table["as_of"]:
        return None, "the closes of the filing's day are not held for every fund"
    elif (theirs := kept["close_feed"]) != (own := own_prints.close_feed(history)):
        said = {own_prints.IEX: "IEX's own closes"}
        return None, " and ".join((f"the run holds {said.get(own, 'closes of all US exchanges')}",
                                   f"the closing reference {said.get(theirs, 'closes of all US exchanges')}"))
    else:
        day, joint = kept["joint"]["session"], kept["joint"]["closes"]
        if apart := [symbol for symbol in FUNDS if not finite(own := closes[symbol].get(day))
                     or abs(own / joint[symbol] - 1) > SAME]:
            return None, f"the run and the closing reference do not share the close of {day} for {', '.join(apart)}"
        source, start = "reference", kept["closes"]
    growth = {symbol: now[symbol] / start[symbol] for symbol in FUNDS}
    return source, {symbol: table["sectors"][symbol] * growth[symbol] / growth["SPY"] for symbol in EIGHT}


def split(prints, after, session, guard, table=None, kept=None):
    """The halves of SPY's move from the close of `after` to its print in `session`, from `{symbol: (percent, clock)}`;
    or `dict(silent, why)`. `kept` is the private closing reference, if the caller has one."""
    table = load() if table is None else table
    told = dict(rule=RULE, basis="estimated", session=session,
                payout_dates_through=guard.held_through(FUNDS, session))
    age = (date.fromisoformat(session) - date.fromisoformat(table["as_of"])).days if table else None
    if table is None or not 0 <= age <= table["max_age_days"]:
        return dict(told, silent="weights", why="no weights from a recent filing are held")
    if date.fromisoformat(table["filed"]) > guard.as_of.date():
        return dict(told, silent="weights", why=f"the filing was not public before {table['filed']}")
    told["weights_as_of"] = table["as_of"]
    used = {symbol: prints.get(symbol) or (None, None) for symbol in FUNDS}
    if gone := [symbol for symbol, (change, at) in used.items() if not finite(change) or not at]:
        return dict(told, silent="print", why=f"no current print of {', '.join(gone)}")
    if late := [symbol for symbol, (_, at) in used.items() if not near(dict(at=at), dict(at=used["SPY"][1]))]:
        return dict(told, silent="clock", why=f"{', '.join(late)}: more than five minutes from SPY's print")
    fixed = guard.together({symbol: change for symbol, (change, _) in used.items()}, after, session)
    if "silent" in fixed:
        return told | fixed
    source, weights = _weights(table, guard.history, after, kept)
    if source is None:
        return dict(told, silent="weights", why=f"the weights cannot be carried from the filing's day: {weights}")
    told["close_feed"] = own_prints.close_feed(guard.history)
    spy, eight = fixed["changes"]["SPY"], sum(fixed["changes"][s] * weights[s] / 100 for s in EIGHT)
    shown = dict(spy=round(spy, 2) or 0.0, eight=round(eight, 2) or 0.0)  # never "-0.0"
    shown["rest"] = round(shown["spy"] - shown["eight"], 2)  # as printed, the two add up
    within = [half for half, error in (("eight", EIGHT_ERROR), ("rest", REST_ERROR)) if abs(shown[half]) <= error]
    opposite = shown["eight"] * shown["rest"] < 0 and min(abs(shown["eight"]), abs(shown["rest"])) >= LIMIT
    return told | dict(
        at=used["SPY"][1], **shown,
        spy_price=round(used["SPY"][0], 2), corrected=fixed["corrected"],
        opposite=None if within else opposite, within_error=within,
        weights="carried", weights_from=source,
        eight_weight_pct=round(sum(weights.values()), 1), eight_error_pct=EIGHT_ERROR,
        rest_error_pct=REST_ERROR) | guard.hindsight


def of(packet, as_of=None, weights=None, kept=None):
    """`split` for one edition's packet. `as_of` later than the run is for studies only, and the answer says so."""
    session = packet["run"]["session"]
    held = own_prints.prints(packet)[0] if session.get("trading_day") else {}
    if not held:
        return dict(rule=RULE, basis="estimated", session=session["date"], silent="print",
                    why="no print of this session")
    return split(held, own_prints.previous(session["date"]), session["date"], Guard.of(packet, as_of), weights,
                 kept)
