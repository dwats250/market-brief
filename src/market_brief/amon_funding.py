"""Policy and funding as one picture (flag `policy_funding_scale`, native reading surface only).

The block asks one question, what the 2-year says about the overnight rate, and answers it as the other rates blocks
do: one small picture, the arithmetic, one sentence naming what it means, and a larger version of the picture one tap
away. Everything is arithmetic on rows the page already holds; nothing is fetched, and no stored record changes.

`extend` returns the view it was given, unchanged, unless the flag is on for the page's session AND the page compares
the 2-year with EFFR on one date AND the Fed's target range for that date is known. When this run read a newer decision
itself (`fed_decision`), the block says what it set.

Overnight rates are published a day late, so for a session after a Fed statement the page still holds the rates and
the range from before the decision applied. When the reviewed calendar (`event_calendar`), or the Fed's own statement
item in this run's evidence, puts a statement between the rates' date and this edition, the block says whose date the
rates are, that the decision came after, and gives the gap and the range as they were then: no reading of the gap and
nothing about the range in the present tense. A decision neither holds is not known here, so every sentence about the
target range names the day it is for (MI-FOUNDATION-03): it is then true whatever followed. The wording rules otherwise:

- the gap (2-year minus EFFR): LEAN bp or more either way is "consistent with" a higher or lower policy rate ahead,
  less points neither way, and the next sentence always says that the gap also contains a term premium, which this page
  does not observe, so it is never presented as a measure of expected policy;
- the range: each overnight rate was inside it (bounds included), or so many bp above its top or below its bottom. The
  closed block speaks of it only when a rate was outside; inside is said one tap away;
- without both legs on one date there is no gap: the former block is drawn and says so (`missing_sentence`);
- the place of SOFR minus EFFR in its own window: at the top, or in its lower, middle or upper third.

A spread is placed in its window only when the evidence gives the target range for every entry of the window: a change
of the range moves EFFR by itself, so the window must be able to say whether it holds one. When it does, it says so.
"""

from . import event_calendar, experiments, official_rates
from .amon_macro import MINUS, bp_text, cents, numeric, shared_gap

FLAG = "policy_funding_scale"
LEAN = 10  # bp: a smaller gap between the 2-year and the overnight rate is said to point neither way
MIN_WINDOW = 10  # entries: a shorter window is not a range (the rule `amon_macro.policy` already uses)
EDGE = 6.0  # % of the scale kept free at each end
LABEL = 13.5  # % of the scale one label takes on a 320 px phone, the narrowest page
NOT_INTRADAY = ("Both rates are published the next business day; neither is an intraday rate. Month-end and settlement "
                "dates can move both, so one day's spread is not evidence of reserve stress.")


PREMIUM = "The gap also contains a term premium, so it is not a clean reading of what is expected."
MISSING = "The 2-year is not compared with the overnight rate: this page does not hold both for one date."


def gap_sentence(gap):
    """The closed block's two sentences: the size and what it is consistent with, and what else is in it."""
    size = abs(gap)
    if size < LEAN:
        level = f"within {size} bp of" if size else "level with"
        return f"The 2-year is {level} the overnight rate, which points neither way. {PREMIUM}"
    side, ahead = ("above", "higher") if gap > 0 else ("below", "lower")
    return (f"The 2-year is {size} bp {side} the overnight rate, consistent with a {ahead} policy rate ahead. "
            f"{PREMIUM}")


def decision_since(packet, day):
    """The Fed decision day, if its statement came on or after the rates' date `day` and before this edition; else
    None. From then until rates dated after it are published, the page's range is the earlier one. The calendar is
    asked first; a meeting it lacks is still known from the Fed's own statement item, while the run's evidence has it
    (two days, `evidence.CONTEXT_WINDOW`)."""
    from .curve import FOMC_STATEMENT
    from .evidence import ET, timestamp
    now = timestamp(packet["run"]["target_time"])
    for m in event_calendar.load():
        if m["statement"] and day <= m["decision_day"].isoformat() and m["statement"] <= now:
            return m["decision_day"].isoformat()
    found = [timestamp(row["published_at"]) for row in packet.get("context_items") or []
             if row.get("published_at") and FOMC_STATEMENT.search(row.get("title") or "")]
    days = [at.astimezone(ET).date().isoformat() for at in found if at <= now]
    return max((d for d in days if d >= day), default=None)


