"""MI-ULTRAREVIEW-01-R1: the five Ultrareview findings on MI-BRIEF-COMPOSITION-02-R1 (`cc14261`), behind the same
`brief_composition` flag.

1. The latest-prints band states its own rows' clock, delayed state and basis, never the page's market-data clock.
2. The earlier-watches tally draws a bounded number of marks; every count stays in the key and the text alternative.
3. The standard What matters next section holds no composed-page branch (it is never rendered with the composition).
4. A watch, an earlier watch, a retired watch and an event have one markup, shared by the standard and composed pages.
5. The composition view returns nothing the page does not read.
"""

import itertools
import json
import re
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, nodes, select_autoescape
from test_amon_brief_03 import edition, native
from test_market_state import hourly
from test_mi_brief_composition_01 import macro_view, participation, view
from test_mi_technical_debt_01_wp1 import EQUITY as EQUITY_IDS
from test_mi_technical_debt_01_wp1 import TREASURY as TREASURY_IDS
from test_mi_technical_debt_01_wp1 import carried, daily, with_events

from market_brief import amon_composition, experiments

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"
FLAG = "brief_composition"


@pytest.fixture
def flags(tmp_path, monkeypatch):
    def choose(**on):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps({"version": "v1", "flags": on}))
        monkeypatch.setattr(experiments, "CONFIG", path)
    choose()  # production: every flag off, never the repository's own flag file
    return choose


def macros():
    env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=select_autoescape(default=True))
    return env.get_template("_amon_composition.html.j2").make_module({"data_only": False})


# --- 1. the latest-prints band states its own clock --------------------------------------------------------------

EQUITY = "Alpaca IEX latest trade versus previous regular close"
LEAD = dict(baseline=EQUITY, unit="%", source="alpaca-iex", zero=50,
            rows=[dict(id="SPY-intraday", topic="SPY", display="−0.59%", value=-0.59),
                  dict(id="QQQ-intraday", topic="QQQ", display="−0.04%", value=-0.04)])
TREASURY = dict(baseline="daily observation 2026-12-08", unit="bp", source="treasury", zero=50,
                rows=[dict(id="treasury-2y-change", topic="US 2Y", display="−3 bp", value=-3),
                      dict(id="treasury-10y-change", topic="US 10Y", display="+1 bp", value=1)])


def row(value, at="2026-12-10T20:59:00+00:00", status="AVAILABLE", lead=LEAD):
    return dict(value=value, unit=lead["unit"], baseline=lead["baseline"], source_id=lead["source"], status=status,
                observed_at=at)


def band(catalog, lead=LEAD):
    return amon_composition.latest(dict(carried=True, opening_comparison=lead), catalog)


def caption(found, read="8:02 AM"):
    html = str(macros().since_read(dict(latest=found), dict(value=read)))
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html[:html.index("</figcaption>")])).strip()


def test_a_daily_lead_is_captioned_with_its_own_date_and_basis():
    """The Ultrareview trigger: a carried read whose lead is the Treasury daily change. The band states the rows'
    observation date and their baseline, never the equity tables' intraday clock or the regular-close basis."""
    found = band({"treasury-2y-change": row(-5, "2026-12-09", lead=TREASURY),
                  "treasury-10y-change": row(2, "2026-12-09", lead=TREASURY)}, TREASURY)
    assert found["clock"] == "Wed, Dec 9" and not found["delayed"]
    assert found["basis"] == "daily change vs Tue, Dec 8"
    assert [r["note"] for r in found["rows"]] == ["", ""]
    text = caption(found)
    assert text.startswith("Latest prints · Wed, Dec 9 observed, not the written analysis · daily change vs Tue, Dec 8")
    assert "regular close" not in text and "PM" not in text


