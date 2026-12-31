"""Macro & rates relationships (MI-CONVERGENCE-05 WP4), behind the `macro_relationships` flag.

Everything new about the native Macro & rates section is composed here from rows the edition's evidence packet
already holds: nothing is fetched, ranked or inferred. `extend` takes the composition `render.macro_composition`
built and, with the flag on, adds one `rel` dict (None-free: a missing object is simply absent) and the new exact-value
groups. With the flag off, `extend` returns its argument untouched, so the page is byte-identical.

The objects, and the test each must pass (it lets the reader see something they would otherwise compute):

- `history`: the dated 2s10s path over the retained Treasury entries, inside "Explore the curve". Drawn only when
  the analysis cites the curve or today's spread is the extreme of the retained path.
- `contrib`: the 10-year's nominal = real + inflation compensation change over 1, 5 and 20 entries on one axis,
  replacing the sentences it restates. Drawn when the legs offset or the analysis cites a leg.
- `policy`: one sentence for the 2-year against the overnight rates, and the plain statement that a market-implied
  policy path is not observed. Only when both legs share a date.
- `strip`: rates and metals/equities on one daily clock, each in its own unit, only when the analysis cites both,
  with one "not observed" line for the dollar and credit series the evidence does not hold.
- `sources`: one source line (source, basis, date) for every figure and exact-value group of the section.
"""
from datetime import date

from . import experiments, official_rates

FLAG = "macro_relationships"
MINUS = "−"
HEIGHT = 124  # px, the spread path's plot
PAD = 20  # px above and below the path, room for a value label
MIN_ENTRIES = 20  # a path needs at least this many retained entries
MIN_OFFSET = 3  # bp: both legs at least this large, with opposite signs, is an offset worth drawing
CHAR_PCT = 2.7  # estimated width of one label character, in % of a 260 px plot
CURVE_IDS = ("treasury-2y", "treasury-5y", "treasury-10y", "treasury-30y", "treasury-2s10s", "treasury-5s30s")
LEG_IDS = ("treasury-real-10y", "treasury-10y-inflation-comp")
RATE_CELLS = ("treasury-real-10y-change", "treasury-10y-change")
OTHER_CELLS = ("GLD-daily", "SLV-daily", "GDX-daily", "SPY-daily", "QQQ-daily")
GROUPS = {"GLD": "Metals", "SLV": "Metals", "GDX": "Metals", "SPY": "Equities", "QQQ": "Equities"}
DOLLAR = ("dxy", "uup", "eurusd", "usdjpy", "dtwexbgs")
CREDIT = ("hyg", "lqd", "jnk", "bamlh0a0hym2", "bamlc0a0cm")
SOURCES = {
    "curve": ("U.S. Treasury", "daily par yields, one official entry"),
    "chart": ("U.S. Treasury", "daily par yields, official entries"),
    "history": ("U.S. Treasury", "daily par yields, one official entry per business day"),
    "parts": ("U.S. Treasury", "nominal and real par curves, same maturity and date"),
    "contrib": ("U.S. Treasury", "nominal and real par curves, each change against the official entry 1, 5 and 20 "
                                 "entries earlier"),
    "funding": ("Federal Reserve Bank of New York", "SOFR and EFFR, each rate's own business day"),
    "strip": ("U.S. Treasury and Alpaca", "real yield entry and completed-session returns, same date"),
}
GROUP_BASIS = {
    "values-nominal": ("U.S. Treasury", "daily par yields, one official entry"),
    "values-spreads": ("U.S. Treasury", "spreads derived from the par yields of one entry"),
    "values-parts": ("U.S. Treasury", "nominal and real par curves; compensation is their difference"),
    "values-history": ("U.S. Treasury", "changes against the official entry 5 and 20 entries earlier"),
    "values-funding": ("Federal Reserve Bank of New York", "each rate's own business day"),
}


def enabled():
    """The flag, read from the flag file alone through the one flag reader (`experiments.enabled`): only exactly
    `true` is on."""
    return experiments.enabled(FLAG)


def bp_text(n):
    return f"{'+' if n > 0 else MINUS if n < 0 else ''}{abs(n)} bp"


def plain_bp(n):
    return f"{MINUS if n < 0 else ''}{abs(n)} bp"


def cents(value):
    return int(round(value * 100))


def long_date(iso):
    return date.fromisoformat(iso).strftime("%b %-d, %Y")


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def source_text(parts, when):
    name, basis = parts
    return " · ".join(filter(None, (name, basis, when)))


# -- 2s10s history -----------------------------------------------------------------------------------------------

