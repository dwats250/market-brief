"""Compact explanatory figures for the reading desk (AH-BRIEF-04).

The visual-first rule (docs/AMON_DESIGN_SYSTEM.md, "Explanatory figures"): when a concept depends on relative
magnitude, change, spread, distribution or mechanism, a compact figure carries it and the prose explains it. These
components draw such figures as plain SVG from numbers the page already states; they never fetch, infer or round
anything the text does not. Each figure is drawn twice, once for the reading column (`wide`) and once for a phone
(`phone`), because one drawing scaled to both either shrinks its labels on a phone or inflates them on a desktop.
The wide drawing is shown from 700px, where it has its full width; the phone drawing below that
(amon-foundation.css).

Components:
- `interval`: point estimates with intervals on one scale (the MI-235 comparison).
- `gap`: two values on one scale and the distance between them.
- `bars`: magnitudes from a common zero, optionally split into parts (a decomposition).
- `dot_strip`: a distribution of points on one line, stacked so no point hides another.

Layout uses an estimate of text width only to choose between placements; the browser geometry check
(experiments/amon-hen/geometry.cjs) measures the drawn labels and fails on any collision or clipping.
"""

import re
from html import escape, unescape
from math import hypot

SANS = 'font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif'
WIDTHS = {"wide": 560, "phone": 310, "letter": 340}  # letter: a Second Read card is wider than a Research inset
PAD = 16
# page tokens: the figure follows the page's palette (and the Brief's light theme) through CSS custom properties
PAGE = {"ink": "var(--ink)", "muted": "var(--muted)", "axis": "var(--line)", "grid": "var(--rule)",
        "a": "var(--frost)", "b": "var(--amber)", "c": "var(--teal)", "neg": "var(--negative)",
        "surface": "var(--surface)", "paper": "var(--paper)"}


def text_width(text, size, weight=400):
    """An estimate of a sans label's advance in px (Inter-like metrics), for choosing placements only."""
    wide = sum(1 for ch in text if ch.isupper() or ch in "%MW—→←")
    narrow = sum(1 for ch in text if ch in " .,:;·'|ilj()1−-")
    rest = len(text) - wide - narrow
    return size * (0.72 * wide + 0.30 * narrow + 0.56 * rest) * (1.06 if weight >= 600 else 1.0)


def wrap(text, size, width):
    """Greedy word wrap against the width estimate."""
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and text_width(trial, size) > width:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + ([line] if line else [])


class Canvas:
    def __init__(self, width, palette):
        self.width, self.palette, self.parts = width, palette, []
        # a Second Read figure sits in the text column and starts on its edge, as the frozen originals do
        self.pad = 4 if width == WIDTHS["letter"] else PAD

    def colour(self, role):
        return self.palette.get(role, role)

    def text(self, x, y, body, *, size=12, role="ink", weight=400, anchor="start", cls=None):
        attrs = f' class="{cls}"' if cls else ""
        self.parts.append(f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size}"{attrs} font-weight="{weight}" '
                          f'text-anchor="{anchor}" style="fill:{self.colour(role)}">{escape(body)}</text>')

    def line(self, x1, y1, x2, y2, *, role="axis", width=1, dash=None, cap="butt"):
        extra = f' stroke-dasharray="{dash}"' if dash else ""
        self.parts.append(f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke-width="{width}"'
                          f'{extra} stroke-linecap="{cap}" style="stroke:{self.colour(role)}"/>')

    def rect(self, x, y, w, h, *, role="a", rx=0, stroke=None):
        paint = f"fill:none;stroke:{self.colour(stroke)}" if stroke else f"fill:{self.colour(role)}"
        self.parts.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{max(w, 0):.1f}" height="{h:.1f}" rx="{rx}" '
                          f'style="{paint}"/>')

    def circle(self, x, y, r, *, role="b", ring=None):
        stroke = f";stroke:{self.colour(ring)};stroke-width:2" if ring else ""
        self.parts.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r}" style="fill:{self.colour(role)}{stroke}"/>')

    def path(self, d, *, role="b"):
        self.parts.append(f'<path d="{d}" style="fill:{self.colour(role)}"/>')

    def svg(self, height, title, desc, cls, ident):
        return (f'<svg class="{cls}" viewBox="0 0 {self.width} {height:.0f}" width="100%" role="img" '
                f'aria-labelledby="{ident}-t {ident}-d" style="max-width:{round(self.width * 1.12)}px;{SANS}">'
                f'<title id="{ident}-t">{escape(title)}</title><desc id="{ident}-d">'
                f'{escape(desc)}</desc>{"".join(self.parts)}</svg>')