def decision_read(packet, day):
    """`(decision day, [low, high])` from the Fed's statement when this run read one of `day` or later, or None."""
    from .evidence import ET, FED_STATEMENT, USABLE, timestamp
    rows = {row["id"]: row for row in packet.get("observations") or []
            if row.get("source_id") == FED_STATEMENT and row.get("status") in USABLE and numeric(row.get("value"))}
    low, high = rows.get("fed-target-lower"), rows.get("fed-target-upper")
    if not (low and high):
        return None
    decided = timestamp(high["observed_at"]).astimezone(ET).date().isoformat()
    return (decided, [low["value"], high["value"]]) if decided >= day else None


def earlier_sentence(gap, when, decided, target, new=None):
    """The closed block's words when a decision came after the rates' date: what they were, and nothing about now
    beyond the range the decision itself set, when this run read it."""
    level = f"{abs(gap)} bp {'above' if gap > 0 else 'below'}" if gap else "level with"
    return (f"These rates are for {when}, before the Fed's {decided} decision applied. Then the 2-year was {level} "
            f"the overnight rate and the target range was {range_text(target)}."
            + ("" if new is None else
               " The decision left it unchanged." if list(map(cents, new)) == list(map(cents, target))
               else f" The decision set it at {range_text(new)}."))


def range_text(target):
    return f"{target[0]:.2f}–{target[1]:.2f}%"


def _outside(rate, target):
    """0 inside the range, bounds included; else the signed distance in bp from the bound it is beyond."""
    low, high, at = cents(target[0]), cents(target[1]), cents(rate)
    return at - high if at > high else at - low if at < low else 0


def range_sentence(effr, sofr, target, when):
    """Where the overnight rates were against the target range on their own day; `sofr` is None when it has no value on
    EFFR's date. Dated and in the past tense, because a later decision may not be known here."""
    where, on = f"the Fed's {range_text(target)} target range", f"On {when}"

    def beyond(n):
        return "above the top" if n > 0 else "below the bottom"

    e = _outside(effr, target)
    if sofr is None:
        return f"{on} EFFR was {f'{abs(e)} bp {beyond(e)} of' if e else 'inside'} {where}."
    s = _outside(sofr, target)
    if not e and not s:
        return f"{on} both overnight rates were inside {where}."
    if s and e:
        first = "" if (s > 0) == (e > 0) else f" {beyond(s)}"
        return f"{on} SOFR was {abs(s)} bp{first} and EFFR {abs(e)} bp {beyond(e)} of {where}."
    name, n, other = ("SOFR", s, "EFFR") if s else ("EFFR", e, "SOFR")
    return f"{on} {name} was {abs(n)} bp {beyond(n)} of {where}; {other} was inside it."


def place_sentence(value, low, high):
    """Today's SOFR minus EFFR within its own window, or "" for a window without a range."""
    if low == high:
        return ""
    at = (value - low) / (high - low)
    where = ("at the top" if value == high else "near the low end" if at < 1 / 3 else
             "near the middle" if at <= 2 / 3 else "near the high end")
    return f"At {plain(value)} bp the spread is {where} of its recent range."


def plain(n):
    return f"{MINUS if n < 0 else ''}{abs(n)}"


