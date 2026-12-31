"""One "Figures on this page" drawer (`figures_drawer`): it holds every figure the former drawers held, each linked to
its evidence row; the shared date is stated once and any other date is carried; every link to a group arrives."""

import json
import re
from html import unescape
from html.parser import HTMLParser

import pytest
from test_funding_scale import prepared
from test_pipeline import fixture_packet, narrative

from market_brief import amon_drawer, amon_funding, experiments, render
from market_brief.evidence import ROOT

FORMER = re.compile(r'<details class="cite proof">.*?</details>', re.S)


@pytest.fixture
def switch(tmp_path, monkeypatch):
    monkeypatch.setattr(experiments, "active", lambda: ["macro_relationships"])

    def choose(start, *others):
        names = [amon_drawer.FLAG, *others]
        path = tmp_path / "flags.json"
        path.write_text(json.dumps(dict(
            flags={"macro_relationships": True, "brief_composition": True, **dict.fromkeys(names, start is not None)},
            **{n: dict(from_session=start) for n in names})))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return choose


def page(packet):
    return render.render(packet, narrative(), target="amon_hen")[1]


def drawer(html):
    start = html.index('id="exact-values"')
    return html[start:html.index("</details>", start)]


class Tree(HTMLParser):
    """Each id's enclosing <details>, by their ids, and every in-page link."""

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.open, self.around, self.links = [], {}, []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get("id"):
            assert attrs["id"] not in self.around, f"{attrs['id']} twice"
            self.around[attrs["id"]] = list(self.open)
        if tag == "details":
            self.open.append(attrs.get("id"))
        if (attrs.get("href") or "").startswith("#"):
            self.links.append(attrs["href"][1:])

    def handle_endtag(self, tag):
        if tag == "details":
            self.open.pop()


# -- the switch -----------------------------------------------------------------------------------------------------

def test_the_committed_file_has_it_off_and_undated():
    committed = json.loads((ROOT / "config/experiments.json").read_text())
    assert committed["flags"][amon_drawer.FLAG] is False and committed[amon_drawer.FLAG] == dict(from_session=None)


@pytest.mark.parametrize("make", [prepared, fixture_packet])
def test_an_earlier_session_is_byte_identical(switch, make):
    packet = make()
    switch(None)
    off = page(packet)
    switch("2099-01-01")
    assert page(packet) == off


# -- nothing is lost, everything arrives ------------------------------------------------------------------------------

@pytest.mark.parametrize("make", [prepared, fixture_packet])
def test_every_former_figure_keeps_its_value_and_its_link(switch, make):
    packet = make()
    switch(None)
    before = page(packet)
    held = FORMER.findall(before[before.index('id="equities"'):] if 'id="equities"' in before else before)
    if 'id="exact-values"' in before:
        start = before.index('id="exact-values"')
        held.append(before[start:before.index("</section>", start)])
    former = {i: v for part in held for i, v in re.findall(
        r'<a href="#(evidence-[^"]+)">[^<]*</a><b>(.*?)</b>', part)}
    switch(packet["run"]["session"]["date"])
    after = page(packet)
    now = dict(re.findall(r'<a href="#(evidence-[^"]+)" aria-label="[^"]+">(.*?)</a>', drawer(after)))
    assert former and {i: v.replace(" % rate", "%") for i, v in former.items()}.items() <= now.items()
    assert f"· {len(now)} linked to their evidence" in drawer(after)
    tree = Tree(after)
    assert not [link for link in tree.links if link not in tree.around]
    groups = {i for i in Tree(before).around if i.startswith("values-") or i == "exact-values"}
    assert groups <= set(tree.around), "every former anchor still resolves"
    for ident, around in tree.around.items():
        if ident.startswith("values-"):
            assert around == ["sources-coverage", "exact-values"], ident
    assert after.index('id="exact-values"') < after.index('id="evidence-ledger"')


