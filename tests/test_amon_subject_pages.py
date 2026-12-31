"""The block and the detail page as drawn (MI-CHRISTMAS-04, page base; nothing here is wired to a page).

The 13 real records are the fixture described in test_amon_subjects.py. The detail page below is invented."""

import copy
import re
from datetime import date, timedelta
from html.parser import HTMLParser

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape
from test_amon_subjects import AT, CLOCK, DAYS, clock_of, made, rate, real, row

from market_brief import amon_subject_detail as D
from market_brief import amon_subjects as S
from market_brief.evidence import ROOT

LATER = "2026-12-10T21:05:00+00:00"
NEW = ("_amon_subjects.html.j2", "_amon_detail.html.j2", "_amon_brief_subjects.css")


def draw(records, clock, **kwargs):
    composed = S.compose(S.select(records, clock=clock), clock=clock, **kwargs)
    environment = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    return environment.from_string('{% import "_amon_subjects.html.j2" as s %}{{ s.jump(c) }}|{{ s.followed(c) }}|'
                                   "{{ s.blocks(c) }}").render(c=composed)


class Page(HTMLParser):
    """Ids, anchors, headings, and every picture with its text alternative; it also checks that tags are closed."""
    VOID = {"meta", "br", "link", "img", "input", "hr"}

    def __init__(self, text):
        super().__init__()
        self.open, self.ids, self.hrefs, self.heads, self.pictures = [], [], [], [], []
        self.feed(text)
        assert not self.open

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.ids += [a["id"]] if "id" in a else []
        self.hrefs += [a["href"]] if tag == "a" else []
        self.heads += [tag] if re.fullmatch("h[1-6]", tag) else []
        if a.get("role") == "img":
            self.pictures.append(a.get("aria-label") or a.get("aria-labelledby"))
        elif tag == "svg":
            assert a.get("aria-hidden") == "true"
        if tag not in self.VOID:
            self.open.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.ids += [dict(attrs)["id"]] if "id" in dict(attrs) else []

    def handle_endtag(self, tag):
        assert self.open.pop() == tag


# --- the block -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("day", DAYS)
def test_every_real_record_is_drawn_with_its_own_words_and_a_text_alternative(day):
    record = real(day)
    text = draw([record], clock_of(day))
    page = Page(text)
    assert page.pictures and all(page.pictures)
    assert text.count("<aside") == 1 and page.heads == ["h2"]
    for words in (record["title"], record["sentence"], record["limit"]):
        assert str(S.Markup.escape(words)) in text
    assert len(page.ids) == len(set(page.ids))


def test_the_estimate_stands_apart_from_the_measured_drawing():
    day = next(d for d in DAYS if DAYS[d]["record"].get("estimate"))
    text = draw([real(day)], clock_of(day))
    note = re.search(r'<p class="est-note"><span class="basis-tag est">Our estimate</span> .*?</p>', text)
    assert note and "≈" not in text[:note.start()] and text.rindex("</figure>") < note.start()


def test_nothing_to_draw_writes_nothing():
    assert draw([], CLOCK) == draw([dict(made(), sentence="It costs $100.")], CLOCK) == "||"


def test_two_independent_developments_are_named_above_the_take_and_the_names_lead_to_them():
    clock = "2026-12-11T15:02:00+00:00"
    oil = made("oil", as_of="2026-12-11T15:00:00+00:00", instrument="USO", baseline="2026-12-10 close",
               rows=[row("Oil fund", -7.35, at="2026-12-11T15:00:00+00:00")])
    jump, _, blocks = draw([oil, rate()], clock).split("|")
    assert Page(jump).hrefs == [f"#{i}" for i in Page(blocks).ids if f"#{i}" in Page(jump).hrefs]
    assert len(Page(jump).hrefs) == 2 and Page(blocks).heads == ["h2", "h3", "h3"]
    assert "not today’s trading" in blocks


def test_an_ordinary_day_has_no_line_above_the_take():
    assert draw([made()], CLOCK).startswith("||<aside")


