"""`verdict_check` (flag, off): our own line when the closing prices contradict a watch's stated confirmation.

A wrong line is as bad as a wrong verdict, so most of these tests pin silence. The numbers are invented."""

import copy
import json
import random

import pytest
from test_cadence import TUE, Day
from test_comparison_alias import opening
from test_continuity import carried_setup

from market_brief import ex_dates, experiments, verdict_check
from market_brief.continuity import interpretation_record
from market_brief.evidence import SECTOR_ETFS
from market_brief.render import render
from market_brief.verdict_check import findings, judge, read_test

DAY = "2026-12-15"
RETURNS = {**{s: -1.5 for s in SECTOR_ETFS}, "XLRE": -0.1, "XLU": -0.6, "SPY": -1.2, "QQQ": 0.9, "SLV": 0.5,
           "GLD": -0.4, "GDX": 0.2, "NVDA": 0.02}


TABLE = json.loads(ex_dates.CONFIG.read_text())
FUNDS = ["SPY", "GDX", *sorted(SECTOR_ETFS)]
SHARES = ["AAPL", "GOOG", "META", "MSFT", "NVDA"]


def period(symbols, first, last, admitted="2026-01-01T00:00:00+00:00"):
    return dict({"symbols": symbols, "from": first, "through": last}, admitted_at=admitted)


WIDE = [period(FUNDS + SHARES, "2026-01-01", "2027-12-31")]


def use_table(monkeypatch, tmp_path, **changes):
    """The committed payout table with `changes`; a value of None removes the key."""
    path = tmp_path / "ex_dates.json"
    path.write_text(json.dumps({k: v for k, v in (TABLE | changes).items() if v is not None}))
    monkeypatch.setattr(ex_dates, "CONFIG", path)


@pytest.fixture(autouse=True)
def widely_covered(monkeypatch, tmp_path):
    """The reading is tested on any day; the committed period and admission times have their own tests below."""
    use_table(monkeypatch, tmp_path, covered=WIDE,
              records=[dict(row, admitted_at="2026-01-01T00:00:00+00:00") for row in TABLE["records"]])


def packet(returns=RETURNS, averages=(("XLI", -2.0),), day=DAY, target="2026-12-16T14:00:00+00:00"):
    rows = [dict(id=f"{s}-daily", topic=s, value=v, status="BACKGROUND", observed_at=day) for s, v in returns.items()]
    rows += [dict(id=f"{s}-dma50", topic=s, value=v, status="BACKGROUND", observed_at=day) for s, v in averages]
    return dict(run=dict(target_time=target), derived=rows)


def watch(confirmation, **changes):
    return dict(dict(id="w", lifecycle="expired", evaluability="assessable", confirmation=confirmation,
                     horizon=dict(declared="SESSION", expires_session=DAY)), **changes)


def status(confirmation, run=None, rows=None, **changes):
    return judge(watch(confirmation, **changes), run or packet(), rows or {})["status"]


@pytest.mark.parametrize("text, answer", [
    ("QQQ closes stronger than SPY", "met"),
    ("SPY outperforms QQQ into the close.", "not_met"),
    ("SLV stays higher and GLD and GDX trade positive.", "not_met"),
    ("SLV and GDX stay ahead of GLD", "met"),
    ("XLRE and XLU stay atop sector returns", "met"),
    ("XLRE stays the top sector", "met"),
    ("XLU stays the top sector", "not_met"),
    ("XLI closes below its 50DMA.", "met"),
    ("XLI closes above its fifty-session average.", "not_met"),
    ("SPY reclaims its prior close while QQQ stays below", "not_met"),
    ("QQQ stays above the prior close as SPY stays below.", "met"),
])
def test_a_plain_test_is_read_exactly(text, answer):
    assert status(text) == answer