def _scale(lo, hi, left, right):
    return lambda v: left + (v - lo) / (hi - lo) * (right - left)


def _ticks(scale):
    lo, hi, step = scale["min"], scale["max"], scale["step"]
    count = round((hi - lo) / step)
    return [round(lo + i * step, 10) for i in range(count + 1)]


def signed(value, digits):
    text = f"{abs(value):.{digits}f}"
    return ("+" if value > 0 else "−" if value < 0 else "") + text


def _axis(c, x, y, scale, *, digits, label_signed=True):
    c.line(c.pad, y, c.width - c.pad, y, role="axis", width=1.2)
    for t in _ticks(scale):
        c.line(x(t), y, x(t), y + 4, role="muted")
        c.text(x(t), y + 17, "0" if t == 0 and label_signed else signed(t, digits) if label_signed
               else f"{t:.{digits}f}", size=12, role="muted",
               anchor="middle")
    return y + 24


def _notes(c, y, notes, size=12, role="muted"):
    for note in notes or ():
        for line in wrap(note, size, c.width - 2 * c.pad):
            y += size + 5
            c.text(c.pad, y, line, size=size, role=role)
    return y


def _directions(c, y, directions):
    if not directions:
        return y
    left, right = directions
    if text_width(left, 12) + text_width(right, 12) + 24 <= c.width - 2 * c.pad:
        c.text(c.pad, y + 15, left, size=12, role="muted")
        c.text(c.width - c.pad, y + 15, right, size=12, role="muted", anchor="end")
        return y + 20
    c.text(c.pad, y + 15, left, size=12, role="muted")
    c.text(c.width - c.pad, y + 32, right, size=12, role="muted", anchor="end")
    return y + 37


def _badge(c, y, badge):
    if not badge:
        return y
    w = text_width(badge["text"], 12, 700) + 18
    c.rect(c.pad, y, w, 22, stroke=badge.get("role", "b"))
    c.text(c.pad + 9, y + 15.5, badge["text"], size=12, weight=700, role=badge.get("role", "b"))
    return y + 34


