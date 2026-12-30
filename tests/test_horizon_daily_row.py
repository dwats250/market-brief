"""A verdict on an expired watch may cite the horizon session's own daily row for its own test (`horizon-daily-row.v1`).

Dec 22, 2026: "XLY closes above its fifty-session average" was to be judged on XLY's last print, a return, which cannot
say where the average was. The analyst cited that print and XLY's distance from the average dated Dec 21, and the paid
analysis was rejected. The values here are invented.
"""

import pytest
from test_comparison_alias import opening
from test_continuity import carried_setup

from market_brief import experiments, synthesize
from market_brief.continuity import continuity_context, horizon_refs, session_rows, validate_state
from market_brief.synthesize import HORIZON_DAILY_ROW, admit_narrative, rows_to_name, supplied_ids

METRICS = {"dma50": "distance from 50DMA", "sma50": "fifty-session average", "daily": "daily return",
           "r20": "twenty-session return", "spread20": "relative to SPY", "close": "regular close",
           "intraday": "premarket return"}
CLOSES = {"2026-12-21": "2026-12-21T21:00:00+00:00", "2026-11-27": "2026-11-27T18:00:00+00:00",
          "2026-12-24": "2026-12-24T18:00:00+00:00"}


def row(ident, observed, value=0.6, **changed):
    topic, kind = ident.split("-")
    return dict(dict(id=ident, topic=topic, metric=METRICS[kind], value=value, unit="%", observed_at=observed,
                     frequency="intraday" if kind == "intraday" else "daily", run_id="close-run",
                     status="DELAYED" if kind == "intraday" else "BACKGROUND",
                     identity=dict(key=f"{topic}|{METRICS[kind]}")), **changed)


def watch(confirmation="XLY closes above its fifty-session average.", contradiction="XLY closes back below it.",
          day="2026-12-21", expires=None, refs=("XLY-sma50", "XLY-intraday")):
    return dict(id="w", lifecycle="expired", hypothesis="h", confirmation=confirmation, contradiction=contradiction,
                horizon=dict(declared="SESSION", expires_at=expires or CLOSES[day], expires_session=day, phrase="p"),
                evidence_refs=list(refs), origin_run_id="open-run", first_observed_at=f"{day}T15:02:00+00:00",
                assessments=[dict(status="new")])


def context_for(carried, dated=None):
    """The analyst's context the next morning: each cited instrument printed just before the horizon closed."""
    day = carried["horizon"]["expires_session"]
    hour = int(CLOSES[day][11:13]) - 1
    prints = {ref: row(ref, f"{day}T{hour}:59:59Z") for ref in ("XLY-intraday", "XLK-intraday")}
    prints["XLY-sma50"] = row("XLY-sma50", "2026-11-20")  # the average the watch was written on: earlier background
    prior = dict(status="available", reason="", anchors={}, closing_character=None, watches=[carried],
                 relationships=[], snapshots={"previous_close": prints})
    assert horizon_refs(carried, prior) == ["previous_close:XLY-intraday"]
    return continuity_context(prior, [], dated=dated)


def judge(carried, cited, rows, on=True):
    update = dict(carried_id="w", assessment="strengthened", evidence_ids=cited, reason="r")
    narrative = dict(character=dict(evidence_ids=[]), watch_updates=[update], relationships=[], changes=[])
    rows = {item["id"]: item for item in rows}
    return validate_state(narrative, context_for(carried), set(rows), set(), dated=rows if on else None)


PRINT = "previous_close:XLY-intraday"
DAY = "2026-12-21"


def test_the_dated_row_that_decides_the_test_is_admitted_beside_the_print_only_while_the_rule_is_on():
    rows = [row("XLY-dma50", DAY)]
    judge(watch(), [PRINT, "XLY-dma50"], rows)
    judge(watch(), [PRINT], rows)
    with pytest.raises(ValueError, match="not allowed XLY-dma50; required one of previous_close:XLY-intraday$"):
        judge(watch(), [PRINT, "XLY-dma50"], rows, on=False)


def test_the_horizon_print_is_still_required():
    with pytest.raises(ValueError, match="horizon prints"):
        judge(watch(), ["XLY-dma50"], [row("XLY-dma50", DAY)])