@pytest.mark.parametrize("text", [
    "NVDA closes with most of its gain intact.", "XLF and XLE hold gains near SPY's through the session.",
    "NVDA moves sharply away from its close after the call", "QQQ closes above 600.",
    "SPY closes above its 50DMA with the opening loss unchanged or smaller.", "SPY does not close higher",
    "GDX keeps falling harder than GLD into the close.", "QQQ stays below", "SPY closes above {{SPY-sma50}}",
    "NVDA matches or beats QQQ into the close.", "GDX and SLV stay the weakest instruments through the session.",
    "NVDA closes the session above its premarket level", "SPY closes above", "",
    # A word that asks for a change from where things stood, or for the whole day, is not one the code can check.
    "XLK falls further behind SPY into the close", "GDX stays further ahead of GLD",
    "SPY turns back higher", "XLK falls lower", "XLK falls still behind SPY",
    # Companions are read only after a plain direction, and only when nothing follows them that could be theirs.
    "GLD opens higher alongside SLV.", "XLK beats SPY alongside QQQ", "QQQ closes higher alongside its peers",
    "QQQ closes higher alongside XLC and XLU lower",
    "QQQ closes higher alongside XLC as SPY closes lower", "QQQ closes higher alongside a firmer XLC",
    "QQQ closes higher not alongside XLC",
    # "Still higher" after a close is higher yet, and "trades higher into the close" may be a rise late in the day.
    "SPY closes still higher", "GLD ends still lower", "XLK finishes still stronger than SPY", "GLD closes back lower",
    "SPY trades back higher at the close", "SPY trades higher into the close", "SPY trades lower to the close",
    "SPY higher into the close", "SPY trades higher with QQQ into the close",
    "SPY stays higher for the full session", "SPY stays higher in the whole session",
])
def test_a_test_with_any_other_word_is_not_read(text):
    assert read_test(text) is None


def test_no_answer_where_the_prices_do_not_give_one():
    assert status("QQQ closes higher", lifecycle="active") == "running"
    for horizon in ("OPENING_HOUR", "NEXT_BRIEF", "EVENT(x)"):
        assert status("QQQ closes higher", horizon=dict(declared=horizon, expires_session=DAY)) == "horizon"
    assert status("NVDA closes higher") == "undecided"  # +0.02 is not one side or the other
    assert status("AMZN closes higher") == "undecided"  # no row
    assert status("QQQ closes higher", packet(day="2026-12-14")) == "undecided"  # another session's bar
    ten = {s: v for s, v in RETURNS.items() if s != "XLB"}
    assert status("XLRE stays the top sector", packet(ten)) == "undecided"
    # "Through the session" can be refuted by the close, never proved by it.
    assert status("QQQ stays higher through the session") == "undecided"
    assert status("SPY stays higher through the session") == "not_met"
    assert status("QQQ stays higher for the session") == "undecided"
    # So can "stays ... into the close": where it stood at noon is not in a closing price (Dec 15: XLRE and XLU).
    for test in ("QQQ stays higher into the close", "QQQ holds above its prior close to the close",
                 "QQQ remains ahead of SPY into the regular close", "QQQ is still positive into the close",
                 "XLRE and XLU stay atop sector returns into the close", "QQQ positive into the close",
                 "QQQ trades above its prior close into the close", "QQQ is higher as SPY stays lower into the close",
                 "QQQ stays higher along with SLV into the close", "XLI stays below its 50DMA into the close"):
        assert status(test) == "undecided", test
    for test in ("SPY stays higher into the close", "SPY remains ahead of QQQ to the close",
                 "XLU stays the top sector into the close", "XLI holds above its 50DMA into the close"):
        assert status(test) == "not_met", test
    # What happens at the close, or is a result of the day, is still proved by it.
    for test in ("QQQ stays higher at the close", "QQQ stays higher by the close", "QQQ turns positive into the close",
                 "QQQ closes higher into the close together with SLV", "QQQ outperforms SPY into the close"):
        assert status(test) == "met", test
    # "In the session" can be proved by the close, never refuted by it: an earlier hour may have met it.
    for test in ("SPY turns positive in the session", "SPY reclaims its prior close in the session",
                 "SPY beats QQQ in the session", "SPY closes higher with QQQ in the session"):
        assert status(test) == "undecided"
    assert status("QQQ turns positive in the session") == "met"


@pytest.mark.parametrize("text", ["XLK trades higher while XLU trades lower", "GLD is still lower at the close",
                                  "QQQ stays higher into the close", "QQQ trades higher by the close"])
def test_plain_levels_are_still_read(text):
    assert read_test(text)


def test_the_print_the_analyst_saw_must_agree_with_the_completed_bar():
    refs = dict(horizon_refs=["previous_close:QQQ-intraday"])
    row = {"previous_close:QQQ-intraday": dict(topic="QQQ", value=-0.2)}
    assert status("QQQ closes higher", rows=row, **refs) == "undecided"
    row["previous_close:QQQ-intraday"]["value"] = 0.7
    assert status("QQQ closes higher", rows=row, **refs) == "met"
    row["previous_close:QQQ-intraday"]["value"] = 0.2  # smaller than the project's SMALL move
    assert status("QQQ closes higher", rows=row, **refs) == "undecided"


LATE = "2026-12-21"  # the committed table lists the sector funds, GDX and (unconfirmed) QQQ for this day, not SPY