def test_the_reading_path_keeps_one_small_link_for_each_former_drawer(switch):
    packet = fixture_packet()
    switch(packet["run"]["session"]["date"])
    path = page(packet).split('id="sources-coverage"')[0]
    links = re.findall(r'<p class="values-link figures-link"><a href="#([^"]+)">Figures</a></p>', path)
    assert links and len(links) == len(set(links)) and "View exact values" not in path


def test_a_group_opens_through_the_pages_own_script(switch):
    packet = prepared()
    switch(packet["run"]["session"]["date"])
    script = page(packet).rsplit("<script>", 1)[1]
    assert "node = node.parentElement" in script and "if (node.tagName === 'DETAILS') node.open = true" in script
    assert "addEventListener('hashchange', reveal)" in script


# -- the tables -------------------------------------------------------------------------------------------------------

DAY, OTHER, CLOCK = "Tue, Dec 29", "Mon, Dec 28", "7:00 AM Vancouver time"


def ref(ident, topic, measure, display, when=DAY):
    return dict(id=ident, topic=topic, label=f"{render.instrument_label(topic)} · {measure}", display=display,
                when=when, anchor=True, anchor_id=f"evidence-{ident}")


def view(sectors=(), equities=(), groups=()):
    return dict(composition=True, macro_view=dict(value_groups=list(groups)),
                sectors=dict(rows=[1], proof=list(sectors)), equities=dict(rows=[1], proof=list(equities)))


def equity(symbol, when, measure="Premarket vs prior close", suffix="intraday"):
    return [ref(f"{symbol}-{suffix}", symbol, measure, "+1.00%", when),
            ref(f"{symbol}-r20", symbol, "20-session return", "+2.00%"),
            ref(f"{symbol}-spread20", symbol, "vs QQQ · 20 sessions", "+3.00 pp"),
            ref(f"{symbol}-dma50", symbol, "vs 50DMA", "+4.00%")]


def only(composed, ident):
    return next(g for g in composed["groups"] if g["id"] == ident)


def test_the_shared_date_is_computed_and_a_whole_columns_clock_stands_in_its_head():
    composed = amon_drawer.compose(view(equities=equity("AAPL", CLOCK) + equity("MSFT", CLOCK)), {})
    assert composed["date"] == DAY and composed["total"] == 8 and composed["clocks"] is True
    group = only(composed, "values-mega-caps")
    assert group["table"]["heads"] == [dict(text="vs QQQ", own=""), dict(text="Change", own="7:00 AM"),
                                       dict(text="20 sessions", own=""), dict(text="vs 50DMA", own="")]
    assert not any(c["own"] for row in group["table"]["rows"] for c in row["cells"])
    assert group["note"] == "vs QQQ: 20-session return spread. Change: premarket vs prior close."


def test_a_figure_of_another_date_or_clock_carries_its_own():
    rows = equity("AAPL", CLOCK) + equity("MSFT", "6:59 AM Vancouver time")
    rows[1]["when"] = OTHER
    table = only(amon_drawer.compose(view(equities=rows), {}), "values-mega-caps")["table"]
    assert [[c["own"] for c in row["cells"]] for row in table["rows"]] == [["", "7:00 AM", OTHER, ""],
                                                                           ["", "6:59 AM", "", ""]]
    assert not any(h["own"] for h in table["heads"])


def test_instruments_with_different_change_measures_each_name_theirs():
    rows = equity("XLI", CLOCK) + equity("XLE", DAY, "Daily return", "daily")
    group = only(amon_drawer.compose(view(sectors=rows), {}), "values-sectors")
    assert [row["cells"][1]["own"] for row in group["table"]["rows"]] == [
        "Premarket vs prior close, 7:00 AM", "Daily return, Tue, Dec 29"]
    assert "Change:" not in group["note"]