def interval(spec, *, variant="wide", palette=PAGE, ident="fig"):
    """Point estimates with their intervals on one scale. Zero, when it is a reference, is a dashed mark behind each
    interval (never through a label) and is named once in a key under the axis."""
    c = Canvas(WIDTHS[variant], palette)
    scale, digits = spec["scale"], spec.get("digits", 3)
    x = _scale(scale["min"], scale["max"], c.pad + 14, c.width - c.pad - 14)
    zero = spec.get("zero_label") is not None
    y = _badge(c, 6, spec.get("badge"))
    single = len(spec["rows"]) == 1
    for row in spec["rows"]:
        if row.get("label"):
            for line in wrap(row["label"], 12.5, c.width - 2 * c.pad):
                c.text(c.pad, y + 13, line, size=12.5, weight=600, role="ink")
                y += 18
            y += 4
        px, lo, hi = x(row["point"]), x(row["low"]), x(row["high"])
        size = 19 if single else 15
        c.text(px, y + size, signed(row["point"], digits), size=size, weight=700, role=row.get("point_role", "b"),
               anchor="middle")
        y += size + 8
        bar = y + 10
        role = row.get("role", "a")
        if zero:
            c.line(x(0), bar - 13, x(0), bar + 13, role="ink", width=1.5, dash="4 3")
        c.line(lo, bar, hi, bar, role=role, width=5)
        for end in (lo, hi):
            c.line(end, bar - 9, end, bar + 9, role=role, width=3)
        c.circle(px, bar, 9 if single else 7, role=row.get("point_role", "b"), ring="paper")
        y = bar + 16
        low_t, high_t = signed(row["low"], digits), signed(row["high"], digits)
        lw, hw = text_width(low_t, 12.5, 600), text_width(high_t, 12.5, 600)
        lx = max(c.pad + lw / 2, min(lo, c.width - c.pad - lw / 2))
        hx = max(c.pad + hw / 2, min(hi, c.width - c.pad - hw / 2))
        if hx - hw / 2 < lx + lw / 2 + 8:  # a narrow interval: the two ends sit apart, outward from the caps
            lx, hx = lo - lw / 2 - 2, hi + hw / 2 + 2
        c.text(lx, y + 13, low_t, size=12.5, weight=600, role=role, anchor="middle")
        c.text(hx, y + 13, high_t, size=12.5, weight=600, role=role, anchor="middle")
        y += 18
        if row.get("interval_label"):
            mid, width = (lo + hi) / 2, text_width(row["interval_label"], 12)
            room = (hx - hw / 2) - (lx + lw / 2)
            if room >= 1.15 * width + 20:
                c.text((lx + lw / 2 + hx - hw / 2) / 2, y - 5, row["interval_label"], size=12, role="muted",
                       anchor="middle")
            else:
                c.text(max(c.pad + width / 2, min(mid, c.width - c.pad - width / 2)), y + 9, row["interval_label"],
                       size=12, role="muted", anchor="middle")
                y += 16
        y += 12
    y = _axis(c, x, y + 2, scale, digits=1)
    y = _directions(c, y, spec.get("directions"))
    if zero:
        c.line(c.pad, y + 12, c.pad + 18, y + 12, role="ink", width=1.5, dash="4 3")
        c.text(c.pad + 26, y + 16, spec["zero_label"], size=12, weight=600, role="ink")
        y += 22
    y = _notes(c, y, spec.get("notes"), role=spec.get("note_role", "muted"))
    return c.svg(y + 8, spec["title"], spec["desc"], f"fx fx-{variant}", f"{ident}-{variant}")


def gap(spec, *, variant="wide", palette=PAGE, ident="fig"):
    """Two values on one scale and the distance between them, labelled once."""
    c = Canvas(WIDTHS[variant], palette)
    scale, digits = spec["scale"], spec.get("digits", 3)
    x = _scale(scale["min"], scale["max"], c.pad + 14, c.width - c.pad - 14)
    (a, b) = spec["points"]
    ax, bx = x(a["value"]), x(b["value"])
    y = 8
    # names and values stacked above each point; the left point's text ends at its point, the right one's starts there
    for p, px, anchor in ((a, ax, "end") if ax < bx else (a, ax, "start"), (b, bx, "start") if ax < bx else
                          (b, bx, "end")):
        tx = px + (6 if anchor == "start" else -6)
        width = max(text_width(p["label"], 12.5, 600), text_width(f'{p["value"]:.{digits}f}', 16, 700))
        if anchor == "end" and tx - width < c.pad:
            tx, anchor = c.pad, "start"
        if anchor == "start" and tx + width > c.width - c.pad:
            tx, anchor = c.width - c.pad, "end"
        p["_t"] = (tx, anchor)
    for p in (a, b):
        tx, anchor = p["_t"]
        c.text(tx, y + 13, p["label"], size=12.5, weight=600, role=p.get("role", "a"), anchor=anchor)
        c.text(tx, y + 33, f'{p["value"]:.{digits}f}', size=16, weight=700, role=p.get("role", "a"), anchor=anchor)
    y += 48
    line_y = y + 8
    c.line(c.pad, line_y, c.width - c.pad, line_y, role="grid", width=1)
    for p, px in ((a, ax), (b, bx)):
        c.line(px, 12, px, line_y - 7, role=p.get("role", "a"), width=1)
        c.circle(px, line_y, 7, role=p.get("role", "a"), ring="paper")
    y = line_y + 16
    lo, hi = sorted((ax, bx))
    c.line(lo, y, hi, y, role="ink", width=1.2)
    for end in (lo, hi):
        c.line(end, y - 5, end, y + 5, role="ink", width=1.2)
    label = spec["gap_label"]
    c.text(max(c.pad + text_width(label, 12.5, 600) / 2, min((lo + hi) / 2, c.width - c.pad - text_width(label, 12.5,
                                                                                                         600) / 2)),
           y + 20, label, size=12.5, weight=600, role="ink", anchor="middle")
    y += 30
    y = _axis(c, x, y + 8, scale, digits=1, label_signed=False)
    y = _notes(c, y, spec.get("notes"))
    return c.svg(y + 8, spec["title"], spec["desc"], f"fx fx-{variant}", f"{ident}-{variant}")


