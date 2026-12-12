"""AH-BRIEF-06: publication hardening of the Amon Hen reading desk (AH-RELEASE-ASSURANCE-01 findings).

Served trees carry no private references, originals, manifests or diagnostics; a release build withholds material
whose distribution rights are undecided; closed relationship rows carry dated previews; tickers are defined at first
use; material events sit under What matters next; repeated clocks are trimmed. The legacy page is untouched.
"""

import importlib.util
import json
import re
from pathlib import Path

import pytest
from test_amon_brief_03 import edition, native
from test_amon_hen import INPUTS, LETTERS, REPLAYS, require_inputs

from market_brief import amon_replay, amon_sections
from market_brief.render import TICKER_NAMES, define_tickers, render

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_scan", ROOT / "experiments" / "amon-hen" / "release_scan.py")
release_scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_scan)
HOLDS = json.loads((ROOT / "experiments" / "amon-hen" / "release-holds.json").read_text())["holds"]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    """A review build and a release build, each with its private record beside it."""
    require_inputs()
    base = tmp_path_factory.mktemp("ah06")
    letters = LETTERS if LETTERS.is_dir() else None
    amon_replay.build(INPUTS, base / "review", REPLAYS, letters)
    amon_replay.build(INPUTS, base / "release", REPLAYS, letters, release=True)
    return base


# -- blocker 1: no private mailbox reference on any served page ------------------------------------------------------

def test_editorial_record_names_no_private_mailbox():
    text = (ROOT / "templates" / "amon-editorial.json").read_text()
    assert not re.search(release_scan.PATTERNS["private mailbox reference"], text)


def test_unpublished_sources_read_as_plain_copy(tmp_path):
    amon_sections.write_sections(tmp_path)
    research = (tmp_path / "research" / "index.html").read_text()
    assert "internal record, not published" in research
    assert not re.search(release_scan.PATTERNS["private mailbox reference"], research)
    private = ROOT / "local" / "private-provenance.json"  # gitignored: the provenance is kept, privately
    if private.is_file():
        assert len(json.loads(private.read_text())["records"]) == 5


# -- blocker 2: originals and the internal manifest stay outside the served tree -------------------------------------

def test_served_tree_scans_clean_and_holds_no_original_or_manifest(built):
    for name in ("review", "release"):
        served = built / name
        assert release_scan.scan(served, release=name == "release") == [], name
        assert not list(served.rglob("legacy.html")) and not (served / "manifest.json").exists()
        private = built / f"{name}-private"
        assert len(list(private.rglob("legacy.html"))) == 8 and (private / "manifest.json").is_file()


def test_private_record_inside_the_served_tree_is_refused(tmp_path):
    require_inputs()
    with pytest.raises(ValueError):
        amon_replay.build(INPUTS, tmp_path / "out", REPLAYS, private=tmp_path / "out" / "private")


def test_build_refuses_a_non_empty_output(tmp_path):
    require_inputs()
    stale = tmp_path / "out" / "second-read" / "001"
    stale.mkdir(parents=True)
    (stale / "index.html").write_text("held")
    with pytest.raises(ValueError):
        amon_replay.build(INPUTS, tmp_path / "out", REPLAYS, release=True)


def test_native_page_carries_no_run_diagnostics():
    html = native(edition("close.zip"))
    assert "Technical details" not in html and "data-checkpoint" not in html and "data-evidence-cutoff" not in html
    assert not re.search(release_scan.PATTERNS["internal run id"], html)
    legacy = render(edition("close.zip")["packet"], **edition("close.zip")["kwargs"])[1]
    assert "Technical details" in legacy and "data-checkpoint" in legacy, "the production page keeps its diagnostics"


def test_scanner_catches_what_it_guards(tmp_path):
    (tmp_path / "a.html").write_text('<p>live-premarket-140228-04680c05 · asher-to-hermes · OPEN_30M</p>')
    (tmp_path / "manifest.json").write_text("{}")
    rules = {f["rule"] for f in release_scan.scan(tmp_path)}
    assert {"internal run id", "private mailbox reference", "checkpoint id", "internal or configuration file"} <= rules


# -- blocker 3: a release build withholds the undecided material; the review build and originals keep it -------------

def test_release_build_withholds_issue_001_and_the_study_statistics(built):
    if not LETTERS.is_dir():
        pytest.skip("the Second Read issues are not held locally")
    review, release = built / "review", built / "release"
    assert (review / "second-read" / "001" / "index.html").is_file()
    assert not (release / "second-read" / "001").exists()
    index = (release / "second-read" / "index.html").read_text()
    assert 'href="001/index.html"' not in index and "rights to share them have not been settled" in index
    research = (release / "research" / "index.html").read_text()
    markers = [m for h in HOLDS for m in h["markers"]]
    assert not [m for m in markers if m in research]
    assert "MI-235" in (review / "research" / "index.html").read_text(), "the review build is unchanged"
    manifest = json.loads((built / "release-private" / "manifest.json").read_text())
    assert manifest["audience"] == "release" and manifest["holds"] == ["mi-235-summary-statistics"]


# -- closed-disclosure previews --------------------------------------------------------------------------------------

