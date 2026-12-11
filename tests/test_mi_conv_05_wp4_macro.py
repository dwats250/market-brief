"""MI-CONVERGENCE-05 WP4: the Macro & rates relationships behind the `macro_relationships` flag.

Flag off: byte-identical to the base (digests of the macro section, generated from a clean export of 53dd433, on the
repository's synthetic rates fixture and on the recorded editions in local/inputs, which skip when absent). Flag on:
every new number traces to the packet, legs on different dates are never combined, every figure has its text
equivalent, nothing is drawn without its data, and the "not observed" lines appear only under their stated condition.
"""

import hashlib
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest
from test_amon_brief_03 import edition, native
from test_pipeline import narrative
from test_rates_intelligence import packet_for

from market_brief import amon_macro, experiments, render
from market_brief.render import formatted

ROOT = Path(__file__).resolve().parents[1]
BASE_COMMIT = "53dd433"
PINNED = {  # sha256 of the flag-off <section id="macro">, base commit 53dd433
    "synthetic": "a808d08818a87d0096abc0e2dbfa0766688a55a66f73531d638c435b2f37c525",
    "close.zip": "440845e2636fc0420affc00675e85b4ad4e431c9874c82b30cae6a1ec41865c3",
    "unseen.zip": "ba7b89cccc98c533c6a59d9538708222b25a52d375845132d51da9532dd7258d",
    "rates.zip": "a69b0345bbf563654d13f26ce55bd79d22b87ce40823bdc0f340dfa2fb27502b",
    "pre.zip": "b2911e8a47c3d5d0f3c0599a40068660a1e75ffe96466436bc38940a591335ff",
    "quiet.zip": "6e7ed9d23d19c52161411d463988a63dae4ec75e236d61fabf00215e1bfc30f0",
}


def macro(html):
    section = html[html.index('<section class="macro" id="macro">'):]
    return section[:section.index("</section>")]


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.fixture
def flags(tmp_path, monkeypatch):
    """`flags(True)` points the flag file at one with the flag on; `flags(False)` at one that lists it off."""
    def choose(on):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps({"version": "v1", "flags": {amon_macro.FLAG: on}}))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return choose


@pytest.fixture
def wired(monkeypatch):
    """Hands `macro_composition` the packet, as the render wiring does (the packet is the evidence's own)."""
    held = {}
    catalog, composition = render.evidence_catalog, render.macro_composition

    def keep(packet):
        held["packet"] = packet
        return catalog(packet)

    monkeypatch.setattr(render, "evidence_catalog", keep)
    monkeypatch.setattr(render, "macro_composition",
                        lambda view, frozen, cat, packet=None: composition(view, frozen, cat, packet or held["packet"]))


def synthetic(packet=None):
    return render.render(packet or packet_for(), narrative(), target="amon_hen", recorded=True)[1]


