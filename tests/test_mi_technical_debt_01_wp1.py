"""MI-TECHNICAL-DEBT-01 WP1: the opening's comparison basis comes from the rows' own metadata (TD-1), on synthetic
carried pages that render in every environment (TD-10: no recorded edition, archive or local/ file is read).

The standard opening figure ("At the analysis" / "The lead, side by side") and the standard "Since the … analysis"
line used to print "change vs the previous regular close" (and, on the figure, "latest trade, not a closing price")
whatever their rows measured. They now read the rows' stored baseline in the band's words (`amon_composition._basis`)
and call a row a latest trade only when it is a current print. An equity lead whose rows are latest trades against
the previous regular close reads exactly as before.

The pages are the WP-MB-STATE-01 scenario (`test_market_state`): an OPEN_30M analysis carried onto the 1:00 PM
HOURLY_1500 page of Monday, Nov 16, with the sample packet's Treasury changes made production-shaped (a daily
observation of Fri, Nov 13 against Thu, Nov 12, as `collect.treasury_rows` stores them). All values are fictional.
"""

import json
import re

import pytest
import test_mi_brief_composition_02 as composition_02
from test_market_state import DAY, OPEN_CLOCK, OPEN_NOW, OPENING, hourly, prints
from test_pipeline import narrative

from market_brief import amon_composition, experiments
from market_brief.continuity import interpretation_record
from market_brief.render import render

EQUITY = ["SPY-intraday", "QQQ-intraday"]
TREASURY = ["treasury-2y-change", "treasury-10y-change"]
DAILY = {"treasury-2y-change": -3, "treasury-10y-change": 1}
REGULAR_CLOSE = "change vs the previous regular close"
LATEST_TRADE = "latest trade, not a closing price"


@pytest.fixture
def flags(tmp_path, monkeypatch):
    def choose(**on):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps({"version": "v1", "flags": on}))
        monkeypatch.setattr(experiments, "CONFIG", path)
    choose()  # production: every flag off
    return choose


def daily(packet, observed="2026-11-13", baseline="daily observation 2026-11-12"):
    """The sample Treasury changes as production stores them (`collect.treasury_rows`)."""
    for row in packet["observations"]:
        if row["id"] in DAILY:
            row.update(value=DAILY[row["id"]], baseline=baseline, observed_at=observed, status="BACKGROUND")
    return packet


def with_events(packet):
    """The page's packet with one release still ahead of its 1:00 PM clock and one already passed (fictional)."""
    packet["events"] = [dict(id="ev-ahead", title="Fictional release ahead", source_id="bls", status="SCHEDULED",
                             scheduled_at=f"{DAY}T21:30:00+00:00", session_relation="AFTER CLOSE"),
                        dict(id="ev-past", title="Fictional release passed", source_id="bls", status="SCHEDULED",
                             scheduled_at=f"{DAY}T13:30:00+00:00", session_relation="BEFORE OPEN")]
    return packet


def carried(lead, take, current=None, analysed=None):
    """The 1:00 PM page carrying the 8:01 AM analysis whose opening cites `lead` and whose take cites `take`."""
    words = narrative()
    for part in ("banner", "character"):
        words[part]["evidence_ids"] = list(lead)
    words["take"]["evidence_ids"] = list(take)
    record = interpretation_record(analysed or daily(prints(OPEN_NOW, "OPEN_30M", OPENING, OPEN_CLOCK)), words)
    return render(current or daily(hourly()), interpretation=record, target="amon_hen", recorded=True)[1]


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def figure_caption(page):
    found = re.search(r'<figcaption id="signed-title">(.*?)</figcaption>', page)
    return found and found.group(1)


def since_line(page):
    found = re.search(r'<p class="sub">(Since the [^<]*)</p>', page)
    return found and found.group(1)


# --- TD-1: the standard opening figure ----------------------------------------------------------------------------

def test_an_equity_lead_reads_exactly_as_before(flags):
    """Byte-identical to a66b756 for latest trades against the previous regular close."""
    page = carried(EQUITY, EQUITY)
    assert figure_caption(page) == (f"<b>At the analysis</b><span>8:01 AM Vancouver time · {REGULAR_CLOSE} · "
                                    f"{LATEST_TRADE}</span>")
    assert since_line(page) == f"Since the 8:01 AM analysis · each on its own clock · {REGULAR_CLOSE}"


