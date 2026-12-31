"""Causes nothing collected can show: asserted, leaned on, named as a possibility, or denied (`causes`).

The sentences are the analyst's own, from published pages; how each was read by hand is in the second column."""

import json

import pytest
from test_comparison_alias import opening
from test_continuity import carried_setup

from market_brief import causes, experiments, synthesize, wording
from market_brief.causes import read


def worst(text, field="text"):
    found = read(text, field)
    return causes.worst(found)


@pytest.mark.parametrize("text, kind, stance", [
    ("This is rotation out of crowded defensives into chips", "positions", "asserted"),
    ("Yesterday's rally was a tech squeeze that is fading", "positions", "asserted"),
    ("The driver is a concentrated unwind in tech.", "positions", "asserted"),
    ("it is position-driven repair in the most beaten names.", "positions", "asserted"),
    ("Money is leaving growth for defensives, not leaving equities wholesale.", "flows", "asserted"),
    ("Tech selling deepens after the open as defensives absorb flows", "flows", "asserted"),
    ("That is a flight to stable cash flows, not a broad market bid.", "haven", "asserted"),
    ("NVDA's deep twenty-session lag accounts for much of QQQ underperforming SPY.", "weight", "asserted"),
    ("SPY is down less than QQQ because NVDA carries the drag.", "weight", "asserted"),
    ("That looks like de-risking the crowded growth trade, not a broad liquidation.", "positions", "leaning"),
    ("which reads more like liquidation than a hedge bid.", "positions", "leaning"),
    ("so this looks like rotation out of crowded growth.", "positions", "leaning"),
    ("The rival read is a broader de-risking that has not yet reached other sectors.", "positions", "possible"),
    ("A metals bid alongside soft tech can mean hedging demand, not a clean rotation.", "positions", "possible"),
    ("Gold acts as a haven if equity selling deepens", "haven", "possible"),
    ("This is rotation into defensives, not broad liquidation;", "positions", "denied"),
    ("so havens are not absorbing the equity weakness.", "haven", "denied"),
    ("Consumer discretionary also leads, so this is not a pure flight to safety.", "haven", "denied"),
])
def test_the_four_stances(text, kind, stance):
    assert worst(text) == (kind, stance)


@pytest.mark.parametrize("text, kind", [
    ("Short covering after a deep drawdown", "positions"),
    ("Month-end rebalancing could explain the curve move.", "calendar"),
    ("Index-weight NVDA alone explains most of the tech drop", "weight"),
    ("Metals may be unwinding Friday's gains on flows alone.", "flows"),
])
def test_the_alternative_field_names_a_possibility(text, kind):
    assert worst(text, "alternative") == (kind, "possible")


def test_a_denial_in_the_alternative_field_stays_a_denial():
    assert worst("Rotation out of AI hardware with no broader de-risking.", "alternative") == ("positions", "denied")


@pytest.mark.parametrize("text", [
    "A one-day unwind of yesterday's mega-cap pop, not a shift in regime.",       # a price reversal
    "Precious metals unwound yesterday's rally in unison after the CPI release.",
    "The premarket gain carries into the open.", "MSFT and NVDA carry deep monthly lags.",
    "Real estate leads while NVDA drags tech lower.",                             # a named pull, no share claimed
    "Leadership is rate-driven defense;", "Free cash flows matter to the group.",
    "The watch has expired.", "Expired without a comparable measurement.",
    "Gold and silver fell, so the two havens split.", "The bid went mostly to defensives.",
    "Quarter-end is Thursday.", "A relief bounce from oversold levels.",
])
def test_prices_and_dates_described_as_such_are_not_causes(text):
    assert read(text, "text") == []


def test_a_cited_row_that_measures_it_supports_the_claim():
    rows = {"x": dict(metric="short interest, share of float"), "SPY-daily": dict(metric="daily return"),
            "exp": dict(title="Quarterly options expiration")}
    value = opening()
    value["summary"][0].update(text="A short squeeze lifted it.", evidence_ids=["SPY-daily"])
    assert [n["stance"] for n in causes.notes(value, rows) if n["path"] == "summary[0].text"] == ["asserted"]
    value["summary"][0]["evidence_ids"] = ["x"]
    assert not [n for n in causes.notes(value, rows) if n["path"] == "summary[0].text"]


def test_notes_quote_their_words_and_a_broken_answer_gives_none():
    value = opening()
    value["take"]["text"] = "This is short covering."
    note, = [n for n in causes.notes(value, {}) if n["path"] == "take.text"]
    assert note == dict(path="take.text", kind="positions", stance="asserted", words="short covering")
    assert causes.notes(None, {}) == [] and causes.notes({"take": 3}, {}) == []


# --- the requirement the analyst is given (`cause_discipline`) ------------------------------------------------------

def on(monkeypatch, *names):
    monkeypatch.setattr(experiments, "analysis_enabled", lambda name, path=None: name in names)


def test_off_the_request_is_the_same_bytes_and_on_only_the_system_prompt_changes(monkeypatch):
    packet, context, _ = carried_setup()
    base = (experiments.ROOT / "prompts/synthesis.md").read_text()
    on(monkeypatch)
    system, user = synthesize.construct_prompt(packet, context=context)
    assert system == base
    on(monkeypatch, "cause_discipline")
    report = {}
    changed, same = synthesize.construct_prompt(packet, context=context, report=report)
    assert same == user and changed != base and report["cause_discipline"] is True
    assert changed == wording.compose(base, {"cause_discipline"})
    assert "CAUSES." in changed and "A\ncausal hypothesis carries tentative" not in changed


def test_both_switches_are_committed_off():
    committed = json.loads(experiments.CONFIG.read_text())
    assert committed["analysis"]["cause_discipline"] is False and committed["flags"]["cause_notes"] is False