def bars(spec, *, variant="wide", palette=PAGE, ident="fig"):
    """Magnitudes from a common zero, each labelled with its own figure; a bar may be split into named parts."""
    c = Canvas(WIDTHS[variant], palette)
    top = spec["max"]
    left, right = c.pad, c.width - c.pad
    x = _scale(0, top, left, right)
    y = 6
    for row in spec["rows"]:
        label, value = row["label"], row["display"]
        lw, vw = text_width(label, 12.5, 600), text_width(value, 14, 700)
        if lw + vw + 14 <= c.width - 2 * c.pad:
            c.text(c.pad, y + 13, label, size=12.5, weight=600, role="ink")
            c.text(c.width - c.pad, y + 13, value, size=14, weight=700, role=row.get("role", "a"), anchor="end")
            y += 20
        else:
            for line in wrap(label, 12.5, c.width - 2 * c.pad):
                c.text(c.pad, y + 13, line, size=12.5, weight=600, role="ink")
                y += 18
            c.text(c.pad, y + 14, value, size=14, weight=700, role=row.get("role", "a"))
            y += 21
        parts = row.get("parts") or [dict(value=row["value"], role=row.get("role", "a"))]
        at = 0.0
        for part in parts:
            c.rect(x(at), y, x(at + part["value"]) - x(at) - (1 if len(parts) > 1 else 0), 14,
                   role=part.get("role", "a"), rx=2)
            at += part["value"]
        y += 14
        if len(parts) > 1:
            # part names on one line when they fit with room to spare, else one line each under its own part
            needed = sum(1.15 * text_width(p["label"], 12) for p in parts) + 16 * (len(parts) - 1)
            together = needed <= c.width - 2 * c.pad
            y += 4
            at = 0.0
            for i, part in enumerate(parts):
                start, end = x(at), x(at + part["value"])
                if together:
                    anchor = "start" if i == 0 else "end" if i == len(parts) - 1 else "middle"
                    tx = start if i == 0 else end if i == len(parts) - 1 else (start + end) / 2
                else:
                    fits = start + 1.15 * text_width(part["label"], 12) <= c.width - c.pad
                    anchor, tx = ("start", start) if fits else ("end", end)
                c.text(tx, y + 13, part["label"], size=12, role=part.get("label_role", "muted"), anchor=anchor)
                at += part["value"]
                if not together and i < len(parts) - 1:
                    y += 17
            y += 16
        y += 14
    y = _notes(c, y - 6, spec.get("notes"), role="ink")
    return c.svg(y + 8, spec["title"], spec["desc"], f"fx fx-{variant}", f"{ident}-{variant}")


