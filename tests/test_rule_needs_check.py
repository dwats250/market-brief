"""The rule `horizon-daily-row.v1` and the flag `verdict_check` belong together: the rule lets a verdict on an average
in, the check prints a line where the closing prices contradict it. Listed alone, the rule would publish a wrong verdict
with nothing beside it. No code prevents that state, so these tests read the committed files. `horizon-daily-row.v2`
asks the same judge before it accepts, so it may be listed alone. All values are invented.
"""

import json

import pytest
from test_horizon_daily_row import CLOSES, watch

from market_brief import continuity, experiments, language, synthesize, verdict_check
from market_brief.evidence import ROOT

ROW, HELD, FLAG = synthesize.HORIZON_DAILY_ROW, continuity.UNTESTABLE_RELATIONSHIP, verdict_check.FLAG
RELEASED = {synthesize.COMPARISON_ALIAS, *synthesize.WITHHOLDING_RULES}
KNOWN = {synthesize.EVIDENCE_ID_ORDER, synthesize.ATTENTION_ROW_NAME, ROW, synthesize.HORIZON_DAILY_ROW_CHECKED,
         HELD, *language.RULES, *RELEASED}


def faults(config, flags):
    """What is wrong with the listed rules beside these flags; empty when nothing is."""
    listed = synthesize.enabled_repairs(config)
    return ([f"{ROW} is listed while {FLAG} is off"] if ROW in listed and flags.get(FLAG) is not True else []) \
        + ([f"{HELD} is held off: it accepts a sentence nothing has checked"] if HELD in listed else []) \
        + [f"no such rule: {name}" for name in sorted(listed - KNOWN)]


def test_the_committed_files_never_list_the_rule_without_the_check():
    config = json.loads((ROOT / "config/editions.json").read_text())
    assert faults(config, json.loads(experiments.CONFIG.read_text())["flags"]) == []
    assert HELD not in synthesize.enabled_repairs()


def test_the_committed_list_holds_only_the_rules_that_leave_something_out():
    """Beside the first repair. The held rules correct a name or admit a row: listing one is the owner's decision. So is
    the check of verdicts, held on December 26, 2026."""
    assert synthesize.enabled_repairs() == RELEASED
    assert synthesize.WITHHOLDING_RULES == ("optional-record.v1", "carried-verdict.v1", "section-paragraph.v1")
    assert not experiments.enabled(FLAG)


@pytest.mark.parametrize("rules, check, said", [
    ([], False, None), ([], True, None), ([ROW], True, None),
    ([ROW], False, "while verdict_check is off"),
    ([ROW], "true", "while verdict_check is off"),  # only exactly true is on
    ([HELD], True, "held off"), ([synthesize.HORIZON_DAILY_ROW_CHECKED], False, None),
    (["horizon-daily-rows.v1"], True, "no such rule"),  # a misspelt name does nothing and gives no error
])
def test_the_guard_sees_each_wrong_state(rules, check, said):
    found = faults(dict(analyst=dict(repairs=[synthesize.COMPARISON_ALIAS, *rules])), {FLAG: check})
    assert (found == []) if said is None else (len(found) == 1 and said in found[0])


@pytest.mark.parametrize("symbol", ["XLY", "SPY"])
def test_the_check_speaks_on_what_the_rule_lets_in_with_the_committed_payout_table(symbol):
    """With a table it cannot read, or without a period for the instrument, the check is silent and gives no error;
    the rule would then stand alone in effect. The day is the short session of Dec 24, read on Monday."""
    day, ref = "2026-12-24", f"previous_close:{symbol}-intraday"
    carried = dict(watch(f"{symbol} closes above its fifty-session average.", f"{symbol} closes below it.", day),
                   evaluability="assessable", horizon_refs=[ref], values={})
    packet = dict(run=dict(target_time="2026-12-28T14:02:00+00:00", session=dict(
        date="2026-12-28", previous_session=day, open="2026-12-28T14:30:00+00:00")), history=[], derived=[
        dict(id=f"{symbol}-{kind}", topic=symbol, status="AVAILABLE", observed_at=day, value=value)
        for kind, value in (("daily", 1.0), ("dma50", 2.0))])
    said = {verdict: [(found["status"], found["session"]) for found in verdict_check.findings(
        packet, dict(watch_updates=[dict(carried_id="w", assessment=verdict, reason="r")]),
        dict(prior_state=dict(watches=[carried], snapshots=[dict(ref=ref, topic=symbol, value=1.0)])), True)]
        for verdict in ("strengthened", "weakened", "reversed")}
    assert carried["horizon"]["expires_at"] == CLOSES[day]
    assert said == dict(strengthened=[], weakened=[("met", day)], reversed=[("met", day)])


@pytest.mark.parametrize("symbol, day, target", [
    ("QQQ", "2026-12-24", "2026-12-28T14:02:00+00:00"),  # payout dates never confirmed
    ("NVDA", "2026-12-24", "2026-12-28T14:02:00+00:00"), ("GDX", "2026-12-30", "2026-12-31T14:02:00+00:00"),
    # The table is over:
    ("XLK", "2027-01-04", "2027-01-05T14:02:00+00:00"), ("SPY", "2027-04-01", "2027-04-02T14:02:00+00:00"),
])
def test_the_check_speaks_on_a_close_below_the_average_too(symbol, day, target):
    """Whatever the payout table holds: what the rule lets in must not stand there unmarked when the price denies it."""
    ref = f"previous_close:{symbol}-intraday"
    carried = dict(watch(f"{symbol} closes above its fifty-session average.", f"{symbol} closes below it.", day,
                         f"{day}T21:00:00+00:00"), evaluability="assessable", horizon_refs=[ref], values={})
    packet = dict(run=dict(target_time=target, session=dict(date=target[:10], previous_session=day)), history=[],
                  derived=[dict(id=f"{symbol}-{kind}", topic=symbol, status="AVAILABLE", observed_at=day, value=value)
                           for kind, value in (("daily", -1.0), ("dma50", -2.0))])
    said = {verdict: [(found["status"], found["by_price"]) for found in verdict_check.findings(
        packet, dict(watch_updates=[dict(carried_id="w", assessment=verdict, reason="r")]),
        dict(prior_state=dict(watches=[carried], snapshots=[dict(ref=ref, topic=symbol, value=-1.0)])), True)]
        for verdict in ("strengthened", "weakened", "reversed", "unresolved")}
    assert said == dict(strengthened=[("not_met", True)], weakened=[], reversed=[], unresolved=[("change_met", True)])