def window_note(packet, first, last, effect=False):
    """What the Fed did to its target range between the entries `first` and `last`: "" for nothing, None when the
    evidence cannot tell. `effect` adds what a step means for a gap measured from EFFR."""
    from .render import short_date  # render imports this module
    record = ((packet.get("rates") or {}).get("funding") or {}).get("effr") or {}
    series = ((packet.get("rates_history") or {}).get("nyfed-effr") or {}).get("series") or []
    inside = [r for r in series if first <= r["date"] <= last]
    if (record.get("change_bp") is None or not inside or inside[0]["date"] != first or inside[-1]["date"] != last
            or not all(r.get("target") and numeric(r.get("rate")) for r in inside)):
        return None
    steps = [(a, b) for a, b in official_rates.target_changes(packet) if first <= a["date"] and b["date"] <= last]
    if not steps:
        return ""
    moves = [cents(b["target"][0]) - cents(a["target"][0]) for a, b in steps]
    verb = "raised" if all(m > 0 for m in moves) else "lowered" if all(m < 0 for m in moves) else "changed"
    ranges = [f"{range_text(steps[0][0]['target'])} on {short_date(steps[0][0]['date'])}"]
    ranges += [f"{range_text(b['target'])} from {short_date(b['date'])}" for _, b in steps]
    text = f"Within this window the Fed {verb} its target range: {', '.join(ranges)}"
    step = [cents(b["rate"]) - cents(a["rate"]) for a, b in steps]
    if effect and (all(s > 0 for s in step) or all(s < 0 for s in step)):
        text += f", so earlier entries compare with a {'lower' if step[0] > 0 else 'higher'} overnight rate"
    return text + "."


def _label_places(places):
    """Label centres for marks at `places` (% of the scale): over their mark, moved apart in the marks' own order
    where they would touch, and kept inside the figure."""
    order = sorted(range(len(places)), key=lambda i: (places[i], i))
    centres = [min(max(places[i], LABEL / 2), 100 - LABEL / 2) for i in order]
    for _ in range(60):
        for k in range(len(centres) - 1):
            short = LABEL - (centres[k + 1] - centres[k])
            if short > 0:
                centres[k] -= short / 2
                centres[k + 1] += short / 2
        centres[0] = max(centres[0], LABEL / 2)
        centres[-1] = min(centres[-1], 100 - LABEL / 2)
    found = [0.0] * len(places)
    for k, i in enumerate(order):
        found[i] = round(centres[k], 2)
    return found


def scale(two, effr, sofr, target, gap, when, decided=False):
    """The positions of the picture: one linear yield scale that does not start at zero. `when` is the day the range is
    for; `decided` leaves the sentence about it out, because a decision has followed."""
    values = [two, effr, *target, *([sofr] if sofr is not None else [])]
    low, span = min(values), max(values) - min(values)

    def at(v):
        return round(EDGE + (100 - 2 * EDGE) * (v - low) / span, 2)

    marks = [dict(key="effr", name="EFFR", display=f"{effr:.2f}%", at=at(effr))]
    if sofr is not None:
        marks.append(dict(key="sofr", name="SOFR", display=f"{sofr:.2f}%", at=at(sofr)))
    marks.append(dict(key="two", name="2Y", display=f"{two:.2f}%", at=at(two)))
    for mark, centre in zip(marks, _label_places([m["at"] for m in marks])):
        mark["label_at"] = centre
    a, b = sorted((at(effr), at(two)))
    said = ", ".join([f"EFFR {effr:.2f}%", *([f"SOFR {sofr:.2f}%"] if sofr is not None else [])])
    level = (f"the 2-year is {abs(gap)} bp {'above' if gap > 0 else 'below'} EFFR" if gap else
             "the 2-year is level with EFFR")
    return dict(marks=marks, band=dict(left=at(target[0]), width=round(at(target[1]) - at(target[0]), 2)),
                span=dict(left=a, width=round(b - a, 2)), value_at=round(min(max((a + b) / 2, 15), 85), 2),
                gap=bp_text(gap), range=f"on {when}: {range_text(target)}",
                label=(f"On one yield scale: the Fed's target range on {when} {range_text(target)}, {said}, "
                       f"2-year {two:.2f}%; {level}."
                       + ("" if decided else f" {range_sentence(effr, sofr, target, when)}")))


def _range_row(name, value, values, basis, note):
    low, high = min(values), max(values)
    if low == high:
        return None
    return dict(name=name, value=bp_text(value), low=f"{plain(low)} bp", high=f"{plain(high)} bp", basis=basis,
                note=note, at=round(100 * (value - low) / (high - low), 2),
                label=f"{name} {plain(value)} bp, in a range from {plain(low)} to {plain(high)} bp over {basis}")


