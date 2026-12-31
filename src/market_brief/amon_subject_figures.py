"""Drawings for one additional subject and its detail page (MI-CHRISTMAS-04), on the canvas of `amon_figures`.

Each is drawn twice, for the reading column and for a phone, as every explanatory figure here is. They print only
figures their record holds; the text alternative is the record's own `alt`. Colour is never the only sign: a side of
zero, an outline, hatching (an estimate) or a label says the same.

- `strip`: one row pointed at among its peers, on one line with a zero
- `steps`: a dated official rate, one step a day, inside its target range when the rows hold one
- `columns`: companies as wide as their share of the index and as deep as their move (an estimate, so hatched)
- `mornings`: past mornings by two measures, the ones the rule names outlined, this one filled
- `dots`: the same by one measure, on one line"""

from datetime import date
from html import escape

from .amon_figures import PAGE, WIDTHS, Canvas, beeswarm, signed, text_width, wrap

TIGHT = 1.12  # the width estimate's own margin, before two labels are said to fit on one line


def dated(on):
    return date.fromisoformat(on).strftime("%a, %b %-d")


class Drawing(Canvas):
    def __init__(self, variant, ident):
        super().__init__(WIDTHS[variant], PAGE)
        self.pad = 1  # a drawing starts on the edge of the text column, like the rows of bars above it
        self.variant, self.ident = variant, f"{ident}-{variant}"

    def hatched(self, x, y, w, h, role):
        name = f"{self.ident}-{''.join(ch for ch in role if ch.isalnum())}"
        if not any(f'id="{name}"' in part for part in self.parts):
            self.parts.insert(0, f'<defs><pattern id="{name}" width="5" height="5" patternUnits="userSpaceOnUse" '
                                 f'patternTransform="rotate(45)"><rect width="2" height="5" '
                                 f'style="fill:{self.colour(role)}"/></pattern></defs>')
        self.parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" '
                          f'style="fill:url(#{name});stroke:{self.colour(role)};stroke-width:1"/>')

    def pair(self, x, y, name, rest, **how):
        """A name in ink and its figures beside it, as one text, so the space between them is the type's own."""
        self.text(x, y, "", size=12, **how)
        self.parts[-1] = self.parts[-1].replace("></text>", (
            f'><tspan font-size="13" font-weight="600">{escape(name)}</tspan>'
            f'<tspan style="fill:{self.colour("muted")}"> {escape(rest)}</tspan></text>'))

    def ring(self, x, y):
        self.parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4.5" style="fill:{self.colour("paper")};'
                          f'stroke:{self.colour("c")};stroke-width:2"/>')

    def key(self, foot, spec):
        """This morning, the ones pointed at (outlined, so colour is not the only sign), and the others."""
        flags = sum(1 for p in spec["points"] if p.get("flag"))
        for kind, words in (("ink", "this morning"), ("open", f"{flags} earlier: {spec['flag_words']}"),
                            ("muted", f"{len(spec['points']) - flags} others")):
            if kind == "open" and not flags:
                continue
            for j, text in enumerate(wrap(words, 12.5, self.width - 2 * self.pad - 24)):
                foot += 18
                if j == 0 and kind == "open":
                    self.ring(self.pad + 7, foot - 4)
                elif j == 0:
                    self.circle(self.pad + 7, foot - 4, 6 if kind == "ink" else 4, role=kind)
                self.text(self.pad + 21, foot, text, size=12.5, role="muted")
        return foot

    def done(self, height, spec):
        return self.svg(height, spec["title"], spec["alt"], f"fx fx-{self.variant}", self.ident)

    def centred(self, x, y, text, **how):
        """Text centred on x, pushed inside the drawing where it would leave it."""
        half = text_width(text, how.get("size", 12), how.get("weight", 400)) * TIGHT / 2
        self.text(min(max(x, self.pad + half), self.width - self.pad - half), y, text, anchor="middle", **how)