def test_a_later_page_draws_one_line_and_no_block():
    day = "2026-11-19"
    text = draw([real(day, followed=DAYS[day]["now"])], f"{day}T21:06:00+00:00")
    _, followed, blocks = text.split("|")
    assert blocks == "" and followed.count("<p ") == 1 and 'class="turned"' in followed
    assert S.Markup.escape(DAYS[day]["now"]["sentence"]) in followed


def test_a_link_is_drawn_only_to_a_page_that_exists():
    href = {"detail": {"energy-2026-12-10": "energy-2026-12-10/index.html"}, "library": {"cost": "../../cost.html"}}
    assert "<a " not in draw([made()], CLOCK, hrefs=href)
    there = made(detail=dict(slug="energy-2026-12-10", exists=True),
                 library=dict(slug="cost", exists=True, title="Cost"))
    assert Page(draw([there], CLOCK, hrefs=href).split("|")[2]).hrefs == ["energy-2026-12-10/index.html",
                                                                          "../../cost.html"]
    assert "<a " not in draw([there], CLOCK)


def test_words_of_a_record_are_text_and_never_markup():
    text = draw([made(title="<b>x</b>", sentence="<script>x</script> moved.")], CLOCK)
    assert "<script" not in text and "<b>x" not in text


# --- the detail page -------------------------------------------------------------------------------------------------

def points(n=40, last="2026-12-09", **more):
    end = date.fromisoformat(last)
    return [dict(day=(end - timedelta(days=i)).isoformat(), x=(i % 7 - 3) / 3, y=(i % 5 - 2) / 3, value=(i % 9 - 4) / 2,
                 flag=i % 8 == 0, **more) for i in range(n)]


def section(kind, **more):
    return dict(dict(kind=kind, heading=f"About {kind}", basis="measured"), **more)


def detail(**changes):
    estimated = [row("Nvidia", -0.26, unit="points", basis="estimated", move=-3.2, weight=8.0)]
    pair = [row("the index", -0.47), row("the average company", -1.21)]
    page = dict(
        schema=D.SCHEMA, slug="energy-2026-12-10", kind="intraday", session="2026-12-10", as_of=AT,
        baseline="2026-12-09 close", edition=dict(clock=CLOCK), source=dict(id="invented", rights="cleared"),
        title="Energy fell", dek="An invented page.", observed_note="500 of 503 stocks", sources="Invented figures.",
        library=dict(slug="cost", title="Cost", exists=True),
        sections=[
            section("measures", figures=[dict(type="ways", alt="Three ways", rows=[
                row("Weighed by size", -0.47, draw="size", text="Large companies count most."),
                row("Up or not", 10.0, draw="share", text="The share above the close.")])]),
            section("pull", basis="estimated", trust="Weights are ours.", figures=[
                dict(type="columns", alt="Nvidia down 0.26 points", rows=estimated,
                     rest=dict(points=-0.2, weight=92.0))]),
            section("width", figures=[dict(type="shares", alt="Energy 5 percent", rows=[row("Energy", 5.0)])]),
            section("compare", figures=[dict(
                type="mornings", alt="Index down 0.47 percent; average company down 1.21 percent", rows=pair,
                points=points(), flag_words="opposite ways", names=["the index", "the average company"],
                corners=["index down", "both up", "both down", "index up"])]),
            section("explain", basis=None, by="editor", items=[dict(text="A reading.", weakens="A later turn.")]),
            section("limits", basis=None, fine=["One reading."])])
    return {**page, **changes}


def part(page, kind):
    return next(s for s in page["sections"] if s["kind"] == kind)


