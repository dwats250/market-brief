"""Less of the same number on a phone (flag `compact_reading`, native composed page only; MI-FOUNDATION-03).

- Equity and metals tables: at phone width each row carried its 20-day return and its distance from the 50-day average
  as a second line of small print. The 50-day distance now has a column of its own at every width; the 20-day return
  keeps its column on a wide page and stays in Figures and the evidence ledger.
- What changed: a judged entry reads the question first and the verdict second, as it was asked and then answered.
- A page that carries an earlier read printed the same value of the same instrument in the supporting observation, in
  Latest prints and in What changed. Each pair now stands once: What changed leaves out the instruments Latest prints
  already shows, and the supporting observation is left out when those two hold every value it had.
- "Little changed" has one meaning, the curve's own rule (`curve.classify`, 2-year and 10-year). The separate line on
  the 2-year and 30-year used the same words for another pair of maturities and could contradict it; it now states its
  own test.
- The box with the 10-year's 20-session change is left out when How far and how fast prints that same figure.
- The 10-year minus 2-year gap is shown with the range it stands in, unless its path is already drawn there.

Nothing is computed that the page does not already hold in its evidence. `extend` returns the view it was given with
the flag off, for an earlier session, without the composed page, or on any defect."""

from . import experiments

FLAG = "compact_reading"
BOTH_QUIET = "little changed at both ends"
BOTH_QUIET_TEXT = "each end moved less than 3 bp"  # `rates.derive_rates`' own threshold


def gap_range(history):
    """`Between 31 and 62 bp over the last 44 Treasury entries, since Mon, Oct 26`, or what makes the last extreme."""
    low, high, n, since = history["low"]["text"], history["high"]["text"], history["count"], history["first_date"]
    if history["extreme"]:
        other = f"the high was {high}" if history["extreme"] == "lowest" else f"the low was {low}"
        return f"{history['extreme']} of {n} Treasury entries since {since}; {other}"
    return f"over the last {n} Treasury entries, since {since}, it ranged from {low} to {high}"


def repeated_backdrop(mv):
    """True when the backdrop box holds one figure, the 10-year's 20-session change, and How far and how fast prints
    the same figure below it. A box with the volatility rank keeps its scale."""
    cells, below = (mv.get("backdrop") or {}).get("cells") or [], (mv.get("previews") or {}).get("history") or {}
    return len(cells) == 1 and "rank" not in cells[0] and cells[0]["display"] == below.get("change")


def once(view):
    """`(support_shown, since_analysis)` for a page that carries a read."""
    since, latest = view.get("since_analysis"), (view.get("composition") or {}).get("latest")
    if not (view.get("carried") and since and since.get("rows")):
        return False, since
    drawn = {row["anchor_id"].removeprefix("evidence-") for row in (latest or {}).get("rows") or []}
    support = [ref for ref in ((view.get("take") or {}).get("refs") or []) if ref["display"]]
    held = drawn | {row["id"] for row in since["rows"]}
    shown = bool(support) and all(ref["id"] in held for ref in support) and not view.get("support_rates")
    rows = [dict(row, before=dict(row["before"], anchor_id=f"interpretation-evidence-{row['id']}"))
            for row in since["rows"] if row["id"] not in drawn]
    return shown, dict(since, rows=rows) if rows or since.get("gaps") else None


def extend(view, packet):
    try:
        if not view.get("composition") or not experiments.dated(FLAG, packet["run"]["session"]["date"]):
            return view
        from .amon_macro import spread_history
        from .render import evidence_catalog
        shown, since = once(view)
        mv, note = view.get("macro_view"), ""
        if mv:
            mv = dict(mv, leaders=[dict(row, text=BOTH_QUIET_TEXT) if row["text"] == BOTH_QUIET else row
                                   for row in mv.get("leaders") or []])
            if repeated_backdrop(mv):
                mv["backdrop"] = None
            promoted = (view["composition"].get("promote") or {}).get("curve") and (mv.get("rel") or {}).get("history")
            if mv.get("gap") and not promoted:
                history = spread_history(packet, evidence_catalog(packet),
                                         (packet.get("curve") or {}).get("observed_at") or "")
                note = gap_range(history) if history else ""
        return dict(view, macro_view=mv, since_analysis=since, compact=dict(gap_range=note, support_shown=shown))
    except Exception as exc:  # noqa: BLE001 - any at all: the page keeps its former layout
        print(f"Compact reading: left out ({type(exc).__name__})", flush=True)
        return view
