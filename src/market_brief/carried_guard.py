"""A carried read whose own instruments have turned against it (MI-FOUNDATION-03, dated flag `carried_guard`, off).

A refresh page carries the opening read unchanged, sometimes for six hours. When an instrument the read's headline or
take cites was on one side of its prior close when the read was written and is now clearly on the other, the page says
so directly above the headline: "Written at 8:02 AM, not a description of now. Since then QQQ, which this headline
cites, has gone from +0.27% to −0.50%." The headline and the take stay word for word and are marked with their hour.

Deterministic, and never a reading of prose: the instruments are the evidence rows the stored analysis itself cites
for its headline (`banner.evidence_ids`) and its take (`take.evidence_ids`); the first number is the row frozen with
the analysis, the second this page's row of the same id, unit, baseline, source and metric. The rule, `RULE`:

  cited      a current-print row (a change against the previous regular close) of the headline or the take
  then       at least FLOOR percentage points from the prior close when the read was written: it had a direction
  now        on the other side of the prior close, by at least SHARE of the instrument's typical daily move
  typical    the median absolute daily change over the last HISTORY sessions of the closes this edition holds

One size does not fit SPY and a gold miner, so the second size is each instrument's own. Both sizes were chosen by
replaying every carried edition from November 3 to December 30, 2026 (docs/carried-guard.md): it is a rule for
reversals, so a claim that only fades, or runs further its own way, is not said here (the Latest prints figure and
What changed show it). It says what two prints were. It does not say the read was wrong, and names no cause.

When it speaks it also gives SPY's two prints, for the market the headline stands in, unless SPY is already among
what it names. It is called the broad market there and never something the headline cites, whether it is cited or not.
The publisher's own SPY line (Amon Hen, `read_since`) then stays out, so a reader meets one notice and not two.

A row that is missing, or on another basis, is never compared; `view` returns None with the flag off, on a page that
wrote its own read, and on any defect, with one line in the log."""

from statistics import median

from . import experiments
from .evidence import USABLE, finite, timestamp

FLAG = "carried_guard"
RULE = "carried-guard.v1"
FLOOR = 0.10  # percentage points
SHARE = 1 / 3  # of the instrument's typical daily move
HISTORY = 60  # daily changes
MIN_HISTORY = 20
BASIS = "versus previous regular close"
MARKET = "SPY"


def typical_move(packet, symbol):
    """The median absolute daily change, in %, of the edition's own daily closes; None without enough of them."""
    closes = next((h.get("closes") for h in packet.get("history") or [] if h.get("symbol") == symbol), None) or []
    closes = closes[-(HISTORY + 1):]
    if len(closes) <= MIN_HISTORY or not all(finite(c) and c > 0 for c in closes):
        return None
    return median(abs(b / a - 1) * 100 for a, b in zip(closes, closes[1:]))


def _comparable(then, now):
    """Two usable current prints of one measure, each a change against the previous regular close."""
    from .render import current_print
    return bool(then and now and current_print(then) and then.get("unit") == "%"
                and str(then.get("baseline") or "").endswith(BASIS)
                and all(then.get(k) == now.get(k) for k in ("unit", "baseline", "source_id", "metric", "topic"))
                and all(r.get("status") in USABLE and finite(r.get("value")) for r in (then, now)))


def reversals(interpretation, packet, catalog):
    """Every cited instrument the rule finds, the headline's first, each once, in the order the analysis cites them."""
    narrative, frozen = interpretation["narrative"], interpretation["evidence"]
    cited = {}
    for part in ("banner", "take"):
        for ident in (narrative.get(part) or {}).get("evidence_ids") or []:
            cited.setdefault(ident, []).append(part)
    found = []
    for ident, parts in cited.items():
        then, now = frozen.get(ident), catalog.get(ident)
        if not _comparable(then, now):
            continue
        typical = typical_move(packet, then["topic"])
        # the values as printed, so the page's own arithmetic decides
        before, after = round(then["value"], 2), round(now["value"], 2)
        if typical and before * after < 0 and abs(before) >= FLOOR and abs(after) >= SHARE * typical:
            found.append(dict(id=ident, symbol=then["topic"], parts=parts, then=then, now=now, typical=typical))
    return found


def market(interpretation, catalog, found):
    """SPY's print the read froze and this page's later one, or None: named already, missing, or not to be compared."""
    ident = f"{MARKET}-intraday"
    then, now = interpretation["evidence"].get(ident), catalog.get(ident)
    if (any(r["symbol"] == MARKET for r in found) or not _comparable(then, now) or then["status"] != "AVAILABLE"
            or now["status"] not in ("AVAILABLE", "DELAYED")
            or not timestamp(now["observed_at"]) > timestamp(then["observed_at"])):
        return None
    return dict(id=ident, symbol=MARKET, then=then, now=now)


def _said(rows):
    """`this headline cites` for the instruments named, by where the analysis cites them."""
    head = [bool("banner" in r["parts"]) for r in rows]
    if all(head):
        return "this headline cites"
    return "the take below cites" if not any(head) else "this headline or its take cites"


def view(interpretation, packet, catalog):
    """`{clock, rows, cites, market, basis}` for the notice above a carried headline, or None."""
    try:
        origin, run = interpretation["origin"], packet["run"]
        if (not experiments.dated(FLAG, run["session"]["date"])
                or origin.get("run_id") == run.get("run_id") and origin["target_time"] == run["target_time"]):
            return None
        found = reversals(interpretation, packet, catalog)
        if not found:
            return None
        from .render import SHARED_CLOCK_TOLERANCE, formatted, pacific_time

        def clock(at):
            return pacific_time(at).removesuffix(" Vancouver time")

        def own(row, shared):  # a print well away from the clock the notice names for all says its own
            return clock(row["observed_at"]) if abs(
                timestamp(row["observed_at"]) - timestamp(shared)) > SHARED_CLOCK_TOLERANCE else ""
        spy, written = market(interpretation, catalog, found), origin["target_time"]
        named = [*found, *([spy] if spy else [])]
        latest = max((r["now"]["observed_at"] for r in named), key=timestamp)

        def shown(r):
            return dict(topic=r["symbol"], then=formatted(r["then"]), now=formatted(r["now"]),
                        now_at=own(r["now"], latest),
                        then_anchor=f"interpretation-evidence-{r['id']}", now_anchor=f"evidence-{r['id']}")
        late = [r["symbol"] for r in named if r["now"]["status"] == "DELAYED"]
        delayed = "" if not late else ", delayed" if len(late) == len(named) else f", {' and '.join(late)} delayed"
        return dict(rule=RULE, clock=clock(written), rows=[shown(r) for r in found], cites=_said(found),
                    market=dict(shown(spy), then_at=own(spy["then"], written)) if spy else None,
                    basis=f"Changes from the previous regular close; latest print {clock(latest)}{delayed}.")
    except Exception as exc:  # noqa: BLE001 - any at all: a display-only notice never costs an edition
        print(f"Carried read: the notice is left out ({type(exc).__name__})", flush=True)
        return None