def on_late(text, returns=None, averages=(), day=LATE):
    run = packet(RETURNS | (returns or {}), averages, day=day, target=f"{day[:8]}{int(day[8:]) + 1}T14:00:00+00:00")
    return status(text, run, horizon=dict(declared="SESSION", expires_session=day))


@pytest.mark.parametrize("text, returns, answer", [
    # A payout can only have lowered the fund, so what it did in spite of one stands.
    ("XLK closes higher", dict(XLK=0.6), "met"),
    ("XLK closes lower", dict(XLK=0.6), "not_met"),
    ("QQQ closes stronger than SPY", {}, "met"),            # an unconfirmed date is a possible payout
    ("QQQ closes behind SPY", {}, "not_met"),
    ("SPY closes stronger than XLU", {}, "not_met"),        # XLU is ahead in spite of its payout
    ("SPY closes behind XLU", {}, "met"),
    # What the payout could have made does not.
    ("XLK closes higher", dict(XLK=-0.6), "payout"),
    ("XLK closes lower", dict(XLK=-0.6), "payout"),
    ("QQQ closes stronger than SPY", dict(QQQ=-2.0), "payout"),
    ("QQQ closes behind SPY", dict(QQQ=-2.0), "payout"),
    ("SPY closes stronger than XLU", dict(XLU=-2.0), "payout"),
    ("SPY closes behind XLU", dict(XLU=-2.0), "payout"),
    # Both sides may have paid: neither order stands.
    ("XLK closes stronger than XLU", dict(XLK=3.0), "payout"),
    ("XLK closes stronger than XLU", dict(XLK=-3.0), "payout"),
    ("GDX closes ahead of QQQ", dict(GDX=5.0), "payout"),
    ("XLRE stays the top sector", {}, "payout"),
    ("XLRE stays the weakest sector", {}, "payout"),
    # One clause that stands decides the whole test only by failing it.
    ("SPY closes higher and XLK closes higher", dict(XLK=-0.6), "not_met"),
    ("SPY closes lower and XLK closes higher", dict(XLK=-0.6), "payout"),
    ("SLV closes higher", {}, "met"),
    ("XLK closes higher", dict(XLK=0.1), "undecided"),      # not a payout's doing: too small either way
])
def test_a_payout_decides_nothing_but_what_happened_in_spite_of_it_stands(text, returns, answer):
    assert on_late(text, returns) == answer


@pytest.mark.parametrize("text, distance, answer", [
    ("XLY closes above its fifty-session average", 0.8, "met"),
    ("XLY closes below its fifty-session average", 0.8, "not_met"),
    ("XLY closes above its fifty-session average", -0.8, "payout"),
    ("XLY closes below its fifty-session average", -0.8, "payout"),
    ("XLY closes above its fifty-session average", 0.2, "undecided"),
])
@pytest.mark.parametrize("day", [LATE, "2026-12-23"])  # the ex-date, and a day with the ex-date behind it
def test_an_average_stands_only_where_the_price_is_above_it(text, distance, answer, day):
    assert on_late(text, averages=(("XLY", distance),), day=day) == answer


def test_counting_a_payout_never_undoes_what_the_check_calls_decided():
    """The rule against the arithmetic: any payout on any session, taken out of the earlier closes and the average."""
    draw = random.Random(20261222)
    for _ in range(3000):
        closes = [100.0]
        for _ in range(50):
            closes.append(closes[-1] * (1 + draw.uniform(-0.02, 0.02)))
        ex, paid = draw.randrange(1, 51), draw.uniform(0, 3)
        counted = [close * (1 - paid / closes[ex - 1]) if at < ex else close for at, close in enumerate(closes)]

        def measures(series):
            return (series[-1] / series[-2] - 1) * 100, (series[-1] / (sum(series[-50:]) / 50) - 1) * 100

        (day, distance), (true_day, true_distance) = measures(closes), measures(counted)
        other = draw.uniform(-2, 2)
        for up in (True, False):
            for kind, value, true in (("sign", day, true_day), ("average", distance, true_distance)):
                clause = dict(kind=kind, who=["A"], whom=[], up=up)
                said = verdict_check._holds(clause, {"A": value}, {"A": value}, 0.25, {"A"}, {"A"})["A"]
                assert said is None or said == ((true > 0) == up)
            for who, whom in ("AB", "BA"):
                said = verdict_check._holds(dict(kind="relative", who=[who], whom=[whom], up=up),
                                            {"A": day, "B": other}, {}, 0.25, {"A"})[who]
                ahead = true_day > other if who == "A" else other > true_day
                assert said is None or said == (ahead == up)


