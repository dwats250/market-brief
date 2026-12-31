"""First-screen accuracy (flag `opening_measures`, native reading surface only): what each number is, and when.

- The lead figure's caption took its first row's clock for all of them. When the rows were printed at different times
  the caption states the span ("6:49–7:01 AM Vancouver time").
- The supporting observation named one row's measure in its header. When the rows carry different measures each row
  names its own ("SPY · vs 50-day average") and the header carries none, so a distance from an average is not read as
  the day's move. Rows that share one measure keep it in the header, as before.

Words only: no value, order or link changes. `extend` returns the view it was given with the flag off, for an earlier
session, or when a clock or label cannot be read."""

from datetime import timedelta

from . import experiments

FLAG = "opening_measures"


def clock_span(rows):
    """The rows' own clocks as one label, or "" when they are the same (the caption is then right already), when one
    is missing, or when dated entries and prints are mixed."""
    from .render import PACIFIC, VANCOUVER_LABEL, short_date, timestamp  # render imports this module
    stamps = [r.get("observed_at") for r in rows]
    if not all(stamps) or len({"T" in s for s in stamps}) != 1 or len({r.get("when") for r in rows}) == 1:
        return ""
    if "T" not in stamps[0]:
        return f"{short_date(min(stamps))} to {short_date(max(stamps))}"
    first, last = (f(timestamp(s).astimezone(PACIFIC) for s in stamps) for f in (min, max))
    if first.date() != last.date():
        return f"{first:%a, %b %-d · %-I:%M %p} to {last:%a, %b %-d · %-I:%M %p} {VANCOUVER_LABEL}"
    if last - first < timedelta(minutes=1):
        return ""
    start = f"{first:%-I:%M}" if f"{first:%p}" == f"{last:%p}" else f"{first:%-I:%M %p}"
    return f"{start}–{last:%-I:%M %p} {VANCOUVER_LABEL}"


def support_rows(refs):
    """The supporting rows with their measure in the label, or None when they all share one."""
    from .render import instrument_label
    rows, measures = [], set()
    for ref in refs:
        name = instrument_label(ref.get("topic") or "")
        lead = f"{name} · "
        if not name or not ref["label"].startswith(lead):
            return None  # not an instrument and its measure (a release item): the page keeps its own label
        measure = ref["label"][len(lead):]
        measures.add(measure)
        word = measure.split(" ", 1)[0]
        said = measure if word.isupper() and len(word) > 1 else measure[:1].lower() + measure[1:]
        rows.append(dict(ref, label=f"{lead}{said.replace('50DMA', '50-day average')}"))
    return rows if len(measures) > 1 else None


def extend(view, packet):
    if not experiments.dated(FLAG, packet["run"]["session"]["date"]):
        return view
    try:
        lead = view.get("opening_comparison") or {}
        shown = [r for r in ((view.get("take") or {}).get("refs") or []) if r.get("display")][:3]
        return dict(view, opening_measures=dict(clock=clock_span(lead["rows"]) if lead.get("rows") else "",
                                                support=support_rows(shown)))
    except Exception as exc:  # noqa: BLE001 - a label never costs the page
        print(f"First-screen measures left out ({type(exc).__name__})", flush=True)
        return view