def test_a_treasury_lead_is_captioned_with_its_own_date_and_basis(flags):
    """The TD-1 trigger: a read that leads with the Treasury daily change. The figure states the rows' observation
    date and their stored baseline; never the regular close, never a latest trade."""
    caption = figure_caption(carried(TREASURY, EQUITY))
    assert caption == "<b>At the analysis</b><span>Fri, Nov 13 · daily change vs Thu, Nov 12</span>"
    assert "regular close" not in caption and "latest trade" not in caption


def test_a_daily_return_lead_is_never_called_a_latest_trade(flags):
    """Daily returns are closing prices: the stored baseline is printed as written (the band's rule), with no price
    kind added."""
    caption = figure_caption(carried(["SPY-daily", "QQQ-daily"], EQUITY))
    assert caption == "<b>At the analysis</b><span>Fri, Nov 13 · prior regular close / price return</span>"


def test_an_uncarried_page_captions_its_own_lead_the_same_way(flags):
    """The figure on the page that made the read ("The lead, side by side")."""
    opening = daily(prints(OPEN_NOW, "OPEN_30M", OPENING, OPEN_CLOCK))
    page = carried(TREASURY, EQUITY, current=opening, analysed=opening)
    assert figure_caption(page) == "<b>The lead, side by side</b><span>Fri, Nov 13 · daily change vs Thu, Nov 12</span>"
    page = carried(EQUITY, EQUITY, current=opening, analysed=opening)
    assert figure_caption(page) == (f"<b>The lead, side by side</b><span>8:01 AM Vancouver time · {REGULAR_CLOSE} · "
                                    f"{LATEST_TRADE}</span>")


def test_a_composed_page_without_a_band_keeps_the_figure_with_its_own_basis(flags):
    """brief_composition on: when the current page holds no comparable print of the lead (here its Treasury rows are
    the sample's, on another baseline), there is no band and the standard figure stands, captioned by its rows."""
    flags(brief_composition=True)
    page = carried(TREASURY, EQUITY, current=hourly())
    assert 'class="signed since-read"' not in page
    assert figure_caption(page) == "<b>At the analysis</b><span>Fri, Nov 13 · daily change vs Thu, Nov 12</span>"


# --- TD-1: the standard "Since the … analysis" line ---------------------------------------------------------------

def test_the_since_line_states_a_shared_daily_basis(flags):
    assert since_line(carried(EQUITY, TREASURY)) == (
        "Since the 8:01 AM analysis · each on its own clock · daily change vs Thu, Nov 12")


def test_rows_on_different_bases_are_never_given_one(flags):
    """The preview replay's six OPEN_1M pages: a twenty-session return, a spread and a latest trade were all called
    "change vs the previous regular close"."""
    line = since_line(carried(EQUITY, EQUITY + TREASURY))
    assert line == "Since the 8:01 AM analysis · each on its own clock and basis"


# --- TD-1: missing metadata: nothing is invented ------------------------------------------------------------------

def test_no_basis_is_stated_for_rows_without_a_recorded_baseline():
    assert amon_composition.since_basis([]) == "each on its own clock"
    assert amon_composition.since_basis(["", ""]) == "each on its own clock"
    assert amon_composition.since_basis(["", "daily observation 2026-11-12"]) == "each on its own clock and basis"


def test_a_row_that_is_not_a_current_print_is_never_called_a_latest_trade():
    lead = dict(baseline="Alpaca IEX latest trade versus previous regular close", rows=[dict(id="A"), dict(id="B")])
    frozen = {"A": dict(metric="premarket return", frequency="intraday"), "B": dict(metric="premarket return")}
    assert amon_composition.lead_caption(lead, frozen) == dict(basis=REGULAR_CLOSE, kind=LATEST_TRADE)
    frozen["B"] = dict(metric="daily return", frequency="daily")
    assert amon_composition.lead_caption(lead, frozen) == dict(basis=REGULAR_CLOSE, kind="")
    assert amon_composition.lead_caption(lead, {}) == dict(basis=REGULAR_CLOSE, kind="")


