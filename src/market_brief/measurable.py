"""Watches that prices can settle (`analysis.measurable_watches`, off; MI-CHRISTMAS-04, DB-05 and DB-16).

Many published watches of Nov 3 to Dec 22, 2026 were written in words no rule can read, and others asked how much of a
gain is left or for the whole way to a close. No later reading mends that: the test has to be measurable
when it is written. Two parts, both under the one switch:

- `PATCHES` put the requirement into the system prompt (`wording`) in place of the present sentence on watches: which
  symbol, which comparison, which moment, which rows;
- `review` reads each new watch with the grammar that will settle it (`verdict_check.read_for`) and says, side by side,
  what stands in the way and how it would have to be written. The result goes into the run's metadata.

Nothing is rejected and nothing is rewritten: a watch without a price test is a smaller loss than the analysis it stands
in, and there is no second paid call to ask for a better one. So `review` measures whether the requirement works.
"""

import re

from . import experiments, verdict_check
from .evidence import SECTOR_ETFS

FLAG = "measurable_watches"

# (old, new) edits to prompts/synthesis.md, applied only while the flag is on (`wording`). Each `old` must occur exactly
# once. The last three are said elsewhere in the prompt; `synopsis` and `cause_discipline` drop the same ones.
PATCHES = (
    ("Watches: one to three, each with a\n"
     "condition, an observable confirmation, a contradiction, and one horizon:\n"
     "OPENING_HOUR, SESSION, NEXT_CLOSE, NEXT_BRIEF, or EVENT(<id>) for a supplied\n"
     "event. Criteria must be observable by the horizon: from premarket, NEXT_BRIEF\n"
     "is the opening-structure update thirty minutes after the open, so a close test\n"
     "needs SESSION. At most three watches carry, new first. A watch names the\n"
     "observable development that would confirm or change the read; watches differ\n"
     "from one another and do not restate the summary.",
     "Watches: one to three distinct,\n"
     "new first, each with a condition, a confirmation, a contradiction, and one\n"
     "horizon: OPENING_HOUR, SESSION (a close), NEXT_CLOSE, NEXT_BRIEF (from\n"
     "premarket, thirty minutes after the open), or EVENT(<id>) for a supplied event.\n"
     "Price alone settles both tests at the horizon, so each is a plain comparison\n"
     "by symbol: `XLE closes above its prior close`, `XLE closes below its 50DMA`,\n"
     "`XLK closes ahead of SPY`, `XLK is the weakest sector`; before a close,\n"
     "`trades` for `closes`. Join two with `while`. Not how much or how long (holds\n"
     "most of its gain, near flat, stays, through the session), no yields, no group\n"
     "without symbols. Cite each symbol's `-intraday` row, else its daily row."),
    ("- `watches`: new watches for questions not already carried; keep the total small.\n", ""),
    ("On a cold start these arrays stay empty except new relationships and watches.\n", ""),
    ("Empty uncertainty and alternative strings are correct without a specific new\npoint. ", ""),
)

# Why a side cannot be settled by price, and how it would have to be written.
HINTS = {
    "yield": "no horizon names the next Treasury curve: test a price instead",
    "words": "write `SYMBOL closes above its prior close`, `closes above its 50DMA`, `closes ahead of SPY` or `is the "
             "weakest sector`, two of them joined with `while`",
    "clock": "the words name another moment than the horizon: a close needs SESSION",
    "extent": "how much of a gain is enough is not said: name the line, `closes above its prior close`",
    "way": "no price is held between two editions: say how it stands at the horizon, `closes` or `trades`",
    "price": "no edition holds a price of this instrument",
    "payout": "its payout dates are not held, so a fall or a lag cannot be told from a payout",
}
YIELD = re.compile(r"\b(?:yields?|curve|treasur(?:y|ies)|2s10s|5s30s|(?:2|5|10|30)-year)\b", re.I)
SHARES = frozenset(("AAPL", "AMZN", "GOOG", "META", "MSFT", "NVDA"))
PRICED = SECTOR_ETFS | SHARES | {"SPY", "QQQ", "GLD", "SLV", "GDX"}  # what every edition after the open asks for


def side(horizon, text, other, day=None, as_of=None):
    """The reasons, as keys of `HINTS`, why price cannot settle one side; empty when it can."""
    clauses = verdict_check.read_test(text, other)
    if not clauses:
        return ["yield" if YIELD.search(text or "") else "words"]
    found = []
    if not verdict_check.read_for(horizon, text, other):
        found.append("clock")
    if any(clause["only"] in ("refute", "prove") and not clause["turn"] for clause in clauses):
        found.append("extent")
    if any(clause["path"] for clause in clauses):
        found.append("way")
    if verdict_check.named(clauses) - PRICED:
        found.append("price")
    if day and as_of and "price" not in found:
        single = verdict_check._may_have_paid(verdict_check.named(clauses), day, as_of)
        if any(why == "unknown" for why in single.values()):
            found.append("payout")
    return found


def noted(narrative, horizons, as_of):
    """`review` for the run's metadata; [] while the flag is off, and on any fault: a note must never cost a run."""
    if not experiments.analysis_enabled(FLAG):
        return []
    try:
        told = review(narrative, horizons, as_of)
    except Exception as exc:  # any at all
        print(f"Measurable watches: not reviewed ({type(exc).__name__})", flush=True)
        return []
    for row in told:  # the public log: the place and our own words, never the analyst's
        if open_sides := [f"{key} {', '.join(row[key])}" for key in ("confirmation", "contradiction") if row[key]]:
            print(f"Watch not settled by price: {row['path']} " + "; ".join(open_sides), flush=True)
    return told


def review(narrative, horizons, as_of):
    """One record per new watch: `dict(path, confirmation, contradiction, hints)`, the two lists of reasons and the
    hint for each reason in them. `horizons` are the resolved ones (`continuity.resolve_horizon`)."""
    told = []
    for index, (watch, horizon) in enumerate(zip(narrative["watches"], horizons, strict=True)):
        sides = {key: side(watch["horizon"], watch[key], watch[other], horizon.get("expires_session"), as_of)
                 for key, other in (("confirmation", "contradiction"), ("contradiction", "confirmation"))}
        told.append(dict(path=f"watches[{index}]", **sides,
                         hints={why: HINTS[why] for why in dict.fromkeys(sum(sides.values(), []))}))
    return told
