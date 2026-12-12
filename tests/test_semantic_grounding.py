"""WP2-B C5: semantic grounding. Each case is a sentence plus the rows it cites; the sentence's direction and scope
words are checked against those rows' signed values, deterministically. The 'numerically right, semantically wrong'
cases quote real values and still say the opposite."""

import pytest

from market_brief import semantic


def move(topic, value, ident=None, magnitude="NOTABLE", metric="intraday return", unit="%"):
    ident = ident or f"{topic}-intraday"
    return ident, dict(id=ident, topic=topic, metric=metric, value=value, unit=unit, magnitude=magnitude,
                       frequency="intraday", status="AVAILABLE", source_id="alpaca-iex",
                       observed_at="2026-09-08T15:00:00+00:00")


def values(*rows):
    return dict(rows)


def check(text, cited, *rows):
    table = values(*rows)
    return semantic.claim_violations(text, cited, table)


QQQ, SPY, XLK, XLE, XLF = move("QQQ", -0.4), move("SPY", -1.1), move("XLK", -2.0), move("XLE", 0.8), move("XLF", -0.3)


# --- the numerically right, semantically wrong sentence ---------------------------------------------------------


def test_a_sentence_with_real_numbers_and_the_wrong_ranking_is_rejected():
    text = "The Nasdaq-100 fell harder than the S&P 500, {{QQQ-intraday}} against {{SPY-intraday}}."
    problems = check(text, ["QQQ-intraday", "SPY-intraday"], QQQ, SPY)
    assert any("do not rank that way" in p for p in problems)


def test_the_same_sentence_with_the_right_ranking_passes():
    text = "The S&P 500 fell harder than the Nasdaq-100, {{SPY-intraday}} against {{QQQ-intraday}}."
    assert check(text, ["SPY-intraday", "QQQ-intraday"], QQQ, SPY) == []


def test_a_quoted_gain_cannot_say_fell():
    problems = check("Energy fell {{XLE-intraday}}.", ["XLE-intraday"], XLE)
    assert any("says fell, but no cited move fell" in p for p in problems)


def test_a_quoted_fall_cannot_say_rose_even_beside_a_gaining_peer():
    problems = check("Technology rose while the broad market held up.", ["XLK-intraday", "XLE-intraday"], XLK, XLE)
    assert any("XLK is named first and says rose" in p for p in problems)


@pytest.mark.parametrize(("text", "cited", "rows", "ok"), [
    ("Technology fell hardest, {{XLK-intraday}}.", ["XLK-intraday", "XLF-intraday"], (XLK, XLF), True),
    ("Financials fell hardest, {{XLF-intraday}}.", ["XLK-intraday", "XLF-intraday"], (XLK, XLF), False),
    ("Financials fell the most, {{XLF-intraday}}.", ["XLK-intraday", "XLF-intraday"], (XLK, XLF), False),
    ("Technology was the weakest sector, {{XLK-intraday}}.", ["XLK-intraday", "XLE-intraday"], (XLK, XLE), True),
    ("Energy was the weakest sector, {{XLE-intraday}}.", ["XLK-intraday", "XLE-intraday"], (XLK, XLE), False),
    ("Energy was the strongest sector, {{XLE-intraday}}.", ["XLK-intraday", "XLE-intraday"], (XLK, XLE), True),
    ("Energy led.", ["XLE-intraday"], (XLE,), False),  # a superlative with no peers cited is unverifiable
])
def test_superlatives_rank_against_the_cited_peers(text, cited, rows, ok):
    assert (check(text, cited, *rows) == []) is ok


@pytest.mark.parametrize(("text", "cited", "rows", "ok"), [
    ("All three sectors fell.", ["XLK-intraday", "XLF-intraday", "XLE-intraday"], (XLK, XLF, XLE), False),
    ("Both sectors fell.", ["XLK-intraday", "XLF-intraday"], (XLK, XLF), True),
    ("Only energy rose.", ["XLK-intraday", "XLF-intraday", "XLE-intraday"], (XLK, XLF, XLE), True),
    ("Only technology fell.", ["XLK-intraday", "XLF-intraday"], (XLK, XLF), False),
    ("Most sectors fell.", ["XLK-intraday", "XLF-intraday", "XLE-intraday"], (XLK, XLF, XLE), True),
    ("Most sectors rose.", ["XLK-intraday", "XLF-intraday", "XLE-intraday"], (XLK, XLF, XLE), False),
    ("None of them rose.", ["XLK-intraday", "XLE-intraday"], (XLK, XLE), False),
])
def test_scope_words_are_counted_against_the_cited_moves(text, cited, rows, ok):
    assert (check(text, cited, *rows) == []) is ok