def beeswarm(xs, r, gap=1.2):
    """Rows (0 = on the line) for points at xs so that no two discs overlap; x is never moved."""
    placed, rows = [], []
    for x in xs:
        row = 0
        while any(abs(x - px) < 2 * r + gap and pr == row for px, pr in placed) or any(
                hypot(x - px, (row - pr) * (2 * r + gap)) < 2 * r + gap for px, pr in placed):
            row += 1
        placed.append((x, row))
        rows.append(row)
    return rows


def dot_strip(spec, *, variant="wide", palette=PAGE, ident="fig"):
    """A distribution on one line: points stacked upward where they would touch; markers for summary values."""
    c = Canvas(WIDTHS[variant], palette)
    lo, hi = spec["domain"]
    x = _scale(lo, hi, c.pad + 8, c.width - c.pad - 8)
    r = spec.get("r", 4.4)
    y = 6
    for line in spec.get("heading_lines", ()):
        c.text(c.pad, y + 13, line, size=13, weight=700, role="ink")
        y += 19
    markers = spec.get("markers", [])
    # marker labels on their own rows, top to bottom, each anchored away from the other marker
    label_rows = []
    for m in markers:
        y += 18
        mx = x(m["value"])
        width = text_width(m["label"], 12, 700)
        anchor = m.get("anchor", "start")
        tx = mx + 4 if anchor == "start" else mx - 4
        if anchor == "start" and tx + width > c.width - c.pad:
            anchor, tx = "end", mx - 4
        if anchor == "end" and tx - width < c.pad:
            anchor, tx = "start", mx + 4
        c.text(tx, y, m["label"], size=12, weight=700, role=m["role"], anchor=anchor)
        label_rows.append(y)
    xs = [x(p["value"]) for p in spec["points"]]
    rows = beeswarm(xs, r)
    stack = max(rows) + 1
    line_y = y + 14 + stack * (2 * r + 1.2) + 4
    zero = x(spec.get("zero", 0))
    c.line(zero, label_rows[0] - 10 if label_rows else y, zero, line_y + 6, role="muted", dash="4 3")
    c.line(c.pad, line_y, c.width - c.pad, line_y, role="axis", width=1.2)
    for m, ly in zip(markers, label_rows):
        mx = x(m["value"])
        if m.get("shape") == "diamond":
            top = ly + 10
            c.path(f"M{mx:.1f},{top:.1f} L{mx + 7:.1f},{top + 7:.1f} L{mx:.1f},{top + 14:.1f} "
                   f"L{mx - 7:.1f},{top + 7:.1f} Z", role=m["role"])
            c.line(mx, top + 14, mx, line_y, role=m["role"], width=1.5)
        else:
            c.line(mx, ly + 4, mx, line_y, role=m["role"], width=2)
    for p, px, row in zip(spec["points"], xs, rows):
        c.circle(px, line_y - r - 1.5 - row * (2 * r + 1.2), r, role=p["role"])
    y = line_y + 18
    c.text(zero, y, spec["zero_label"], size=12, role="ink", anchor="middle")
    left, right = spec["directions"]
    zw = text_width(spec["zero_label"], 12) / 2
    zw *= 1.15
    if (c.pad + 1.15 * text_width(left, 12) + 16 < zero - zw
            and zero + zw + 16 + 1.15 * text_width(right, 12) < c.width - c.pad):
        c.text(c.pad, y, left, size=12, role="muted")
        c.text(c.width - c.pad, y, right, size=12, role="muted", anchor="end")
    else:
        y += 17
        c.text(c.pad, y, left, size=12, role="muted")
        c.text(c.width - c.pad, y, right, size=12, role="muted", anchor="end")
    y += 4
    y = _notes(c, y, spec.get("notes"), size=12, role="ink")
    return c.svg(y + 8, spec["title"], spec["desc"], f"fx fx-{variant}", f"{ident}-{variant}")


COMPONENTS = {"interval": interval, "gap": gap, "bars": bars, "dot_strip": dot_strip}


