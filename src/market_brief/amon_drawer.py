"""One "Figures on this page" drawer (flag `figures_drawer`, native reading surface only).

The exact values under the equity tables, the metals table and the rates section were separate drawers in the reading
path. Here they are one drawer inside Sources & coverage: rows that share a shape become a small table, everything
else a short row, and the date most of them share is stated once. Nothing is computed, dropped or renamed:

- every figure is the page's own proof line (`refs`), with its link to its evidence-ledger row; one that fits no table
  is listed under it, so the drawer always holds every figure the former drawers held;
- a figure of another date or clock carries it, in its column head when the whole column shares it, else in its cell;
- the rates groups keep their ids (`values-nominal`, `values-parts`, …), so every link to one still arrives; the
  page's own script opens the drawers around the target.

`extend` returns the view it was given with the flag off, for an earlier session, or without the composed page."""

from collections import Counter

from . import experiments
from .evidence import USABLE

FLAG = "figures_drawer"
MATURITIES = ("3m", "2y", "5y", "10y", "30y")
SPREADS = ("2s10s", "5s30s", "2s30s", "3m10y")
HORIZONS = (("", "Yield"), ("-change", "1 day"), ("-change-5s", "5 days"), ("-change-20s", "20 days"))
VANCOUVER = " Vancouver time"


def _measure(ref):
    """The measure in a figure's label: what follows its instrument's name."""
    from .render import instrument_label  # render imports this module
    lead = f"{instrument_label(ref.get('topic') or '')} · "
    return ref["label"][len(lead):] if ref["label"].startswith(lead) else ref["label"]


class Figures:
    """The figures not yet placed, and the date they are read against."""

    def __init__(self, refs, common, catalog):
        self.left, self.common, self.catalog, self.placed = {r["id"]: r for r in refs}, common, catalog, 0

    def ledger(self, ident):
        """A rates figure the evidence ledger holds and the former drawers left out (the 3-month's daily change): a
        table that showed a dash for it would say it does not exist."""
        from .render import compact_clock, formatted, instrument_label, reader_metric_label
        row = self.catalog.get(ident) or {}
        if (not ident.startswith(("treasury-", "nyfed-")) or row.get("status") not in USABLE
                or not isinstance(row.get("value"), (int, float))):
            return None
        return dict(id=ident, label=f"{instrument_label(row['topic'])} · {reader_metric_label(row)}", anchor=True,
                    display=formatted(row), when=compact_clock(row.get("observed_at")), anchor_id=f"evidence-{ident}")

    def cell(self, ident):
        ref = self.left.pop(ident, None) or self.ledger(ident)
        self.placed += bool(ref)
        return ref and dict(ref, display=ref["display"].replace(" % rate", "%"),
                            own="" if ref["when"] == self.common else ref["when"].removesuffix(VANCOUVER))

    def table(self, first, columns, rows):
        """`columns` is `[(suffix, head)]`, `rows` `[(name, id stem)]`. A row or column without a figure is left out."""
        drawn = [(name, [self.cell(stem + suffix) for suffix, _ in columns]) for name, stem in rows]
        drawn = [(name, cells) for name, cells in drawn if any(cells)]
        used = [i for i in range(len(columns)) if any(cells[i] for _, cells in drawn)]
        heads = []
        for i in used:
            column = [cells[i] for _, cells in drawn if cells[i]]
            shared = {c["own"] for c in column}
            own = shared.pop() if len(shared) == 1 else ""
            if own:
                for c in column:
                    c["own"] = ""
            heads.append(dict(text=columns[i][1], own=own))
        return dict(first=first, heads=heads, rows=[dict(name=n, cells=[c[i] for i in used]) for n, c in drawn]) \
            if drawn else None

    def rest(self, idents):
        """Figures that fit no table, as short rows under their own label."""
        return [self.cell(i) for i in list(self.left) if i in idents]

    def merge(self, topics, suffixes, into):
        """One column for a measure whose row differs by instrument (a print, or a daily return). Returns the one
        measure of its figures, or "": each figure then carries its own measure beside its date."""
        found = {t: ref for t in topics for s in suffixes if (ref := self.left.get(t + s))}
        measures = {_measure(ref) for ref in found.values()}
        for t, ref in found.items():
            del self.left[ref["id"]]
            self.left[t + into] = ref if len(measures) == 1 else dict(ref, when=f"{_measure(ref)}, {ref['when']}")
        return measures.pop() if len(measures) == 1 else ""


