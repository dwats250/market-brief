"""First-screen accuracy (`opening_measures`): the lead figure states the span of its rows' clocks, a supporting row
names its own measure when the rows differ, and the light theme's large numerals are readable."""

import json
import re

import pytest
from test_pipeline import narrative
from test_rates_intelligence import packet_for

from market_brief import amon_measures, experiments, render
from market_brief.evidence import ROOT


def row(at, when=None):
    return dict(observed_at=at, when=when or render.compact_clock(at))


@pytest.mark.parametrize("stamps, said", [
    (["2026-12-30T13:49:00+00:00", "2026-12-30T14:00:00+00:00", "2026-12-30T14:01:00+00:00"],
     "6:49–7:01 AM Vancouver time"),
    (["2026-12-30T14:01:00+00:00", "2026-12-30T13:49:00+00:00"], "6:49–7:01 AM Vancouver time"),
    (["2026-12-30T18:58:00+00:00", "2026-12-30T19:01:00+00:00"], "11:58 AM–12:01 PM Vancouver time"),
    (["2026-12-29T20:59:00+00:00", "2026-12-30T14:01:00+00:00"],
     "Tue, Dec 29 · 1:59 PM to Wed, Dec 30 · 7:01 AM Vancouver time"),
    (["2026-12-28", "2026-12-29"], "Mon, Dec 28 to Tue, Dec 29"),
    (["2026-12-30T16:02:10+00:00", "2026-12-30T16:02:50+00:00"], ""),  # one clock: the caption is right already
    (["2026-12-29", "2026-12-30T14:01:00+00:00"], ""), (["2026-12-29", None], "")])
def test_the_span_of_the_rows_clocks(stamps, said):
    assert amon_measures.clock_span([row(s) for s in stamps]) == said


def ref(topic, measure, display="−0.17%"):
    return dict(id="x", topic=topic, label=f"{render.instrument_label(topic)} · {measure}", display=display, when="w")


def test_each_row_names_its_measure_only_when_the_measures_differ():
    mixed = [ref("SPY", "vs 50DMA"), ref("QQQ", "Premarket vs prior close"), ref("NVDA", "vs QQQ · 20 sessions"),
             ref("XLE", "Intraday vs prior close")]
    assert [r["label"] for r in amon_measures.support_rows(mixed)] == [
        "SPY · vs 50-day average", "QQQ · premarket vs prior close", "NVDA · vs QQQ · 20 sessions",
        "Energy · XLE · intraday vs prior close"]
    assert amon_measures.support_rows([mixed[1], ref("SPY", "Premarket vs prior close")]) is None
    assert amon_measures.support_rows([]) is None
    assert amon_measures.support_rows([mixed[0], dict(mixed[1], label="A release")]) is None


@pytest.fixture
def switch(tmp_path, monkeypatch):
    monkeypatch.setattr(experiments, "active", lambda: [])

    def choose(start):
        path = tmp_path / "flags.json"
        path.write_text(json.dumps(dict(flags={amon_measures.FLAG: start is not None},
                                        **{amon_measures.FLAG: dict(from_session=start)})))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return choose


def page(packet, story):
    return render.render(packet, story, target="amon_hen")[1]


def test_the_page_changes_only_from_the_first_session_and_only_where_it_was_wrong(switch):
    packet, story = packet_for(), narrative()
    story["take"] = dict(text="A take.", evidence_ids=["treasury-10y", "treasury-10y-change", "nyfed-sofr"])
    session = packet["run"]["session"]["date"]
    switch(None)
    off = page(packet, story)
    switch("2099-01-01")
    assert page(packet, story) == off
    switch(session)
    on = page(packet, story)
    aside = lambda html: re.search(r'<aside class="support".*?</aside>', html, re.S)[0]  # noqa: E731
    captions = [re.search(r'class="caption">Supporting observation<span>(.*?)</span>', aside(h))[1] for h in (off, on)]
    assert captions[0].startswith(captions[1]) and len(captions[1]) < len(captions[0])
    labels = re.findall(r"<dt>(.*?)</dt>", aside(on))
    assert len(labels) == 3 and all(" · " in label for label in labels)
    values = lambda html: re.findall(r"<dd.*?</dd>", aside(html))  # noqa: E731
    assert values(on) == values(off)


def test_the_committed_file_has_it_off_and_undated():
    committed = json.loads((ROOT / "config/experiments.json").read_text())
    assert committed["flags"][amon_measures.FLAG] is False
    assert committed[amon_measures.FLAG] == dict(from_session=None)


def test_a_fault_never_costs_the_page(switch, monkeypatch, capsys):
    packet = packet_for()
    switch(None)
    off = page(packet, narrative())
    switch(packet["run"]["session"]["date"])
    monkeypatch.setattr(amon_measures, "support_rows", None)
    assert page(packet, narrative()) == off and "left out (TypeError)" in capsys.readouterr().out


def luminance(colour):
    parts = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = (c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def test_the_numerals_are_readable_in_the_light_theme_and_unchanged_in_the_dark():
    read = lambda name: (ROOT / "templates" / name).read_text()  # noqa: E731
    foundation, brief = read("amon-foundation.css"), read("_amon_brief.css")
    assert "color:var(--rate-up)" in read("_amon_brief_measures.css")
    rate = re.search(r'data-theme="light"\]\{--rate-up:(#\w+)', brief)[1]
    paper = re.search(r'data-theme="light"\]\{color-scheme:light;--paper:(#\w+)', read("brief.html.j2"))[1]
    light, dark = sorted((luminance(rate), luminance(paper)), reverse=True)
    assert (light + 0.05) / (dark + 0.05) >= 4.5
    assert re.search(r"--rate-up:(#\w+)", foundation)[1] == re.search(r"--frost:(#\w+)", foundation)[1]