def test_a_lead_without_an_observation_time_states_no_clock(flags):
    """The figure never prints an empty clock and a stray separator."""
    analysed = daily(prints(OPEN_NOW, "OPEN_30M", OPENING, OPEN_CLOCK), observed="")
    caption = figure_caption(carried(TREASURY, EQUITY, analysed=analysed))
    assert caption == "<b>At the analysis</b><span>daily change vs Thu, Nov 12</span>"


# --- TD-10: the band on a whole page, in every environment --------------------------------------------------------

def band_caption(page):
    figure = page[page.index('<figure class="signed since-read"'):]
    return text(figure[:figure.index("</figcaption>")])


def test_the_band_on_a_synthetic_page_states_its_rows_clock_and_basis(flags):
    """What `test_mi_ultrareview_01_r1.test_recorded_bands_read_as_before` checks on the recorded editions (local
    only), on a page every checkout renders."""
    flags(brief_composition=True)
    assert band_caption(carried(EQUITY, EQUITY)) == (
        f"Latest prints · 1:00 PM observed, not the written analysis · {REGULAR_CLOSE} · tick and small figure at "
        "the 8:01 AM read")


def test_the_synthetic_scenario_is_the_one_documented(flags):
    """Guards the fixture itself: the page is Monday's 1:00 PM HOURLY_1500 page carrying the 8:01 AM analysis."""
    packet = daily(hourly())
    assert packet["run"]["session"]["date"] == DAY and packet["run"]["checkpoint"] == "HOURLY_1500"
    rows = {r["id"]: r for r in packet["observations"]}
    assert {i: (rows[i]["value"], rows[i]["observed_at"], rows[i]["baseline"]) for i in TREASURY} == {
        "treasury-2y-change": (-3, "2026-11-13", "daily observation 2026-11-12"),
        "treasury-10y-change": (1, "2026-11-13", "daily observation 2026-11-12")}


# --- TD-10: the recorded-edition invariants of MI-BRIEF-COMPOSITION-02-R1, on synthetic pages -------------------------

SYNTHETIC = {
    "equity lead, carried": lambda: carried(EQUITY, EQUITY, current=with_events(daily(hourly()))),
    "treasury lead, carried": lambda: carried(TREASURY, EQUITY + TREASURY, current=with_events(daily(hourly()))),
    "the opening page itself": lambda: carried(EQUITY, EQUITY, current=with_events(
        daily(prints(OPEN_NOW, "OPEN_30M", OPENING, OPEN_CLOCK))), analysed=daily(prints(OPEN_NOW, "OPEN_30M",
                                                                                          OPENING, OPEN_CLOCK))),
}
CHECKS = [composition_02.test_recorded_editions_never_show_the_past_as_ahead,
          composition_02.test_a_carried_page_keeps_the_editorial_unit_and_shows_the_latest_prints_inside_it,
          composition_02.test_ended_watch_details_are_one_disclosure_and_marks_never_stand_alone]


@pytest.mark.parametrize("check", CHECKS, ids=lambda c: c.__name__.removeprefix("test_"))
@pytest.mark.parametrize("scenario", list(SYNTHETIC))
def test_the_recorded_edition_invariants_hold_on_synthetic_pages(check, scenario, flags, monkeypatch):
    """The same assertions as the recorded-edition tests (which need the gitignored local/inputs), run unchanged on
    pages every checkout renders: the check's own `native(edition(name))` renders the synthetic scenario."""
    monkeypatch.setattr(composition_02, "edition", lambda name: name)
    monkeypatch.setattr(composition_02, "native", lambda name: SYNTHETIC[name]())
    check(scenario, flags)


def test_the_synthetic_carried_page_shows_the_band_so_the_invariants_are_exercised(flags):
    """The carried-page invariant returns early on a page with no band; the synthetic carried pages have one."""
    flags(brief_composition=True, analysis_depth=True)
    for name in ("equity lead, carried", "treasury lead, carried"):
        assert 'class="signed since-read"' in SYNTHETIC[name](), name