def test_an_instrument_the_table_does_not_keep_may_have_made_a_payout():
    """Some shares are in no period of the table; nor, for a run before its admission, are its own funds."""
    assert status("AMZN closes higher", packet(RETURNS | dict(AMZN=1.0))) == "met"
    assert status("AMZN closes higher", packet(RETURNS | dict(AMZN=-1.0))) == "payout"
    assert status("AMZN closes stronger than TSLA", packet(RETURNS | dict(AMZN=1.0, TSLA=-1.0))) == "payout"
    assert status("NVDA closes higher", packet(RETURNS | dict(NVDA=-1.0))) == "not_met"  # in the table, none that day
    assert status("SPY closes higher") == "not_met"
    # QQQ's one date comes from vendors, not from its issuer's schedule: the true one may be any other day.
    assert status("QQQ closes lower", packet(RETURNS | dict(QQQ=-1.0))) == "payout"
    assert status("SPY closes ahead of QQQ", packet(RETURNS | dict(QQQ=-2.0))) == "payout"
    assert status("QQQ closes higher") == "met"
    for text in ("SPY closes higher", "GLD closes higher"):  # a run from before the table was kept knows no period
        assert status(text, packet(target="2025-12-31T00:00:00+00:00")) == "uncovered"


@pytest.mark.parametrize("text, returns, answer", [
    ("QQQ and XLK turn positive alongside XLC.", dict(QQQ=0.6, XLK=0.7, XLC=1.1), "met"),
    ("QQQ and XLK turn positive alongside XLC.", dict(QQQ=0.04, XLK=0.8, XLC=1.4), "undecided"),
    ("QQQ and XLK turn positive alongside XLC.", dict(QQQ=0.6, XLK=0.7, XLC=-1.1), "undecided"),  # only the companion
    ("QQQ and XLK turn positive alongside XLC.", dict(QQQ=0.6, XLK=-0.7, XLC=1.1), "not_met"),
    ("QQQ closes higher into the close together with SLV", {}, "met"),
    ("QQQ closes higher along with SLV by the close", {}, "met"),
    ("QQQ closes higher along with SLV through the session", {}, "undecided"),
    ("SPY closes lower with GLD while QQQ stays higher", {}, "met"),
    ("QQQ closes higher with XLK positive", dict(XLK=-0.7), "not_met"),  # a clause of its own, as before
    ("QQQ closes higher with XLK and XLU negative", dict(XLK=-0.7, XLU=-0.7), "met"),
])
def test_companions_must_do_the_same_but_never_refute_the_test(text, returns, answer):
    assert status(text, packet(RETURNS | returns)) == answer


def test_a_companions_miss_is_not_given_as_the_reason():
    result = judge(watch("QQQ and XLK turn positive alongside XLC."),
                   packet(RETURNS | dict(QQQ=0.6, XLK=-0.7, XLC=-1.1)), {})
    assert [fact["symbol"] for fact in result["facts"]] == ["XLK"]


def on_day(day, target="2027-12-31T14:00:00+00:00"):
    return dict(run=packet(day=day, target=target), horizon=dict(declared="SESSION", expires_session=day))


@pytest.mark.parametrize("text", ["XLU closes ahead of SPY", "XLU closes higher", "XLI closes below its 50DMA.",
                                  "NVDA closes higher"])
@pytest.mark.parametrize("day", ["2026-08-19", "2027-03-19", "2027-06-22"])
def test_nothing_is_said_outside_every_period_of_the_payout_table(monkeypatch, tmp_path, text, day):
    """A payout the table does not list must never decide a line."""
    use_table(monkeypatch, tmp_path)
    assert min(span["from"] for span in TABLE["covered"]) == "2026-08-20"
    assert max(span["through"] for span in TABLE["covered"]) == "2027-03-18"
    assert status(text, **on_day(day)) == "uncovered"
    context = dict(prior_state=dict(watches=[watch(text, horizon=on_day(day)["horizon"])], snapshots=[]))
    for verdict in ("strengthened", "weakened"):
        narrative = dict(watch_updates=[dict(carried_id="w", assessment=verdict)])
        assert findings(on_day(day)["run"], narrative, context, enabled=True) == []