def test_the_band_states_the_latest_row_clock_and_a_lagging_row_carries_its_own():
    """The equity tables' rule: one clock for the latest print; a row older than the shared-clock tolerance (five
    minutes) carries its own, and a row within it does not."""
    found = band({"SPY-intraday": row(-2.92), "QQQ-intraday": row(-3.27, "2026-12-10T20:40:00+00:00")})
    assert found["clock"] == "1:59 PM Vancouver time"
    assert [r["note"] for r in found["rows"]] == ["", "1:40 PM"]
    html = str(macros().since_read(dict(latest=found), dict(value="8:02 AM")))
    assert '<span class="who">QQQ<small>1:40 PM</small></span>' in html and '<span class="who">SPY</span>' in html
    near = band({"SPY-intraday": row(-2.92), "QQQ-intraday": row(-3.27, "2026-12-10T20:58:00+00:00")})
    assert near["clock"] == "1:59 PM Vancouver time" and [r["note"] for r in near["rows"]] == ["", ""]


def test_a_print_from_another_day_carries_its_date():
    found = band({"SPY-intraday": row(-2.92), "QQQ-intraday": row(-3.27, "2026-12-09T20:59:00+00:00")})
    assert [r["note"] for r in found["rows"]] == ["", "Wed, Dec 9 · 1:59 PM"]


def declarations(css, selector):
    """Every declaration that applies to `selector` exactly, across rules and selector lists, whitespace, comments and
    declaration order ignored (a later declaration wins, as in the cascade for equal specificity)."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    found = {}
    for selectors, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css):
        if any(" ".join(s.split()) == selector for s in selectors.split(",")):
            for part in body.split(";"):
                name, _, value = part.partition(":")
                if value.strip():
                    found[name.strip()] = " ".join(value.split())
    return found


def test_a_row_note_never_widens_the_name_column():
    """Review of 7c06216: each signed row is its own grid, so a long note would move that row's zero. The note
    wraps inside the column's minimum instead.

    Source-level by necessity (MI-TECHNICAL-DEBT-01 TD-6): the guarded behaviour is layout (a row's zero staying in
    place), which only a browser engine shows, and the suite has no engine in every environment. The check reads the
    stylesheet's effective declarations for the selector, so reformatting the rule cannot fail it."""
    rule = declarations((TEMPLATES / "_amon_brief_composition.css").read_text(), ".since-read .who small")
    assert rule.get("max-width") == "6.5rem" and rule.get("display") == "block"


def test_the_text_alternative_carries_each_rows_own_clock_and_status():
    """Review of 7c06216: the figure is one image to assistive technology, so its label says what the row notes
    say."""
    found = band({"SPY-intraday": row(-2.92, status="DELAYED"),
                  "QQQ-intraday": row(-3.27, "2026-12-10T20:40:00+00:00")})
    assert found["summary"] == ("SPY −2.92% now (delayed), −0.59% at the read; "
                                "QQQ −3.27% now (1:40 PM), −0.04% at the read")
    html = str(macros().since_read(dict(latest=found), dict(value="8:02 AM")))
    assert 'aria-label="SPY −2.92% now (delayed), −0.59% at the read; QQQ −3.27% now (1:40 PM)' in html


def test_near_close_prints_are_marked_as_the_tables_mark_them():
    every = band({"SPY-intraday": row(-2.92, status="PROVISIONAL"),
                  "QQQ-intraday": row(-3.27, status="PROVISIONAL")})
    assert every["provisional"] and [r["note"] for r in every["rows"]] == ["", ""]
    assert "· provisional · change vs the previous regular close ·" in caption(every)
    one = band({"SPY-intraday": row(-2.92, status="PROVISIONAL"), "QQQ-intraday": row(-3.27)})
    assert not one["provisional"] and [r["note"] for r in one["rows"]] == ["provisional", ""]
    assert "provisional" not in caption(one)


def test_an_unrecognised_baseline_is_printed_as_stored():
    lead = dict(LEAD, baseline="twenty-session price return minus SPY", unit="pp", source="alpaca")
    found = band({"SPY-intraday": row(-2.92, lead=lead), "QQQ-intraday": row(-3.27, lead=lead)}, lead)
    assert found["basis"] == "twenty-session price return minus SPY"


