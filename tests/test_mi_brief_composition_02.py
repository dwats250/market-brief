"""MI-BRIEF-COMPOSITION-02: the composed Brief's final refinement, behind the same `brief_composition` flag.

A page that carries an earlier read leads with the market as last observed: the read's own lead instruments at the
latest print, a tick at their print when the read was made, then the read under its own clock. What matters next
holds only what is still ahead at the page's clock; watches past their horizon and releases whose time passed move to
the record. Shared explanations are stated once. Every number is one the page already prints; nothing is re-worded
in the analysis and nothing new is measured. Flag off: unchanged (the identity builds are in the campaign packet).
"""

import json
import re
from pathlib import Path

import pytest
from test_amon_brief_03 import edition, native

from market_brief import amon_composition, experiments

ROOT = Path(__file__).resolve().parents[1]
FLAG = "brief_composition"
RECORDED = ["close.zip", "data_only.zip", "open.zip", "pre.zip", "quiet.zip", "rates.zip", "refresh.zip", "unseen.zip"]


@pytest.fixture
def flags(tmp_path, monkeypatch):
    def choose(**on):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps({"version": "v1", "flags": on}))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return choose


def section(page, start):
    i = page.find(start)
    return page[i:page.index("</section>", i)] if i >= 0 else ""


def record(page):
    i = page.find('id="record"')
    return page[i:page.find('<details class="drawer guide', i)] if i >= 0 else ""


# --- the latest prints on a page that carries an earlier read ---------------------------------------------------

LEAD = dict(baseline="Alpaca IEX latest trade versus previous regular close", unit="%", source="alpaca-iex", zero=50,
            rows=[dict(id="SPY-intraday", topic="SPY", display="−0.59%", value=-0.59),
                  dict(id="QQQ-intraday", topic="QQQ", display="−0.04%", value=-0.04)])


def row(value, **over):
    return dict(dict(value=value, unit="%", baseline=LEAD["baseline"], source_id="alpaca-iex", status="DELAYED",
                     metric="intraday return", observed_at="2026-12-10T20:59:00+00:00"), **over)


def test_the_latest_prints_pair_each_lead_instrument_with_its_print_at_the_read():
    catalog = {"SPY-intraday": row(-2.92), "QQQ-intraday": row(-3.27)}
    band = amon_composition.latest(dict(carried=True, opening_comparison=LEAD), catalog)
    assert [(r["topic"], r["then_display"], r["now_display"]) for r in band["rows"]] == [
        ("SPY", "−0.59%", "−2.92%"), ("QQQ", "−0.04%", "−3.27%")]
    assert band["clock"] == "1:59 PM Vancouver time"
    spy, qqq = band["rows"]
    assert band["zero"] == 100 and spy["tone"] == "below" and spy["direction"] == "negative"
    assert spy["start"] + spy["length"] == pytest.approx(band["zero"])  # a bar ends on the common zero
    assert qqq["length"] == pytest.approx(100) and spy["tick"] == pytest.approx(100 - 100 * 0.59 / 3.27)
    assert band["summary"] == "SPY −2.92% now, −0.59% at the read; QQQ −3.27% now, −0.04% at the read"


@pytest.mark.parametrize("change", [dict(baseline="premarket"), dict(unit="pp"), dict(source_id="other"),
                                    dict(status="UNAVAILABLE"), dict(value=None)])
def test_no_band_unless_every_lead_instrument_has_a_comparable_current_print(change):
    catalog = {"SPY-intraday": row(-2.92), "QQQ-intraday": {**row(-3.27), **change}}
    assert amon_composition.latest(dict(carried=True, opening_comparison=LEAD), catalog) is None
    assert amon_composition.latest(dict(carried=True, opening_comparison=LEAD), {"SPY-intraday": row(-2.92)}) is None


def test_no_band_on_the_page_that_made_the_read():
    catalog = {"SPY-intraday": row(-2.92), "QQQ-intraday": row(-3.27)}
    assert amon_composition.latest(dict(carried=False, opening_comparison=LEAD), catalog) is None
    assert amon_composition.latest(dict(carried=True, opening_comparison=None), catalog) is None


# --- what is still ahead, and what has passed --------------------------------------------------------------------

def watch(expired, **more):
    return dict(dict(condition="c", phrase="Into the close", expired=expired, state="expired" if expired else "active"),
                **more)