def _instruments(figures, first, refs):
    """One table of instruments and their four measures, and a note that names the two that differ by edition."""
    from .render import INSTRUMENT_LABELS, SECTOR_LABELS
    topics = list(dict.fromkeys(r["topic"] for r in refs))
    change = figures.merge(topics, ("-intraday", "-daily"), "-shown")
    spread = figures.merge(topics, ("-spread20",), "-spread")
    table = figures.table(first, [("-spread", spread.split(" · ")[0] or "Spread"), ("-shown", "Change"),
                                  ("-r20", "20 sessions"), ("-dma50", "vs 50DMA")],
                          [(SECTOR_LABELS.get(t) or INSTRUMENT_LABELS.get(t) or t, t) for t in topics])
    note = [f"{spread.split(' · ')[0]}: 20-session return spread."] if spread else []
    note += [f"Change: {change[:1].lower()}{change[1:]}."] if change else []
    if table and any(None in row["cells"] for row in table["rows"]):
        note.append("A dash: no figure in this edition.")
    return table, " ".join(note)


def _source(group, common):
    text = group.get("source") or ""
    return text.removesuffix(f" · {common}").removesuffix(" · dates as listed")


def _derived(group, common):
    """The group's short rows: the shared date is dropped, and daily changes the table already shows become one note
    with the day they are from."""
    rows, since = [], [r for r in group.get("rows") or [] if r.get("since")]
    one = len({r["since"] for r in since}) == 1
    for r in group.get("rows") or []:
        if not (one and r.get("since")):
            rows.append(dict(r, when="" if r["when"] == common else r["when"]))
    return rows, f"1 day: from {since[0]['since']}." if one else ""


def compose(view, catalog):
    mv, sectors, equities, metals = (view.get(k) or {} for k in ("macro_view", "sectors", "equities", "cross_asset"))
    if not view.get("composition"):
        return None
    given = {g["id"]: g for g in mv.get("value_groups") or []}
    shown = [(part.get("proof") or []) if part.get("rows") else [] for part in (sectors, equities, metals)]
    refs = [*(r for g in given.values() for r in g.get("refs") or []), *(r for part in shown for r in part)]
    if not refs:
        return None
    dates = Counter(r["when"] for r in refs if r["when"] and VANCOUVER not in r["when"])
    common = dates.most_common(1)[0][0] if dates else ""
    figures = Figures(refs, common, catalog)
    groups = []

    def add(ident, title, table=None, listed=(), rows=(), note="", source=""):
        if table or listed or rows or ident in given:  # a group the page links to is always there
            groups.append(dict(id=ident, title=title, table=table, listed=list(listed), rows=list(rows), note=note,
                               source=source))

    def rates(ident, title, table=None):
        g = given.get(ident) or {}
        ids = {r["id"] for r in g.get("refs") or []}
        rows, note = _derived(g, common)
        if ident == "values-history" and any(i.endswith(("-5s", "-20s")) for i in ids):
            note = "Changes over 5 and 20 days are in the tables above."
        add(ident, title, table, figures.rest(ids), rows, note, _source(g, common))

    names = {m: m.upper() for m in MATURITIES}
    rates("values-nominal", "Yields and changes",
          figures.table("Maturity", HORIZONS, [(names[m], f"treasury-{m}") for m in MATURITIES]))
    rates("values-parts", "Real yields and inflation compensation",
          figures.table("Maturity", (("", "Level"), *HORIZONS[1:]), [
              *((f"{names[m]} real", f"treasury-real-{m}") for m in MATURITIES),
              *((f"{names[m]} inflation comp.", f"treasury-{m}-inflation-comp") for m in MATURITIES)]))
    rates("values-history", "History and volatility")
    rates("values-spreads", "Curve spreads", figures.table(
        "Spread", (("", "Level"), ("-change", "1 day")), [(s, f"treasury-{s}") for s in SPREADS]))
    rates("values-curve-history", "Curve history, 2s10s")
    rates("values-funding", "Funding", figures.table("Rate", (("", "Level"), ("-change", "1 day")), [
        ("SOFR", "nyfed-sofr"), ("EFFR", "nyfed-effr"), ("SOFR − EFFR", "nyfed-sofr-effr")]))
    for ident, title, first, part in (("values-sectors", "Sectors", "Sector", shown[0]),
                                      ("values-mega-caps", "Mega caps", "Symbol", shown[1]),
                                      ("values-metals", "Metals", "Fund", shown[2])):
        if part:
            table, note = _instruments(figures, first, part)
            add(ident, title, table, figures.rest({r["id"] for r in part}), note=note)
    if figures.left:  # a figure of a kind this module does not know
        add("values-other", "Other figures", None, figures.rest(set(figures.left)))
    return dict(groups=groups, ids=[g["id"] for g in groups], date=common, total=figures.placed,
                clocks=any(VANCOUVER in r["when"] for r in refs))


def extend(view, packet):
    if not experiments.dated(FLAG, packet["run"]["session"]["date"]):
        return view
    try:
        from .render import evidence_catalog
        drawer = compose(view, evidence_catalog(packet))
        return dict(view, figures_drawer=drawer) if drawer else view
    except Exception as exc:  # noqa: BLE001 - the former drawers are drawn instead
        print(f"Figures drawer left out ({type(exc).__name__})", flush=True)
        return view
