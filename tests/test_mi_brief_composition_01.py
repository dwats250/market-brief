"""MI-BRIEF-COMPOSITION-01: the composed Brief behind the `brief_composition` flag (native reading surface only).

Flag off: the page carries none of the composition and the production page never does. Flag on: the page is
recomposed (one equity-market section, then Macro & rates, then What matters next) from views it already holds;
the composition rules name only observations that are extreme on their own stated scale, never more than three,
and draw counts of stored outcomes without a score.
"""

import json
import re
from pathlib import Path

import pytest
from test_pipeline import narrative
from test_rates_intelligence import packet_for

from market_brief import amon_composition, experiments, render

ROOT = Path(__file__).resolve().parents[1]
FLAG = "brief_composition"
MARKS = ('class="standouts"', 'class="rel-head', 'class="equity-market"', 'class="continuity"', "_composition")


@pytest.fixture
def flags(tmp_path, monkeypatch):
    def choose(**on):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps({"version": "v1", "flags": on}))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return choose


def native():
    return render.render(packet_for(), narrative(), target="amon_hen", recorded=True)[1]


def legacy():
    return render.render(packet_for(), narrative())


def test_the_flag_exists_and_is_off_in_the_repository():
    assert FLAG in experiments.FLAGS
    assert json.loads((ROOT / "config/experiments.json").read_text())["flags"][FLAG] is False


def test_flag_off_the_native_page_carries_no_composition(flags, monkeypatch):
    flags(**{FLAG: False})
    listed_off = native()
    monkeypatch.setattr(experiments, "CONFIG", ROOT / "absent.json")
    assert native() == listed_off
    assert not [mark for mark in MARKS if mark in listed_off]
    assert 'id="equities"' not in listed_off


def test_the_production_page_and_markdown_never_change(flags):
    flags(**{FLAG: False})
    off = legacy()
    flags(**{FLAG: True})
    assert legacy() == off
    assert not [mark for mark in MARKS if mark in off[1]]


def test_flag_on_recomposes_the_reading_order(flags):
    """As revised by MI-BRIEF-COMPOSITION-02: what is still ahead follows the read; the equity market, Macro & rates,
    then the record (what has passed and the state of earlier watches)."""
    flags(**{FLAG: True})
    page = native()
    ahead, equities = page.index('<section class="next ahead"'), page.index('id="equities"')
    macro, record = page.index('id="macro"'), page.index('id="record"')
    assert ahead < equities < macro < record
    assert '<section class="next">' not in page  # ahead and past are never one section
    assert page.count("<h2>Equity structure</h2>") == 1 and "<h2>Sector view</h2>" not in page
    assert page.count("<h2>What matters next</h2>") == 1 and page.count('id="macro"') == 1
    assert 'href="#explore-curve">Explore the curve</a>' not in page  # no inline jump after the 2s10s summary


def test_flag_on_keeps_every_table_row_and_evidence_anchor(flags):
    flags(**{FLAG: False})
    off = native()
    flags(**{FLAG: True})
    on = native()
    rows = lambda html: sorted(re.findall(r"<tr><td><b>[^<]+</b>", html))  # noqa: E731
    assert rows(on) == rows(off)
    anchors = lambda html: set(re.findall(r'id="(evidence-[^"]+)"', html))  # noqa: E731
    assert anchors(on) == anchors(off)
    assert ('id="sector-view"' in on) == ('id="sector-view"' in off)  # a fragment the page links to is kept


def test_a_head_sentence_is_not_repeated_in_the_disclosure_beneath_it(flags):
    flags(**{FLAG: True, "macro_relationships": True})
    page = native()
    heads = re.findall(r'<div class="rel-head[^"]*" id="([^"]+)">(.*?)</div>\s*(<details.*?</details>)', page, re.S)
    assert heads
    for ident, head, disclosure in heads:
        for sentence in re.findall(r'<p class="x-read">(.*?)</p>', head, re.S):
            assert sentence not in disclosure, ident


# --- the rules ---------------------------------------------------------------------------------------------


def participation(key="divergent", kind="section", status="measured"):
    return dict(kind=kind, status=status, clock="10:00 AM ET", indexes=[
        dict(key="NDX", name="Nasdaq-100", proxy="QQQ", status="measured", adv_display="23.0%", clock="10:00 AM ET",
             move=dict(symbol="QQQ", display="+0.09%"),
             verdict=dict(key=key, label="Flat index, weak breadth underneath")),
        dict(key="SPX", name="S&P 500", proxy="SPY", status="measured", adv_display="9.8%", clock="10:00 AM ET",
             move=dict(symbol="SPY", display="−0.47%"), verdict=dict(key="confirmed", label="Broad decline"))])


def macro_view(extreme="lowest", rank=99.6, offsets=()):
    return dict(basis="Wed, Dec 9", gap=dict(display="+14 bp"), parts=dict(sentence="Real and compensation offset."),
                previews=dict(curve=dict(date="Wed, Dec 9"),
                              history=dict(rank=rank, rank_display="100th", date="Wed, Dec 9")),
                rel=dict(history=dict(extreme=extreme, note="lowest of 300 daily entries since Sep 26, 2025"),
                         contrib=dict(rows=[dict(label="1 day")], offsets=list(offsets))))


PANEL = dict(volatility=dict(text="6.74 bp a day over the 20 days; 99.6th percentile of its last 252 readings (m)"))