def test_an_average_reaching_outside_the_period_may_hold_a_payout(monkeypatch, tmp_path):
    """Fifty sessions may reach outside the period, where a payout may be missing from the table."""
    early = [dict(row, admitted_at="2026-01-01T00:00:00+00:00") for row in TABLE["records"]]  # XLI is in the table
    use_table(monkeypatch, tmp_path, records=early, covered=[period(FUNDS, "2026-12-18", "2026-12-31")])
    assert status("SLV closes higher", **on_day("2026-12-23")) == "met"
    assert status("SLV closes higher", **on_day("2026-12-31")) == "met"
    on = dict(horizon=dict(declared="SESSION", expires_session="2026-12-18"))
    for symbol, distance, answer in (("XLI", -2.0, "payout"), ("XLI", 2.0, "not_met"), ("GLD", -2.0, "met")):
        run = packet(day="2026-12-18", averages=((symbol, distance),))
        assert status(f"{symbol} closes below its 50DMA.", run, **on) == answer


@pytest.mark.parametrize("symbol, day, answer", [
    ("XLI", "2026-11-03", "payout"),  # Aug 25 to Nov 3: the payout of Sep 21 is inside
    ("XLI", "2026-11-30", "payout"),  # Sep 21 to Nov 30: still inside, on its first day
    ("XLI", "2026-12-01", "met"),  # Sep 22 to Dec 1: none inside
    ("SPY", "2026-11-30", "met"),  # Sep 18 is one session before the first of the fifty
    ("GDX", "2026-11-03", "met"),  # paid once a year, in December
    ("XLI", "2026-12-21", "payout"),
    ("GDX", "2026-12-28", "payout"),  # Dec 21
    ("QQQ", "2026-12-02", "payout"),  # vendors only: it may have paid on another day
    ("NVDA", "2026-12-01", "met"),  # Sep 10 is before its fifty sessions, and Dec 2 after them
    ("NVDA", "2026-12-02", "payout"),
    ("AMZN", "2026-12-02", "payout"),  # not in the table
])
def test_the_committed_table_reaches_the_averages_of_november(monkeypatch, tmp_path, symbol, day, answer):
    """A close below the average proves nothing while a listed payout is among its fifty sessions, and stands when the
    issuer's schedule has none there. A run that began before the dates were added is told nothing."""
    use_table(monkeypatch, tmp_path)
    on = dict(horizon=dict(declared="SESSION", expires_session=day))
    for target, expected in (("2026-12-31T21:00:00+00:00", answer), ("2026-12-22T02:00:00+00:00", "uncovered")):
        run = packet(day=day, averages=((symbol, -2.0),), target=target)
        assert status(f"{symbol} closes below its 50DMA.", run, **on) == expected


def test_a_period_counts_only_for_a_run_that_began_after_it_was_added(monkeypatch, tmp_path):
    """14:00 UTC on Dec 22: the wide period was not yet kept, nor was the payout of Sep 21 inside XLI's average. With a
    period that has no clock the run would call the test met, where the payout could have decided it."""
    use_table(monkeypatch, tmp_path)
    on = dict(horizon=dict(declared="SESSION", expires_session="2026-11-30"))
    for target, answer in (("2026-12-22T14:00:00+00:00", "uncovered"), ("2026-12-23T14:00:00+00:00", "payout")):
        run = packet(day="2026-11-30", averages=(("XLI", -2.0),), target=target)
        assert status("XLI closes below its 50DMA.", run, **on) == answer
    # Nor may a record count when only the period named it too early.
    late = [period(FUNDS, "2026-08-20", "2026-12-31", "2026-12-22T20:03:00+00:00"), period(["SPY"], "2026-08-20",
                                                                                         "2026-12-31")]
    use_table(monkeypatch, tmp_path, covered=late)
    run = packet(day="2026-11-30", averages=(("XLI", -2.0),), target="2026-12-22T14:00:00+00:00")
    assert status("XLI closes below its 50DMA.", run, **on) == "payout"


def test_one_instruments_period_says_nothing_of_another(monkeypatch, tmp_path):
    """Funds publish a year and companies a quarter: a share nobody has announced a date for may still have paid."""
    use_table(monkeypatch, tmp_path, covered=[period(FUNDS, "2026-08-20", "2027-06-30"),
                                              period(SHARES, "2026-08-20", "2026-12-31")])
    on = on_day("2027-02-24")
    for returns, answers in ((dict(SPY=-1.0, NVDA=-1.0), ("met", "payout")),
                             (dict(SPY=1.0, NVDA=1.0), ("not_met", "not_met"))):
        on["run"] = packet(RETURNS | returns, day="2027-02-24", target="2027-12-31T14:00:00+00:00")
        assert tuple(status(f"{symbol} closes lower", **on) for symbol in ("SPY", "NVDA")) == answers


