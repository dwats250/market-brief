"""AH-BRIEF-02: the native Brief opening on the consolidated producer, and The Second Read from its frozen issues."""

import hashlib
import json
import re
from pathlib import Path

import pytest
from test_market_state import hourly, opening_record

from market_brief import amon_letters, amon_replay
from market_brief.continuity import admit_interpretation
from market_brief.render import opening_comparison, render, since_analysis

ROOT = Path(__file__).resolve().parents[1]
INPUTS = ROOT / "local" / "inputs"
LETTERS = ROOT / "local" / "letters"
REPLAYS = ROOT / "experiments" / "amon-hen" / "replays.json"
CATALOG = json.loads((ROOT / "experiments" / "amon-hen" / "letters.json").read_text())["issues"]
BASIS = "Alpaca IEX latest trade versus previous regular close"


def row(value, observed, status="AVAILABLE", **extra):
    return dict(dict(value=value, unit="%", baseline=BASIS, source_id="alpaca-iex", metric="premarket return",
                     topic="SPY", observed_at=observed, status=status), **extra)


# --- Pure functions ------------------------------------------------------------------------------------------------

def test_since_analysis_reads_the_same_measure_at_two_clocks():
    frozen = {"SPY-intraday": row(0.19415, "2026-12-08T15:02:31Z")}
    current = {"SPY-intraday": row(0.48260, "2026-12-08T20:59:59Z", status="DELAYED")}
    result = since_analysis(["SPY-intraday"], frozen, current)
    (only,) = result["rows"]
    assert (only["before"]["display"], only["after"]["display"], only["delta"]) == ("+0.19%", "+0.48%", "+0.29 pp")
    assert only["after"]["delayed"] and only["direction"] == "positive"
    assert result["gaps"] == []


def test_since_analysis_difference_reconciles_with_the_printed_values():
    # −0.9045 prints −0.90 and −0.1078 prints −0.11: the page says +0.79 pp, as a reader would subtract
    frozen = {"XLI-intraday": row(-0.9045, "2026-12-08T15:02:31Z", topic="XLI")}
    current = {"XLI-intraday": row(-0.1078, "2026-12-08T20:59:59Z", topic="XLI")}
    assert since_analysis(["XLI-intraday"], frozen, current)["rows"][0]["delta"] == "+0.79 pp"


def test_since_analysis_names_gaps_instead_of_comparing_across_bases():
    frozen = {"SPY-intraday": row(0.19, "2026-12-08T15:02:31Z"), "QQQ-intraday": row(0.3, "x", topic="QQQ")}
    current = {"SPY-intraday": row(0.48, "2026-12-08T20:59:59Z", baseline="versus the open")}
    result = since_analysis(["SPY-intraday", "QQQ-intraday"], frozen, current)
    assert result["rows"] == []
    assert [g["reason"] for g in result["gaps"]] == ["this page measures it on a different basis",
                                                    "no comparable print on this page"]


def test_signed_figure_zero_follows_the_plotted_range():
    frozen = {"A": row(1.0, "t", topic="A"), "B": row(-3.0, "t", topic="B")}
    refs = [dict(id="A", topic="A"), dict(id="B", topic="B")]
    figure = opening_comparison(refs, frozen)
    assert figure["zero"] == pytest.approx(75.0)  # −3 … +1: zero three quarters along, not at the midline
    a, b = figure["rows"]
    assert (a["start"], a["length"]) == (pytest.approx(75.0), pytest.approx(25.0))
    assert (b["start"], b["length"]) == (pytest.approx(0.0), pytest.approx(75.0))


def test_legacy_page_never_carries_the_native_layer():
    legacy = render(hourly(), interpretation=opening_record())[1]
    assert "Amon Hen" not in legacy and "edition-clocks" not in legacy and "--serif" not in legacy