def both(spec, ident, palette=PAGE):
    """The wide and phone drawings of one figure; CSS shows one (`.fx-wide` / `.fx-phone`)."""
    draw = COMPONENTS[spec["component"]]
    return "".join(draw(spec, variant=v, palette=palette, ident=ident) for v in ("wide", "phone"))


def numbers_in(spec):
    """Every figure a drawing prints as a number (for the test that a figure states nothing its text does not)."""
    found = []
    if spec["component"] == "interval":
        for row in spec["rows"]:
            found += [row["point"], row["low"], row["high"]]
    elif spec["component"] == "gap":
        found += [p["value"] for p in spec["points"]]
    elif spec["component"] == "bars":
        found += [row["display"] for row in spec["rows"]]
    return found


# -- phone compositions of frozen Second Read figures -------------------------------------------------------------
# An issue's figures are part of its frozen record. On a phone some crowd: Issue 000's dot plot drew nine discs over
# each other inside 25px. A phone composition redraws the same figure with these components from the original SVG's
# own numbers and coordinates (positions stay linear; nothing is added, dropped or reworded) and the page shows it
# only on a phone. Each parser asserts the structure it expects, so a different original fails the build instead of
# being redrawn wrong.

LETTER = {"ink": "#ECEFF4", "muted": "#A7B2C6", "axis": "#8A96AD", "grid": "#5B677F", "paper": "#2E3440",
          "a": "#88C0D0", "b": "#EBCB8B"}

_ATTR = r'(\w[\w-]*)="([^"]*)"'


def _elements(svg, tag):
    found = []
    for m in re.finditer(rf"<{tag}\b([^>]*?)(/>|>(.*?)</{tag}>)", svg, re.S):
        attrs = dict(re.findall(_ATTR, m.group(1)))
        if m.group(3) is not None:
            body = re.sub(r"<[^>]+>", "", m.group(3) or "")
            attrs["_text"] = unescape(body).replace("\xa0", " ").strip()
        found.append(attrs)
    return found


def _number(text):
    return float(text.replace("−", "-").replace("+", ""))


def _concept_dot_strip(svg):
    texts, circles, lines = _elements(svg, "text"), _elements(svg, "circle"), _elements(svg, "line")
    paths = _elements(svg, "path")
    assert len(circles) >= 3 and len(paths) == 1, "dot plot: expected discs and one mean diamond"
    heading = texts[0]
    axis_y = next(float(ln["y1"]) for ln in lines if ln["y1"] == ln["y2"])
    zero_line = next(ln for ln in lines if ln.get("stroke-dasharray"))
    zero_x = float(zero_line["x1"])
    under = [t for t in texts if float(t["y"]) > axis_y and float(t["y"]) < axis_y + 30]
    zero_label = next(t for t in under if t.get("text-anchor") == "middle")
    left = next(t for t in under if t is not zero_label and t.get("text-anchor", "start") == "start")
    right = next(t for t in under if t.get("text-anchor") == "end")
    notes = [t["_text"] for t in texts if float(t["y"]) > axis_y + 30]
    disc_fills = {c["fill"] for c in circles}
    labels = [t for t in texts if t.get("fill") in disc_fills and float(t["y"]) < axis_y]
    median_line = next(ln for ln in lines if ln.get("stroke") in disc_fills and ln["x1"] == ln["x2"])
    mean_x = float(paths[0]["d"].split()[0][1:].split(",")[0])
    markers = []
    for t in sorted(labels, key=lambda t: float(t["y"])):
        is_median = t["fill"] == median_line["stroke"]
        markers.append(dict(label=t["_text"], value=float(median_line["x1"]) if is_median else mean_x,
                            role=t["fill"], anchor=t.get("text-anchor", "start"),
                            shape=None if is_median else "diamond"))
    xs = [float(c["cx"]) for c in circles] + [m["value"] for m in markers] + [zero_x]
    span = max(xs) - min(xs)
    return dict(component="dot_strip", title="", desc="", heading_lines=[heading["_text"]],
                domain=(min(xs) - 0.12 * span, max(xs) + 0.12 * span), zero=zero_x, zero_label=zero_label["_text"],
                directions=(left["_text"], right["_text"]), markers=markers, r=float(circles[0]["r"]),
                points=[dict(value=float(c["cx"]), role=c["fill"]) for c in sorted(circles, key=lambda c:
                                                                                      float(c["cx"]))],
                notes=[" ".join(notes)] if notes else [])