@pytest.mark.parametrize("text, day, answer", [
    ("SPY closes higher", "2027-01-05", "not_met"),
    ("SPY closes higher", "2027-03-18", "not_met"),  # its next date is the third Friday of March
    ("XLI closes below its 50DMA.", "2027-03-05", "payout"),  # December's dates are inside its average to the end
    ("NVDA closes higher", "2027-01-05", "payout"),
    ("GDX closes higher", "2027-01-05", "payout"),
    ("XLU closes higher", "2027-01-05", "payout"),  # no payout before mid-March for years is history, not a schedule
    ("QQQ closes higher", "2027-01-05", "payout"),
    ("SLV closes higher", "2027-01-05", "not_met"),
])
def test_january_does_not_fall_silent(monkeypatch, tmp_path, text, day, answer):
    """The 2027 schedules are not out. What the issuers' own documents already settle goes on being said."""
    use_table(monkeypatch, tmp_path)
    returns = {**{s: -1.0 for s in RETURNS}, "XLU": -3.0}
    run = packet(returns, day=day, target="2027-12-31T14:00:00+00:00")
    assert status(text, run, horizon=dict(declared="SESSION", expires_session=day)) == answer


@pytest.mark.parametrize("changes", [
    dict(covered=None), dict(covered=[]), dict(covered="2026"), dict(covered={"from": "2026-01-01"}),
    dict(covered=[{"from": "2026-01-01", "through": "2027-12-31"}]), dict(covered=[*WIDE, None]),
    dict(covered=[{k: v for k, v in WIDE[0].items() if k != "admitted_at"}]),
    dict(records=None), dict(schema="other"),
])
def test_a_table_without_a_usable_period_silences_everything(monkeypatch, tmp_path, changes):
    use_table(monkeypatch, tmp_path, **dict(covered=WIDE) | changes)
    assert status("QQQ closes higher") == "uncovered"


@pytest.mark.parametrize("confirmation, verdict, said", [
    ("XLRE and XLU stay atop sector returns", "reversed", "met"),
    ("XLRE and XLU stay atop sector returns", "weakened", "met"),
    ("SLV and GDX stay ahead of GLD", "unresolved", "met"),
    ("SLV and GDX stay ahead of GLD", "strengthened", None),
    ("SPY closes higher", "strengthened", "not_met"),
    ("SPY closes higher", "weakened", None),
    ("SPY closes higher", "reversed", None),
    ("SPY closes higher", "unresolved", None),
])
def test_only_a_contradiction_is_said(confirmation, verdict, said):
    context = dict(prior_state=dict(watches=[watch(confirmation)], snapshots=[]))
    narrative = dict(watch_updates=[dict(carried_id="w", assessment=verdict, reason="r", evidence_ids=[])])
    assert findings(packet(), narrative, context) == []  # the committed flag is off
    found = findings(packet(), narrative, context, enabled=True)
    assert [f["status"] for f in found] == ([said] if said else [])
    if said:
        assert f"“{confirmation}”" in found[0]["text"] and "Dec 15" in found[0]["text"]


def test_a_watch_the_rules_left_undecided_is_not_marked():
    context = dict(prior_state=dict(watches=[watch("SLV closes higher", evaluability="missing_evidence")]))
    narrative = dict(watch_updates=[dict(carried_id="w", assessment="unresolved")])
    assert findings(packet(), narrative, context, enabled=True) == []


@pytest.mark.parametrize("part", ["_settled", "judge", "sentence"])
def test_a_fault_in_any_part_costs_only_the_line_and_is_logged(judged, part, monkeypatch, capsys):
    """The link to the outcomes and the sentence stood outside the guard: a fault there lost a paid analysis."""
    run, context, narrative = judged
    assert len(findings(run, narrative, context, enabled=True)) == 1

    def broken(*args, **kwargs):
        raise RuntimeError("planted")
    monkeypatch.setattr(verdict_check, part, broken)
    assert findings(run, narrative, context, enabled=True) == []
    said = capsys.readouterr().out  # otherwise it looks exactly like "no verdict is contradicted"
    assert "Verdict check" in said and "left out (RuntimeError)" in said
    monkeypatch.setattr(experiments, "enabled", lambda name: name == verdict_check.FLAG)
    assert "verdict_checks" not in interpretation_record(run, narrative, context)


def test_a_damaged_outcomes_record_costs_only_the_line(judged):
    run, context, narrative = judged
    for damage in ([1], dict(previous=[1]), dict(previous=dict(items=[dict(id="w")]))):
        broken = dict(run, continuity=dict(watch_outcomes=damage))
        assert findings(broken, narrative, context, enabled=True) == []