def strip(spec, variant, ident):
    c = Drawing(variant, ident)
    lead = next(r for r in spec["rows"] if r.get("lead"))
    rest = sorted((r for r in spec["rows"] if not r.get("lead")), key=lambda r: r["value"])
    values = [r["value"] for r in spec["rows"]] + [0]
    low, high = min(values), max(values)
    left, right = c.pad + 7, c.width - c.pad - 7
    x = lambda v: left + (v - low) / ((high - low) or 1) * (right - left)  # noqa: E731
    name = f"{lead['label']} {signed(lead['value'], 2)}%"
    peers = f"{spec.get('others') or 'The others'} {signed(rest[0]['value'], 2)}% to {signed(rest[-1]['value'], 2)}%"
    first = lead["value"] <= rest[0]["value"]  # the row pointed at lies left of its peers
    y = 14
    c.text(c.pad if first else c.width - c.pad, y, name, size=13, weight=600, anchor="start" if first else "end")
    if (text_width(name, 13, 600) + text_width(peers, 13, 600)) * TIGHT + 16 > c.width - 2 * c.pad:
        y += 19
    c.text(c.width - c.pad if first else c.pad, y, peers, size=13, weight=600, anchor="end" if first else "start")
    r = 5
    rows = beeswarm([x(v["value"]) for v in rest], r)
    line = y + 18 + max(rows) * (2 * r + 1.2) + r
    c.line(c.pad, line, c.width - c.pad, line, role="axis")
    c.line(x(0), line - 12, x(0), line + 12, role="muted")
    for row, up in zip(rest, rows):
        c.circle(x(row["value"]), line - up * (2 * r + 1.2), r, role="muted", ring="paper")
    c.circle(x(lead["value"]), line, 7, role="neg" if lead["value"] < 0 else "var(--positive)", ring="paper")
    c.centred(x(0), line + 27, "0%", role="muted")
    return c.done(line + 34, spec)


def steps(spec, variant, ident):
    c = Drawing(variant, ident)
    rows = spec["rows"]
    held = all("band_low" in r and "band_high" in r for r in rows)
    values = [r["value"] for r in rows] + ([v for r in rows for v in (r["band_low"], r["band_high"])] if held else [])
    low, high = min(values), max(values)
    top, bottom = 12, 96
    y = lambda v: bottom - (v - low) / ((high - low) or 1) * (bottom - top)  # noqa: E731
    slot = (c.width - 2 * c.pad) / len(rows)
    x = lambda i: c.pad + i * slot  # noqa: E731
    if held:
        for i, row in enumerate(rows):
            c.rect(x(i), y(row["band_high"]), slot + 0.4, y(row["band_low"]) - y(row["band_high"]), role="grid")
    ink = "var(--rate-up)"
    start = 0
    for i in range(1, len(rows) + 1):  # one stroke for as long as the rate stands still
        if i == len(rows) or rows[i]["value"] != rows[start]["value"]:
            c.line(x(start), y(rows[start]["value"]), x(i), y(rows[start]["value"]), role=ink, width=2.4)
            if i < len(rows):
                c.line(x(i), y(rows[start]["value"]), x(i), y(rows[i]["value"]), role=ink, width=2.4, cap="square")
            start = i
    unit = "%" if rows[0]["unit"] == "%" else " bp"
    rises = rows[-1]["value"] >= rows[0]["value"]  # the first figure stands on the side the line does not go to
    c.text(c.pad + 6, y(rows[0]["value"]) + (18 if rises else -8), f"{rows[0]['value']:.2f}{unit}", size=14, weight=600)
    c.text(c.width - c.pad - slot - 8, y(rows[-1]["value"]) + 5, f"{rows[-1]['value']:.2f}{unit}", size=14, weight=600,
           anchor="end")
    foot = bottom + 18
    c.text(c.pad, foot, dated(rows[0]["on"]), role="muted")
    c.text(c.width - c.pad, foot, dated(rows[-1]["on"]), role="muted", anchor="end")
    if held:
        c.rect(c.pad, foot + 10, 14, 10, role="grid")
        c.text(c.pad + 20, foot + 19, spec.get("band") or "the target range", role="muted")
        foot += 20
    return c.done(foot + 8, spec)