class Outside(HTMLParser):
    """The text a reader sees without opening any disclosure."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth, self.parts = 0, []

    def handle_starttag(self, tag, attrs):
        self.depth += tag == "details"

    def handle_endtag(self, tag):
        self.depth -= tag == "details"

    def handle_data(self, data):
        if not self.depth and data.strip():
            self.parts.append(" ".join(data.split()))


def closed_text(html):
    parser = Outside()
    parser.feed(macro(html))
    return parser.parts


# --- flag off: byte-identical ---------------------------------------------------------------------------------

def test_the_committed_flag_is_off():
    assert amon_macro.enabled() is False


def test_flag_off_synthetic_section_is_byte_identical_to_the_base(flags, wired):
    assert digest(macro(synthetic())) == PINNED["synthetic"]  # the committed config: flag absent or off
    flags(False)
    assert digest(macro(synthetic())) == PINNED["synthetic"]


def test_flag_on_without_the_packet_changes_nothing(flags):
    """Handed no packet the extension has nothing to draw: it returns the composition it was given, untouched."""
    flags(True)
    composition = dict(basis="Wed, Dec 9")
    assert amon_macro.extend(composition, {}, {}, {}, None) is composition and composition == dict(basis="Wed, Dec 9")


@pytest.mark.parametrize("name", ["close.zip", "unseen.zip", "rates.zip", "pre.zip", "quiet.zip"])
def test_flag_off_recorded_editions_are_byte_identical_to_the_base(name, flags, wired):
    ed = edition(name)
    flags(False)
    assert digest(macro(native(ed))) == PINNED[name]


def test_flag_off_whole_page_equals_a_page_with_no_flag_entry(flags, wired, tmp_path, monkeypatch):
    ed = edition("close.zip")
    flags(False)
    off = native(ed)
    monkeypatch.setattr(experiments, "CONFIG", tmp_path / "absent.json")
    assert native(ed) == off


# --- flag on: what is drawn, and where it comes from ----------------------------------------------------------

def rows_of(packet):
    return {r["id"]: r for r in [*packet["observations"], *packet["derived"]]}


def test_history_path_is_the_packets_own_2s10s_and_ends_on_its_derived_row(flags, wired):
    packet = packet_for()
    flags(True)
    html = synthetic(packet)
    section = macro(html)
    series = packet["rates_history"]["treasury"]["series"]
    spread = [round(r["values"]["10Y"] * 100) - round(r["values"]["2Y"] * 100) for r in series]
    own = rows_of(packet)["treasury-2s10s"]["value"]
    assert spread[-1] == round(own) and series[-1]["date"] == packet["curve"]["observed_at"]
    assert f"2s10s over {len(series)} Treasury entries" in section
    group = section[section.index('id="values-curve-history"'):]
    group = group[:group.index("</dl>")]
    for value in (spread[0], max(spread), min(spread), spread[-1]):
        assert f"<b>{amon_macro.plain_bp(value)}</b>" in group
    assert group.count("<b>") == 4
    assert 'href="#values-curve-history"' in section, "the path links to its exact values"
    assert "values-curve-history" in html.split('id="exact-values"')[0] or 'id="values-curve-history"' in html


def test_every_figure_has_a_text_equivalent(flags, wired):
    flags(True)
    section = macro(synthetic())
    plots = re.findall(r'<div class="sf-plot" role="img" aria-label="([^"]+)"', section)
    assert plots
    for label in plots:
        assert label and section.count(label) >= 2, "the aria-label sentence is also visible text"
    for block in re.findall(r'<figure class="contribfig".*?</figure>', section, re.S):
        assert block.count('class="cf-row"') >= 2
        for row in re.findall(r'<li class="cf-row">.*?</li>', block, re.S):
            assert re.search(r"real yield .*?bp.*inflation compensation .*?bp.*10-year .*?bp", row, re.S)
    assert 'class="sf-pt"' in section and re.search(r'<svg[^>]*aria-hidden="true"', section)


def test_every_new_object_has_a_source_line(flags, wired):
    flags(True)
    section = macro(synthetic())
    figures = list(re.finditer(r'<figure class="(?:spreadfig|contribfig|alignfig)"', section))
    assert figures
    for found in figures:
        after = section[found.end():]
        after = after[:min(i for i in (after.find("<figure"), after.find("<details"), len(after)) if i >= 0)]
        assert 'class="ah-source-line"' in after, section[found.start():found.start() + 60]
    pattern = r'<div class="values-group" id="(values-[a-z-]+)">(.*?)(?=<div class="values-group"|</div></details>)'
    groups = re.findall(pattern, section, re.S)
    assert groups
    for ident, body in groups:
        assert 'class="ah-source-line"' in body, ident


def test_contribution_replaces_the_sentences_it_restates(flags, wired):
    off_html = synthetic()
    flags(True)
    on = macro(synthetic())
    assert 'class="contribfig"' in on and "nominal −12 = real −11 + inflation compensation −1 bp" in macro(off_html)
    assert "nominal −12 = real −11 + inflation compensation −1 bp" not in on


def test_same_date_legs_are_the_only_ones_compared_in_the_synthetic_fixture(flags, wired):
    """The fixture's SOFR and EFFR are Nov 19 while the Treasury entry is Nov 20: no 2-year gap, no policy line."""
    flags(True)
    section = macro(synthetic())
    assert "above EFFR" not in section and "market-implied" not in section and "Not observed" not in section


# --- unit behaviour of the composers --------------------------------------------------------------------------

def spread_packet(rows, observed=None):
    series = [dict(date=d, values={"2Y": a, "10Y": b}) for d, a, b in rows]
    return dict(rates_history=dict(treasury=dict(series=series))), observed or rows[-1][0]


