"""AH-BRIEF-05: release-candidate editorial cohesion (Dotty's AH-EDITORIAL-GRAMMAR-01 and the Director's Macro & rates
composition), on the recorded editions and on unit inputs."""

import re
from datetime import datetime, timezone

import pytest
from test_amon_brief_03 import edition, native

from market_brief.render import new_york


def macro(html):
    section = html[html.index('<section class="macro" id="macro">'):]
    return section[:section.index("</section>")]


# --- Clocks ------------------------------------------------------------------------------------------------------

def test_new_york_clock_is_two_hours_ahead_of_vancouver_in_december():
    # this tzdata keeps Vancouver on UTC-7 all year, so New York is two hours ahead in December
    at = datetime(2026, 12, 8, 21, 59, tzinfo=timezone.utc)
    assert new_york(at, False) == "4:59 PM ET"
    assert new_york(at, True) == "4:59 PM ET Tue, Dec 8"


def test_new_york_clock_names_the_date_when_it_has_rolled_past_vancouver():
    assert new_york(datetime(2026, 12, 9, 3, 30, tzinfo=timezone.utc), False) == "10:30 PM ET"  # 8:30 PM Tue
    late = datetime(2026, 12, 9, 5, 30, tzinfo=timezone.utc)  # 10:30 PM Tue in Vancouver, 12:30 AM Wed in New York
    assert new_york(late, False) == "12:30 AM ET Wed, Dec 9"
    assert new_york(None, False) == ""


def test_session_details_give_new_york_beside_vancouver():
    html = native(edition("close.zip"))
    assert "Vancouver and New York" in html
    assert re.search(r'<span class="ny">\d{1,2}:\d\d (AM|PM) ET', html)


# --- What changed ------------------------------------------------------------------------------------------------

def test_what_changed_keeps_each_window_with_its_zone():
    """New York now stands beside Vancouver, so a window keeps its zone (the accepted wording)."""
    html = native(edition("close.zip"))
    changed = html[html.index('class="since changed"'):html.index('<div class="read')]
    assert "Vancouver time" in changed


# --- Reading order -----------------------------------------------------------------------------------------------

def test_no_rates_interstitial_and_the_page_reads_in_the_grammar_order():
    for name in ("close.zip", "unseen.zip", "pre.zip", "quiet.zip", "rates.zip", "data_only.zip"):
        html = native(edition(name))
        assert 'class="rates-lead' not in html and "rates-takeaway" not in html.split("</style>")[-1]
        order = [html.find(s) for s in ('class="next"', 'id="macro"', 'id="sector-view"', 'id="how-to-read"',
                                        'id="sources-coverage"')]
        present = [i for i in order if i >= 0]
        assert 'id="sources-coverage"' in html and present == sorted(present), (name, order)


# --- Macro & rates: the Director's composition -------------------------------------------------------------------

def test_macro_leads_with_the_cited_backdrop_and_keeps_the_curve_table_in_flow():
    section = macro(native(edition("close.zip")))
    first = section.index('<details class="ah-disclosure')
    flow = section[:first]
    assert "Treasury observations · " in flow
    assert 'class="backdrop"' in flow and "+17 bp" in flow and "96th" in flow
    assert "Historical volatility rank" in flow and "252" in flow
    assert '<table class="narrow-first rates">' in flow
    assert "Not a measurement of today" in flow
    assert "2s10s" in flow and "+22 bp" in flow


def test_each_relationship_has_its_own_titled_disclosure_closed_by_default():
    section = macro(native(edition("close.zip")))
    for ident, title in (("explore-curve", "Explore the curve"), ("explore-real-yields", "Real yields and inflation"),
                         ("rates-context", "Rates history and volatility"), ("funding", "Overnight funding")):
        m = re.search(rf'<details class="ah-disclosure drawer explore" id="{ident}"><summary><span class="x-title">'
                      rf'{title}</span><span class="x-sub">[^<]+</span>', section)
        assert m, ident
    assert " open" not in re.findall(r"<details[^>]*>", section)[0]


