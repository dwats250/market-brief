"""The page behind one subject: its record, what refuses it, and the page (MI-CHRISTMAS-04, page base).

`subject-detail.v1` is written by the direction that owns the subject and drawn by `_amon_detail.html.j2`. The sections
stand in one fixed order; each states whether it is measured or our estimate, and one figure never holds both.
Explanations are the analyst's or an editor's words; no code fills them in. `amon_replay` writes the page beside its
edition, with the flag `subject_blocks`.

The page holds what was known at its edition and is never drawn again. What came later is a line of the session record
(`addition`), which the publisher puts into its part "added": the frame has the place, the heading and the style of
every later line from the start. The links at its end may change; nothing else does."""

import re
from functools import lru_cache

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup

from . import amon_subject_figures as figures
from . import amon_subjects as subjects
from .amon_subjects import SLUG, day, display, finite, hour, moment, words_in
from .evidence import ET, ROOT

SCHEMA = "subject-detail.v1"
SECTIONS = ("measures", "story", "pull", "width", "compare", "explain", "limits")
FIGURES = (*subjects.FIGURES, "ways", "shares", "columns", "mornings", "dots")
DETAIL_PARTS = ("added",)  # where lines may be added to the published page
AUTHORS = {"analyst": "the analyst’s words, not measured", "editor": "an editor’s words, not measured"}
FEWEST = 40  # mornings, before a page may say how this one compares
OUTCOME = re.compile(r"\b(?:by|at|into) the (?:close|end of the day)\b|\b(?:ended|closed|finished)\b|\bsince turned\b|"
                     r"\bby (?:noon|midday|the afternoon)\b|\blater (?:that|in the|the same) (?:day|session)\b", re.I)