def _hero_interval(svg):
    texts, circles, lines, rects = (_elements(svg, k) for k in ("text", "circle", "line", "rect"))
    assert len(circles) == 1 and len(rects) == 1, "interval: expected one estimate and one badge"
    axis_y = next(float(ln["y1"]) for ln in lines if ln["y1"] == ln["y2"] and ln.get("stroke-width") == "1.2")
    ticks = [t for t in texts if abs(float(t["y"]) - (axis_y + 18)) < 1]
    values = [_number(t["_text"]) for t in ticks]
    xs = [float(t["x"]) for t in ticks]
    per = (xs[-1] - xs[0]) / (values[-1] - values[0])

    def value(px):
        return values[0] + (float(px) - xs[0]) / per

    bar = next(ln for ln in lines if ln["y1"] == ln["y2"] and ln.get("stroke-width") == "5")
    point = next(t for t in texts if t.get("font-size") == "20")
    ends = sorted((t for t in texts if t.get("fill") == bar["stroke"]), key=lambda t: float(t["x"]))
    spec_point, low, high = _number(point["_text"]), _number(ends[0]["_text"]), _number(ends[1]["_text"])
    # faithfulness: the printed numbers are the drawn positions
    for printed, drawn in ((spec_point, circles[0]["cx"]), (low, bar["x1"]), (high, bar["x2"])):
        assert abs(value(drawn) - printed) < 0.002, f"interval: {printed} is not where it is drawn"
    zero_x = next(float(ln["x1"]) for ln in lines if ln.get("stroke-dasharray"))
    zero_label = next(t for t in texts if abs(float(t["x"]) - zero_x - 6) < 0.6)
    middle = [t for t in texts if t["y"] == ends[0]["y"] and t not in ends]
    below = sorted((t for t in texts if float(t["y"]) > axis_y + 20), key=lambda t: float(t["y"]))
    directions = [t for t in below if t["y"] == below[0]["y"]]
    notes = [t["_text"] for t in below if t["y"] != below[0]["y"]]
    step = round(values[1] - values[0], 6)
    return dict(component="interval", title="", desc="", digits=3,
                badge=dict(text=texts[0]["_text"], role=rects[0]["stroke"]), zero_label=zero_label["_text"],
                scale=dict(min=values[0], max=values[-1], step=step),
                rows=[dict(point=spec_point, low=low, high=high, role=bar["stroke"], point_role=circles[0]["fill"],
                           interval_label=middle[0]["_text"] if middle else None)],
                directions=tuple(t["_text"] for t in sorted(directions, key=lambda t: float(t["x"]))),
                notes=notes, note_role="ink")


PHONE = {"dot_strip": _concept_dot_strip, "interval": _hero_interval}


def phone_composition(kind, figure_markup, ident):
    """The phone drawing of one frozen figure, from its original SVG; title and description stay the original's."""
    svg = re.search(r"<svg\b.*?</svg>", figure_markup, re.S).group(0)
    spec = PHONE[kind](svg)
    title = _elements(svg, "title")[0]["_text"] if "<title" in svg else ""
    desc = _elements(svg, "desc")[0]["_text"] if "<desc" in svg else ""
    spec.update(title=title, desc=desc)
    return COMPONENTS[spec["component"]](spec, variant="letter", palette=LETTER, ident=ident).replace(
        'class="fx fx-letter"', 'class="fx fx-phone"')