def test_it_never_raises_on_a_malformed_record():
    assert findings(packet(), {}, dict(prior_state=dict(watches=[{}])), enabled=True) == []  # one without an id
    context = dict(prior_state=dict(watches=[watch("SPY closes higher", horizon=dict(declared="SESSION"))]))
    narrative = dict(watch_updates=[dict(carried_id="w", assessment="strengthened"),
                                    dict(carried_id="gone", assessment="strengthened")])
    assert findings(packet(), narrative, context, enabled=True) == []


@pytest.fixture
def judged():
    """The continuity fixture with its one carried watch expired at a completed close that did not meet its test."""
    run, context, _ = carried_setup()
    run, context = copy.deepcopy(run), copy.deepcopy(context)
    carried = context["prior_state"]["watches"][0]
    row = next(r for r in run["derived"] if r["id"] == "SPY-daily")
    row["value"], day = 1.2, row["observed_at"]  # the sample's own move is too small to decide anything
    carried.update(lifecycle="expired", evaluability="assessable",
                   confirmation="SPY closes lower",
                   horizon=dict(carried["horizon"], declared="SESSION", expires_session=day))
    narrative = dict(opening(), watch_updates=[dict(carried_id=carried["id"], assessment="strengthened",
                                                    reason="The index held its ground.", evidence_ids=["SPY-daily"])])
    return run, context, narrative


@pytest.mark.parametrize("target", ["brief", "amon_hen"])
def test_the_line_stands_under_the_verdict_and_changes_nothing_else(judged, target, monkeypatch):
    run, context, narrative = judged
    before = json.dumps(narrative)
    off = interpretation_record(run, narrative, context)
    kwargs = dict(target=target) if target != "brief" else {}
    plain = render(run, narrative, context, interpretation=off, **kwargs)
    monkeypatch.setattr(experiments, "enabled", lambda name: name == verdict_check.FLAG)
    on = interpretation_record(run, narrative, context)
    monkeypatch.undo()  # a page is written from the stored record, whatever the flag says by then
    assert "verdict_checks" not in off and set(on) - set(off) == {"verdict_checks"}
    assert {k: v for k, v in on.items() if k not in ("verdict_checks", "content_hash")} \
        == {k: v for k, v in off.items() if k != "content_hash"}
    markdown, page = render(run, narrative, context, interpretation=on, **kwargs)
    line = on["verdict_checks"][0]["text"]
    assert page.count(line) == 1 and line in markdown and "The index held its ground." in page
    span = f'<span class="judged"><span class="role">Check</span>{line}</span>'
    assert page.replace(span, "") == plain[1]
    assert json.dumps(narrative) == before


def test_an_unresolved_verdict_carries_the_line_where_it_stands(judged):
    run, context, narrative = judged
    carried = context["prior_state"]["watches"][0]
    carried["confirmation"] = "SPY closes higher"
    narrative["watch_updates"][0]["assessment"] = "unresolved"
    checks = findings(run, narrative, context, enabled=True)
    assert [c["status"] for c in checks] == ["met"]
    record = dict(interpretation_record(run, narrative, context), verdict_checks=checks)
    markdown, page = render(run, narrative, context, interpretation=record)
    assert page.count(checks[0]["text"]) == 1 and checks[0]["text"] in markdown