DATED = re.compile(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.? (\d{1,2})\b")
LOOKING_BACK = "The limits were chosen looking back at these mornings, so this count describes them and tests nothing."


def comparison_reasons(figure, session):
    points = figure.get("points")
    keys = ("x", "y") if figure["type"] == "mornings" else ("value",)
    if not isinstance(points, list) or len(points) < FEWEST:
        return [f"fewer than {FEWEST} mornings to compare with"]
    out = []
    if any(not isinstance(p, dict) or day(p.get("day")) is None or not all(finite(p.get(k)) for k in keys)
           for p in points):
        return ["a morning without its date or its figures"]
    if any(p["day"] >= session for p in points):
        out.append("it compares with this morning itself, or with later ones")
    if not isinstance(figure.get("flag_words"), str) or not figure["flag_words"].strip():
        out.append("the mornings pointed at are not named")
    if figure["type"] == "mornings" and (len(figure.get("corners") or ()) != 4 or len(figure.get("names") or ()) != 2
                                         or len(figure["rows"]) != 2):
        out.append("the two measures or the four corners are not named")
    return out


def drawing_reasons(figure, clock, session, estimated):
    out = subjects.figure_reasons(figure, clock, types=FIGURES, estimates=estimated, session=session)
    if out:
        return out
    rows, type_ = figure["rows"], figure["type"]
    if estimated and any(r["basis"] != "estimated" for r in rows):
        out.append("a measured figure in an estimated drawing")
    if type_ in ("mornings", "dots"):
        out += comparison_reasons(figure, session)
    if type_ == "columns":
        rest = figure.get("rest")
        if not estimated:
            out.append("shares of the index are an estimate and must be marked as one")
        if any(not finite(r.get("move")) or not finite(r.get("weight")) or r["weight"] <= 0 for r in rows) \
                or not isinstance(rest, dict) or not finite(rest.get("points")) or not finite(rest.get("weight")) \
                or rest["weight"] <= 0:
            out.append("a column without its width or depth")
        elif len({r["move"] > 0 for r in rows}) > 1 or any(r["move"] == 0 for r in rows):
            out.append("columns on both sides of zero: draw them as rows")
        elif abs(sum(r["weight"] for r in rows) + rest["weight"] - 100) > 1:
            out.append("the columns do not make up the whole index")
    if type_ == "shares" and any(not 0 <= r["value"] <= 100 or r["unit"] != "%" for r in rows):
        out.append("a share outside 0 to 100")
    if type_ == "ways" and any(r.get("draw") not in ("size", "count", "middle", "share") or not r.get("text")
                               for r in rows):
        out.append("a way of measuring without its words or its drawing")
    return out


def section_reasons(section, clock, session):
    if not isinstance(section, dict) or section.get("kind") not in SECTIONS:
        return ["a section of an unknown kind"]
    kind, basis, out = section["kind"], section.get("basis"), []
    if not isinstance(section.get("heading"), str) or not 0 < len(section["heading"]) <= 60:
        out.append("no heading, or one longer than 60 characters")
    drawn = section.get("figures") or []
    if (drawn and basis not in subjects.BASES) or (basis is not None and basis not in subjects.BASES):
        out.append("it does not say whether it is measured or our estimate")
    if basis == "estimated" and not section.get("trust"):
        out.append("an estimate that does not say how far to trust it")
    for figure in drawn:
        out += drawing_reasons(figure, clock, session, basis == "estimated")
    if kind == "compare" and not any(f.get("type") in ("mornings", "dots") for f in drawn if isinstance(f, dict)):
        out.append("a comparison that does not draw every morning")
    if kind == "explain":
        items = section.get("items")
        if section.get("by") not in list(AUTHORS) or not isinstance(items, list) or not items or any(
                not isinstance(i, dict) or not i.get("text") or not i.get("weakens") for i in items):
            out.append("a reading without its author, or without what would weaken it")
        if basis is not None or drawn:
            out.append("a reading is not a measurement")
    elif section.get("items"):
        out.append("readings stand only in their own section")
    if kind == "limits" and not (section.get("text") or section.get("fine")):
        out.append("no limits are stated")
    return [f"{kind}: {reason}" for reason in out]


def texts(node):
    """Every text of the page that a reader could see."""
    if isinstance(node, dict):
        return [t for k, v in node.items() if k not in subjects.PRIVATE for t in texts(v)]
    if isinstance(node, (list, tuple)):
        return [t for v in node for t in texts(v)]
    return [node] if isinstance(node, str) and not (moment(node) or day(node)) else []


def outcome_reasons(page):
    """Figures of a later hour, as far as words can show it: a sentence with a figure that speaks of the close. They
    are added later, each with its hour. And the dek quotes only what the page holds."""
    known = [v for s in page["sections"] for f in s.get("figures") or [] for v in subjects.held(f)]
    out, session = [], day(page["session"])
    for sentence in (s for t in texts({k: v for k, v in page.items() if k != "library"})
                     for s in re.split(r"(?<=[.!?])\s", t)):
        named = {f"{m[:3]} {d}" for m, d in DATED.findall(sentence)} - {session.strftime("%b %-d")}
        if OUTCOME.search(sentence) and re.search(r"\d", sentence) and not named:
            out.append(f"a later figure: {sentence[:60]}")
    if missing := subjects.unheld(page["dek"], known):
        out.append(f"the dek quotes a percentage no row holds: {', '.join(missing)}")
    return out


def validate(page):
    """Every reason not to publish this page; an empty list means it may be drawn. A page is refused whole: the block
    on the Brief then stands without its link. A page that cannot be read or drawn is refused, never raised."""
    try:
        out = page_reasons(page)
        if not out:
            view(page)
        return out
    except Exception as exc:  # noqa: BLE001 - an unreadable page is one absent page, never a lost edition
        return [f"unreadable ({type(exc).__name__})"]


def page_reasons(page):
    if not isinstance(page, dict) or page.get("schema") != SCHEMA:
        return [f"schema is not {SCHEMA}"]
    out = []
    edition = page.get("edition") if isinstance(page.get("edition"), dict) else {}
    clock, as_of, session = moment(edition.get("clock")), moment(page.get("as_of")), page.get("session")
    if clock is None or as_of is None or as_of > clock:
        return ["no clock, or one after its edition's"]
    if day(session) is None or session != clock.astimezone(ET).date().isoformat():
        return ["its session is not its edition's"]
    if not isinstance(page.get("slug"), str) or not SLUG.fullmatch(page["slug"]):
        out.append("no plain slug")
    if not isinstance(page.get("source"), dict) or page["source"].get("rights") != "cleared":
        out.append("rights are not cleared")
    for field, most in dict(title=60, dek=260, sources=200, observed_note=60).items():
        if not isinstance(page.get(field), str) or not 0 < len(page[field].strip()) <= most:
            out.append(f"{field} is missing or longer than {most} characters")
    if page.get("baseline") is not None and (reason := subjects.baseline_reason(page["baseline"], day(session))):
        out.append(reason)
    sections = page.get("sections")
    if not isinstance(sections, list) or not sections:
        return out + ["no sections"]
    for section in sections:
        out += section_reasons(section, clock, session)
    kinds = [s.get("kind") for s in sections if isinstance(s, dict) and s.get("kind") in SECTIONS]
    if kinds != sorted(set(kinds), key=SECTIONS.index):
        out.append("the sections are not in the page's one order")
    if "limits" not in kinds:
        out.append("no limits are stated")
    out += [f"it says “{word}”" for word in words_in(page)]
    out += outcome_reasons(page) if not out else []
    return list(dict.fromkeys(out + subjects.prices(page, counts=page.get("kind") == "release")))


# --- the view --------------------------------------------------------------------------------------------------------

def span_of(points):
    days = sorted(p["day"] for p in points)
    return f"{len(points)} earlier mornings, {short(days[0])} to {short(days[-1])}"


def short(value):
    return day(value).strftime("%b %-d")


def drawing_view(figure, ident, baseline, on):
    type_, rows = figure["type"], figure["rows"]
    if type_ in subjects.FIGURES:
        view = subjects.figure_view(figure, ident, baseline)
        view["horizon"] = None  # the section's own tags name it
        if "svg" in view:  # on a page that lasts, "Today" is the name of its day
            view["svg"] = Markup(view["svg"].replace(">Today<", f">{on}<"))  # noqa: S704 - our own drawing
    elif type_ in ("shares", "ways"):
        view = dict(type=type_, alt=figure["alt"], rows=[
            dict(r, display=f"{r['value']:.0f}%" if type_ == "shares" or r["draw"] == "share"
                 else display(r["value"], r["unit"])) for r in rows])
    else:
        spec = dict(figure, title=figure.get("caption") or rows[0]["label"])
        if type_ == "mornings":
            spec["now"] = dict(x=rows[0]["value"], y=rows[1]["value"])
        elif type_ == "dots":
            now = rows[0]
            spec["now"] = dict(value=now["value"], words=f"this morning {display(now['value'], now['unit'])}")
        view = dict(type=type_, svg=Markup(figures.both(type_, spec, ident)))  # noqa: S704
    return dict(view, caption=figure.get("caption"))


def beyond_words(figure):
    out = figures.beyond(dict(figure, now=dict(x=figure["rows"][0]["value"], y=figure["rows"][1]["value"])))
    return [f"{short(p['day'])} lies beyond the edge: {figure['names'][0]} {display(p['x'], '%')}, "
            f"{figure['names'][1]} {display(p['y'], '%')}." for p in out]


def section_view(section, page):
    kind, drawn = section["kind"], section.get("figures") or []
    rows = [r for f in drawn for r in f["rows"] if f["type"] != "order"]
    horizon, note, fine = None, section.get("note"), list(section.get("fine") or [])
    on = f"{day(page['session']):%A}"
    if kind == "explain":
        note = note or AUTHORS[section["by"]]
    elif kind == "compare":
        figure = next(f for f in drawn if f["type"] in ("mornings", "dots"))
        note = note or f"{span_of(figure['points'])}, at {hour(figure['rows'][0]['at'])}"
        fine += ([" ".join(beyond_words(figure))] if figure["type"] == "mornings" and beyond_words(figure) else [])
        fine.append(LOOKING_BACK)
    elif rows:
        horizon = subjects.horizon_view(rows, page.get("baseline"))
        note = note or horizon["rest"]
        if horizon["kind"] == "day":  # on a page that lasts, "Today" is the name of its day
            horizon["words"] = on
    return dict(kind=kind, heading=section["heading"], basis=section.get("basis"), horizon=horizon, note=note,
                intro=section.get("intro"), text=section.get("text") or [], fine=fine, trust=section.get("trust"),
                items=section.get("items"),
                figures=[drawing_view(f, f"d-{kind}-{i}", page.get("baseline"), on) for i, f in enumerate(drawn)])


def view(page, *, library=None):
    """`library`: `{slug: href}` of the entries that exist when this page is built."""
    entry = page.get("library") or {}
    href = (library or {}).get(entry.get("slug")) if entry.get("exists") is True else None
    return dict(title=page["title"], dek=page["dek"], session=page["session"],
                date=day(page["session"]).strftime("%B %-d, %Y"), edition=hour(page["edition"]["clock"]),
                observed=hour(page["as_of"]), observed_note=page["observed_note"],
                one_number=page.get("one_number"), sources=page["sources"],
                sections=[section_view(s, page) for s in page["sections"]],
                library=dict(href=href, text=entry.get("title") or "the lasting explanation") if href else None)


def base_style():
    """The Brief's own first stylesheet (its palette, both themes, and its elements), read from the Brief's template:
    one copy, so this page cannot drift from it. A rule the production page draws behind a switch is left out; anything
    else that only the Brief's own rendering could settle is refused."""
    found = re.search(r"<style>\n(:root\{.*?)</style>", (ROOT / "templates/brief.html.j2").read_text(), re.S)
    style = re.sub(r"\{% if \w+ %\}(?:(?!\{[{%]).)*\{% endif \+?%\}", "", found[1], flags=re.S) if found else "{{"
    if "{{" in style or "{%" in style:
        raise ValueError("the Brief's first stylesheet is not where this page reads it")
    return Markup(style)  # noqa: S704


@lru_cache(maxsize=1)
def template():
    environment = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    return environment.get_template("_amon_detail.html.j2")


def render(page, *, site_root="../../..", library=None, day=None):
    """The whole page as first published, or None when the record is refused (`validate` says why). `day`: the name and
    the address of the page of its session, `dict(name, href)` as an edition's own end has them; without one the page
    leads back to its edition."""
    if validate(page):
        return None
    return template().render(page=view(page, library=library), base_style=base_style(), site_root=site_root, day=day)


# --- what came later --------------------------------------------------------------------------------------------------



def _last_price(line, symbols):
    """The figures of a session that has ended, or None: an edition whose prices could not be taken has none."""
    rows = {row["symbol"]: row for row in line.get("rows") or []}
    rows = [rows[symbol] for symbol in symbols if symbol in rows]
    if not rows:
        return None
    from .amon_day import _called, clock, signed, words_of
    told = [f"{words_of(_called(row['symbol']))} <b>{signed(row['value'])}</b>" for row in rows]
    start = "At the close " if line.get("closing") else f"{words_of(line['said'])} Last price {clock(rows[0]['at'])}: "
    return f"{start}{', '.join(told)}."


def addition(line, symbols=("SPY",)):
    """One line of the session record as a whole `<article data-line>` for the part "added"; "" when it has nothing to
    say here. A turn of the subject, a word of a person (`said`), or the end of the session: then the last figures of
    `symbols`, which are the index alone or those that the subject is about."""
    from .amon_day import LATER, _stamp, signed, words_of  # that module reads this one's stylesheet
    from .amon_day import moment as clock_of
    if line["kind"] == "seal":
        words = _last_price(line, tuple(symbols))
        ended = line["closing"][:10] if line.get("closing") else line["last_edition"][:10]
    elif line["kind"] == "subject" and line.get("as") == "later":
        value, ended = line["rows"][0]["value"], line["about"][:10]
        words = f"The index had turned {'lower' if value < 0 else 'higher'}: <b>{signed(value)}</b>."
    elif line.get("as") and line.get("said"):
        about = line["about"] if isinstance(line["about"], str) else line["about"][0]
        words, ended = words_of(line["said"]), about[:10]
    else:
        raise ValueError(f"no words for a line of the kind {line['kind']}")
    if words is None:
        return ""
    when = f"{LATER.get(line.get('as'), 'Later')} · {clock_of(moment(line['known_at']), ended)}"
    return (f'<article data-line="{line["id"]}" class="sda-line"><p class="sda-when">{_stamp(line, when)}</p>'
            f"<p>{words}</p></article>")