def spread_history(packet, catalog, observed):
    """The 2s10s path over the retained Treasury entries, or None. Same date for both legs (one row), no entry
    later than the edition's own Treasury date, no filling of a missing leg, and the last point must be the
    edition's own 2s10s print."""
    rows = [r for r in ((packet.get("rates_history") or {}).get("treasury") or {}).get("series") or []
            if r.get("date") and observed and r["date"] <= observed]
    points = []
    for row in rows:
        legs = row.get("values") or {}
        if not (numeric(legs.get("2Y")) and numeric(legs.get("10Y"))):
            return None
        points.append((row["date"], cents(legs["10Y"]) - cents(legs["2Y"]), legs))
    own = (catalog.get("treasury-2s10s") or {}).get("value")
    if (len(points) < MIN_ENTRIES or points[-1][0] != observed or not numeric(own) or points[-1][1] != round(own)
            or any(a[0] >= b[0] for a, b in zip(points, points[1:]))):
        return None
    values = [p[1] for p in points]
    lo, hi, last = min(values), max(values), len(points) - 1
    if lo == hi:
        return None
    at_lo = last if values[last] == lo else values.index(lo)
    at_hi = last if values[last] == hi else values.index(hi)
    span = HEIGHT - 2 * PAD
    n = len(points)

    def x(i):
        return 1000 * i / (n - 1)

    def y(v):
        return PAD + (hi - v) / (hi - lo) * span

    path = "M" + " L".join(f"{x(i):.1f} {y(v):.1f}" for i, (_, v, _) in enumerate(points))
    zero = round(y(0), 1) if lo <= 0 <= hi else None
    marks, taken = [], []
    wanted = [(last, None), (0, None), (at_hi, "above"), (at_lo, "below")]
    seen = set()
    for index, side in wanted:
        if index in seen:
            continue
        seen.add(index)
        v = values[index]
        side = side or ("above" if v >= (lo + hi) / 2 else "below")
        text = plain_bp(v)
        at = 100 * index / (n - 1)
        width = len(text) * CHAR_PCT
        anchor = "start" if at < 12 else "end" if at > 88 else "mid"
        left = at if anchor == "start" else at - width if anchor == "end" else at - width / 2
        mark = dict(at=round(at, 2), top=round(100 * y(v) / HEIGHT, 2), text=text, side=side, anchor=anchor,
                    index=index)
        clash = any(m["side"] == side and left < m["right"] + 1 and left + width > m["left"] - 1 for m in taken)
        marks.append(dict(mark, label=not clash))
        taken.append(dict(side="none", left=0, right=0) if clash else dict(side=side, left=left, right=left + width))
    below = [v for _, v, _ in points if v < 0]
    first, latest = points[0], points[-1]
    extreme = "lowest" if values[last] == lo else "highest" if values[last] == hi else ""
    point = lambda i: dict(date=long_date(points[i][0]), bp=values[i], text=plain_bp(values[i]),  # noqa: E731
                           ten=points[i][2]["10Y"], two=points[i][2]["2Y"])
    sentence = (f"2s10s over the last {n} Treasury entries, {long_date(first[0])} to {long_date(latest[0])}: "
                f"{plain_bp(first[1])} on {long_date(first[0])}; high {plain_bp(hi)} on {long_date(points[at_hi][0])}; "
                f"low {plain_bp(lo)} on {long_date(points[at_lo][0])}; latest {plain_bp(latest[1])} on "
                f"{long_date(latest[0])}.")
    if extreme:
        sentence += f" The latest entry is the {extreme} of the {n}."
    sentence += (" It stayed above zero in every entry." if lo > 0 else
                 f" It was below zero on {len(below)} of the {n} entries." if below else " It touched zero.")
    return dict(count=n, height=HEIGHT, path=path, zero=zero, marks=marks, sentence=sentence, extreme=extreme,
                first=point(0), last=point(last), high=point(at_hi), low=point(at_lo),
                first_date=long_date(first[0]), last_date=long_date(latest[0]),
                note=(f"{extreme} of {n} daily entries since {long_date(first[0])}" if extreme else ""))


# -- nominal = real + compensation over the horizons ---------------------------------------------------------------

HORIZONS = (("1d", "1 day"), ("5s", "5 days"), ("20s", "20 days"))