def test_curve_gap_and_decomposition_figures_carry_their_values():
    section = macro(native(edition("close.zip")))
    curve = section[section.index('id="explore-curve"'):section.index('id="explore-real-yields"')]
    assert 'class="gapfig"' in curve and "+22 bp" in curve and "4.79%" in curve and "5.01%" in curve
    parts = section[section.index('id="explore-real-yields"'):section.index('id="rates-context"')]
    assert 'class="partsfig"' in parts and "5.01%" in parts and "2.89%" in parts and "2.12%" in parts
    assert "inflation risk and liquidity" in parts and "feds200805" in parts


def test_history_explains_what_the_percentile_is_and_is_not():
    section = macro(native(edition("close.zip")))
    hist = section[section.index('id="rates-context"'):section.index('id="funding"')]
    assert "6.39 bp" in hist and "neither the yield level" in hist and "nor a forecast" in hist


def test_funding_distinguishes_secured_from_unsecured_and_its_publication_day():
    section = macro(native(edition("close.zip")))
    fund = section[section.index('id="funding"'):]
    text = re.sub(r"<[^>]+>", "", fund)
    assert "SOFR 3.91%" in text and "SOFR − EFFR +2 bp" in text and "business day" in text
    assert "published the next one" in fund


def test_exact_values_are_grouped_and_every_link_reaches_its_group():
    html = native(edition("close.zip"))
    section = macro(html)
    assert 'id="exact-values"' in section
    groups = re.findall(r'class="values-group" id="(values-[a-z]+)"', section)
    assert groups and groups[0] == "values-nominal"
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    assert not {h for h in re.findall(r'href="#([^"]+)"', html) if h not in ids}


def test_a_rates_led_edition_without_spreads_links_no_missing_group():
    html = native(edition("rates.zip"))
    ids = set(re.findall(r'\bid="([^"]+)"', html))
    assert not {h for h in re.findall(r'href="#([^"]+)"', html) if h not in ids}
    assert 'class="rates-lead' not in html


# --- Shared roles ------------------------------------------------------------------------------------------------

def test_sector_table_is_a_target_and_equities_share_its_basis_note_once():
    html = native(edition("close.zip"))
    assert '<section id="sector-view">' in html
    assert html.count('class="fine shared-note"') <= 1


def test_reading_guide_summary_has_title_and_subtitle():
    html = native(edition("close.zip"))
    # AH-DESIGN-STANDARD-01: the shared disclosure macro carries the title and the subtitle
    assert ('<summary class="ah-disclosure-heading"><span class="ah-disclosure-title">How to read this brief</span>'
            '<span class="ah-disclosure-detail">Clocks, comparisons, tickers and evidence marks</span>') in html


# --- Research Library handoff ------------------------------------------------------------------------------------

@pytest.mark.private_tree
def test_every_library_route_resolves_on_todays_research_page(tmp_path):
    from market_brief import amon_sections
    from market_brief.render import LIBRARY_ROUTES, library_links
    amon_sections.write_sections(tmp_path)
    ids = set(re.findall(r'\bid="([^"]+)"', (tmp_path / "research" / "index.html").read_text()))
    for key, link in library_links().items():
        assert link.split("#")[1] in ids, key
    # the collection's stable ids, which the integration will route to
    assert {stable for stable, _ in LIBRARY_ROUTES.values()} == {"yield-curve", "real-yields-and-breakevens",
                                                                  "overnight-money"}
    html = native(edition("close.zip"))
    for link in library_links().values():
        assert link in html


def test_a_rate_cited_in_the_opening_links_to_its_place_in_macro():
    """Dotty: if rates explain the read, the number stays near it and links to the Macro component."""
    html = native(edition("pre.zip"))
    opening = html[:html.index('class="next"')]
    assert "+29 bp" in opening and '<a href="#macro">In context: Macro &amp; rates</a>' in opening