def compose(view, packet, catalog):
    """The block's own view, or None when its conditions do not hold."""
    from .render import short_date
    mv = view.get("macro_view") or {}
    policy = (mv.get("rel") or {}).get("policy")
    panel = (view.get("macro") or {}).get("panel") or {}
    shown, record = panel.get("funding"), (packet.get("rates") or {}).get("funding") or {}
    target = (record.get("effr") or {}).get("target")
    if not (view.get("composition") and mv.get("funding_line") and policy and shown and target):
        return None
    two, effr, sofr = (catalog.get(i) or {} for i in ("treasury-2y", "nyfed-effr", "nyfed-sofr"))
    day = effr["observed_at"]
    listed = {r["name"]: r for r in shown["rows"]}
    if (record["effr"].get("date") != day or not listed.get("EFFR", {}).get("id")
            or cents(target[0]) >= cents(target[1])
            or not (shown["target"] or "").startswith(f"FOMC target range {range_text(target)}")):
        return None
    same = numeric(sofr.get("value")) and sofr.get("observed_at") == day
    secured = sofr["value"] if same else None
    gap = cents(two["value"]) - cents(effr["value"])
    when = short_date(day)
    read = decision_read(packet, day)
    decided = read[0] if read else decision_since(packet, day)

    # Statements the former rows made about a rate that the picture does not: kept as short notes.
    notes = [f"{r['name']} for {r['date']} was revised by the New York Fed." for r in shown["rows"] if r.get("revised")]
    if not same:
        r = listed.get("SOFR") or dict(level="not collected")
        notes.append(f"SOFR {r['level']} is for {r['date']}, another date, so it is not drawn." if r.get("date") else
                     f"SOFR: {r['level']}{'; ' + r['change'] if r.get('change') else ''}.")

    # Each spread in its own recent window, only where the window can say whether the target range changed inside it.
    ranges, place = [], ""
    shared = shared_gap(packet, (packet.get("curve") or {}).get("observed_at") or "")
    if len(shared) >= MIN_WINDOW and shared[-1] == (day, gap):
        note = window_note(packet, shared[0][0], day, effect=True)
        if note is not None:
            ranges.append(_range_row("2-year minus EFFR", gap, [v for _, v in shared],
                                     f"{len(shared)} shared entries from {short_date(shared[0][0])}",
                                     policy.get("target_change") or note))
    trend = record.get("trend") or []
    spread = cents(secured) - cents(effr["value"]) if same else None
    if same and len(trend) >= MIN_WINDOW and (trend[-1]["date"], trend[-1]["spread_bp"]) == (day, spread):
        note = window_note(packet, trend[0]["date"], day)
        if note is not None:
            values = [t["spread_bp"] for t in trend]
            row = _range_row("SOFR minus EFFR", spread, values,
                             f"{len(trend)} business days from {short_date(trend[0]['date'])}",
                             shown.get("target_change") or note)
            ranges.append(row)
            place = place_sentence(spread, min(values), max(values)) if row else ""
    ranges = [r for r in ranges if r]
    stands = "" if decided else range_sentence(effr["value"], secured, target, when)
    outside = _outside(effr["value"], target) or same and _outside(secured, target)
    return dict(scale=scale(two["value"], effr["value"], secured, target, gap, when, bool(decided)),
                effr=f"{effr['value']:.2f}%", two=f"{two['value']:.2f}%", gap=bp_text(gap),
                date="" if mv.get("basis") == when and not decided else when,
                sentence=(earlier_sentence(gap, when, short_date(decided), target, read and read[1]) if decided else
                          f"{gap_sentence(gap)} {stands}" if outside else gap_sentence(gap)),
                stands="" if outside else stands, notes=notes,
                ranges=ranges, place=place, fine=NOT_INTRADAY)