def contribution(packet, curve_date, cited, short_date):
    rates = packet.get("rates") or {}
    if not (rates.get("nominal_ok") and rates.get("real_ok")) or rates.get("observed_at") != curve_date:
        return None
    nominal = (rates.get("horizons") or {}).get("10Y") or {}
    real, comp = (rates.get("real") or {}).get("10Y") or {}, (rates.get("compensation") or {}).get("10Y") or {}
    rows = []
    for key, label in HORIZONS:
        n, r, c = nominal.get(key) or {}, real.get(key) or {}, comp.get(key) or {}
        legs = (n.get("bp"), r.get("bp"), c.get("bp"))
        if not all(numeric(v) for v in legs) or not (n.get("since") == r.get("since") == c.get("since")):
            continue  # a horizon whose legs do not share their dates is not drawn
        if abs(legs[0] - (legs[1] + legs[2])) > 1:
            continue  # the legs must reconcile to the nominal change within rounding
        rows.append(dict(label=label, since=short_date(n["since"]), nominal=int(legs[0]), real=int(legs[1]),
                         comp=int(legs[2])))
    offsets = [r for r in rows if r["real"] * r["comp"] < 0 and min(abs(r["real"]), abs(r["comp"])) >= MIN_OFFSET]
    if len(rows) < 2 or not (offsets or any(i.startswith(LEG_IDS) for i in cited)):
        return None
    ends = [v for r in rows for v in (0, r["real"], r["real"] + r["comp"])]
    low, high = min(ends), max(ends)
    pad = max(high - low, 1) * 0.06
    low, high = low - pad, high + pad

    def at(v):
        return round(100 * (v - low) / (high - low), 2)

    def seg(a, b):
        return dict(left=at(min(a, b)), width=round(abs(at(b) - at(a)), 2))

    for r in rows:
        reach = r["real"] + r["comp"]
        r.update(real_seg=seg(0, r["real"]), comp_seg=seg(r["real"], reach), end=at(reach),
                 real_text=bp_text(r["real"]), comp_text=bp_text(r["comp"]), nominal_text=bp_text(r["nominal"]))

    def verb(v):
        return "rose" if v > 0 else "fell" if v < 0 else "was unchanged"

    def sentence(r):
        end = "" if r["nominal"] == 0 else f" {abs(r['nominal'])} bp"
        return (f"Over {r['label']} the real yield {verb(r['real'])} {abs(r['real'])} bp and inflation compensation "
                f"{verb(r['comp'])} {abs(r['comp'])} bp; they offset, so the 10-year yield {verb(r['nominal'])}{end}.")

    words = [sentence(r) for r in offsets]
    return dict(rows=rows, zero=at(0), sentence=" ".join(words), offsets=[r["label"] for r in offsets])


# -- the 2-year against the overnight rates -----------------------------------------------------------------------

def shared_gap(packet, observed):
    """`[(date, 2-year minus EFFR in bp)]` for every entry both retained series share, up to `observed`."""
    history = packet.get("rates_history") or {}
    yields = {r["date"]: (r.get("values") or {}).get("2Y") for r in (history.get("treasury") or {}).get("series") or []}
    return [(r["date"], cents(yields[r["date"]]) - cents(r["rate"]))
            for r in (history.get("nyfed-effr") or {}).get("series") or []
            if r.get("date") and r["date"] <= observed and numeric(yields.get(r["date"])) and numeric(r.get("rate"))]


def policy(packet, catalog, observed, short_date):
    two, effr, sofr = (catalog.get(i) or {} for i in ("treasury-2y", "nyfed-effr", "nyfed-sofr"))
    if (not (numeric(two.get("value")) and numeric(effr.get("value")))
            or two.get("observed_at") != effr.get("observed_at")):
        return None  # legs on different dates are not compared
    when = short_date(two["observed_at"])
    gap = cents(two["value"]) - cents(effr["value"])

    def side(n):
        return f"{abs(n)} bp {'above' if n > 0 else 'below'}" if n else "level with"

    text = f"The 2-year yield ({two['value']:.2f}%) is {side(gap)} EFFR ({effr['value']:.2f}%), both {when}"
    rows = [dict(label="2Y − EFFR", display=bp_text(gap), when=when, ids=["treasury-2y", "nyfed-effr"],
                 detail=f"{two['value']:.2f}% − {effr['value']:.2f}%")]
    if numeric(sofr.get("value")) and sofr.get("observed_at") == two["observed_at"]:
        diff = cents(two["value"]) - cents(sofr["value"])
        text += f", and {side(diff)} SOFR ({sofr['value']:.2f}%)"
        rows.append(dict(label="2Y − SOFR", display=bp_text(diff), when=when, ids=["treasury-2y", "nyfed-sofr"],
                         detail=f"{two['value']:.2f}% − {sofr['value']:.2f}%"))
    text += "."
    history, change = packet.get("rates_history") or {}, ""
    yields = {r["date"]: (r.get("values") or {}).get("2Y") for r in (history.get("treasury") or {}).get("series") or []}
    shared = shared_gap(packet, observed)
    if len(shared) >= 10 and shared[-1] == (two["observed_at"], gap):
        values = [v for _, v in shared]
        text += (f" Over the last {len(shared)} entries both series share ({short_date(shared[0][0])} to "
                 f"{short_date(shared[-1][0])}) the gap to EFFR ranged {min(values)} to {max(values)} bp.")
        rows[0]["range"] = f"{min(values)} to {max(values)} bp over {len(shared)} shared entries"
        change = official_rates.target_line(packet, shared[0][0], shared[-1][0], yields)  # "" while its flag is off
    return dict(text=text, rows=rows, ids=["treasury-2y", "nyfed-effr", "nyfed-sofr"], target_change=change,
                not_observed=("A market-implied policy path is not observed: no futures, swap or probability series "
                              "is in this edition's evidence. This compares two observed rates; it is not a forecast."))


