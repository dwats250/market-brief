"""AH-BRIEF-03: the shared foundation, the owner findings on the native Brief, and editorial prominence."""

import json
import re
from pathlib import Path

import pytest
from test_market_state import hourly, opening_record

from market_brief import amon_replay, amon_sections, experiments
from market_brief.continuity import admit_interpretation
from market_brief.render import macro_prominence, render

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "local" / "inputs"
REPLAYS = ROOT / "experiments" / "amon-hen" / "replays.json"


def masthead(html):
    """The masthead with its page-specific parts (current route, path to the site root) normalised away."""
    block = re.search(r'<header class="ah-mast">.*?</header>', html, re.S).group(0)
    return re.sub(r'href="(\.\./?)+', 'href="', block.replace(' aria-current="page"', ""))


# --- One masthead, one frame -------------------------------------------------------------------------------------

@pytest.mark.private_tree
def test_every_reading_desk_page_carries_the_same_masthead(tmp_path):
    brief = render(hourly(), interpretation=opening_record(), target="amon_hen", recorded=True, site_root="..")[1]
    amon_sections.write_sections(tmp_path)
    research = (tmp_path / "research" / "index.html").read_text()
    archive = amon_sections.environment().get_template("letter-archive.html").render(issues=[], css="")
    editions = amon_sections.environment().get_template("amon-editions.html").render(records=[])
    pages = {"brief": brief, "research": research, "second-read": archive, "editions": editions}
    reference = masthead(brief)
    for name, html in pages.items():
        assert html.count('class="ah-mast"') == 1, name
        assert masthead(html) == reference, name
        assert "<link" not in html and "--frame:1000px" in html, name  # the foundation is inlined, not linked
    assert 'aria-current="page">Brief<' in brief and 'aria-current="page">The Second Read<' in archive
    assert 'aria-current="page">Research<' in research and "aria-current" not in masthead(editions)


def test_the_second_read_takes_the_publication_type_over_its_unchanged_article_stylesheet():
    # Superseded by MI-BRIEF-COMPOSITION-02-R1 (owner-directed): the Second Read now takes the publication's faces
    # from the shared chrome layer, which loads after the accepted article stylesheet; that stylesheet is not edited.
    archive = amon_sections.environment().get_template("letter-archive.html").render(issues=[], css="LETTER")
    chrome = re.findall(r"<style>(.*?)</style>", archive, re.S)
    letter = next(i for i, css in enumerate(chrome) if "LETTER" in css)
    assert "--section-gap" in chrome[letter + 1]  # the foundation, then the chrome layer, after the article sheet
    layer = chrome[letter + 2]
    assert "var(--serif)" in layer and "var(--sans)" in layer and "var(--mono)" not in layer
    assert "body{font:var(--body)/var(--body-lh) var(--sans)}" in layer


# --- Editorial prominence: only what the accepted analysis cites ---------------------------------------------------

def ref(i, label, display="+1"):
    return dict(id=i, label=label, display=display, when="Mon, Dec 7", anchor=True,
                anchor_id=f"interpretation-evidence-{i}")


def view(summary=(), macro_paragraphs=(), take=()):
    proof = lambda *ids: [dict(id=i) for i in ids]  # noqa: E731
    return dict(summary=[dict(refs=list(summary))], take=dict(refs=list(take)) if take else None,
                macro=dict(paragraphs=[dict(refs=list(macro_paragraphs))], yields_proof=proof("treasury-10y"),
                           panel_proof=proof("treasury-10y-change-20s", "nyfed-sofr"), facts_proof=[],
                           releases=[dict(proof=proof("bls-payrolls"))]),
                cross_asset=dict(proof=proof("GLD-r20")))


FROZEN = {"treasury-10y-change-20s": dict(unit="bp", value=17, metric="twenty-session yield change",
                                          source_id="treasury"),
          "treasury-10y": dict(unit="%", value=5.01, metric="daily par yield", source_id="treasury"),
          "nyfed-sofr": dict(unit="% rate", value=3.9, metric="overnight reference rate", source_id="nyfed-sofr"),
          "GLD-r20": dict(unit="%", value=-7.02, metric="twenty-session return", source_id="alpaca-daily"),
          "bls-payrolls": dict(unit="k", value=-6, metric="nonfarm payroll change", source_id="bls"),
          "XLK-intraday": dict(unit="%", value=1.09, metric="intraday return", source_id="alpaca-iex")}


def test_prominence_lifts_only_cited_macro_rows_under_the_pages_own_groups():
    v = view(summary=[ref("XLK-intraday", "XLK · Intraday"),
                      ref("GLD-r20", "Gold fund · GLD · 20-session return", "−7.02%")],
             macro_paragraphs=[ref("treasury-10y-change-20s", "US 10Y · Twenty-session yield change", "+17 bp"),
                               ref("nyfed-sofr", "SOFR · Overnight reference rate", "3.90%")])
    result = macro_prominence(v, FROZEN)
    assert [(c["id"], c["group"], c["tone"]) for c in result["opening"]] == [
        ("GLD-r20", "Metals", "direction-negative")]
    assert [(c["id"], c["group"], c["tone"]) for c in result["section"]] == [
        ("treasury-10y-change-20s", "Rates", "bp-up"), ("nyfed-sofr", "Funding", "")]
    assert result["cited"] == ["Funding", "Metals", "Rates"]
    # an equity row is never promoted into a macro component; an uncited macro row never is either
    promoted = [c["id"] for c in result["opening"] + result["section"]]
    assert not {"XLK-intraday", "treasury-10y", "bls-payrolls"} & set(promoted)