def columns(spec, variant, ident):
    """`rows`: label, move (%), weight (% of the index), points; all on one side of zero. `rest`: weight and points."""
    c = Drawing(variant, ident)
    rows = sorted(spec["rows"], key=lambda r: -abs(r["move"]))
    down = rows[0]["move"] < 0
    rest = spec["rest"]
    deepest, plot, wide = abs(rows[0]["move"]), 150, c.width - 2 * c.pad
    scale = plot / deepest
    zero_side = 34  # room for the rest's own words on the other side of zero
    tips, at = [], c.pad
    for row in rows:
        width = row["weight"] / 100 * wide
        tips.append((at, width, abs(row["move"]) * scale))
        at += width
    label_x = at + 22
    places, last = [], -99.0
    for _x, _w, tip in reversed(tips):  # the shallowest first; each label at or below its column's end, 18px apart
        last = max(tip, last + 18)
        places.insert(0, last)
    depth = max(places[0], plot) + 10
    y = (lambda d: zero_side + d) if down else (lambda d: 8 + depth - d)
    role = "neg" if down else "var(--positive)"
    for (left, width, tip), place, row in zip(tips, places, rows):
        c.hatched(left, min(y(0), y(tip)), max(width - 1.2, 1.5), tip, role)
        c.line(left + width / 2, y(tip), label_x - 5, y(place), role="muted", width=1)
        c.pair(label_x, y(place) + 4, row["label"], f"{signed(row['move'], 1)}%, {row['weight']:.1f}% of the index")
    average = rest["points"] / rest["weight"] * 100
    height = max(abs(average) * scale, 1.5)
    c.hatched(at, y(0) if (average < 0) else y(0) - height, c.width - c.pad - at, height, "muted")
    c.line(c.pad, y(0), c.width - c.pad, y(0), role="ink", width=1.2)
    words = f"everything else, {rest['weight']:.0f}% of the index: ≈ {signed(rest['points'], 2)}"
    if text_width(words, 12) * TIGHT > c.width - c.pad - at:
        words = f"everything else: ≈ {signed(rest['points'], 2)}"
    above = down  # the words stand on the side the named columns do not use
    c.text(c.width - c.pad, y(0) - max(8, height * (average > 0) + 6) if above else y(0) + max(
        18, height * (average < 0) + 18), words, role="muted", anchor="end")
    bottom = (zero_side + depth) if down else (y(0) + 26)
    c.text(c.pad, bottom + 14, "wide: share of the index · " + ("deep" if down else "tall") + ": the move",
           role="muted")
    return c.done(bottom + 22, spec)


def edges(spec):
    """Half the width and half the height drawn. One morning far outside the others is drawn at the edge, not given the
    scale; `beyond` names it for the words beside the drawing."""
    reach = {}
    for k in ("x", "y"):
        sizes = sorted(abs(p[k]) for p in spec["points"])
        reach[k] = max(1.08 * sizes[-2 if sizes[-1] > 1.4 * sizes[-2] else -1], 1.15 * abs(spec["now"][k]), 0.01)
    return reach


def beyond(spec):
    reach = edges(spec)
    return [p for p in spec["points"] if abs(p["x"]) > reach["x"] or abs(p["y"]) > reach["y"]]