def moved_rows(packet, catalog):
    """What leaves the block, for the exact values' Funding group: each daily change with the day it is from, the
    spread's window, SOFR's own range, the target range, and the full dates of the 2-year's window."""
    from .render import short_date
    record = (packet.get("rates") or {}).get("funding") or {}
    trend, rows = record.get("trend") or [], []
    window = f"{short_date(trend[0]['date'])} to {short_date(trend[-1]['date'])}" if len(trend) >= 2 else ""
    for key, name in (("sofr", "SOFR"), ("effr", "EFFR")):
        item = record.get(key) or {}
        if item.get("change_bp") is not None and f"nyfed-{key}" in catalog:
            rows.append(dict(label=f"{name}, 1 day", when=short_date(item["date"]), display=bp_text(item["change_bp"]),
                             detail=f"from {short_date(item['prior_date'])}", since=short_date(item["prior_date"])))
    spread = record.get("spread") or {}
    if spread and "nyfed-sofr-effr" in catalog:
        detail = [] if spread.get("change_bp") is None else [
            f"{bp_text(spread['change_bp'])} from {short_date(spread['prior_date'])}"]
        if window:
            low, high = (f(t["spread_bp"] for t in trend) for f in (min, max))
            detail.append(f"range {plain(low)} to {plain(high)} bp over {len(trend)} shared business days, {window}")
        rows.append(dict(label="SOFR − EFFR", when=short_date(spread["date"]), display=bp_text(spread["bp"]),
                         detail=" · ".join(detail) or "one day"))
    if window:
        rows.append(dict(label="SOFR range", when=window, detail=f"over the same {len(trend)} shared business days",
                         display=f"{min(t['sofr'] for t in trend):.2f}–{max(t['sofr'] for t in trend):.2f}%"))
    effr = record.get("effr") or {}
    if effr.get("target"):
        rows.append(dict(label="Fed target range", when=short_date(effr["date"]), display=range_text(effr["target"]),
                         detail=f"on {short_date(effr['date'])}, as the New York Fed gives it with that day's EFFR"))
    return rows


def _groups(groups, packet, catalog):
    from .render import short_date
    shared = shared_gap(packet, (packet.get("curve") or {}).get("observed_at") or "")
    found = []
    for group in groups:
        if group["id"] == "values-funding":
            rows = [dict(r, detail=f"{r['detail']}, {short_date(shared[0][0])} to {short_date(shared[-1][0])}")
                    if " shared entries" in r["detail"] and shared else r for r in group.get("rows") or []]
            group = dict(group, rows=rows + moved_rows(packet, catalog))
        found.append(group)
    return found


def former(view, packet):
    """The page when the picture cannot be drawn: the former block, with the day its target range is for and, when a
    decision followed, that it did; and, in place of its closed sentence, that the gap is missing when no day has both
    legs. A range the block already dates (a decision this run read) keeps its own words."""
    from .render import short_date
    macro, mv = view.get("macro") or {}, view.get("macro_view") or {}
    panel = macro.get("panel") or {}
    shown, effr = panel.get("funding"), ((packet.get("rates") or {}).get("funding") or {}).get("effr") or {}
    if not shown:
        return view
    target = effr.get("target")
    if target and shown.get("target") == f"FOMC target range {range_text(target)}":
        decided = decision_since(packet, effr["date"])
        shown = dict(shown, target=f"{shown['target']} on {short_date(effr['date'])}"
                     + (f", before the Fed's {short_date(decided)} decision applied" if decided else ""))
    missing = MISSING if view.get("composition") and not (mv.get("rel") or {}).get("policy") else ""
    return dict(view, macro=dict(macro, panel=dict(panel, funding=shown)), funding_missing=missing)


def extend(view, packet):
    """The view with `funding_scale` and the moved figures, or the view itself. A block that cannot be composed never
    costs the page: the former block is drawn, and the kind of fault is in the log."""
    if not experiments.dated(FLAG, packet["run"]["session"]["date"]):
        return view
    try:
        from .render import evidence_catalog
        catalog = evidence_catalog(packet)
        block = compose(view, packet, catalog)
        if block is not None:
            mv = view["macro_view"]
            return dict(view, funding_scale=block,
                        macro_view=dict(mv, value_groups=_groups(mv["value_groups"], packet, catalog)))
    except Exception as exc:  # noqa: BLE001 - any at all
        print(f"Policy and funding: the scale is left out ({type(exc).__name__})", flush=True)
    try:
        return former(view, packet)
    except Exception as exc:  # noqa: BLE001 - any at all
        print(f"Policy and funding: the former block is undated ({type(exc).__name__})", flush=True)
        return view