@pytest.mark.parametrize("wrong, why", [
    (row("XLY-dma50", "2026-12-18"), "an earlier session"),
    (row("XLY-dma50", "2026-12-22"), "a later session"),
    (row("XLY-dma50", "2026-12-20"), "no session at all"),
    (row("XLY-dma50", None), "no date"),
    (row("XLY-dma50", f"{DAY}T21:00:00+00:00"), "a time, so not a daily row"),
    (row("XLY-dma50", DAY, frequency="intraday"), "labelled intraday"),
    (row("XLY-dma50", DAY, status="STALE"), "stale"),
    (row("XLY-dma50", DAY, value=None), "no value"),
    (row("XLK-dma50", DAY), "another instrument"),
    (row("XLY-sma50", DAY), "another measure: the average's own level"),
    (row("XLY-daily", DAY), "another measure: the day's return"),
    (row("XLY-r20", DAY), "another measure: twenty sessions"),
    (row("XLY-spread20", DAY), "another measure: against SPY"),
    (row("XLY-close", DAY), "another measure: the closing price"),
    (row("XLY-intraday", f"{DAY}T20:59:59Z"), "a print of the horizon's session, under its current id"),
    (row("XLY-intraday", "2026-12-22T14:00:00Z"), "this morning's print"),
], ids=lambda value: value if isinstance(value, str) else "")
def test_wrong_evidence_is_refused_with_the_rule_on(wrong, why):
    with pytest.raises(ValueError, match=f"not allowed {wrong['id']}"):
        judge(watch(), [PRINT, wrong["id"]], [wrong])
    with pytest.raises(ValueError, match=f"not allowed {wrong['id']}"):  # nor beside the right row
        judge(watch(), [PRINT, "XLY-dma50", wrong["id"]], [row("XLY-dma50", DAY), wrong])


@pytest.mark.parametrize("day, wrong", [
    ("2026-11-27", ["2026-11-25", "2026-11-26", "2026-11-30"]),  # early close after Thanksgiving, judged on Monday
    ("2026-12-24", ["2026-12-23", "2026-12-25", "2026-12-28"]),  # early close before Christmas Day
])
def test_an_early_close_and_a_holiday_take_only_the_horizon_sessions_row(day, wrong):
    judge(watch(day=day), [PRINT, "XLY-dma50"], [row("XLY-dma50", day)])
    for other in wrong:
        with pytest.raises(ValueError, match="not allowed XLY-dma50"):
            judge(watch(day=day), [PRINT, "XLY-dma50"], [row("XLY-dma50", other)])
    # Four o'clock is not that session's close, so a horizon stated so is not one the daily row was measured at.
    assert session_rows(watch(day=day, expires=f"{day}T21:00:00+00:00"), {"XLY-dma50": row("XLY-dma50", day)}) == []


def ends(expires_at, session=DAY, declared="SESSION"):
    return dict(horizon=dict(declared=declared, expires_at=expires_at, expires_session=session))


@pytest.mark.parametrize("changed", [
    ends("2026-12-21T15:30:00+00:00"),  # the opening hour
    ends("2026-12-21T19:00:00+00:00"),  # 14:00 ET
    ends("2026-12-25T21:00:00+00:00", "2026-12-25"),  # a holiday
    # An event, or the next edition, at the very minute of the close is still not a close.
    ends(CLOSES[DAY], declared="EVENT(x)"), ends(CLOSES[DAY], declared="NEXT_BRIEF"), ends(CLOSES[DAY], declared=None),
    ends("not a time"), ends(None), dict(horizon=dict(declared="SESSION", expires_session=DAY)),
    dict(horizon=None), dict(lifecycle="active")])
def test_only_a_horizon_that_is_a_sessions_close_admits_a_daily_row(changed):
    rows = {"XLY-dma50": row("XLY-dma50", (changed.get("horizon") or {}).get("expires_session", DAY))}
    assert session_rows(dict(watch(), **changed), rows) == []


ALL = {f"{symbol}-{kind}": row(f"{symbol}-{kind}", DAY) for symbol in ("XLY", "XLK", "SPY", "QQQ") for kind in METRICS}