def days(n, start=1):
    return [f"2026-{(i // 28) + 1:02d}-{(i % 28) + 1:02d}" for i in range(start, start + n)]


def path(n=30, flat=False):
    return [(d, 4.00, 4.10 + (0 if flat else 0.01 * (i % 7))) for i, d in enumerate(days(n))]


def catalog_for(rows, value=None):
    last = rows[-1]
    return {"treasury-2s10s": dict(value=round(100 * (last[2] - last[1])) if value is None else value)}


def test_history_needs_same_date_legs_and_the_editions_own_last_point():
    rows = path()
    packet, observed = spread_packet(rows)
    assert amon_macro.spread_history(packet, catalog_for(rows), observed)["count"] == 30
    assert amon_macro.spread_history(packet, catalog_for(rows), days(31)[-1]) is None, "last entry is not the edition's"
    assert amon_macro.spread_history(packet, catalog_for(rows, value=99), observed) is None, "last point is not its row"
    assert amon_macro.spread_history(packet, {}, observed) is None
    broken = [list(r) for r in rows]
    broken[5][1] = None  # a missing leg is never filled
    packet, observed = spread_packet([tuple(r) for r in broken])
    assert amon_macro.spread_history(packet, catalog_for(rows), observed) is None


def test_history_ignores_entries_after_the_editions_own_date():
    rows = path()
    packet, observed = spread_packet(rows)
    base = amon_macro.spread_history(packet, catalog_for(rows), observed)
    later = dict(date="2099-01-01", values={"2Y": 1.0, "10Y": 9.0})
    packet["rates_history"]["treasury"]["series"].append(later)
    assert amon_macro.spread_history(packet, catalog_for(rows), observed) == base


def test_history_draws_the_zero_line_only_when_the_path_reaches_it():
    rows = path()
    packet, observed = spread_packet(rows)
    assert amon_macro.spread_history(packet, catalog_for(rows), observed)["zero"] is None
    crossing = [(d, 4.05, 4.00 + 0.02 * (i - 8)) for i, d in enumerate(days(30))]
    packet, observed = spread_packet(crossing)
    drawn = amon_macro.spread_history(packet, catalog_for(crossing), observed)
    assert drawn["zero"] is not None and "below zero on" in drawn["sentence"]


def test_history_has_nothing_to_draw_when_flat_short_or_absent():
    flat = path(flat=True)
    packet, observed = spread_packet(flat)
    assert amon_macro.spread_history(packet, catalog_for(flat), observed) is None
    short = path(10)
    packet, observed = spread_packet(short)
    assert amon_macro.spread_history(packet, catalog_for(short), observed) is None
    assert amon_macro.spread_history({}, {}, "2026-01-01") is None


def rates_block(rows, observed="2026-12-09"):
    """rows: {horizon: (nominal, real, comp, since)}"""
    def leg(i):
        return {h: dict(bp=v[i], since=v[3]) for h, v in rows.items()}
    return dict(rates=dict(nominal_ok=True, real_ok=True, observed_at=observed, horizons={"10Y": leg(0)},
                           real={"10Y": leg(1)}, compensation={"10Y": leg(2)}))


def test_contribution_draws_offsets_and_reconciles_each_horizon():
    packet = rates_block({"1d": (-9, -7, -2, "2026-12-08"), "5s": (-15, -10, -5, "2026-12-02"),
                          "20s": (4, 15, -11, "2026-11-09")})
    out = amon_macro.contribution(packet, "2026-12-09", [], render.short_date)
    assert [r["label"] for r in out["rows"]] == ["1 day", "5 days", "20 days"] and out["offsets"] == ["20 days"]
    assert "real yield rose 15 bp" in out["sentence"] and "inflation compensation fell 11 bp" in out["sentence"]
    assert all(r["nominal"] == r["real"] + r["comp"] for r in out["rows"])
    # legs on different dates, or legs that do not add up, are not drawn
    packet = rates_block({"1d": (-9, -7, -2, "2026-12-08"), "5s": (-15, -10, -5, "2026-12-02"),
                          "20s": (4, 15, -11, "2026-11-09")})
    packet["rates"]["real"]["10Y"]["20s"]["since"] = "2026-11-10"
    packet["rates"]["horizons"]["10Y"]["5s"]["bp"] = -9
    out = amon_macro.contribution(packet, "2026-12-09", ["treasury-real-10y"], render.short_date)
    assert out is None or [r["label"] for r in out["rows"]] == ["1 day"]  # one horizon is too few to draw