def test_a_missing_figure_is_a_dash_and_said():
    rows = equity("AAPL", CLOCK) + equity("MSFT", CLOCK)[1:]
    group = only(amon_drawer.compose(view(equities=rows), {}), "values-mega-caps")
    assert group["table"]["rows"][1]["cells"][1] is None
    assert group["note"].endswith("A dash: no figure in this edition.")


def test_a_rates_figure_only_the_ledger_holds_is_not_shown_as_missing():
    groups = [dict(id="values-nominal", refs=[ref("treasury-3m", "US 3M", "Daily par yield", "4.47%"),
                                              ref("treasury-2y", "US 2Y", "Daily par yield", "4.85%"),
                                              ref("treasury-2y-change", "US 2Y", "Daily change", "0 bp")])]
    row = dict(id="treasury-3m-change", topic="US 3M", metric="daily yield change", unit="bp", value=-3,
               observed_at="2026-12-29", status="CLOSED")
    status = next(iter(sorted(amon_drawer.USABLE)))
    held = amon_drawer.compose(view(groups=groups), {row["id"]: dict(row, status=status)})
    cell = only(held, "values-nominal")["table"]["rows"][0]["cells"][1]
    assert cell["display"] == "−3 bp" and cell["anchor_id"] == "evidence-treasury-3m-change" and held["total"] == 4
    unusable = amon_drawer.compose(view(groups=groups), {row["id"]: dict(row, status="UNAVAILABLE")})
    assert only(unusable, "values-nominal")["table"]["rows"][0]["cells"][1] is None


def test_a_figure_that_fits_no_table_and_a_group_left_empty_are_still_there():
    groups = [dict(id="values-nominal", refs=[ref("treasury-7y", "US 7Y", "Daily par yield", "4.9%", OTHER)]),
              dict(id="values-history", refs=[ref("treasury-2y-change-20s", "US 2Y", "Twenty-session yield change",
                                                  "+11 bp")])]
    composed = amon_drawer.compose(view(groups=groups), {})
    assert [r["id"] for r in only(composed, "values-nominal")["listed"]] == ["treasury-7y"]
    assert only(composed, "values-history")["note"] == "Changes over 5 and 20 days are in the tables above."


def test_with_the_funding_picture_each_daily_change_states_the_day_it_is_from_once(switch):
    packet = prepared()
    switch(packet["run"]["session"]["date"], amon_funding.FLAG)
    held = drawer(page(packet))
    funding = held[held.index('id="values-funding"'):]
    prior = render.short_date(packet["rates"]["funding"]["sofr"]["prior_date"])
    assert f"1 day: from {prior}." in funding and "SOFR, 1 day" not in funding and "SOFR range" in funding


def test_without_the_composed_page_or_after_a_fault_the_former_drawers_stay(switch, monkeypatch, capsys):
    packet = prepared()
    switch(None)
    off = page(packet)
    assert amon_drawer.compose(dict(view(), composition=None), {}) is None
    switch(packet["run"]["session"]["date"])
    monkeypatch.setattr(amon_drawer, "Figures", None)
    assert page(packet) == off and "left out (TypeError)" in capsys.readouterr().out


def test_every_figure_link_says_what_it_is(switch):
    packet = fixture_packet()
    switch(packet["run"]["session"]["date"])
    for label, shown in re.findall(r'aria-label="([^"]+)">([^<]+)</a>', drawer(page(packet))):
        assert unescape(label).endswith(f": {unescape(shown)}") and len(label) > len(shown) + 3


def test_the_stylesheet_names_only_the_drawers_own_classes_and_known_tokens():
    css = re.sub(r"/\*.*?\*/", "", (ROOT / "templates/_amon_brief_figures.css").read_text(), flags=re.S)
    for selector in re.findall(r"([^{}]+)\{", css):
        assert all(re.match(r"\.figures", part.strip()) for part in selector.split(",")), selector
    assert not re.search(r"#[0-9a-f]{3,6}\b|url\(|@import", css)