def test_prominence_does_not_repeat_what_the_page_already_shows():
    payrolls = ref("bls-payrolls", "Employment Situation · Nonfarm payroll change", "−6k")
    v = view(summary=[payrolls], take=[payrolls], macro_paragraphs=[payrolls])
    result = macro_prominence(v, FROZEN, support_ids=["bls-payrolls"])
    assert result["opening"] == [] and result["section"] == []  # in the supporting observation already
    assert result["lead_releases"] == [0], "a cited release joins the reading flow"


def test_prominence_keeps_citation_order_with_no_display_cap():
    """AH-BRIEF-05 (Director refinement 1): citation is the mechanism; a fixed count of four no longer suppresses
    the fifth and sixth cited rows."""
    rows = [ref(f"treasury-{n}y", f"US {n}Y · Daily par yield", f"{n}.00%") for n in range(1, 7)]
    frozen = {r["id"]: dict(unit="%", value=1.0, metric="daily par yield", source_id="treasury") for r in rows}
    v = view(summary=rows)
    v["macro"]["yields_proof"] = [dict(id=r["id"]) for r in rows]
    assert [c["id"] for c in macro_prominence(v, frozen)["opening"]] == [r["id"] for r in rows]


# --- Owner findings on the recorded Dec 8 editions ----------------------------------------------------------------

def edition(name, flags=None, monkeypatch=None):
    if not (INPUTS / name).is_file():
        pytest.skip("recorded editions are not present (local/inputs is gitignored)")
    entries = {e["file"]: e for e in json.loads(REPLAYS.read_text())}
    ed = amon_replay.inputs(INPUTS / name, entries[name]["source"])
    carried = ed["meta"].get("interpretation")
    if carried:
        origin = next(amon_replay.inputs(INPUTS / f, e["source"]) for f, e in entries.items()
                      if (amon_replay.inputs(INPUTS / f, e["source"])["kwargs"].get("interpretation") or {})
                      .get("content_hash") == carried["content_hash"])
        ed["kwargs"]["interpretation"] = admit_interpretation(
            {"interpretation": origin["kwargs"]["interpretation"]}, ed["packet"])[0]
    return ed


def native(ed):
    return render(ed["packet"], **ed["kwargs"], target="amon_hen", recorded=True)[1]


def test_rates_stay_in_flow_and_uncited_metals_go_to_a_disclosure():
    """AH-BRIEF-05: the curve table stays in the reading flow; the cited +17 bp leads in the broader backdrop; each
    relationship (curve, real yields, history, funding, other observations) has its own titled disclosure."""
    html = native(edition("close.zip"))
    section = html[html.index('<section class="macro" id="macro">'):]
    section = section[:section.index("</section>")]
    first = section.index('<details class="ah-disclosure')
    more = section.index('id="more-macro"')
    assert section.index('<table class="narrow-first rates">') < first, "the rates group never vanishes into a drawer"
    assert section.index("Metals") > more, "uncited metals wait in a disclosure"
    assert 'class="backdrop"' in section[:first] and "+17 bp" in section[:first] and "bp-up" in section[:first]
    assert section.count('<details class="ah-disclosure drawer explore"') == 5


def test_cited_metals_join_the_reading_flow():
    html = native(edition("pre.zip"))
    section = html[html.index('<section class="macro" id="macro">'):]
    first = section.index('<details class="ah-disclosure')
    assert section.index("Metals") < first and "−7.02%" in section[:first] and "−5.74 pp" in section[:first]


def test_basis_point_changes_carry_a_direction_class_only_on_the_native_page():
    ed = edition("close.zip")
    assert re.search(r'<span class="rate-change bp-down">.*?−1 bp', native(ed))
    legacy = render(ed["packet"], **ed["kwargs"])[1]
    assert "bp-down" not in legacy and '<span class="rate-change">' in legacy


def test_recorded_timeline_is_pinned_to_its_generation(monkeypatch, tmp_path):
    flags = tmp_path / "flags.json"
    flags.write_text(json.dumps({"flags": {"session_timeline": True}}))
    monkeypatch.setattr(experiments, "CONFIG", flags)
    ed = edition("close.zip")
    html = native(ed)
    timeline = html[html.index('<section class="st"'):]
    assert 'data-native="1" data-archive="1"' in timeline[:300]
    assert "At generation <b" in timeline and "archived ? ms(D.generated) : Date.now()" in timeline
    assert "drawer.open = true" not in timeline, "the native timeline stays one line until opened"
    legacy = render(ed["packet"], **ed["kwargs"])[1]
    assert "data-archive" not in legacy and "drawer.open = true" in legacy and "Now <b" in legacy


def test_the_reading_guide_is_its_own_link_target_ahead_of_sources_on_the_native_page():
    # AH-BRIEF-03 nested the guide in Sources & coverage; AH-BRIEF-04 (owner, Pixel review) makes it a reader's
    # destination: its own disclosure, #how-to-read, ahead of the technical record (test_amon_brief_04 pins the rest)
    html = native(edition("close.zip"))
    guide = html.index('id="how-to-read"')
    assert html.index("How to read this brief") > guide and guide < html.index('<section class="audit">')
    assert html.count("How to read this brief") == 1