def test_the_page_is_whole_and_says_which_section_is_measured_and_which_is_ours():
    assert D.validate(detail()) == []
    text = D.render(detail(), library={"cost": "../../../cost.html"})
    page = Page(text[text.index("<html"):])
    assert page.heads.count("h1") == 1 and page.heads[0] == "h1" and len(page.ids) == len(set(page.ids))
    assert all(h[1:] in page.ids for h in page.hrefs if h.startswith("#"))
    assert "../index.html" in page.hrefs and "../../../cost.html" in page.hrefs
    assert all(page.pictures)
    order = [text.index(f'<section id="{k}">') for k in D.SECTIONS if k != "story"]
    assert order == sorted(order)
    pull = text[text.index('<section id="pull">'):text.index('<section id="width">')]
    assert "Our estimate" in pull and "Measured" not in pull and "How far to trust this" in pull
    assert text.count("Our estimate") == 1


def test_the_publisher_and_its_scan_would_take_the_page():
    text = D.render(detail())
    for refused in ("Review replay", "data-live=", 'class="synopsis"', 'class="fine session-handoff"', "/home/"):
        assert refused not in text
    assert "cost.html" not in text  # the library entry does not exist where this page is built


# --- the page grows ---------------------------------------------------------------------------------------------------

WEDNESDAY = dict(name="Wednesday", href="sessions/2027-02-10/index.html")


def marks(page):
    return set(re.findall(r'data-now="[a-z]+"|data-part="[a-z]+"|data-end="[a-z]+"|data-near(?=[ >])', page))


def test_the_form():
    """What stands on it at first never moves; what comes later has its place, which the publisher fills."""
    page = D.render(detail())
    assert marks(page) == {'data-now="links"', 'data-part="added"', 'data-end="added"', "data-near"}
    assert D.DETAIL_PARTS == ("added",) and "What followed" not in page and "data-line" not in page
    # As approved: what came later stands before the limits, and the way to the lasting explanation is the last word.
    order = [page.index(words) for words in ('id="explain"', 'data-part="added"', 'id="limits"', 'data-now="links"',
                                             "<nav data-near")]
    assert order == sorted(order)


def test_nothing_above_was_changed_stands_with_the_first_addition_and_not_before():
    """The frame holds the heading and the sentence from the start, hidden until a line stands under them."""
    page = D.render(detail())
    frame = page[page.index('<div data-part="added"'):page.index('<i data-end="added">')]
    assert re.sub(r"<[^>]+>", " ", frame).split() == "Added later Nothing above was changed.".split()
    assert ".sda-more,.sda-jump{display:none}" in page  # the lines themselves are never hidden by a rule
    assert "main:has([data-part=added] article) :is(.sda-more,.sda-jump){display:block}" in page
    assert '<a class="sda-jump" href="#added">Added ↓</a>' in page


def test_the_way_back():
    page = D.render(detail(), day=WEDNESDAY)
    assert '<a href="../../../sessions/2027-02-10/index.html">← The whole of Wednesday</a>' in page
    assert "belongs to" not in page and "observed that day; written for the 8:02 AM edition" in page
    assert "Back to" not in page
    alone = D.render(detail())  # its day has no page
    assert '<a href="../index.html">← Back to the 8:02 AM edition</a>' in alone and "sessions/" not in alone


def test_a_lasting_page_names_its_day_and_never_says_today():
    page = D.render(detail())
    assert "</svg>Thursday</span>" in page and "</svg>Today</span>" not in page and ">Today</title>" not in page


def kept(ident, kind="subject", at="2027-02-10T16:01:36.250000+00:00", **more):
    """One line of the session record, as `session_record` writes them."""
    return dict(id=ident, kind=kind, known_at=at, page=True, about="2027-02-10-open-30m/subject/beneath", **more)


def spy(value, at="2027-02-10T16:01:36+00:00", symbol="SPY"):
    return dict(symbol=symbol, value=value, unit="%", at=at, baseline="2027-02-09 close", source="alpaca-iex")


TURNED = kept("2027-02-10-hourly-1100/subject/beneath/turned", rows=[spy(-0.5)], was=0.8, **{"as": "later"})


