"""Stray model text is removed or refused at acceptance, while `stray-text.v1` is listed.

Nov 3, 2026, 10:02: the accepted take ended "only a morning squeeze.Hmm.Wait." and stood on seven pages. Among 69
retained answers the take ended in stray characters in six: this one, a doubled full stop, three zero-width spaces and a
no-break space. The faulty endings below are those; the other sentences are made up."""

import copy
import json

import pytest
from test_comparison_alias import opening, paid_response
from test_continuity import carried_setup

from market_brief import language, synthesize
from market_brief.language import STRAY_TEXT, mend, strays

INCIDENT = "XLP recovering while XLK fades would show it was only a morning squeeze.Hmm.Wait."
CLEAN = "XLP recovering while XLK fades would show it was only a morning squeeze."


@pytest.mark.parametrize("text, mended", [
    (INCIDENT, CLEAN),
    (CLEAN + " Hmm.", CLEAN),
    (CLEAN + "Wait", CLEAN),
    (CLEAN + " OK. Done.", CLEAN),
    ("It would make it a broader tech bid instead..", "It would make it a broader tech bid instead."),
    ("QQQ reclaiming its 50DMA would show it wrong.\u200b", "QQQ reclaiming its 50DMA would show it wrong."),
    ("QQQ would show it wrong.  \u200b", "QQQ would show it wrong."),
    ("NVDA would show it wrong.\xa0", "NVDA would show it wrong."),
    ("Nasdaq extends its slide.\n", "Nasdaq extends its slide."),
    ("Gold rose.Silver fell.", "Gold rose. Silver fell."),
    ("Gold rose {{GLD-daily}}.Silver fell.", "Gold rose {{GLD-daily}}. Silver fell."),
])
def test_what_can_be_removed_without_choosing_words_is_removed(text, mended):
    assert strays(text) and mend(text) == mended and not strays(mended)


@pytest.mark.parametrize("text", [
    "Wait, XLP is lower, so this is wrong. Tech leads.",             # it may take back what stands before it
    "Tech leads. Actually, staples lead.",
    "Tech leads. Let me check the take for trade words.",
    "Tech leads. I should cite QQQ-intraday here.",
    "Tech leads, see evidence_ids.",
    "The **rally** fades.", "```json", "Tech leads <b>again</b>.",
    "Tech leads \u79d1\u6280.",
    "Tech leads because the",                                        # nothing whole would be left
    # Independent review, Dec 23: a broken-off sentence may be taking back the one before it, so it is never cut.
    "Gold fell with stocks. In fact it rose, and the", "QQQ held its gain. It did not, but",
    "Tech leads the tape. No, that is wrong because", "Gold rose. Silver fell while the",
    "Tech leads. In fact energy does, and the.Hmm.",
])
def test_what_only_the_analyst_could_put_right_is_not_mended(text):
    assert strays(text) and mend(text) is None


@pytest.mark.parametrize("text", [
    "CPI came out before the open; it may have triggered the move, but no source here shows that.",
    "Volatility is high, a backdrop that long-duration tech is sensitive to.",
    "Wait for the close before trusting it.", "The market is waiting. Wait-and-see trading leads.",
    "U.S. stocks slip; Meta Platforms, Inc. Trades lower.", "The S&P 500 is at {{SPY-daily}}...",
    "NVDA-led selling hits the SPY-heavy names; 2s10s flattens \u2013 a \u201cbull\u201d move.",
    "There is no prior entry to compare with.", "Is it over? Not yet!", "Is it over? No.",
    "Class I shares lead.", "XLK closes ahead of XLP", "Okay-ish breadth, no more.",
])
def test_ordinary_sentences_are_left_alone(text):
    assert not strays(text) and mend(text) == text


def test_an_identifier_the_analyst_was_given_is_stray_outside_its_braces():
    ids = {"SPY-intraday", "cmp-latest-AAPL-intraday"}
    assert strays("SPY-intraday fell.", ids) and not strays("{{SPY-intraday}} is the print.", ids)
    assert not strays("SPY-led selling.", ids)


def rules(monkeypatch, *listed):
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: set(listed))


def faulty(text=INCIDENT):
    value = opening()
    value["take"]["text"] = text
    return value