# -- rates and metals or equities on one daily clock ---------------------------------------------------------------

def strip(view, catalog, packet, short_date, compact_clock, formatted, instrument_label, metric_label):
    cited = set((view.get("prominence") or {}).get("cited") or [])
    if "Metals" not in cited or not cited & {"Rates", "Funding"}:
        return None
    rate = next((catalog[i] for i in RATE_CELLS if numeric((catalog.get(i) or {}).get("value"))), None)
    if not rate or not rate.get("observed_at") or "T" in rate["observed_at"]:
        return None
    day = rate["observed_at"]
    cells = []
    for ident in (next(i for i in RATE_CELLS if catalog.get(i) is rate),) + OTHER_CELLS:
        row = catalog.get(ident) or {}
        if not numeric(row.get("value")) or row.get("observed_at") != day:
            continue  # only entries on the rate's own date share its clock
        unit, value = row.get("unit"), row["value"]
        tone = ("bp-up" if value > 0 else "bp-down" if value < 0 else "bp-flat") if unit == "bp" else (
            "direction-positive" if value > 0 else "direction-negative" if value < 0 else "")
        group = "Rates" if ident in RATE_CELLS else GROUPS[row.get("topic", "")]
        name, _, symbol = instrument_label(row["topic"]).partition(" \u00b7 ")
        cells.append(dict(id=ident, group=group, name=symbol or name, detail=name if symbol else "",
                          measure=metric_label(row).lower(), display=formatted(row), tone=tone,
                          anchor_id=f"evidence-{ident}", when=compact_clock(day)))
    if not any(c["group"] == "Rates" for c in cells) or len([c for c in cells if c["group"] != "Rates"]) < 2:
        return None
    later = any(r.get("observed_at", "")[:10] > day and "T" in r.get("observed_at", "")
                for r in (catalog.get(i) or {} for i in ("GLD-intraday", "SLV-intraday", "GDX-intraday")))
    ids = {k.lower() for k in catalog}
    missing = [name for name, series in (("a dollar or currency series", DOLLAR), ("a credit-spread series", CREDIT))
               if not ids & set(series)]
    line = ""
    if missing:
        reads = {"a dollar or currency series": "gold and real yields",
                 "a credit-spread series": "equities against rates"}
        one = len(missing) == 1
        read = (f"It could change how {reads[missing[0]]} read together" if one else
                "Either could change how gold, real yields and equities read together")
        line = (f"Not observed: {' and '.join(missing)}. {read}; nothing stands in for "
                f"{'it' if one else 'them'} here.")
    note = ("The metals table above is a later intraday print; it is not compared with this entry."
            if later else "")
    return dict(cells=cells, title="Rates, metals and equities on one daily clock",
                basis=f"entries for {short_date(day)}", note=note, not_observed=line, date=short_date(day),
                source=source_text(SOURCES["strip"], short_date(day)))


# -- composition --------------------------------------------------------------------------------------------------

def funding_when(panel, short_date):
    rows = ((panel or {}).get("funding") or {}).get("rows") or []
    dates = {r["name"]: r.get("date") for r in rows if r.get("date")}
    if not dates:
        return ""
    if len(set(dates.values())) == 1:
        return next(iter(dates.values()))
    return "; ".join(f"{n} {d}" for n, d in dates.items())