def mornings(spec, variant, ident):
    """`points`: day, x, y, flag. `now`: x, y. `names`: the two measures. `corners`: words for the four corners."""
    c = Drawing(variant, ident)
    reach = edges(spec)
    left, right = c.pad, c.width - c.pad
    # each quarter is named outside the drawing, so no name ever lies under a morning
    named = [wrap(words, 12, (right - left) / 2 - 14) for words in spec["corners"]]
    top = 8 + 15 * max(len(named[0]), len(named[1]))
    bottom = top + (300 if variant == "wide" else 280)
    clamp = lambda v, k: max(-reach[k], min(reach[k], v))  # noqa: E731
    x = lambda v: left + 8 + (clamp(v, "x") + reach["x"]) / (2 * reach["x"]) * (right - left - 16)  # noqa: E731
    y = lambda v: bottom - 8 - (clamp(v, "y") + reach["y"]) / (2 * reach["y"]) * (bottom - top - 16)  # noqa: E731
    c.rect(left, top, x(0) - left, y(0) - top, role="surface")
    c.rect(x(0), y(0), right - x(0), bottom - y(0), role="surface")
    c.rect(left, top, right - left, bottom - top, stroke="grid")
    c.line(left, y(0), right, y(0), role="muted")
    c.line(x(0), top, x(0), bottom, role="muted")
    for i, lines in enumerate(named):  # top left, top right, bottom left, bottom right
        for j, text in enumerate(lines):
            c.text(right if i % 2 else left, top - 6 - 15 * (len(lines) - 1 - j) if i < 2 else bottom + 16 + 15 * j,
                   text, role="muted", anchor="end" if i % 2 else "start")
    for p in sorted(spec["points"], key=lambda p: bool(p.get("flag"))):
        if p.get("flag"):
            c.ring(x(p["x"]), y(p["y"]))
        else:
            c.circle(x(p["x"]), y(p["y"]), 4, role="muted", ring="paper")
    c.circle(x(spec["now"]["x"]), y(spec["now"]["y"]), 7.5, role="ink", ring="paper")
    foot = bottom + 8 + 15 * max(len(named[2]), len(named[3]))
    return c.done(c.key(foot, spec) + 8, spec)


def dots(spec, variant, ident):
    """`points`: day, value, flag. `now`: value and words. Every morning on one line, stacked where they would touch."""
    c = Drawing(variant, ident)
    now, r = spec["now"], 4.5
    points = sorted(spec["points"], key=lambda p: abs(p["value"]))
    values = [p["value"] for p in points] + [now["value"], 0]
    left, right = c.pad + 9, c.width - c.pad - 9
    x = lambda v: left + (v - min(values)) / ((max(values) - min(values)) or 1) * (right - left)  # noqa: E731
    up = beeswarm([x(p["value"]) for p in points], r)
    line = 34 + max(max(up) * (2 * r + 1.2) + 2 * r, 18)
    c.centred(x(now["value"]), 13, now["words"], size=13, weight=600)
    c.line(x(now["value"]), 20, x(now["value"]), line, role="ink", width=1.2)
    c.line(c.pad, line, c.width - c.pad, line, role="axis")
    c.line(x(0), line - 4, x(0), line + 8, role="muted")
    for p, level in zip(points, up):
        at = line - r - 1.5 - level * (2 * r + 1.2)
        c.ring(x(p["value"]), at) if p.get("flag") else c.circle(x(p["value"]), at, r - 0.3, role="muted")
    c.circle(x(now["value"]), line - 8.5, 7, role="ink", ring="paper")
    c.centred(x(0), line + 22, "0%", role="muted")
    if x(0) - left > 60:
        c.text(c.pad, line + 22, "← fell", role="muted")
    if right - x(0) > 60:
        c.text(c.width - c.pad, line + 22, "rose →", role="muted", anchor="end")
    return c.done(c.key(line + 32, spec) + 8, spec)


DRAWINGS = dict(strip=strip, steps=steps, columns=columns, mornings=mornings, dots=dots)


def both(kind, spec, ident):
    """The reading-column and the phone drawing; the page's own styles show one of them."""
    return "".join(DRAWINGS[kind](spec, variant, ident) for variant in ("wide", "phone"))