def test_contribution_is_quiet_without_an_offset_or_a_citation_and_without_its_data():
    steady = rates_block({"1d": (-2, -1, -1, "2026-12-08"), "5s": (-4, -2, -2, "2026-12-02"),
                          "20s": (-6, -3, -3, "2026-11-09")})
    assert amon_macro.contribution(steady, "2026-12-09", [], render.short_date) is None
    assert amon_macro.contribution(steady, "2026-12-09", ["treasury-real-10y-change"], render.short_date)
    assert amon_macro.contribution(steady, "2026-12-08", ["treasury-real-10y-change"], render.short_date) is None
    assert amon_macro.contribution({}, "2026-12-09", [], render.short_date) is None


def policy_catalog(two_at="2026-12-09", effr_at="2026-12-09", sofr_at="2026-12-09"):
    return {"treasury-2y": dict(value=4.78, observed_at=two_at), "nyfed-effr": dict(value=3.89, observed_at=effr_at),
            "nyfed-sofr": dict(value=3.91, observed_at=sofr_at)}


def test_policy_states_both_dates_and_that_no_policy_path_is_observed():
    out = amon_macro.policy({}, policy_catalog(), "2026-12-09", render.short_date)
    assert "89 bp above EFFR (3.89%), both Wed, Dec 9" in out["text"] and "87 bp above SOFR" in out["text"]
    assert "not observed" in out["not_observed"] and "not a forecast" in out["not_observed"]
    assert [r["display"] for r in out["rows"]] == ["+89 bp", "+87 bp"]


def test_policy_does_not_combine_legs_from_different_dates():
    assert amon_macro.policy({}, policy_catalog(effr_at="2026-12-08"), "2026-12-09", render.short_date) is None
    out = amon_macro.policy({}, policy_catalog(sofr_at="2026-12-08"), "2026-12-09", render.short_date)
    assert "SOFR" not in out["text"] and len(out["rows"]) == 1
    assert amon_macro.policy({}, {}, "2026-12-09", render.short_date) is None


def strip_inputs(cited=("Rates", "Metals"), real_at="2026-12-09", gld_at="2026-12-09", extra=()):
    row = lambda unit, value, topic, at, metric: dict(unit=unit, value=value, topic=topic, observed_at=at,  # noqa: E731
                                                       metric=metric)
    catalog = {"treasury-real-10y-change": row("bp", -7, "US 10Y real", real_at, "daily real yield change"),
               "GLD-daily": row("%", 2.36, "GLD", gld_at, "daily return"),
               "SLV-daily": row("%", 4.44, "SLV", "2026-12-09", "daily return"),
               "SPY-daily": row("%", 0.01, "SPY", "2026-12-09", "daily return")}
    catalog.update({k: dict(value=1, observed_at="2026-12-09", topic=k, unit="%", metric="x") for k in extra})
    return dict(prominence=dict(cited=list(cited))), catalog


def make_strip(view, catalog):
    return amon_macro.strip(view, catalog, {}, render.short_date, render.compact_clock, formatted,
                            render.instrument_label, lambda r: render.reader_metric_label(r))


def test_strip_needs_the_analysis_to_cite_both_rates_and_metals():
    view, catalog = strip_inputs()
    assert make_strip(view, catalog)["cells"]
    for cited in (("Rates",), ("Metals",), ()):
        assert make_strip(dict(prominence=dict(cited=list(cited))), catalog) is None


def test_strip_keeps_only_entries_on_the_rates_own_date():
    view, catalog = strip_inputs(gld_at="2026-12-10")
    out = make_strip(view, catalog)
    assert [c["name"] for c in out["cells"]] == ["US 10Y real", "SLV", "SPY"]
    view, catalog = strip_inputs(real_at="2026-12-10T20:00:00Z")  # a timestamped rate shares no daily clock
    assert make_strip(view, catalog) is None


