"""MI-CHRISTMAS-04 (DB-16), flag `named_horizon_prints` (off): a watch that cites daily rows alone can be judged.

Before the open no print of a sector fund exists, so a premarket watch on one cites its daily rows. Until now nothing
at its horizon could then stand for it, and the rules allowed only "unresolved", while the close edition held the
prices."""

import json

import pytest

from market_brief import experiments
from market_brief.continuity import (
    comparator_refs,
    continuity_context,
    evaluability,
    horizon_refs,
    named_prints,
    prior_values,
    validate_state,
)

FLAG = "named_horizon_prints"
WROTE, CLOSE = "2026-12-14T14:02:00+00:00", "2026-12-14T21:00:00+00:00"


@pytest.fixture
def on(monkeypatch):
    real = experiments.analysis_enabled
    monkeypatch.setattr(experiments, "analysis_enabled", lambda name, path=None: name == FLAG or real(name, path))


def row(symbol, value, frequency="intraday", at="2026-12-14T20:59:30+00:00"):
    return dict(topic=symbol, metric="change", unit="%", value=value, frequency=frequency, status="AVAILABLE",
                observed_at=at, run_id="close")


def prior(**prints):
    rows = {f"{s}-intraday": row(s, v) for s, v in prints.items()}
    rows |= {f"{s}-daily": row(s, 1.0, "daily", "2026-12-11") for s in ("XLK", "XLP", "XLV")}
    return dict(snapshots=dict(previous_close=rows))


def watch(confirmation="XLK beats XLV and XLP into the close.", refs=("XLK-daily", "XLP-daily"), declared="SESSION",
          ends=CLOSE):
    return dict(id="w", lifecycle="expired", origin_run_id="r", first_observed_at=WROTE, evidence_refs=list(refs),
                confirmation=confirmation, contradiction="XLP leads.", values={},
                horizon=dict(declared=declared, expires_at=ends, expires_session="2026-12-14"))


def test_the_flag_is_off_and_nothing_changes():
    assert json.loads(experiments.CONFIG.read_text())["analysis"][FLAG] is False
    held = prior(XLK=1.0, XLV=-0.5, XLP=-0.4)
    assert horizon_refs(watch(), held) == [] and evaluability(watch(), held, []) == "missing_evidence"


def test_a_watch_on_daily_rows_is_judged_on_the_closing_prints_of_what_it_names(on):
    held = prior(XLK=1.0, XLV=-0.5, XLP=-0.4)
    assert horizon_refs(watch(), held) == ["previous_close:XLK-intraday"]
    assert comparator_refs(watch(), held) == ["previous_close:XLP-intraday", "previous_close:XLV-intraday"]
    assert evaluability(watch(), held, []) == "assessable"


@pytest.mark.parametrize("carried, prints", [
    (watch(), dict(XLK=1.0, XLV=-0.5)),  # one of the named has no print
    (watch("XLK keeps its shine into the close"), dict(XLK=1.0, XLV=-0.5, XLP=-0.4)),  # words no rule reads
    (watch(refs=("XLK-daily", "XLY-intraday")), dict(XLK=1.0, XLV=-0.5, XLP=-0.4)),  # it cites a print of its own
])
def test_a_doubt_leaves_it_undecided(on, carried, prints):
    assert horizon_refs(carried, prior(**prints)) == [] and evaluability(carried, prior(**prints), []) != "assessable"


def compared(symbol, status="changed", at="2026-12-14T15:01:30+00:00"):
    return dict(status=status, prior_ref=f"latest:{symbol}-intraday", current_observed_at=at)


def test_the_next_brief_judges_it_on_its_own_prints(on):
    carried = watch("XLK beats XLP at the opening update", declared="NEXT_BRIEF", ends="2026-12-14T15:00:00+00:00")
    both = [compared("XLK"), compared("XLP")]
    assert evaluability(carried, prior(), both) == "assessable"
    assert evaluability(carried, prior(), both[:1]) != "assessable"
    assert evaluability(carried, prior(), [compared("XLK"), compared("XLP", "unavailable")]) != "assessable"
    another = [compared(s, at="2026-12-15T14:01:00+00:00") for s in ("XLK", "XLP")]
    assert evaluability(carried, prior(), another) != "assessable"  # another session's prints


def test_an_instrument_named_in_words_keeps_its_print(on, monkeypatch):
    rows = {"AMZN-intraday": row("AMZN", 1.0), "SPY-intraday": row("SPY", 1.0)}
    named = watch("Amazon closes above its 50DMA", refs=("AMZN-sma50",))
    assert named_prints(named, rows) == {"AMZN-intraday"}
    monkeypatch.undo()
    assert named_prints(named, rows) == set()


@pytest.mark.parametrize("bound", [None, dict(context="changed"), dict(comparisons="changed")])
def test_every_print_the_analyst_is_told_to_cite_is_supplied_and_accepted(on, bound):
    """A reference named in `horizon_refs` but not supplied would refuse the verdict, and with it the whole analysis."""
    held = prior(XLK=1.0, XLV=-0.5, XLP=-0.4) | dict(status="available", relationships=[], closing_character=None,
                                                     anchors={})
    held["watches"] = [watch() | dict(hypothesis="Technology leads.", assessments=[dict(status="new")])]
    context = continuity_context(held, [], bound)
    told = context["prior_state"]["watches"][0]
    assert told["evaluability"] == "assessable" and told["horizon_refs"] == ["previous_close:XLK-intraday"]
    cited = [*told["horizon_refs"], *told["comparator_refs"]]
    assert set(cited) <= set(prior_values(context))
    verdict = dict(carried_id="w", assessment="strengthened", reason="It led.", evidence_ids=cited)
    validate_state(dict(character=dict(evidence_ids=[]), watch_updates=[verdict], relationships=[], changes=[]),
                   context, set(), set())