@pytest.mark.parametrize("test, subjects", [
    ("XLY closes above its fifty-session average.", "XLY"),
    ("XLY closes back below its 50DMA", "XLY"),
    ("XLY holds above its 50-day average into the close", "XLY"),
    ("XLY reclaims its 50DMA at the close.", "XLY"),
    ("XLY and XLK close above their 50-day averages.", "XLK XLY"),
    ("SPY, XLY, and XLK all close above their 50DMAs.", "SPY XLK XLY"),
    ("XLY closes above its 50DMA and XLK closes below its 50DMA.", "XLK XLY"),
    ("SPY closes higher, XLY and XLK close above their 50DMAs.", "XLK XLY"),
    ("If XLK leads, XLY closes above its 50DMA.", "XLY"),
    # Merely mentioned beside the test: not a subject.
    ("XLK beats SPY and XLY closes above its fifty-session average.", "XLY"),
    ("XLK stays ahead of SPY, XLY closes above its 50DMA.", "XLY"),
    ("XLK leads SPY and QQQ and XLY closes above its 50DMA.", "XLY"),
    ("XLK leads and XLY closes above its fifty-session average.", "XLY"),
    ("XLY closes above its 50DMA while XLK stays positive.", "XLY"),
    ("XLY closes above its 50DMA and XLK stays positive.", "XLY"),
    ("XLY closes above its fifty-session average, outpacing XLK.", "XLY"),
    ("SPY closes lower with XLK weaker as XLY closes above its 50DMA.", "XLY"),
    # The subject cannot be told, or something else is measured: nothing.
    ("Unlike XLK, XLY closes above its fifty-session average.", ""),
    ("XLK beats SPY and XLY and QQQ close above their 50DMAs.", ""),
    ("Despite SPY, XLY and XLK close above their 50DMAs.", ""),
    ("With SPY, XLY and XLK close above their 50DMAs.", ""),
    ("XLK, XLY closes above its 50DMA.", ""),
    ("XLK and XLY closes above its 50DMA.", ""),
    ("XLK rather than XLY closes above its 50DMA.", ""),
    ("XLK but not XLY closes above its 50DMA.", ""),
    ("XLK or XLY closes above its 50DMA.", ""),
    ("XLK, unlike XLY, closes above its 50DMA.", ""),
    ("The gap between XLK and XLY closes above its fifty-session average.", ""),
    ("XLK leads and the gap between SPY and XLY closes above its 50DMA.", ""),
    ("The ratio of XLK to XLY closes above its 50DMA.", ""),
    ("XLK/XLY closes above its 50DMA.", ""),
    ("XLK's lead over SPY and XLY closes above its 50DMA.", ""),
    ("XLY volume closes above its 50DMA.", ""),
    ("XLY closes above SPY's 50DMA.", ""),
    ("XLY closes above their 50DMAs.", ""),
    ("XLY closes above its 50DMA relative to SPY.", ""),
    ("XLY closes above its 50DMA, relative to SPY.", ""),
    ("XLY closes above its 50DMA by more than XLK.", ""),
    ("XLY closes above its 50DMA volume.", ""),
    ("XLY closes above its 50DMA high.", ""),
    ("XLY closes further below its 50DMA.", ""),
    ("XLY does not close above its 50DMA.", ""),
    ("XLY closes above its 200DMA.", ""), ("XLY closes at a higher fifty-session average.", ""),
    ("XLYX closes above its 50DMA.", ""), ("Consumer shares close above their 50DMA.", ""),
    # A day's move, however worded: the horizon prints decide it.
    ("XLY, XLK and SPY close above prior closes.", ""), ("XLY closes higher than its premarket level.", ""),
    ("XLY closes higher than XLK.", ""), ("XLY volume stays higher.", ""), ("XLY closes higher.", ""), ("", "")])
def test_only_the_subject_of_the_average_test_is_admitted(test, subjects):
    expected = [f"{symbol}-dma50" for symbol in subjects.split()]
    assert session_rows(watch(test, ""), ALL) == expected
    assert session_rows(watch("", test), ALL) == expected
    # The analyst is told of exactly these rows, and the validator accepts exactly these beside the print.
    told = context_for(watch(test, ""), ALL)
    assert told["prior_state"]["watches"][0].get("session_rows", []) == expected
    for ident in ALL:
        if ident in expected:
            judge(watch(test, ""), [PRINT, ident], ALL.values())
        else:
            with pytest.raises(ValueError, match=f"not allowed {ident}"):
                judge(watch(test, ""), [PRINT, ident], ALL.values())


def test_the_first_version_is_off_in_the_committed_configuration():
    assert HORIZON_DAILY_ROW not in synthesize.enabled_repairs()


@pytest.mark.parametrize("rules, supplied", [(set(), False), ({HORIZON_DAILY_ROW}, True)])
def test_the_validator_hands_over_the_supplied_evidence_only_while_the_rule_is_listed(monkeypatch, rules, supplied):
    packet, context, _ = carried_setup()
    seen = []
    monkeypatch.setattr(synthesize, "validate_state", lambda *args, dated=None: seen.append(dated))
    admit_narrative(opening(), packet, context, None, rules)
    assert [bool(rows) for rows in seen] == [supplied]
    assert not supplied or set(seen[0]) <= supplied_ids(context)


# --- the flag `horizon_row_names`: the analyst is told which rows those are ------------------------------------

def test_the_context_names_the_rows_the_validator_would_admit_and_is_otherwise_unchanged():
    told, untold = context_for(watch(), ALL), context_for(watch())
    state, plain = told["prior_state"], untold["prior_state"]
    assert state["watches"][0].pop("session_rows") == ["XLY-dma50"]
    assert state["note"].startswith(plain["note"]) and "session_rows" in state["note"]
    state["note"] = plain["note"]
    assert told == untold
    nothing = {"XLY-dma50": row("XLY-dma50", "2026-12-18")}  # no row of the horizon's session: nothing is said
    assert context_for(watch(), nothing) == untold


@pytest.mark.parametrize("flag, rules, told", [
    (False, {HORIZON_DAILY_ROW}, False), (True, set(), False), (True, {HORIZON_DAILY_ROW}, True)])
def test_rows_are_named_only_with_both_the_flag_and_the_rule(monkeypatch, flag, rules, told):
    packet, context, _ = carried_setup()
    monkeypatch.setattr(experiments, "analysis_enabled", lambda name: flag and name == "horizon_row_names")
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: rules)
    rows = rows_to_name(packet, context)
    assert (rows is not None) == told
    assert not told or set(rows) <= supplied_ids(context)


def test_the_flag_is_off_in_the_committed_configuration():
    assert experiments.analysis_enabled("horizon_row_names") is False