def test_a_band_whose_latest_print_is_from_another_session_is_dated():
    """The release-clock rule: a print from an earlier session never reads as this session's time."""
    catalog = {"SPY-intraday": row(-2.92), "QQQ-intraday": row(-3.27)}
    view = dict(carried=True, opening_comparison=LEAD)
    assert amon_composition.latest(dict(view, session=dict(date="2026-12-10")), catalog)["clock"] == (
        "1:59 PM Vancouver time")
    assert amon_composition.latest(dict(view, session=dict(date="2026-12-11")), catalog)["clock"] == (
        "Thursday, Dec 10 · 1:59 PM Vancouver time")


def test_delayed_is_the_rows_own_status():
    every = band({"SPY-intraday": row(-2.92, status="DELAYED"), "QQQ-intraday": row(-3.27, status="DELAYED")})
    assert every["delayed"] and [r["note"] for r in every["rows"]] == ["", ""]
    assert "· delayed · change vs the previous regular close ·" in caption(every)
    one = band({"SPY-intraday": row(-2.92, status="DELAYED"), "QQQ-intraday": row(-3.27)})
    assert not one["delayed"] and [r["note"] for r in one["rows"]] == ["delayed", ""]
    assert "delayed" not in caption(one)
    neither = band({"SPY-intraday": row(-2.92), "QQQ-intraday": row(-3.27)})
    assert not neither["delayed"] and "delayed" not in caption(neither)


def test_the_caption_never_reads_the_page_clock(flags):
    """On a whole page (MI-TECHNICAL-DEBT-01 TD-6, was a template-source search): the page's market-data clock is
    1:00 PM and the read's lead is a Treasury daily observation of Fri, Nov 13. The band states the rows' date and
    basis, never the page's clock or the regular-close basis."""
    flags(**{FLAG: True})
    page = carried(TREASURY_IDS, EQUITY_IDS)
    assert re.search(r'<div class="ah-clock"><dt>Market data</dt><dd><b>1:00 PM</b>', page)
    figure = page[page.index('<figure class="signed since-read"'):]
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", figure[:figure.index("</figcaption>")])).strip()
    assert text.startswith("Latest prints · Fri, Nov 13 observed, not the written analysis · daily change vs Thu, "
                           "Nov 12 ·")
    assert "1:00 PM" not in text and "regular close" not in text


def test_no_band_when_a_lead_print_has_no_observation_time():
    assert band({"SPY-intraday": row(-2.92), "QQQ-intraday": row(-3.27, "")}) is None


@pytest.mark.parametrize("name, expected", [
    ("close.zip", "Latest prints · 1:59 PM observed, not the written analysis · delayed · change vs the previous "
                  "regular close · tick and small figure at the 8:02 AM read"),
    ("quiet.zip", "Latest prints · 9:02 AM observed, not the written analysis · change vs the previous regular close "
                  "· tick and small figure at the 8:02 AM read"),
    ("refresh.zip", "Latest prints · 1:02 PM observed, not the written analysis · change vs the previous regular "
                    "close · tick and small figure at the 8:02 AM read")])
def test_recorded_bands_read_as_before(name, expected, flags):
    """On every recorded edition the rows share the page's print, so the caption is unchanged; the refresh's one
    row a minute behind stays within the tolerance and carries no clock of its own."""
    flags(**{FLAG: True, "analysis_depth": True})
    page = native(edition(name))
    figure = page[page.index('<figure class="signed since-read"'):]
    figure = figure[:figure.index("</figure>")]
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", figure[:figure.index("</figcaption>")])).strip()
    assert text == expected
    assert "<small>" not in "".join(re.findall(r'<span class="who">.*?</span>', figure))


# --- 2. the tally is bounded; the record is complete -------------------------------------------------------------

def calls(strengthened, weakened, reversed_, without):
    ended = strengthened + weakened + reversed_ + without
    words = [dict(word="strengthened", n=strengthened), dict(word="weakened", n=weakened),
             dict(word="reversed", n=reversed_)]
    return dict(counts=dict(ended=ended, with_verdict=ended - without, without_verdict=without,
                            awaiting_judgement=2, still_open=1),
                verdict_words=[w for w in words if w["n"]],
                window=dict(first_day="Mon, Nov 30", last_day="Fri, Dec 11"),
                score="No score or hit rate is given.", deterministic=dict(reason="The stored criteria are prose."))