def test_ahead_holds_only_what_is_still_ahead_at_the_page_clock():
    nxt = dict(watches=[watch(False), watch(True)], paragraphs=["p"], retired=[dict(hypothesis="r")],
               carried=[dict(hypothesis="a", expired=False, state="active"), dict(hypothesis="b", expired=False,
                                                                                    state="judged")],
               events=[dict(title="CPI", passed=""), dict(title="Real Earnings", passed="scheduled time passed")])
    split = amon_composition.ahead(dict(next=nxt, carried=False))
    assert [w["expired"] for w in split["watches"]] == [False] and split["paragraphs"] == ["p"]
    assert [c["hypothesis"] for c in split["earlier"]] == ["a"] and [e["title"] for e in split["events"]] == ["CPI"]
    past = split["past"]
    assert [w["expired"] for w in past["watches"]] == [True] and [c["hypothesis"] for c in past["earlier"]] == ["b"]
    assert [e["title"] for e in past["events"]] == ["Real Earnings"] and past["retired"] and past["paragraphs"] == []


def test_a_carried_reads_paragraphs_travel_with_its_watches():
    open_, ended = dict(watches=[watch(False)], paragraphs=["p"]), dict(watches=[watch(True)], paragraphs=["p"])
    assert amon_composition.ahead(dict(next=open_, carried=True))["paragraphs"] == ["p"]
    split = amon_composition.ahead(dict(next=ended, carried=True))
    assert split["paragraphs"] == [] and split["past"]["paragraphs"] == ["p"]
    assert amon_composition.ahead(dict(next=ended, carried=False))["paragraphs"] == ["p"]  # the read's own page


def test_the_nothing_carried_note_is_dated_or_dropped():
    note = "First edition of this session; nothing is carried forward yet."
    base = dict(since=dict(note=note, label=None), interpretation_clock="8:01 AM Vancouver time")
    assert amon_composition.since_note(dict(base, carried=False)) == note
    assert amon_composition.since_note(dict(base, carried=True)) == (
        "The 8:01 AM read had no earlier edition of this session to carry forward.")
    inherited = dict(base, carried=False, analysis_depth=dict(sessions=dict(inherited=dict(day="Wed, Dec 9"))))
    assert amon_composition.since_note(inherited) is None  # the record says what was inherited
    other = "Nothing comparable had moved by the 8:01 AM read: 3 prior-close observations repeated."
    assert amon_composition.since_note(dict(base, since=dict(note=other), carried=True)) == other
    assert amon_composition.since_note(dict(base, since=dict(note=note, label="vs premarket"))) is None


# --- one statement, once -----------------------------------------------------------------------------------------

NOTES = ["Each Change is the last trade seen before the 4:00 PM ET regular-session close, not an official closing "
         "price.", "The 20-session and 50DMA columns use daily history through Wed, Dec 9; the Thu, Dec 10 daily bar "
         "is not published yet.", "AMZN: after-hours trade, not shown."]


def tables(notes=NOTES):
    t = dict(rows=[1], change_label="Intraday vs prior close", asof="as of 1:59 PM Vancouver time", notes=notes)
    return dict(sectors=dict(t, spread_label="20-session return spread vs SPY"),
                equities=dict(t, spread_label="20-session return spread vs QQQ"))


def test_the_equity_key_keeps_every_stored_note_word_for_word():
    view = tables()
    key = amon_composition.equity_key(view, amon_composition.equity(view)["shared"])
    assert [r["term"] for r in key["rows"]] == ["vs SPY · vs QQQ", "Change", "20D · 50DMA"]
    assert key["rows"][1]["text"] == ("Intraday vs prior close, as of 1:59 PM Vancouver time; the last trade seen "
                                      "before the 4:00 PM ET regular-session close, not an official closing price.")
    assert key["rows"][2]["text"] == "Daily history through Wed, Dec 9; the Thu, Dec 10 daily bar is not published yet."
    assert key["loose"] == ["AMZN: after-hours trade, not shown."]
    assert amon_composition.equity_key(view, None) is None


def test_metals_point_to_the_key_only_on_the_same_basis():
    view = tables()
    shared = amon_composition.equity(view)["shared"]
    metals = dict(rows=[1], change_label="Intraday vs prior close", asof="as of 1:59 PM Vancouver time", notes=NOTES)
    assert amon_composition.metals_same_basis(dict(view, cross_asset=metals), shared)
    for other in (dict(asof="as of 1:01 PM Vancouver time"), dict(notes=NOTES[:1]), dict(notes=[])):
        assert not amon_composition.metals_same_basis(dict(view, cross_asset=dict(metals, **other)), shared)
    assert not amon_composition.metals_same_basis(dict(view, cross_asset=metals), None)


def test_rates_heads_drop_only_the_date_the_section_already_states():
    pv = dict(display="+14 bp", date="Wed, Dec 9")
    view = dict(macro_view=dict(basis="Wed, Dec 9", previews=dict(curve=pv, parts=dict(pv, date="Tue, Dec 8"))))
    out = amon_composition.heads(view, None)
    assert out["curve"]["date"] is None and out["parts"]["date"] == "Tue, Dec 8" and out["history"] is None
    assert pv["date"] == "Wed, Dec 9"  # the page's own view is not changed