def extend(mv, view, frozen, catalog, packet):
    """Add the relationships to the composition `mv`. Returns `mv` itself, unchanged, with the flag off."""
    if mv is None or packet is None or not enabled():
        return mv
    from . import render  # late: render imports this module

    short_date, compact_clock, formatted = render.short_date, render.compact_clock, render.formatted
    session = packet["run"]["session"]
    macro, curve, panel = view["macro"], view["macro"].get("curve"), view["macro"].get("panel")
    cited = [r["id"] for p in macro["paragraphs"] for r in p["refs"]]
    cited += [c["id"] for c in (view.get("prominence") or {}).get("section", [])]
    rates_cited = "Rates" in ((view.get("prominence") or {}).get("cited") or [])
    observed = (packet.get("curve") or {}).get("observed_at") or ""
    when = mv.get("basis") or ""
    rel = {}

    tenors = {i for i in cited if i.startswith(("treasury-2y", "treasury-5y", "treasury-10y", "treasury-30y"))
              and not i.startswith(("treasury-5y-infl", "treasury-10y-infl", "treasury-30y-infl"))}
    curve_cited = any(i.startswith(("treasury-2s10s", "treasury-5s30s")) for i in cited) or len(
        {i.split("-")[1] for i in tenors}) >= 2
    history = spread_history(packet, catalog, observed) if mv.get("gap") else None
    if history and (curve_cited or history["extreme"]):
        rel["history"] = history
        if history["extreme"] and rates_cited:
            rel["gap_note"] = history["note"]
    contrib = contribution(packet, observed, cited, short_date) if mv.get("parts") else None
    if contrib:
        rel["contrib"] = contrib
    frame = policy(packet, catalog, observed, short_date) if mv.get("funding_line") else None
    if frame:
        rel["policy"] = frame
    cross = strip(view, catalog, packet, short_date, compact_clock, formatted, render.instrument_label,
                  lambda row: render.reader_metric_label(row, session))
    if cross:
        rel["strip"] = cross

    # one source line (source, basis, date) per figure and exact-value group
    sources = {}
    if curve:
        sources["gap"] = source_text(SOURCES["curve"], when)
        prior = (packet.get("curve") or {}).get("prior_observed_at")
        both = f"{when} and {short_date(prior)}" if prior else when
        sources["curve_chart"] = source_text(SOURCES["curve"], both)
    if mv.get("parts"):
        sources["parts"] = source_text(SOURCES["parts"], mv["parts"]["date"])
    if contrib:
        sources["contrib"] = source_text(SOURCES["contrib"], when)
    if panel and panel.get("chart"):
        ch = panel["chart"]
        sources["chart"] = source_text(SOURCES["chart"], f"{ch['first']['text']} to {ch['last']['text']}")
    if history:
        sources["history"] = source_text(SOURCES["history"], f"{history['first_date']} to {history['last_date']}")
    if mv.get("funding_line") or (panel or {}).get("funding"):
        text = source_text(SOURCES["funding"], funding_when(panel, short_date))
        sources["funding"] = text + ("; 2-year yield from U.S. Treasury, same date" if frame else "")
    rel["sources"] = sources

    groups = {g["id"]: dict(g) for g in mv["value_groups"]}
    for ident, group in groups.items():
        dates = {r["when"] for r in group["refs"] if r.get("when")}
        group["source"] = source_text(GROUP_BASIS[ident], next(iter(dates)) if len(dates) == 1 else "dates as listed")
    if history:
        groups["values-curve-history"] = dict(
            id="values-curve-history", title="Curve history, 2s10s", refs=[],
            rows=[dict(label=f"2s10s · {role}", when=p["date"], display=p["text"],
                       detail=f"10Y {p['ten']:.2f}% − 2Y {p['two']:.2f}%")
                  for role, p in (("first", history["first"]), ("high", history["high"]), ("low", history["low"]),
                                  ("latest", history["last"]))],
            source=source_text(SOURCES["history"], f"{history['first_date']} to {history['last_date']}"))
    if frame:
        funding = groups.setdefault("values-funding", dict(id="values-funding", title="Funding", refs=[],
                                                           source=source_text(GROUP_BASIS["values-funding"], "")))
        funding["rows"] = [dict(label=r["label"], when=r["when"], display=r["display"],
                                detail=r["detail"] + (f" · range {r['range']}" if r.get("range") else ""))
                           for r in frame["rows"]]
    order = ["values-nominal", "values-spreads", "values-curve-history", "values-parts", "values-history",
             "values-funding"]
    ordered = [groups[i] for i in order if i in groups]
    return dict(mv, rel=rel, value_groups=ordered, value_ids=[g["id"] for g in ordered])