def view(**parts):
    return dict(dict(participation_view=None, macro_view=None, macro=dict(panel=PANEL), sectors={}, equities={},
                     analysis_depth=None), **parts)


def test_standouts_name_only_extremes_on_a_stated_scale():
    found = amon_composition.standouts(view(participation_view=participation(), macro_view=macro_view()))
    assert [s["key"] for s in found] == ["participation-NDX", "curve", "history"]  # breadth first, then rates
    assert "23.0% of members rising" in found[0]["detail"] and found[1]["detail"].startswith("lowest of 300")
    assert found[2]["detail"].startswith("99.6th percentile of its last 252 readings; 6.74 bp a day")
    quiet = view(participation_view=participation(key="confirmed"), macro_view=macro_view(extreme=None, rank=60.0))
    assert amon_composition.standouts(quiet) == []


def test_a_carried_or_unmeasured_reading_is_never_a_standout():
    for reading in (participation(kind="carried_reference"), participation(status="not_measured"), None):
        assert amon_composition.standouts(view(participation_view=reading)) == []


def test_rank_thresholds_and_the_limit_of_three():
    for rank, expected in ((95.0, True), (94.9, False), (5.0, True), (5.1, False)):
        keys = [s["key"] for s in amon_composition.standouts(view(macro_view=macro_view(extreme=None, rank=rank)))]
        assert ("history" in keys) is expected
    crowded = view(participation_view=participation(), macro_view=macro_view(offsets=["1 day"]))
    crowded["participation_view"]["indexes"][1]["verdict"]["key"] = "divergent"
    assert len(amon_composition.standouts(crowded)) == amon_composition.MAX_STANDOUTS


def test_at_most_one_relationship_is_promoted_and_only_a_standout():
    found = amon_composition.standouts(view(participation_view=participation(), macro_view=macro_view()))
    assert amon_composition.promote(found) == dict(curve=True, history=False, parts=False)
    assert amon_composition.promote([]) == dict(curve=False, history=False, parts=False)
    only_rank = amon_composition.standouts(view(macro_view=macro_view(extreme=None)))
    assert amon_composition.promote(only_rank) == dict(curve=False, history=False, parts=False)  # no figure of it
    offset = amon_composition.standouts(view(macro_view=macro_view(extreme=None, offsets=["1 day"])))
    assert [s["key"] for s in offset] == ["history", "parts"]
    assert amon_composition.promote(offset) == dict(curve=False, history=False, parts=True)


def test_the_history_preview_uses_the_stored_statement_rank():
    preview = amon_composition.history_preview(view(macro_view=macro_view()))
    assert preview["rank_display"] == "99.6th" and preview["rank"] == 99.6
    assert amon_composition.history_preview(view(macro_view=macro_view(), macro=dict(panel={}))) is None


def table(change="Intraday vs prior close", asof="as of 8:01 AM Vancouver time", against="SPY"):
    return dict(rows=[1], change_label=change, asof=asof, notes=[],
                spread_label=f"20-session return spread vs {against}")


def test_one_footer_only_for_a_genuinely_shared_basis():
    shared = amon_composition.equity(view(sectors=table(), equities=table(against="QQQ")))["shared"]
    assert shared.startswith("Both tables: 20-session return spread against the benchmark named in the column head")
    assert "intraday vs prior close" in shared and "as of 8:01 AM Vancouver time" in shared
    differing = (dict(change="Daily change", asof="Wed, Dec 9"), dict(asof="as of 7:01 AM Vancouver time"))
    for other in differing:
        assert amon_composition.equity(view(sectors=table(**other), equities=table(against="QQQ")))["shared"] is None
    assert amon_composition.equity(view(sectors=table(), equities={}))["shared"] is None


def test_continuity_draws_counts_of_stored_outcomes_and_no_score():
    calls = dict(counts=dict(ended=6, with_verdict=3, without_verdict=3, awaiting_judgement=1, still_open=2),
                 verdict_words=[dict(word="strengthened", n=2), dict(word="weakened", n=1)],
                 window=dict(first_day="Mon, Nov 30", last_day="Thu, Dec 10"), score="No score or hit rate is given.",
                 deterministic=dict(reason="The stored criteria are prose; none is scored."))
    drawn = amon_composition.continuity(dict(earlier_calls=calls, sessions={}))
    assert [(g["label"], g["n"]) for g in drawn["groups"]] == [
        ("strengthened", 2), ("weakened", 1), ("ended without a verdict", 3)]
    assert sum(g["n"] for g in drawn["groups"]) == drawn["total"] == 6 and drawn["awaiting"] == 1
    assert not {"rate", "hit_rate", "accuracy", "percent"} & set(drawn)
    assert amon_composition.continuity(None) is None and amon_composition.continuity(dict(sessions={})) is None


def test_the_stylesheet_adds_no_colour_font_or_asset():
    css = (ROOT / "templates/_amon_brief_composition.css").read_text()
    body = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(|url\(|@font-face|@import", body)
    assert set(re.findall(r"var\(--([a-z0-9-]+)", body)) <= {
        "measure", "inset", "s1", "s2", "s3", "s4", "s5", "s6", "rule", "ink", "muted", "faint", "teal", "amber",
        "sans", "label", "label-track", "target",  # target: the foundation touch size (-02-R1)
        "section-gap", "section-pad"}  # the foundation's section rhythm (-02-R1, canonical)