def test_a_production_day_logs_the_place_alone_and_every_later_page_keeps_the_line(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    day = Day(monkeypatch, tmp_path)
    seen = []

    def one(run, narrative, context, enabled=None):
        seen.append(narrative)
        return [dict(path="watch_updates[0]", carried_id="w", assessment="strengthened", status="not_met",
                     session=DAY, facts=[], text="On closing prices, a line.")]

    monkeypatch.setattr(verdict_check, "findings", one)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    out = capsys.readouterr().out
    assert "Verdict check: watch_updates[0] strengthened, confirmation not_met" in out and "a line" not in out
    first = day.bundle()["interpretation"]["verdict_checks"]
    monkeypatch.setattr(verdict_check, "findings", lambda *a, **k: [])
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    assert len(seen) == 1 and day.bundle()["interpretation"]["verdict_checks"] == first


# --- plain forms added with `outcomes`, which settles both sides with this grammar ------------------------------------

@pytest.mark.parametrize("text, answer", [
    ("QQQ keeps outpacing SPY at the close", "met"), ("QQQ keeps lagging SPY into the close", "not_met"),
    # "Keeps" is about the way there; "leads", like "beats", and a change of place are settled by the close.
    ("QQQ keeps outpacing SPY into the close", "undecided"), ("QQQ keeps leading SPY into the close", "undecided"),
    ("QQQ leads SPY into the close", "met"), ("XLK slips below its prior close into the close", "met"),
    ("SLV recovers its prior close into the close", "met"), ("XLK fades to flat or lower into the close", "met"),
    ("QQQ prints above its prior close into the close", "met"),
    ("SLV and GLD both trade above the prior close", "not_met"),
    ("GLD recovers its prior close", "not_met"), ("XLK slips below its prior close", "met"),
    ("QQQ fades below its prior close", "not_met"), ("XLRE slips to flat or lower", "undecided"),
    ("XLK slips to flat or lower", "met"), ("XLU remains the bottom sector", "not_met"),
    ("XLRE outperforms staples and utilities by the close", "met"), ("Health care closes higher", "not_met"),
    ("QQQ closes higher after the release", "unread"), ("QQQ stays higher through the opening hour", "unread"),
    ("QQQ stays higher through the close", "undecided"),
])
def test_other_plain_forms(text, answer):
    assert status(text) == answer


@pytest.mark.parametrize("text, answer", [
    ("SPY holds its gain", "not_met"), ("SLV holds its gain", "undecided"),
    ("SPY gives back its gain into the close", "met"),
    ("SPY gives back its opening gain", "met"), ("SLV gives back its opening gain", "undecided"),
])
def test_a_gain_kept_or_lost_is_decided_only_the_way_a_price_can(text, answer):
    values = {f"{s}-intraday": dict(topic=s, value=2.0) for s in ("SPY", "SLV")}
    assert status(text, values=values) == answer


@pytest.mark.parametrize("before, session", [(-1.0, DAY), (0.0, DAY), (None, DAY), (3.0, "2026-12-14")])
def test_without_a_gain_when_it_was_written_nothing_is_said_of_one(before, session):
    """"XLE gives back its gain", written on -1.00%, was called met at -0.60%; so was a gain of the day before."""
    values = {} if before is None else {"SPY-intraday": dict(topic="SPY", value=before)}
    for text in ("SPY gives back its gain", "SPY gives back its opening gain", "SPY holds its gain"):
        assert status(text, values=values, first_observed_at=f"{session}T14:02:00+00:00") == "undecided"


@pytest.mark.parametrize("day, answer", [(DAY, "met"), ("2026-12-21", "payout")])
def test_a_turn_higher_is_not_said_where_a_payout_may_be_why_it_stood_lower(day, answer):
    held = watch("GDX turns higher", values={"GDX-intraday": dict(topic="GDX", value=-0.3)},
                 horizon=dict(declared="SESSION", expires_session=day))
    run = packet(dict(RETURNS, GDX=0.4), day=day, target="2026-12-22T14:00:00+00:00")
    assert judge(held, run, {})["status"] == answer
    lower = dict(held, confirmation="GDX closes higher")
    assert judge(lower, run, {})["status"] == "met"  # that it closed higher stands in spite of a payout


@pytest.mark.parametrize("before, session, answer", [(0.4, DAY, "met"), (0.6, DAY, "undecided"),
                                                     (0.4, "2026-12-14", "undecided")])
def test_a_gain_at_least_as_large_as_when_the_watch_was_written_was_held(before, session, answer):
    values = {"SLV-intraday": dict(topic="SLV", value=before)}
    assert status("SLV holds its gain", values=values, first_observed_at=f"{session}T14:02:00+00:00") == answer


@pytest.mark.parametrize("before, answer", [(0.4, "met"), (-0.4, "undecided"), (None, "undecided")])
def test_turning_lower_is_measured_from_where_the_price_stood(before, answer):
    values = {} if before is None else {"SPY-intraday": dict(topic="SPY", value=before)}
    assert status("SPY turns lower", values=values) == answer
    assert status("SPY and GLD turn lower alongside XLK", values=values) == "undecided"  # GLD's start is not known


def test_the_check_never_speaks_against_what_the_page_says_the_test_did():
    context = dict(prior_state=dict(watches=[watch("SPY closes higher")], snapshots=[]))
    narrative = dict(watch_updates=[dict(carried_id="w", assessment="strengthened")])
    for state, said in (("not_met", 1), ("partly_met", 1), ("met", 0), ("too_close", 0), ("evidence_missing", 0)):
        run = packet()
        run["continuity"] = dict(watch_outcomes=dict(previous=dict(items=[dict(
            id="w", confirmation=dict(state=state))])))
        assert len(findings(run, narrative, context, enabled=True)) == said
