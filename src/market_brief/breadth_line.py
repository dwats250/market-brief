"""One sentence on what the S&P 500's own stocks did at the open: the share above their previous close and the median
stock's change, from the Market Lab's 10:00 record. Flag `breadth_line`, off by default, Amon Hen Brief only.

It is the small form of `participation.section`. A replay of 50 sessions (Oct 7 - Dec 21 2026) showed what that section
costs: its label for the S&P 500 held to the close on 23 of them, and two collectors a minute or two apart gave
different labels on 14 of 84 index readings. The two measured numbers do not have that fault, and they do not depend on
whether SPY, RSP, QQQ or QEW trades without a payout that day. So this module gives no label, no index move, no cause.

Two steps, because a published page must never change:
- `extract(record, session)`: the few figures of one Lab record, or the reason there are none. The desk keeps the result
  beside the run it publishes, once, whichever it is: a record that arrives later is not used.
- `view(kept, packet)`: the sentence for that session's OPEN_30M page, or None. The gates are here and in `extract`;
  a reading that fails one is left out, never repaired.
Read from the Lab record: `breadth.SPX` with `adv%`, `median%`, `>+1%`, `<-1%`, `successfully_quoted_count`,
`requested_constituent_count`, `asof`; `utc`, `checkpoint`, `errors`; `prev_close_date` in `breadth.SPX` or `tape`.
"""

import hashlib
import json
from datetime import date, timedelta

from . import experiments, participation
from .evidence import ET, timestamp
from .observation_contract import finite

SCHEMA = "mb-breadth-line/1"
CHECKPOINT = "OPEN_30M"


def extract(record, session):
    """The kept figures of one Lab OPEN30 record (its exact bytes, or None when there is no record). Never raises."""
    kept = dict(schema=SCHEMA, session=session, status="absent")
    if record is None:
        return dict(kept, reason="no Market Lab record")
    kept["record_sha256"] = hashlib.sha256(record).hexdigest()
    try:
        raw = json.loads(record)
        spx = raw["breadth"]["SPX"]
        block = dict(adv_pct=finite(spx["adv%"]), median_pct=finite(spx["median%"]), up_1pct=spx[">+1%"],
                     down_1pct=spx["<-1%"], n=spx["successfully_quoted_count"], of=spx["requested_constituent_count"])
        captured, asof = timestamp(raw["utc"]), timestamp(str(spx["asof"]))
        counts = all(isinstance(block[k], int) and not isinstance(block[k], bool)
                     for k in ("up_1pct", "down_1pct", "n", "of"))
        local, begun = asof.astimezone(ET), captured.astimezone(ET)
        problem = (
            "not the 10:00 record" if raw["checkpoint"] != "OPEN30" else
            "the record names an error in its breadth" if "breadth" in (raw.get("errors") or {}) else
            "another session" if not local.date().isoformat() == begun.date().isoformat() == session else
            "before the regular open" if local.time() < participation.REGULAR_OPEN else
            # A five-minute bar is labelled by its start, so a forming one may carry the capture's own minute.
            "the prices are too old" if captured - asof > participation.MAX_AGE else
            "prices from after the capture" if asof - captured > timedelta(minutes=1) else
            "a figure is missing" if not counts or None in (block["adv_pct"], block["median_pct"]) else
            "fewer than 90% of the members" if block["n"] * 100 < participation.MIN_COVERAGE_PCT * block["of"] else
            "a figure outside any plausible range" if not participation.breadth_in_range("SPX", block) else None)
        if problem:
            return dict(kept, reason=problem)
        baseline = date.fromisoformat(spx.get("prev_close_date") or raw["tape"]["prev_close_date"]).isoformat()
        return dict(kept, status="measured", captured_at=captured.isoformat(), previous_session=baseline,
                    **{k: block[k] for k in ("adv_pct", "median_pct", "n", "of")})
    except Exception as error:  # noqa: BLE001 - an optional sentence must never cost an edition
        return dict(kept, reason=f"unreadable record ({type(error).__name__})")


def starts():
    """The first session whose page may carry the sentence, or None (nothing is added)."""
    if not experiments.enabled("breadth_line"):
        return None
    start = experiments.section("breadth_line").get("from_session")
    try:
        return start if date.fromisoformat(start).isoformat() == start else None
    except (TypeError, ValueError):
        return None


def applies(packet):
    """`through_session`, when set, is the last session to carry the sentence. It is how the sentence is stopped once a
    page has it: switching the flag off would change that page, and the publisher refuses a build that does."""
    run, start = packet["run"], starts()
    through = experiments.section("breadth_line").get("through_session")
    if isinstance(through, str) and run["session"]["date"] > through:
        return False
    return (start is not None and run.get("checkpoint") == CHECKPOINT and run["session"].get("trading_day") is True
            and run["session"]["date"] >= start)


def _median(value):
    value = round(value, 2)
    return "unchanged" if value == 0 else f"{'up' if value > 0 else 'down'} {abs(value):.2f}%"


def view(kept, packet, read=True):
    """`{text, basis}` for the page, or None. `read`: whether the page carries an analysis of its own."""
    if not applies(packet) or not isinstance(kept, dict):
        return None
    try:
        run = packet["run"]
        captured, target = timestamp(kept["captured_at"]), timestamp(run["target_time"])
        if (kept["schema"] != SCHEMA or kept["status"] != "measured" or kept["session"] != run["session"]["date"]
                or kept["previous_session"] != run["session"]["previous_session"]
                or not timedelta(0) <= target - captured <= participation.MAX_AGE):
            return None
        clock = participation._clock(captured)
        return dict(
            text=(f"{kept['adv_pct']:.0f}% of S&P 500 stocks were above their previous close, and the median stock was "
                  f"{_median(kept['median_pct'])}."),
            basis=(f"Our own measurement of {kept['n']} of {kept['of']} stocks, from Yahoo Finance prices at about "
                   f"{clock}. Price only: a payout counts as a fall."
                   + (" The read was written without it." if read else "")))
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