def text_of(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def test_an_addition_says_when():
    html = D.addition(TURNED)
    assert "Later · 9:01 AM" in html and 'datetime="2027-02-10T16:01:36+00:00"' in html
    assert html.startswith(f'<article data-line="{TURNED["id"]}"') and html.endswith("</article>")
    assert text_of(html) == "Later · 9:01 AM The index had turned lower: −0.50% ."
    assert Page(html).heads == []


def test_an_addition_of_another_day_names_it():
    html = D.addition(dict(TURNED, known_at="2027-02-11T14:01:36+00:00"))
    assert "Later · Thu, Feb 11, 7:01 AM" in html and 'datetime="2027-02-11T14:01:36+00:00"' in html


CLOSING = dict(id="2027-02-10-close-1m/seal", kind="seal", known_at="2027-02-10T21:01:10+00:00", page=True,
               closing="2027-02-10-CLOSE_1M", said="Closed.", rows=[
                   spy(-0.9), spy(0.4, symbol="QQQ"), spy(-1.2, symbol="USO")])


def test_the_closing_figure_is_the_index_or_the_subjects_own():
    assert text_of(D.addition(CLOSING)) == "Later · 2:01 PM At the close S&amp;P 500 −0.90% ."
    own = D.addition(CLOSING, symbols=("SPY", "USO"))
    assert text_of(own) == "Later · 2:01 PM At the close S&amp;P 500 −0.90% , Oil −1.20% ."


def test_a_closing_figure_that_is_not_there_is_no_addition():
    failed = {k: v for k, v in CLOSING.items() if k != "rows"}
    assert D.addition(failed) == "" and D.addition(CLOSING, symbols=("RSP",)) == ""


def test_a_day_that_nobody_closed_never_says_at_the_close():
    """The next session's first edition seals it; its figure is a last price, with the hour of that price."""
    line = dict(id="2027-02-11-premarket/seal/2027-02-10", kind="seal", known_at="2027-02-11T14:01:10+00:00", page=True,
                last_edition="2027-02-10-HOURLY_1500", said="No closing edition.", rows=[
                    spy(-1.6, "2027-02-10T20:01:00+00:00")])
    assert text_of(D.addition(line)) == (
        "Later · Thu, Feb 11, 7:01 AM No closing edition. Last price 1:01 PM: S&amp;P 500 −1.60% .")


@pytest.mark.parametrize("as_, word", [("correction", "Correction"), ("added", "Later"), ("outcome", "Outcome")])
def test_a_word_of_a_person_stands_as_it_was_written(as_, word):
    line = kept("2027-02-12-1/note", "note", "2027-02-12T17:30:00+00:00", said="The fund paid <i>that</i> day.",
                by="person", **{"as": as_})
    html = D.addition(line)
    assert f"{word} · Fri, Feb 12, 10:30 AM" in html and "paid &lt;i&gt;that&lt;/i&gt; day." in html


def test_a_line_without_words_for_it_is_refused():
    with pytest.raises(ValueError, match="no words"):
        D.addition(dict(TURNED, kind="edition"))


def test_the_first_style_serves_every_later_line():
    page = D.render(detail())
    lines = [D.addition(TURNED), D.addition(CLOSING), D.addition(kept("n/note", "note", said="x", **{"as": "added"}))]
    used = {c for html in lines for group in re.findall(r'class="([^"]*)"', html) for c in group.split()}
    assert used and all(f".{name}" in page[:page.index("</head>")] for name in used)


@pytest.mark.parametrize("words, refused", [
    ("By the close the index had fallen 3.00%.", True), ("The index ended down 3.00%.", True),
    ("Energy fell 4.93%.", False), ("At the close on Dec 9 the gap was 2.10%.", False),
    ("The two-year yield is published after the close.", False)])
def test_figures_of_a_later_hour_do_not_stand_on_the_first_version(words, refused):
    for where in ("text", "intro"):
        page = detail()
        part(page, "width")[where] = [words] if where == "text" else words
        assert any("a later figure" in r for r in D.validate(page)) is refused, D.validate(page)


def test_the_dek_quotes_only_percentages_the_opening_figures_hold():
    assert D.validate(detail(dek="The index was down 0.47%.")) == []
    assert any("no row holds" in r for r in D.validate(detail(dek="The index was down 1.90%.")))


def test_the_clock_note_stands_in_the_block_and_in_the_later_line():
    record = real("2026-11-06")
    environment = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    macro = environment.get_template("_amon_subjects.html.j2").module
    own = dict(SPY=dict(value=0.5746, at="2026-11-06T15:02:23+00:00"))
    view = S.compose(S.select([record], clock="2026-11-06T15:02:40+00:00", prints=own),
                     clock="2026-11-06T15:02:40+00:00")
    text = str(macro.blocks(view))
    assert text.count('class="own-clock"') == 1 and text.index("</figure>") < text.index("was read at 8:02 AM")
    late = dict(SPY=dict(value=0.30, at="2026-11-06T20:59:00+00:00"))
    view = S.compose(S.select([dict(record, followed=DAYS["2026-11-06"]["now"])], clock="2026-11-06T21:06:00+00:00",
                              prints=late), clock="2026-11-06T21:06:00+00:00")
    assert "+0.30%, was read at 1:59 PM" in str(macro.followed(view))


def test_a_comparison_says_how_many_mornings_and_that_its_limits_look_back():
    text = D.render(detail())
    assert "40 earlier mornings, Oct 31 to Dec 9, at 8:00 AM" in text and D.LOOKING_BACK in text


def test_a_comparison_by_one_measure_is_drawn_on_one_line():
    page = detail()
    part(page, "compare")["figures"] = [dict(type="dots", alt="Energy down 4.93 percent", rows=[row()], points=points(),
                                             flag_words="twice its typical move")]
    assert D.validate(page) == [] and "this morning −4.93%" in D.render(page)


def edit(kind, **changes):
    return lambda page: part(page, kind).update(changes)


def figure(kind, **changes):
    return lambda page: part(page, kind)["figures"][0].update(changes)


@pytest.mark.parametrize("change, word", [
    (lambda p: p.update(schema="x"), "schema"),
    (lambda p: p["source"].update(rights="private"), "rights"),
    (lambda p: p.update(session="2026-12-09"), "session"),
    (lambda p: p.update(as_of=LATER), "clock"),
    (lambda p: p.update(slug="../x"), "slug"),
    (lambda p: p.update(title="x" * 61), "title"),
    (lambda p: p.update(dek="The index stood at 6,000.12."), "price"),
    (lambda p: p.update(dek="A safe day."), "safe"),
    (lambda p: p.update(dek="SPY fell to 712.34."), "price"),
    (lambda p: p.update(baseline="banana"), "baseline"),
    (figure("width", rows=[row("Energy", 5.0, at="2026-12-09T15:00:00+00:00")]), "another day"),
    (lambda p: p["sections"].reverse(), "order"),
    (lambda p: p["sections"].pop(), "limits"),
    (lambda p: p["sections"].append(copy.deepcopy(p["sections"][-1])), "order"),
    (edit("width", basis=None), "measured or our estimate"),
    (edit("pull", trust=None), "trust"),
    (edit("pull", basis="measured"), "pull"),
    (edit("explain", by="code"), "author"),
    (edit("explain", items=[dict(text="A reading.")]), "weaken"),
    (edit("explain", basis="measured"), "not a measurement"),
    (edit("width", items=[dict(text="A", weakens="B")]), "own section"),
    (lambda p: p["sections"].insert(0, dict(section("followed"), added_at=LATER)), "unknown kind"),
    (figure("compare", points=points(39)), "fewer than 40"),
    (figure("compare", points=points(40, last="2026-12-10")), "later"),
    (figure("compare", corners=["a"]), "corners"),
    (figure("width", rows=[row("Energy", 105.0)]), "outside"),
    (figure("width", rows=[row("Energy", 5.0, at=LATER)]), "width"),
    (figure("pull", rest=dict(points=-0.2, weight=50.0)), "whole index"),
    (figure("measures", alt=""), "measures"),
])
def test_a_broken_page_is_refused_whole_with_its_reason(change, word):
    page = detail()
    change(page)
    assert any(word in reason for reason in D.validate(page)), D.validate(page)
    assert D.render(page) is None


@pytest.mark.parametrize("junk", [None, 3, "x", [None], {"kind": {}}])
def test_a_malformed_page_is_refused_and_never_raises(junk):
    def settled(page):  # refused with a reason, or drawn
        return D.validate(page) or D.render(page)

    assert D.validate(junk) and D.render(junk) is None
    for field in detail():
        assert settled(detail(**{field: junk}))
    for kind in ("measures", "pull", "width", "compare", "explain", "limits"):
        for field in ("heading", "basis", "figures", "items", "by"):
            page = detail()
            part(page, kind)[field] = junk
            assert settled(page)
        if part(detail(), kind).get("figures"):
            for field in ("type", "rows", "points", "alt", "rest", "corners", "names", "flag_words"):
                page = detail()
                part(page, kind)["figures"][0][field] = junk
                assert settled(page)


def test_words_of_the_page_are_text_and_never_markup():
    page = detail(title="<b>x</b>")
    part(page, "compare")["figures"][0]["flag_words"] = "<img src=x>"
    text = D.render(page)
    assert "<b>x" not in text and "<img" not in text


def test_the_palette_is_the_briefs_own():
    """Byte for byte, but for a rule of the production page that stands behind a switch (`wrap_table_times`)."""
    style, brief = D.base_style(), (ROOT / "templates/brief.html.j2").read_text()
    switched = "{% if wrap_table_times %}table td.number>small{white-space:normal}{% endif +%}"
    assert style.startswith(":root{") and brief.count(switched) == 1 and style in brief.replace(switched, "")


@pytest.mark.parametrize("inside", ["{{ colour }}", "{% include 'x.css' %}",
                                    "{% if a %}b{c:d}{% else %}b{c:e}{% endif %}"])
def test_a_stylesheet_that_cannot_be_read_as_it_stands_is_refused(tmp_path, monkeypatch, inside):
    (tmp_path / "templates").mkdir()
    (tmp_path / "templates/brief.html.j2").write_text("<style>\n:root{--ink:#000}" + inside + "\n</style>")
    monkeypatch.setattr(D, "ROOT", tmp_path)
    with pytest.raises(ValueError, match="first stylesheet"):
        D.base_style()


# --- nothing existing uses it yet ------------------------------------------------------------------------------------

def test_no_existing_style_reaches_the_note_on_two_clocks():
    """The note was first named `clocks`, a class the Brief's own style keeps on one line: it ran off the page."""
    others = "".join(p.read_text() for p in (ROOT / "templates").glob("*") if p.is_file() and p.name not in NEW)
    note = re.search(r'<p class="([\w-]+)">{{ s.clocks }}', (ROOT / "templates" / NEW[0]).read_text())[1]
    assert not re.search(rf"\.{note}\b", others)


def test_the_new_style_touches_no_class_an_existing_template_uses():
    css = re.sub(r"/\*.*?\*/", "", (ROOT / "templates/_amon_brief_subjects.css").read_text(), flags=re.S)
    selectors = [s.strip() for block in re.findall(r"([^{}]+)\{", css) for s in block.split(",")]
    first = {m[0] for s in selectors if (m := re.match(r"(\.[\w-]+)+", s))}
    assert first
    others = "".join(p.read_text() for p in (ROOT / "templates").glob("*") if p.is_file() and p.name not in NEW)
    used = {f".{c}" for group in re.findall(r'class="([^"]*)"', others) for c in re.findall(r"[\w-]+", group)}
    assert [s for s in sorted(first) if set(re.findall(r"\.[\w-]+", s)) <= used] == []
    assert [s for s in selectors if not re.match(r"\.[\w-]+|@media|:root|html", s)] == []