def test_a_comparison_that_does_not_name_and_cite_both_instruments_fails_rather_than_passes():
    problems = check("The Nasdaq-100 fell harder than the S&P 500.", ["QQQ-intraday"], QQQ)
    assert problems == ["a comparison must name and cite both instruments"]


def test_relative_words_rank_signed_values():
    assert check("Energy outperformed technology.", ["XLE-intraday", "XLK-intraday"], XLE, XLK) == []
    assert check("Technology outperformed energy.", ["XLE-intraday", "XLK-intraday"], XLE, XLK)
    assert check("Technology lagged energy.", ["XLE-intraday", "XLK-intraday"], XLE, XLK) == []


def test_a_level_cannot_back_a_direction_word():
    level = move("US 10Y", 4.2, "treasury-10y", metric="daily par yield")
    assert any("cites no move" in p for p in check("Ten-year yields rose.", ["treasury-10y"], level))
    change = move("US 10Y", 0.05, "treasury-10y-change", metric="daily yield change")
    assert check("Ten-year yields rose.", ["treasury-10y-change"], change) == []


def test_little_changed_requires_small_moves():
    small = move("SPY", 0.05, magnitude="SMALL")
    assert check("The S&P 500 was little changed.", ["SPY-intraday"], ("SPY-intraday", small[1])) == []
    assert check("The S&P 500 was little changed.", ["SPY-intraday"], SPY)


def test_a_sentence_using_both_directions_must_cite_both():
    assert check("The Nasdaq-100 fell while energy rose.", ["QQQ-intraday", "XLE-intraday"], QQQ, XLE) == []
    both_down = check("The Nasdaq-100 fell while the S&P 500 rose.", ["QQQ-intraday", "SPY-intraday"], QQQ, SPY)
    assert any("share one sign" in p for p in both_down)


def test_every_claim_cites_evidence_and_is_one_sentence():
    assert semantic.claim_violations("Breadth faded.", [], {}) == ["a claim sentence must cite at least one "
                                                                    "evidence id"]
    two = semantic.claim_violations("Breadth faded. Energy rose.", ["XLE-intraday"], values(XLE))
    assert "a claim record is exactly one sentence" in two
    assert any("not among the supplied" in p for p in semantic.claim_violations("Energy rose.", ["gone"], {}))


def test_an_absence_is_declared_not_claimed_inside_an_observed_sentence():
    problems = check("Energy rose and funding was not observed.", ["XLE-intraday"], XLE)
    assert any("absence is declared with `absent`" in p for p in problems)


@pytest.mark.parametrize(("domain", "rows", "ok"), [
    ("credit", [], True),
    ("funding", [], True),
    ("funding", [dict(id="nyfed-sofr", source_id="nyfed-sofr", topic="SOFR", status="AVAILABLE")], False),
    ("rates", [dict(id="t10", source_id="treasury", topic="US 10Y", status="AVAILABLE")], False),
    ("credit", [dict(id="hy", topic="HY OAS", source_id="fred", status="AVAILABLE")], False),
])
def test_an_absence_holds_only_when_the_domain_is_empty_in_the_supplied_evidence(domain, rows, ok):
    table = {row["id"]: row for row in rows}
    text = f"We have no {domain} evidence to say the weakness spread there."
    assert (semantic.absence_violations(text, domain, [], table) == []) is ok


def test_an_absence_must_name_its_domain_and_cite_nothing():
    assert semantic.absence_violations("Nothing to report here.", "funding", [], {})
    assert semantic.absence_violations("Funding was not observed.", "funding", ["x"], {})
    assert semantic.absence_violations("Funding was not observed.", "weather", [], {})


def test_breadth_absence_is_false_when_a_full_sector_cohort_printed():
    rows = dict(move(s, 0.1) for s in ("XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY"))
    assert semantic.absence_violations("Breadth was not observed.", "breadth", [], rows)
    assert semantic.absence_violations("Breadth was not observed.", "breadth", [], dict(list(rows.items())[:3])) == []