def test_the_curve_note_drops_only_a_restatement_of_the_column_head():
    note = "Daily change versus Tue, Dec 8. Not a measurement of today's intraday reaction."
    assert amon_composition.curve_note(dict(macro_view=dict(table_note=note))) == (
        "Not a measurement of today's intraday reaction.")
    assert amon_composition.curve_note(dict(macro_view=dict(table_note="Something else."))) == "Something else."


def test_the_dated_breadth_note_keeps_its_clock_and_capture_time():
    pv = dict(kind="carried_reference", clock="10:00 AM ET (8:00 AM Vancouver time)",
              reader_limitations=[dict(clock="10:00:02 AM ET (8:00:02 AM Vancouver time)")])
    assert amon_composition.breadth_note(pv) == ("Market Lab, 10:00 AM ET (8:00 AM Vancouver time); capture began "
                                                 "10:00:02 AM ET (8:00:02 AM Vancouver time).")
    assert amon_composition.breadth_note(dict(pv, kind="section")) is None


def test_the_reads_own_window_comes_first_and_nothing_else_changes():
    depth = dict(x=1, changed=dict(rule="r", windows=[dict(kind="preceding"), dict(kind="analysis")]))
    moved = amon_composition._analysis_first(depth)
    assert [w["kind"] for w in moved["changed"]["windows"]] == ["analysis", "preceding"] and moved["x"] == 1
    assert [w["kind"] for w in depth["changed"]["windows"]] == ["preceding", "analysis"]
    assert amon_composition._analysis_first(dict(changed=dict(windows=[dict(kind="preceding")]))) is None


# --- the recorded editions ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", RECORDED)
def test_recorded_editions_never_show_the_past_as_ahead(name, flags):
    flags(**{FLAG: True, "analysis_depth": True})
    page = native(edition(name))
    ahead, past = section(page, '<section class="next ahead"'), record(page)
    assert "horizon passed" not in ahead and "time passed" not in ahead
    assert 'class="watch state-active"' not in past
    ids = set(re.findall(r'\bid="([^"]+)"', page))
    assert {h for h in re.findall(r'href="#([^"]+)"', page)} <= ids  # every fragment link lands on this page
    assert len(re.findall(r'\bid="([^"]+)"', page)) == len(ids)  # no id twice


@pytest.mark.parametrize("name", RECORDED)
def test_a_carried_page_keeps_the_editorial_unit_and_shows_the_latest_prints_inside_it(name, flags):
    """As revised by -02-R1: the headline and synthesis open the page under the read's clock label, the two clocks
    follow, and the latest prints take the place of the read's own figure inside the Take row, never before or
    between the headline and its synthesis."""
    flags(**{FLAG: False, "analysis_depth": True})
    off = native(edition(name))
    flags(**{FLAG: True, "analysis_depth": True})
    page = native(edition(name))
    assert 'class="ah-clock-group"' in page  # the explicit market-data and analysis clocks, always
    if 'class="signed since-read"' not in page:
        return
    h1, clocks, band = page.index("<h1"), page.index('class="ah-clock-group"'), page.index('class="signed since-read"')
    assert page.index('class="read-kicker"') < h1 < clocks < band
    assert "observed, not the written analysis" in page[band:band + 600]
    assert "<b>At the analysis</b>" not in page and "<b>At the analysis</b>" in off  # the band takes its place
    end = page.index("</figure>", band)
    for now, then in re.findall(r'class="value[^"]*" href="#evidence-[^"]+">([^<]+)<small>([^<]+)</small>',
                                page[band:end]):
        assert now in off and then in off  # both prints were already on the page


@pytest.mark.parametrize("name", RECORDED)
def test_ended_watch_details_are_one_disclosure_and_marks_never_stand_alone(name, flags):
    """-02-R1: an ended watch in the record keeps its question, mark and status in view; its prints and tests are
    one disclosure (closed on a phone, always shown on a wider screen by the stylesheet). Every evidence mark is
    bound to the word before it."""
    flags(**{FLAG: True, "analysis_depth": True})
    page = native(edition(name))
    assert ' <details class="cite">' not in page
    ends = r'(?=<div class="watch|<span class="eyebrow|<details|<ul class="events|<div class="continuity|</section)'
    for card in re.findall(r'<div class="watch state-[^"]+">.*?</div>' + ends, record(page), re.S):
        if '<details class="past-detail">' in card:
            assert card.index('class="question"') < card.index('class="meta"') < card.index("past-detail")


def test_the_composition_stylesheet_still_adds_no_colour_font_or_asset():
    css = (ROOT / "templates/_amon_brief_composition.css").read_text()
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(|url\(|@font-face|@import", body)