def test_not_observed_line_names_only_what_is_missing_and_only_with_the_strip():
    view, catalog = strip_inputs()
    both = make_strip(view, catalog)["not_observed"]
    assert both.startswith("Not observed: a dollar or currency series and a credit-spread series")
    view, catalog = strip_inputs(extra=("DXY",))
    only_credit = make_strip(view, catalog)["not_observed"]
    assert "credit-spread" in only_credit and "dollar" not in only_credit
    view, catalog = strip_inputs(extra=("DXY", "HYG"))
    assert make_strip(view, catalog)["not_observed"] == ""
    view, catalog = strip_inputs(cited=("Rates",))
    assert make_strip(view, catalog) is None


# --- recorded editions ----------------------------------------------------------------------------------------

def test_a_rates_led_recorded_edition_gets_the_relationships(flags, wired):
    ed = edition("close.zip")
    flags(True)
    section = macro(native(ed))
    assert "values-curve-history" in section and "market-implied policy path" in section
    assert 'class="spreadfig"' in section or 'class="contribfig"' in section


@pytest.mark.parametrize("name", ["quiet.zip", "pre.zip", "data_only.zip"])
def test_quiet_editions_keep_a_closed_page_that_is_unchanged(name, flags, wired):
    """Nothing in the reading flow (outside every disclosure) changes unless the analysis cites the relationship."""
    ed = edition(name)
    flags(False)
    off = native(ed)
    flags(True)
    on = native(ed)
    cited = 'class="relation"' in macro(off) and 'aria-label="In the analysis"' in macro(off)
    if cited:
        pytest.skip("this edition cites rates")
    assert closed_text(on) == closed_text(off)


def test_the_stylesheet_uses_only_the_foundation_tokens():
    css = (ROOT / "templates/_amon_brief_macro.css").read_text()
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b", css) and "url(" not in css and "@import" not in css
    assert "font-family" not in css and "@font-face" not in css
    assert set(re.findall(r"var\((--[a-z0-9-]+)", css)) <= {
        "--sans", "--s1", "--s2", "--s3", "--s4", "--s5", "--inset", "--faint", "--muted", "--ink", "--line", "--rule",
        "--teal", "--paper"}


def test_every_contribution_number_is_a_derived_row_of_the_packet(flags, wired):
    packet = packet_for()
    rows = rows_of(packet)
    flags(True)
    section = macro(synthetic(packet))
    figure = re.search(r'<figure class="contribfig".*?</figure>', section, re.S).group(0)
    shown = [int(n.replace("−", "-")) for n in re.findall(r"</span> ([+−]?\d+) bp</span>", figure)]
    suffix = {"1 day": "", "5 days": "-5s", "20 days": "-20s"}
    expected = []
    for label in re.findall(r'<p class="cf-when">([^<]+)<', figure):
        end = suffix[label]
        expected += [round(rows[f"{stem}{end}"]["value"]) for stem in
                     ("treasury-real-10y-change", "treasury-10y-inflation-comp-change", "treasury-10y-change")]
    assert shown == expected and shown


def test_the_policy_gap_is_the_difference_of_two_rows_the_packet_holds():
    catalog = policy_catalog()
    out = amon_macro.policy({}, catalog, "2026-12-09", render.short_date)
    assert out["rows"][0]["display"] == amon_macro.bp_text(round(100 * (catalog["treasury-2y"]["value"]
                                                                       - catalog["nyfed-effr"]["value"])))
    assert set(out["rows"][0]["ids"]) <= set(catalog)


def test_without_retained_history_nothing_new_is_drawn(flags, wired):
    """A packet with no `rates_history` (an edition from before the history, or a Treasury outage) draws no path,
    no contribution view and no 2-year comparison; the section is its flag-off self apart from source lines."""
    from test_rates_intelligence import packet_for as build
    from test_rates_intelligence import raw_input
    packet = build(raw_input(history=False))
    flags(False)
    off = macro(synthetic(packet))
    flags(True)
    on = macro(synthetic(packet))
    assert 'class="spreadfig"' not in on and 'class="contribfig"' not in on and "values-curve-history" not in on
    assert "market-implied" not in on and "Not observed" not in on
    assert re.sub(r'<span class="ah-source-line">.*?</span>', "", on) == off