def drawn(*counts):
    return amon_composition.continuity(dict(earlier_calls=calls(*counts), sessions={}))


def test_a_small_tally_draws_one_mark_per_ended_watch():
    k = drawn(12, 5, 1, 15)
    assert [(g["n"], g["drawn"]) for g in k["groups"]] == [(12, 12), (5, 5), (1, 1), (15, 15)]
    assert not k["scaled"] and k["total"] == 33


@pytest.mark.parametrize("counts", [(200, 100, 3, 197), (1000, 1, 1, 1), (41, 0, 0, 0), (21, 0, 0, 20)])
def test_a_large_tally_draws_at_most_the_cap_in_proportion_and_keeps_every_count(counts):
    k = drawn(*counts)
    cap = amon_composition.MAX_MARKS
    assert k["scaled"] and sum(g["drawn"] for g in k["groups"]) == cap
    assert [g["n"] for g in k["groups"]] == [n for n in counts if n] and k["total"] == sum(counts)
    lifted = sum(1 for g in k["groups"] if g["n"] * cap / k["total"] < 1)  # groups raised to their one mark
    for g in k["groups"]:
        assert g["drawn"] >= 1  # every stored outcome is still seen
        assert abs(g["drawn"] - g["n"] * cap / k["total"]) < 1 + lifted


def test_a_larger_count_never_draws_fewer_marks():
    """Review of 7c06216: a group raised to its one mark took a remainder mark too (1/2/40 drew 2/1/37). Over a
    grid of counts: the cap is met exactly, every group keeps a mark, and the marks keep the counts' order."""
    grid = (0, 1, 2, 3, 5, 9, 20, 39, 40, 41, 100, 1000)
    for counts in itertools.product(grid, repeat=4):
        groups = [dict(n=n) for n in counts if n]
        if sum(counts) <= amon_composition.MAX_MARKS:
            continue
        amon_composition._draw(groups)
        assert sum(g["drawn"] for g in groups) == amon_composition.MAX_MARKS, counts
        assert min(g["drawn"] for g in groups) >= 1, counts
        for a, b in itertools.permutations(groups, 2):
            assert not (a["n"] > b["n"] and a["drawn"] < b["drawn"]), counts
    assert [g["drawn"] for g in drawn(1, 2, 0, 40)["groups"]] == [1, 2, 37]  # was [2, 1, 37]


def test_the_tally_markup_is_bounded_and_states_every_count():
    html = str(macros().continuity(dict(continuity=drawn(2000, 900, 30, 1500))))
    tally = re.search(r'<div class="tally".*?</div>', html, re.S).group(0)
    assert tally.count("<i ") == amon_composition.MAX_MARKS
    assert 'aria-label="4430 earlier watches ended: 2000 strengthened, 900 weakened, 30 reversed, 1500 ended ' \
           'without a verdict"' in tally
    assert [int(n) for n in re.findall(r"<b>(\d+)</b>", html)] == [2000, 900, 30, 1500]
    assert "One mark per ended watch" not in html
    assert f"at most {amon_composition.MAX_MARKS}" in html and "the key gives every count" in html
    small = str(macros().continuity(dict(continuity=drawn(2, 1, 0, 3))))
    assert re.search(r'<div class="tally".*?</div>', small, re.S).group(0).count("<i ") == 6
    assert "One mark per ended watch" in small and "at most" not in small


# --- 3 and 4. one markup, no dead branch ---------------------------------------------------------------------------

def template_macros():
    """Each template's parsed macros: {template: {macro name: node}}, from Jinja's own parser, so whitespace and
    layout of the source never matter."""
    env = Environment(loader=FileSystemLoader(TEMPLATES))
    return {name: {m.name: m for m in env.parse(env.loader.get_source(env, name)[0]).find_all(nodes.Macro)}
            for name in env.list_templates(extensions=["j2"])}