def test_closed_relationship_rows_carry_dated_previews():
    html = native(edition("close.zip"))
    previews = dict(re.findall(r'<span class="x-preview pv-(\w+)">(.*?)</span></summary>', html, re.S))
    text = {k: re.sub(r"<[^>]+>", "", v) for k, v in previews.items()}
    assert "2Y 4.79% · 10Y 5.01% → +22 bp · Mon, Dec 7" in text["curve"]
    assert "10Y 5.01% = real 2.89% + compensation 2.12% · Mon, Dec 7" in text["parts"]
    assert "+17 bp over 20 sessions" in text["history"] and "96th percentile · Mon, Dec 7" in text["history"]
    assert "SOFR 3.91% · SOFR − EFFR +2 bp · Mon, Dec 7 business day" in text["funding"]
    # the miniatures are decorative; the numbers beside them are their text equivalent
    assert all('aria-hidden="true"' in v for k, v in previews.items() if k != "funding")
    assert html.count('id="explore-curve"') == 1


# -- tickers, events, clocks -------------------------------------------------------------------------------------------

def test_tickers_are_defined_at_first_use_without_editing_the_text():
    html = native(edition("open.zip"))
    marked = re.findall(r'<abbr class="tk" title="([^"]+)">(\w+)</abbr>', html)
    tickers = [t for _, t in marked]
    assert len(tickers) == len(set(tickers)) and "SPY" in tickers
    key = re.search(r"Tickers on this page</dfn></dt><dd>(.*?)</dd>", html).group(1)
    assert key.startswith(tickers[0] + ":")
    page = '<html><body><p>SPY and SPY</p><script>var SPY=1</script><p>XLKX SPY-ish</p></body></html>'
    assert define_tickers(page).count('<abbr class="tk"') == 1 and "var SPY=1" in define_tickers(page)
    assert set(TICKER_NAMES) >= {"SPY", "QQQ", "XLK", "GLD"}
    # markup-safe (Codex review of f647d98): quoted ">" in an attribute, the body tag's own attributes, SVG text,
    # a script holding a tag, an evidence mark's list; an existing <abbr> counts as the definition
    for page, expect in (
            ('<body title="SPY"><p title="x > SPY">a</p><p>SPY</p></body>', '<p><abbr class="tk"'),
            ('<body><svg><text>SPY</text></svg><p>SPY</p></body>', '<svg><text>SPY</text></svg><p><abbr'),
            ('<body><script>let s="<abbr>";</script><p>SPY</p></body>', '<p><abbr class="tk"'),
            ('<body><details class="cite"><span>XLK</span></details><p>XLK</p></body>', '</details><p><abbr'),
            ('<BODY><P>SPY</P></BODY>', '<P><abbr class="tk"'),
            ("<body><details CLASS='x cite'><span>XLK</span></details><p>XLK</p></body>", "</details><p><abbr"),
            ('<body><details class="cite"><abbr title="f">SPY</abbr></details><p>SPY</p></body>', '</details><p><abbr'),
            # only the real class attribute, as exact whitespace-separated tokens (AH-RELEASE-ASSURANCE-02)
            ('<body><details data-class="cite"><p>XLK</p></details></body>', '<details data-class="cite"><p><abbr'),
            ('<body><details class="cite-note"><p>XLK</p></details></body>', '<details class="cite-note"><p><abbr'),
            ('<body><details class="x-cite"><p>XLK</p></details></body>', '<details class="x-cite"><p><abbr'),
            ('<body><details title="class=cite"><p>XLK</p></details></body>', '<details title="class=cite"><p><abbr'),
            ('<body><details class=cite><span>XLK</span></details><p>XLK</p></body>', '</details><p><abbr'),
            ('<body><details class="proof\tcite"><span>XLK</span></details><p>XLK</p></body>', '</details><p><abbr'),
            ('<body><details id="a" class = "cite proof"><span>XLK</span></details><p>XLK</p></body>',
             '</details><p><abbr'),
    ):
        out = define_tickers(page)
        assert out.count('class="tk"') == 1 and expect in out, page
    out = define_tickers('<body><p><abbr title="x">SPY</abbr> then SPY</p><!--ah:tickers--></body>')
    assert 'class="tk"' not in out and "SPY: S&amp;P 500 fund" in out


def test_native_page_has_no_sub_second_record_stamps():
    html = native(edition("close.zip"))
    assert not re.search(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d", html)


def test_material_events_sit_under_what_matters_next_on_the_native_page_only():
    ed = edition("pre.zip")
    html, legacy = native(ed), render(ed["packet"], **ed["kwargs"])[1]
    for page, first in ((html, ">Events<"), (legacy, ">Watches<")):
        if ">Events<" in page and ">Watches<" in page:
            assert page.index(first) < page.index(">Watches<" if first == ">Events<" else ">Events<")


def test_carried_analysis_clock_is_not_restated_under_its_heading():
    html = native(edition("close.zip"))
    # "Since the 8:02 AM analysis" heads the block; the note under it does not repeat the clock
    assert "Since the 8:02 AM analysis" in html and "The analysis above is unchanged; its take" in html
    # the inherited comparison window keeps its legacy wording verbatim (semantic parity)
    assert "through the 8:02 AM Vancouver time analysis" in html


def test_responsive_and_touch_rules_are_present():
    css = (ROOT / "templates" / "_amon_brief.css").read_text()
    assert "td.number>small{white-space:normal}" in css
    assert "details.cite>summary::after" in css
    assert ".ah-mast nav a::after" in (ROOT / "templates" / "amon-foundation.css").read_text()