def test_native_page_is_the_consolidated_page_with_its_own_opening():
    native = render(hourly(), interpretation=opening_record(), target="amon_hen", recorded=True)[1]
    assert len(re.findall(r"<h1[ >]", native)) == 1
    assert 'class="edition-clocks"' in native and 'class="ah-mast"' in native
    # one masthead: the consolidated "Market Brief" strip is replaced, not stacked
    assert 'class="masthead"' not in native
    # the consolidated body below the opening is still there
    for section in ("What matters next", "Sources &amp; coverage"):
        assert section in native, section
    # AH-BRIEF-06: the run diagnostics drawer is the production page's, not the reader's
    assert "Technical details" not in native
    assert not re.search(r"<[^>]*\sdata-next-at=", native), "a replay never counts down to its next update"


def test_letter_extract_refuses_unpinned_bytes():
    with pytest.raises(ValueError, match="sha256"):
        amon_letters.extract("<html></html>", edition="SR-X", sha256="0" * 64, origin="test")


# --- Frozen issues (local, rights-scoped) ------------------------------------------------------------------------

def present(entry):
    path = LETTERS / entry["file"]
    if not path.is_file():
        pytest.skip("The Second Read originals are local only (local/letters is gitignored)")
    return path.read_text(encoding="utf-8")


def article(html):
    """The article: the <main> element, with the reading-desk anchor id on the native page normalised away."""
    html = html.replace('<main id="reading">', "<main>")
    return html[html.index("<main>"):html.index("</main>") + len("</main>")]


@pytest.mark.parametrize("entry", CATALOG, ids=[e["edition"] for e in CATALOG])
def test_native_issue_reproduces_the_original_article(entry):
    source = present(entry)
    record = amon_letters.extract(source, edition=entry["edition"], sha256=entry["sha256"], origin=entry["origin"])
    page = amon_letters.render_issue(record)
    original, native = article(source), article(page)
    # The only permitted difference: each figure's title/description ids become its own (R3 reused `t`/`d`)
    normalized = re.sub(r'(id|aria-labelledby)="[a-z]+-([a-z](?: [a-z]+-[a-z])?)"',
                        lambda m: f'{m.group(1)}="{re.sub(r"[a-z]+-", "", m.group(2))}"', native)
    assert normalized == original or native == original
    assert len(set(re.findall(r' id="([^"]+)"', native))) == len(re.findall(r' id="([^"]+)"', native))


def test_native_issue_uses_the_accepted_stylesheet_unchanged():
    present(CATALOG[0])
    css = amon_letters.letter_css()
    assert hashlib.sha256(css.encode()).hexdigest() == hashlib.sha256(
        re.findall(r"<style>(.*?)</style>", (LETTERS / CATALOG[0]["file"]).read_text(), re.S)[1].encode()).hexdigest()


# --- The recorded Dec 8 edition: the comparison verifies against already-published evidence -------------------

def test_dec_8_close_compares_spy_with_the_opening_analysis():
    if not (INPUTS / "close.zip").is_file():
        pytest.skip("recorded editions are not present (local/inputs is gitignored)")
    entries = {e["file"]: e for e in json.loads(REPLAYS.read_text())}
    opening = amon_replay.inputs(INPUTS / "open.zip", entries["open.zip"]["source"])
    close = amon_replay.inputs(INPUTS / "close.zip", entries["close.zip"]["source"])
    carried = close["meta"]["interpretation"]
    assert carried["content_hash"] == opening["kwargs"]["interpretation"]["content_hash"]
    record, _ = admit_interpretation({"interpretation": opening["kwargs"]["interpretation"]}, close["packet"])
    html = render(close["packet"], **dict(close["kwargs"], interpretation=record), target="amon_hen",
                  recorded=True)[1]
    spy = re.search(r'<span class="who">SPY</span><span class="then"><b>([^<]+)</b><small>([^<]+)</small>.*?'
                    r'<a href="#evidence-SPY-intraday">([^<]+)</a></b><small>([^<]+)</small>.*?<b>([^<]+)</b>', html)
    assert spy.groups() == ("+0.19%", "8:02 AM", "+0.48%", "1:59 PM · delayed", "+0.29 pp")
    assert close["packet"]["run"]["target_time"].startswith("2026-12-08T21:02:29.718041")
    assert "Carried from the opening structure edition, unchanged" in html