def run(value, calls=None):
    packet, context, _ = carried_setup()
    return synthesize.synthesize_openrouter(packet, api_key="k", context=context,
                                            requester=paid_response(value, calls if calls is not None else []))


def test_unlisted_the_answer_is_accepted_exactly_as_today():
    assert STRAY_TEXT not in synthesize.enabled_repairs()
    output, model = run(faulty())
    assert output["take"]["text"] == INCIDENT and model["repairs"] == []


def test_listed_the_tail_is_cut_recorded_and_the_answer_can_be_rebuilt_without_a_second_request(monkeypatch, capsys):
    rules(monkeypatch, STRAY_TEXT)
    value, calls = faulty(), []
    kept = copy.deepcopy(value)
    output, model = run(value, calls)
    assert len(calls) == 1 and value == kept
    assert output["take"]["text"] == CLEAN
    assert model["repairs"] == [{"rule": STRAY_TEXT, "path": "take.text", "from": INCIDENT, "to": CLEAN}]
    assert synthesize.as_returned(output, model["repairs"]) == value
    printed = capsys.readouterr().out
    assert "Text repaired (stray-text.v1): take.text" in printed and "Hmm" not in printed  # the log is public


def test_an_optional_sentence_that_cannot_be_mended_is_left_empty(monkeypatch):
    rules(monkeypatch, STRAY_TEXT)
    value = opening()
    value["summary"][0]["alternative"] = "Let me think about flows."
    output, model = run(value)
    assert output["summary"][0]["alternative"] == "" and model["repairs"][0]["path"] == "summary[0].alternative"
    assert synthesize.as_returned(output, model["repairs"]) == value


def test_a_retraction_that_breaks_off_refuses_the_answer_instead_of_leaving_the_false_sentence(monkeypatch):
    """Independent review: "Gold fell with stocks." stood alone after the cut, and was accepted."""
    rules(monkeypatch, STRAY_TEXT)
    with pytest.raises(synthesize.NarrativeRejected, match="stray text in the analysis at take.text"):
        run(faulty("Gold fell with stocks. In fact it rose, and the"))
    value = opening()
    value["summary"][0]["uncertainty"] = "Gold fell with stocks. In fact it rose, and the"
    output, model = run(value)  # a field that may be empty loses both sentences, never only the second
    assert output["summary"][0]["uncertainty"] == "" and len(model["repairs"]) == 1


def test_characters_nobody_sees_are_taken_out_of_every_sentence_field(monkeypatch):
    """Zero-width spaces on Nov 10, Dec 15 and Dec 18, a hard space on Nov 11."""
    rules(monkeypatch, STRAY_TEXT)
    clean, value = opening(), opening()
    places = [(record, key) for _, record, key in language._texts(value) if record[key]]
    assert len(places) > 8
    for at, (record, key) in enumerate(places):
        record[key] = record[key].replace(" ", ("\u200b ", "\xa0", " \u2060", "\u200d ")[at % 4], 1) + "\u200b"
    output, model = run(value)
    assert output == clean and len(model["repairs"]) == len(places)
    assert synthesize.as_returned(output, model["repairs"]) == value


def test_a_required_sentence_that_cannot_be_mended_refuses_the_answer_and_the_public_reason_quotes_nothing(monkeypatch):
    rules(monkeypatch, STRAY_TEXT)
    value = faulty("Tech leads. Actually, staples lead.")
    with pytest.raises(synthesize.NarrativeRejected) as caught:
        run(value)
    assert caught.value.narrative == value
    said = synthesize.log_reason(caught.value)
    assert said.startswith("analysis rejected: stray text in the analysis at take.text;") and "staples" not in said


def test_an_untouched_answer_has_no_repair_and_the_same_bytes(monkeypatch):
    plain = run(opening())[0]
    rules(monkeypatch, STRAY_TEXT, language.RELEASE_LEVEL)
    output, model = run(opening())
    assert json.dumps(output) == json.dumps(plain) and model["repairs"] == []


@pytest.mark.parametrize("broken", [None, [], {"take": None}, {"take": {"text": 5}}, {"summary": ["x"]}])
def test_a_malformed_answer_is_left_for_the_validator(broken):
    assert language.repair(broken, {}, {STRAY_TEXT, language.RELEASE_LEVEL}) == (broken, [])