def template_ast(name):
    """One template's parse tree, from Jinja's own parser."""
    env = Environment(loader=FileSystemLoader(TEMPLATES))
    return env.parse(env.loader.get_source(env, name)[0])


def blocks(html, start):
    """Each element that opens with `start`, through its own closing tag (nested elements of the same name kept)."""
    tag = re.match(r"<(\w+)", start).group(1)
    found, at = [], html.find(start)
    while at >= 0:
        depth = 0
        for m in re.finditer(rf"<(/?){tag}\b[^>]*>", html[at:]):
            depth += -1 if m.group(1) else 1
            if not depth:
                break
        else:
            raise AssertionError(f"{start} is never closed")
        found.append(html[at:at + m.end()])
        at = html.find(start, at + m.end())
    return found


PAST = '<details class="past-detail"><summary>Prints and tests</summary>'


def placed(card):
    """A card as the standard page prints it: the composed record folds a past card's prints and tests into one
    disclosure (`past_body`, the same macro's `past` argument), which is placement, not another markup."""
    if PAST not in card:
        return card
    assert card.endswith("</details></div>")
    return card.replace(PAST, "", 1)[:-len("</details></div>")] + "</div>"


def test_the_standard_next_section_has_no_composed_branch(flags):
    """Finding 3. A dead branch prints nothing, so it cannot be seen in output: the check is on the parsed template
    (MI-TECHNICAL-DEBT-01 TD-6, was a slice of the source text), and the rendered pages show that the standard section
    is the standard page's alone."""
    section = template_macros()["brief.html.j2"]["next_section"]
    assert "composition" not in {n.name for n in section.find_all(nodes.Name)}
    standard = carried(EQUITY_IDS, EQUITY_IDS)
    flags(**{FLAG: True})
    composed = carried(EQUITY_IDS, EQUITY_IDS)
    assert standard.count('<section class="next">') == 1 and '<section class="next">' not in composed
    assert '<section class="next ahead"' in composed


def test_one_markup_for_watches_and_events(flags):
    """Finding 4, on rendered pages (MI-TECHNICAL-DEBT-01 TD-6, was a search of the template sources): each watch
    and each event reads byte for byte the same on the standard and the composed page. The composed page only places
    them: the composition's line-end marks keep a no-break space before a citation mark, and its record folds a past
    card's tests into a disclosure. Each shared macro is defined once, in brief.html.j2, by the parsed templates."""
    standard = carried(EQUITY_IDS, EQUITY_IDS, current=with_events(daily(hourly())))
    flags(**{FLAG: True})
    composed = carried(EQUITY_IDS, EQUITY_IDS, current=with_events(daily(hourly()))).replace("\xa0", " ")
    for start in ('<div class="watch state-', "<li><b>Fictional release"):
        cards = blocks(standard, start)
        assert len(cards) == 2 and sorted(placed(c) for c in blocks(composed, start)) == sorted(cards), start
    defined = {name: [t for t, macros in template_macros().items() if name in macros]
               for name in ("watch_card", "earlier_card", "retired_card", "events_block")}
    assert defined == {name: ["brief.html.j2"] for name in defined}
    # a copy under another name (the original finding kept an `events_list` beside `events_block`) is caught by its
    # markup: the composition's own templates print no watch card and no event list of their own
    for name in ("_amon_composed.html.j2", "_amon_composition.html.j2"):
        own = "".join(n.data for n in template_ast(name).find_all(nodes.TemplateData))
        assert '<div class="watch state-' not in own and '<ul class="events">' not in own, name


# --- 5. nothing computed that the page does not read ---------------------------------------------------------------

def test_compose_returns_nothing_the_page_does_not_read():
    found = amon_composition.compose(view(participation_view=participation(), macro_view=macro_view()))
    assert "standouts_note" not in found and not hasattr(amon_composition, "NOTE")
    assert found["standouts"] and not [s for s in found["standouts"] if "anchor" in s]
