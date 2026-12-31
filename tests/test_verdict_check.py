"""`verdict_check` (flag, off): our own line when the closing prices contradict a watch's stated confirmation.

A wrong line is as bad as a wrong verdict, so most of these tests pin silence. The numbers are invented."""

import copy
import json
import random
import re

import exchange_calendars as xcals
import pytest
from test_cadence import TUE, Day
from test_comparison_alias import opening
from test_continuity import carried_setup

from market_brief import ex_dates, experiments, payouts, verdict_check
from market_brief.continuity import interpretation_record
from market_brief.evidence import SECTOR_ETFS
from market_brief.render import render
from market_brief.verdict_check import findings, judge, read_for, read_test

DAY = "2026-12-15"
RETURNS = {**{s: -1.5 for s in SECTOR_ETFS}, "XLRE": -0.1, "XLU": -0.6, "SPY": -1.2, "QQQ": 0.9, "SLV": 0.5,
           "GLD": -0.4, "GDX": 0.2, "NVDA": 0.02}


TABLE = json.loads(ex_dates.CONFIG.read_text())
# The periods as first entered, on December 22, 2026: a later entry must not break what is tested on these.
FIRST = [span for span in TABLE["covered"] if span["admitted_at"] < "2026-12-23"]
GDX_2027 = [span for span in TABLE["covered"] if span["symbols"] == ["GDX"]]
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


def wrote(text, returns=RETURNS):
    """The prints a watch was written on, standing as its words ask: the other way round for a word of change."""
    way = -1 if re.search(r" (?:turn|slip|fade|fall|recover)", text) else 1
    return {f"{symbol}-intraday": dict(topic=symbol, value=way * value) for symbol, value in returns.items()}


def status(confirmation, run=None, rows=None, **changes):
    """The status, with "by price" after it where only a payout nobody can rule out keeps the answer open."""
    result = judge(watch(confirmation, **changes), run or packet(), rows or {})
    return result["status"] + (" by price" if result.get("by_price") else "")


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
    assert status(text, values=wrote(text)) == answer


@pytest.mark.parametrize("text", [
    "NVDA closes with most of its gain intact.", "XLF and XLE hold gains near SPY's through the session.",
    "NVDA moves sharply away from its close after the call", "QQQ closes above 600.",
    "SPY closes above its 50DMA with the opening loss unchanged or smaller.", "SPY does not close higher",
    "GDX keeps falling harder than GLD into the close.", "QQQ stays below", "SPY closes above {{SPY-sma50}}",
    "NVDA matches QQQ into the close.", "GDX and SLV stay the weakest instruments through the session.",
    "NVDA closes the session above its premarket level", "SPY closes above", "",
    # A word that asks for a change from where things stood, or for the whole day, is not one the code can check.
    "XLK falls further behind SPY into the close", "GDX stays further ahead of GLD",
    "SPY turns back higher", "XLK falls lower", "XLK falls still behind SPY",
    # Companions are read only after a plain direction, and only when nothing follows them that could be theirs.
    "GLD opens still higher alongside SLV.", "XLK beats SPY alongside QQQ", "QQQ closes higher alongside its peers",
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
        assert status(test, values=wrote(test)) == "undecided", test
    for test in ("SPY stays higher into the close", "SPY remains ahead of QQQ to the close",
                 "XLU stays the top sector into the close", "XLI holds above its 50DMA into the close"):
        assert status(test) == "not_met", test
    # What happens at the close, or is a result of the day, is still proved by it.
    for test in ("QQQ stays higher at the close", "QQQ stays higher by the close", "SLV turns positive into the close",
                 "QQQ closes higher into the close together with SLV", "QQQ outperforms SPY into the close"):
        assert status(test, values=wrote(test)) == "met", test
    # "In the session" can be proved by the close, never refuted by it: an earlier hour may have met it.
    for test in ("SPY turns positive in the session", "SPY reclaims its prior close in the session",
                 "SPY beats QQQ in the session"):
        assert status(test) == "undecided"
    # "Closes" is one moment of it, and "stays" the whole of it: neither is a matter of any hour.
    assert status("SPY closes higher with QQQ in the session") == "not_met"
    assert status("SLV closes higher in the session") == "met"
    assert status("SLV stays higher in the session", values=wrote("stays")) == "undecided"
    assert status("SPY stays higher in the session", values=wrote("stays")) == "not_met"
    assert status("SLV turns positive in the session", values=wrote(" turn")) == "met"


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
    return status(text, run, horizon=dict(declared="SESSION", expires_session=day),
                  values=wrote(text, RETURNS | (returns or {})))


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
    ("XLY closes above its fifty-session average", -0.8, "not_met by price"),
    ("XLY closes below its fifty-session average", -0.8, "met by price"),
    ("XLY closes above its fifty-session average", 0.2, "undecided"),
])
@pytest.mark.parametrize("day", [LATE, "2026-12-23"])  # the ex-date, and a day with the ex-date behind it
def test_an_average_stands_where_the_price_is_above_it_and_by_price_alone_below(text, distance, answer, day):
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
    ("SPY and XLK turn positive alongside XLC.", dict(SPY=0.6, XLK=0.7, XLC=1.1), "met"),
    ("SPY and XLK turn positive alongside XLC.", dict(SPY=0.04, XLK=0.8, XLC=1.4), "undecided"),
    ("SPY and XLK turn positive alongside XLC.", dict(SPY=0.6, XLK=0.7, XLC=-1.1), "undecided"),  # only the companion
    ("SPY and XLK turn positive alongside XLC.", dict(SPY=0.6, XLK=-0.7, XLC=1.1), "not_met"),
    ("QQQ closes higher into the close together with SLV", {}, "met"),
    ("QQQ closes higher along with SLV by the close", {}, "met"),
    ("QQQ closes higher along with SLV through the session", {}, "undecided"),
    ("SPY closes lower with GLD while QQQ stays higher", {}, "met"),
    ("QQQ closes higher with XLK positive", dict(XLK=-0.7), "not_met"),  # a clause of its own, as before
    ("QQQ closes higher with XLK and XLU negative", dict(XLK=-0.7, XLU=-0.7), "met"),
])
def test_companions_must_do_the_same_but_never_refute_the_test(text, returns, answer):
    assert status(text, packet(RETURNS | returns), values=wrote(text, RETURNS | returns)) == answer


def test_a_companions_miss_is_not_given_as_the_reason():
    result = judge(watch("SPY and XLK turn positive alongside XLC."),
                   packet(RETURNS | dict(SPY=0.6, XLK=-0.7, XLC=-1.1)), {})
    assert [fact["symbol"] for fact in result["facts"]] == ["XLK"]


def on_day(day, target="2027-12-31T14:00:00+00:00"):
    return dict(run=packet(day=day, target=target), horizon=dict(declared="SESSION", expires_session=day))


@pytest.mark.parametrize("text", ["XLU closes ahead of SPY", "XLU closes higher", "NVDA closes higher",
                                  "XLI closes below its 50DMA while XLU closes lower"])
@pytest.mark.parametrize("day", ["2026-08-19", "2027-03-19", "2027-06-22"])
def test_nothing_is_said_outside_every_period_of_the_payout_table(monkeypatch, tmp_path, text, day):
    """A payout the table does not list must never decide a line. A test of an average is read by price alone."""
    use_table(monkeypatch, tmp_path, covered=FIRST)
    assert min(span["from"] for span in FIRST) == "2026-08-20"
    assert max(span["through"] for span in FIRST) == "2027-03-18"
    assert status(text, **on_day(day)) == "uncovered"
    context = dict(prior_state=dict(watches=[watch(text, horizon=on_day(day)["horizon"])], snapshots=[]))
    for verdict in ("strengthened", "weakened"):
        narrative = dict(watch_updates=[dict(carried_id="w", assessment=verdict)])
        assert findings(on_day(day)["run"], narrative, context, enabled=True) == []


@pytest.mark.parametrize("day", ["2027-03-19", "2027-06-22"])
def test_the_year_kept_for_one_fund_settles_nothing_for_the_others(monkeypatch, tmp_path, day):
    """GDX's period runs to December 2027. After SPY's own end a fall of SPY, a sector fund or a share stays open."""
    use_table(monkeypatch, tmp_path, covered=[*FIRST, *GDX_2027])
    for symbol in ("SPY", "XLU", "NVDA", "QQQ"):
        run = packet(RETURNS | {symbol: -1.0}, day=day, target="2027-12-31T14:00:00+00:00")
        on = dict(run=run, horizon=dict(declared="SESSION", expires_session=day))
        assert (status(f"{symbol} closes lower", **on), status(f"{symbol} closes higher", **on)) == ("payout", "payout")
    run = packet(RETURNS | dict(GDX=-1.0), day=day, target="2027-12-31T14:00:00+00:00")
    assert status("GDX closes lower", run, horizon=dict(declared="SESSION", expires_session=day)) == "met"


def test_an_average_reaching_outside_the_period_may_hold_a_payout(monkeypatch, tmp_path):
    """Fifty sessions may reach outside the period, where a payout may be missing from the table."""
    early = [dict(row, admitted_at="2026-01-01T00:00:00+00:00") for row in TABLE["records"]]  # XLI is in the table
    use_table(monkeypatch, tmp_path, records=early, covered=[period(FUNDS, "2026-12-18", "2026-12-31")])
    assert status("SLV closes higher", **on_day("2026-12-23")) == "met"
    assert status("SLV closes higher", **on_day("2026-12-31")) == "met"
    on = dict(horizon=dict(declared="SESSION", expires_session="2026-12-18"))
    for symbol, distance, answer in (("XLI", -2.0, "met by price"), ("XLI", 2.0, "not_met"),
                                     ("GLD", -2.0, "met")):
        run = packet(day="2026-12-18", averages=((symbol, distance),))
        assert status(f"{symbol} closes below its 50DMA.", run, **on) == answer


@pytest.mark.parametrize("symbol, day, answer", [
    ("XLI", "2026-11-03", "met by price"),  # Aug 25 to Nov 3: the payout of Sep 21 is inside
    ("XLI", "2026-11-30", "met by price"),  # Sep 21 to Nov 30: still inside, on its first day
    ("XLI", "2026-12-01", "met"),  # Sep 22 to Dec 1: none inside
    ("SPY", "2026-11-30", "met"),  # Sep 18 is one session before the first of the fifty
    ("GDX", "2026-11-03", "met"),  # paid once a year, in December
    ("XLI", "2026-12-21", "met by price"),
    ("GDX", "2026-12-28", "met by price"),  # Dec 21
    ("QQQ", "2026-12-02", "met by price"),  # vendors only: it may have paid on another day
    ("NVDA", "2026-12-01", "met"),  # Sep 10 is before its fifty sessions, and Dec 2 after them
    ("NVDA", "2026-12-02", "met by price"),
    ("AMZN", "2026-12-02", "met by price"),  # not in the table
])
def test_the_committed_table_reaches_the_averages_of_november(monkeypatch, tmp_path, symbol, day, answer):
    """A close below the average proves nothing while a listed payout is among its fifty sessions, and stands when the
    issuer's schedule has none there: until then, and for a run that began before the dates were added, it is said by
    price alone."""
    use_table(monkeypatch, tmp_path)
    on = dict(horizon=dict(declared="SESSION", expires_session=day))
    for target, expected in (("2026-12-31T21:00:00+00:00", answer),
                             ("2026-12-22T02:00:00+00:00", "met by price")):
        run = packet(day=day, averages=((symbol, -2.0),), target=target)
        assert status(f"{symbol} closes below its 50DMA.", run, **on) == expected


def test_a_period_counts_only_for_a_run_that_began_after_it_was_added(monkeypatch, tmp_path):
    """14:00 UTC on Dec 22: the wide period was not yet kept, nor was the payout of Sep 21 inside XLI's average. With a
    period that has no clock the run would call the test met, payouts or not, where one could have decided it."""
    use_table(monkeypatch, tmp_path)
    on = dict(horizon=dict(declared="SESSION", expires_session="2026-11-30"))
    for target, answer in (("2026-12-22T14:00:00+00:00", "uncovered"), ("2026-12-23T14:00:00+00:00", "met")):
        run = packet(day="2026-11-30", averages=(("XLI", -2.0),), target=target)
        assert status("XLI closes below its 50DMA.", run, **on) == "met by price"
        assert status("SPY closes lower", run, **on) == answer
    # Nor may a record count when only the period named it too early.
    late = [period(FUNDS, "2026-08-20", "2026-12-31", "2026-12-22T20:03:00+00:00"), period(["SPY"], "2026-08-20",
                                                                                         "2026-12-31")]
    use_table(monkeypatch, tmp_path, covered=late)
    run = packet(day="2026-11-30", averages=(("XLI", -2.0),), target="2026-12-22T14:00:00+00:00")
    assert status("XLI closes below its 50DMA.", run, **on) == "met by price"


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
    ("XLI closes below its 50DMA.", "2027-03-05", "met by price"),  # December's dates are inside its average to the end
    ("NVDA closes higher", "2027-01-05", "payout"),
    ("GDX closes higher", "2027-01-05", "not_met"),  # VanEck's 2027 schedule: December 20, and perhaps December 28
    ("GDX closes higher", "2027-12-20", "payout"),
    ("XLU closes higher", "2027-01-05", "payout"),  # no payout before mid-March for years is history, not a schedule
    ("QQQ closes higher", "2027-01-05", "payout"),
    ("SLV closes higher", "2027-01-05", "not_met"),
])
def test_january_does_not_fall_silent(monkeypatch, tmp_path, text, day, answer):
    """Before State Street's 2027 schedule is entered, what the issuers' own documents settle goes on being said."""
    use_table(monkeypatch, tmp_path, covered=[*FIRST, *GDX_2027])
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
    # But the distance from an average is a price, and needs no table to be read as one.
    assert status("XLI closes above its 50DMA") == "not_met by price"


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
    context = dict(prior_state=dict(watches=[watch(confirmation, values=wrote(confirmation))], snapshots=[]))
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
    assert status(text, values=wrote(text)) == answer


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
    for state, said in (("not_met", 1), ("partly_met", 1), ("met", 0), ("too_close", 0), ("evidence_missing", 0),
                        ("payout", 0)):  # the page leaves it open; this line counts payouts
        run = packet()
        run["continuity"] = dict(watch_outcomes=dict(previous=dict(items=[dict(
            id="w", confirmation=dict(state=state), contradiction=dict(state="too_close"))])))
        assert len(findings(run, narrative, context, enabled=True)) == said


# --- forms added on Dec 22, 2026 (chosen looking back on the retained watches) -------------------------------------

@pytest.mark.parametrize("text, other, plain", [
    ("SPY regular close above its fifty-session average", "", "SPY closes above its 50-day average"),
    ("SPY closes below it again", "SPY regular close above its fifty-session average", "SPY closes below its 50DMA"),
    ("Both fall below SPY's session return", "XLRE and XLU stay atop sector returns into the close",
     "XLRE and XLU fall below SPY"),
    ("QQQ closes lower with NVDA turning higher", "", "QQQ closes lower with NVDA turns higher"),
    ("GLD closes lower and trails SPY again", "", "GLD closes lower and GLD trails SPY"),
    ("NVDA matches or beats QQQ into the close", "", "NVDA beats QQQ into the close"),
    ("XLU trades as the weakest sector", "", "XLU is the weakest sector"),
    ("GLD turns higher with SPY still up", "", "GLD turns higher with SPY still higher"),
])
def test_the_same_test_in_other_words_is_read_the_same(text, other, plain):
    assert read_test(text, other) == read_test(plain) is not None


def test_a_list_ends_where_the_next_clause_begins():
    first, second = read_test("GDX outpaces GLD and SLV holds gains")
    assert (first["who"], first["whom"], second["who"]) == (["GDX"], ["GLD"], ["SLV"])


@pytest.mark.parametrize("text, other", [
    ("SPY closes below it", ""),  # nothing says what "it" is
    ("SPY closes below it", "SPY closes above its 50DMA and its prior close"),  # or it may be either
    ("QQQ closes below it", "SPY closes above its 50DMA"),  # another instrument's
    ("Both close lower", "SPY closes higher"), ("It closes lower", "SPY and QQQ close higher"),
    ("Both close lower", ""),
    ("SPY falls about as much as QQQ", ""), ("GDX falls harder than GLD", ""), ("XLK falls in line with SPY", ""),
    ("XLY and XLC hold up", ""), ("QQQ firms", ""), ("SPY closes near its 50DMA", ""),
])
def test_what_the_new_forms_leave_open_is_still_not_read(text, other):
    assert read_test(text, other) is None


@pytest.mark.parametrize("value, answer", [(0.1, True), (-0.24, True), (0.6, None), (-0.9, None), (1.0, False),
                                           (-1.4, False)])
def test_near_flat_is_what_the_project_calls_small_and_never_what_it_calls_notable(value, answer):
    part, = verdict_check.weigh(read_test("GLD stays near flat"), [({"GLD": value}, {})], DAY,
                                verdict_check.timestamp("2026-12-16T14:00:00+00:00"), {"GLD": 0.1})
    assert part["answer"] is answer


@pytest.mark.parametrize("text, before, after, answer", [
    ("GLD rises", 0.5, 1.2, True), ("GLD rises", 1.2, 0.5, None),  # up on the day, down since
    ("GLD rises", -1.0, -0.5, None), ("GLD rises", 0.5, -0.5, False), ("GLD keeps falling", -0.5, -1.2, True),
    ("GLD falls further", -1.2, -0.5, None), ("GLD falls", None, -0.5, None),
    ("GLD holds most of its gain", 2.0, 1.3, True), ("GLD holds most of its gain", 2.0, 1.2, None),
    ("GLD holds most of its gain", 2.0, -0.4, False), ("GLD holds its gain", 2.0, 1.3, None),
])
def test_a_move_is_decided_only_when_both_starting_points_agree_and_most_is_more_than_half(text, before, after, answer):
    part, = verdict_check.weigh(read_test(text), [({"GLD": after}, {})], DAY,
                                verdict_check.timestamp("2026-12-16T14:00:00+00:00"),
                                {} if before is None else {"GLD": before})
    assert part["answer"] is answer


@pytest.mark.parametrize("text, plain", [
    ("GDX gives back its lead over GLD", "GDX trails GLD"), ("XLV moves back above XLE", "XLV closes above XLE"),
    ("GDX overtakes GLD", "GDX leads GLD"), ("GDX keeps its lead over GLD", "GDX leads GLD"),
    ("GLD reclaims its prior close", "GLD closes above its prior close"),
    ("GLD trades back below its 50DMA", "GLD trades below its 50DMA"),
])
def test_words_that_say_how_it_stood_before_are_read_as_the_plain_test_and_that(text, plain):
    clause, = read_test(text)
    assert clause["start"] in ("other", "same") and dict(clause, start=None) == read_test(plain)[0]


def answered(text, written, close, averages=(), day=DAY):
    part, = verdict_check.weigh(read_test(text), [(close, dict(averages))], day,
                                verdict_check.timestamp("2026-12-22T14:00:00+00:00"), written)
    return part["answer"], part["why"]


@pytest.mark.parametrize("text, written, close, found", [
    # Independent review, Dec 23, 2026: each of the first four was "met" though nothing changed hands.
    ("NVDA gives up its lead over QQQ", dict(NVDA=-2.0, QQQ=0.5), dict(NVDA=-1.0, QQQ=0.5), (None, "stood")),
    ("XLP overtakes XLK", dict(XLP=1.0, XLK=-1.0), dict(XLP=1.0, XLK=0.2), (None, "stood")),
    ("GDX keeps its lead over GLD", dict(GDX=-1.0, GLD=0.0), dict(GDX=1.0, GLD=0.0), (None, "stood")),
    ("XLV moves back above XLE", dict(XLV=1.0, XLE=0.0), dict(XLV=1.0, XLE=0.2), (None, "stood")),
    ("SPY reclaims its prior close", dict(SPY=1.0), dict(SPY=1.0), (None, "stood")),
    ("SPY closes back below its prior close", dict(SPY=-1.0), dict(SPY=-1.0), (None, "stood")),
    # The change did happen.
    ("GDX gives up its lead over GLD", dict(GDX=2.0, GLD=0.5), dict(GDX=-1.0, GLD=0.5), (True, None)),
    ("XLP overtakes XLK", dict(XLP=-1.0, XLK=1.0), dict(XLP=1.0, XLK=0.2), (True, None)),
    ("GDX keeps its lead over GLD", dict(GDX=1.0, GLD=0.0), dict(GDX=1.0, GLD=0.0), (True, None)),
    ("SPY reclaims its prior close", dict(SPY=-1.0), dict(SPY=1.0), (True, None)),
    # That it did not happen is known from the close alone.
    ("XLP overtakes XLK", {}, dict(XLP=-1.0, XLK=1.0), (False, None)),
    ("GDX keeps its lead over GLD", dict(GDX=1.0, GLD=0.0), dict(GDX=-1.0, GLD=0.0), (False, None)),
    ("SPY reclaims its prior close", {}, dict(SPY=-1.0), (False, None)),
    # Without a price from when it was written, or from one of the two, nothing is said.
    ("XLP overtakes XLK", {}, dict(XLP=1.0, XLK=0.2), (None, "start")),
    ("XLP overtakes XLK", dict(XLP=-1.0), dict(XLP=1.0, XLK=0.2), (None, "start")),
    ("SPY reclaims its prior close", {}, dict(SPY=1.0), (None, "start")),
    # "Into the close" still asks for the way there, and a lead there never was is the better reason.
    ("GDX holds its lead over GLD into the close", dict(GDX=1.0, GLD=0.0), dict(GDX=1.0, GLD=0.0), (None, "path")),
    ("GDX holds its lead over GLD into the close", dict(GDX=-1.0, GLD=0.0), dict(GDX=1.0, GLD=0.0), (None, "stood")),
])
def test_a_change_is_met_only_when_it_stood_the_other_way_before(text, written, close, found):
    assert answered(text, written, close) == found


@pytest.mark.parametrize("started, close, distance, found", [
    (-1.0, 1.0, 0.8, (True, None)),    # at -1.0 it stood about 1.2 below
    (0.6, 1.0, 0.8, (None, "stood")),  # at +0.6 about 0.4 above
    (None, 1.0, 0.8, (None, "start")), (0.6, -1.0, -0.8, (False, None)),
])
def test_an_average_is_reclaimed_only_from_below_it(started, close, distance, found):
    """Where the price stood against its average when the watch was written follows from the two returns of the day."""
    written = {} if started is None else dict(SPY=started)
    for text in ("SPY reclaims its 50DMA", "SPY closes back above its 50DMA"):
        assert answered(text, written, dict(SPY=close), dict(SPY=distance)) == found


@pytest.mark.parametrize("text, written, close", [
    ("GDX overtakes GLD", dict(GDX=-1.0, GLD=0.0), dict(GDX=1.0, GLD=0.0)),
    ("GLD gives up its lead over GDX", dict(GDX=-1.0, GLD=0.0), dict(GDX=1.0, GLD=0.0)),
    ("GDX reclaims its prior close", dict(GDX=-1.0), dict(GDX=1.0)),
])
def test_a_payout_that_may_be_why_it_stood_the_other_way_leaves_it_open(text, written, close):
    assert answered(text, written, close, day=LATE) == (None, "payout")


@pytest.mark.parametrize("verb, start, close, failed", [("falls", -0.3, -1.0, 1.0), ("drops", -0.3, -1.0, 1.0),
                                                        ("slides", -0.3, -1.0, 1.0), ("rises", 0.3, 1.0, -1.0),
                                                        ("climbs", 0.3, 1.0, -1.0)])
def test_a_move_into_the_close_is_about_the_way_there(verb, start, close, failed):
    """Independent review: at -2.5 at two o'clock and -1.0 at the close, "GLD falls into the close" was met."""
    for text in (f"GLD {verb} into the close", f"GLD {verb} further to the close"):
        assert answered(text, dict(GLD=start), dict(GLD=close)) == (None, "path")
        assert answered(text, dict(GLD=start), dict(GLD=failed)) == (False, None)
    assert answered(f"GLD {verb} by the close", dict(GLD=start), dict(GLD=close)) == (True, None)


def test_falling_behind_or_below_into_the_close_is_still_settled_there():
    above = dict(GLD=2.0, SLV=1.0)
    assert answered("GLD falls below its prior close into the close", above, dict(GLD=-1.0)) == (True, None)
    assert answered("GLD falls behind SLV into the close", above, dict(GLD=-1.0, SLV=1.0)) == (True, None)


def test_a_lead_there_never_was_is_the_reason_before_a_possible_payout():
    """It would stay open without the payout too."""
    assert answered("GDX gives up its lead over GLD", dict(GDX=-1.0, GLD=0.0), dict(GDX=-1.0, GLD=0.0),
                    day=LATE) == (None, "stood")


def test_a_premarket_gain_is_the_one_a_watch_was_written_on_only_when_it_was_written_before_the_open():
    clauses, now = read_test("GLD holds its premarket gain"), verdict_check.timestamp("2026-12-16T14:00:00+00:00")
    for early, answer in ((True, True), (False, None)):
        part, = verdict_check.weigh(clauses, [({"GLD": 1.5}, {})], DAY, now, {"GLD": 1.0}, premarket=early)
        assert part["answer"] is answer


SPY_DAY = "2026-12-18"  # SPY's ex-date; its amount in the committed table is 2.336525 on a close near 697


def with_history(returns, averages=(), day=SPY_DAY, close=697.0, target="2026-12-22T14:00:00+00:00"):
    days = [d.date().isoformat() for d in xcals.get_calendar("XNYS").sessions_window(day, -60)]
    return dict(packet(returns, averages, day, target), history=[
        dict(symbol="SPY", dates=days, closes=[close] * 60, adjustment="split")])


@pytest.mark.parametrize("move, answer", [(-2.0, "met"), (-0.5, "payout"), (-0.1, "undecided")])
def test_a_payout_of_known_amount_settles_what_it_could_not_have_changed(move, answer):
    """It adds about 0.34 points: a fall of two points is a fall either way, one of half a point is not clear of it."""
    run = with_history(dict(SPY=move))
    horizon = dict(declared="SESSION", expires_session=SPY_DAY)
    assert status("SPY closes lower", run, horizon=horizon) == answer


def test_an_amount_is_used_only_when_held_then_and_on_the_same_shares(monkeypatch, tmp_path):
    horizon = dict(declared="SESSION", expires_session=SPY_DAY)
    for run in (with_history(dict(SPY=-2.0), target="2026-12-21T14:00:00+00:00"),  # retrieved on Dec 22
                with_history(dict(SPY=-2.0), close=350.0)):  # as after a split
        assert status("SPY closes lower", run, horizon=horizon) == "payout"
    monkeypatch.setattr(payouts, "CONFIG", tmp_path / "none.json")
    assert status("SPY closes lower", with_history(dict(SPY=-2.0)), horizon=horizon) == "payout"


def test_a_payout_of_known_amount_inside_the_average_is_counted_there():
    day = "2026-12-22"
    horizon = dict(declared="SESSION", expires_session=day)
    for distance, answer in ((-3.0, "met"), (-0.4, "met by price")):
        run = with_history(dict(SPY=-1.0), (("SPY", distance),), day, target="2026-12-23T14:00:00+00:00")
        assert status("SPY closes below its 50DMA", run, horizon=horizon) == answer
    added = verdict_check.added_by_payouts(run, {"SPY"}, day, verdict_check.timestamp("2026-12-23T14:00:00+00:00"),
                                           dict(SPY=0.0))
    assert not added[0] and added[1]["SPY"] == pytest.approx(100 * (697 + 2.336525) / (697 + 2.336525 * 3 / 50) - 100)


# --- the published wrong verdicts the first reading missed (Dec 22, 2026) ------------------------------------------

def found_for(verdict, carried, run, reason="r", rows=()):
    context = dict(prior_state=dict(watches=[carried], snapshots=list(rows)))
    narrative = dict(watch_updates=[dict(carried_id="w", assessment=verdict, reason=reason, evidence_ids=[])])
    return findings(run, narrative, context, enabled=True)


ATOP = dict(contradiction="Both fall below SPY's session return")


@pytest.mark.parametrize("verdict, confirmation, returns, said", [
    ("reversed", "XLRE and XLU stay atop sector returns into the close", {}, "change_not_met"),  # Dec 15, 2026
    ("weakened", "XLRE and XLU stay atop sector returns into the close", {}, None),  # a matter of strength
    ("unresolved", "XLRE and XLU stay atop sector returns into the close", {}, None),
    ("reversed", "XLRE and XLU stay atop sector returns", dict(XLB=1.0), None),  # the confirmation did fail
    ("unresolved", "XLRE and XLU firm", dict(SPY=1.2), "change_met"),
    ("strengthened", "XLRE and XLU firm", dict(SPY=1.2), "change_met"),
    ("reversed", "XLRE and XLU firm", dict(SPY=1.2), None),
    ("reversed", "XLRE and XLU firm", dict(SPY=-0.2), None),  # one of the two only, and too close
])
def test_what_would_change_a_watch_is_held_against_the_verdict(verdict, confirmation, returns, said):
    found = found_for(verdict, watch(confirmation, values=wrote(confirmation), **ATOP), packet(RETURNS | returns))
    assert [f["status"] for f in found] == ([said] if said else [])
    if said:
        assert "would change it, “Both fall below SPY's session return”, " + (
            "happened" if said == "change_met" else "did not happen") in found[0]["text"]


def test_a_closing_row_said_to_be_missing_that_the_run_holds():
    carried, run = watch("SPY regular close above its fifty-session average"), packet(averages=(("SPY", -2.0),))
    found, = found_for("unresolved", carried, run, "No SPY close row is available; SPY remains below its 50DMA.")
    assert found["text"] == ("This edition does hold the close of Dec 15: SPY \u22121.20%; "
                             "SPY \u22122.00% from its 50-day average.")
    for reason in ("No AMZN close row is available.", "No opening-hour prints for SPY.", "No new close is available."):
        assert found_for("unresolved", carried, run, reason) == []
    assert found_for("unresolved", dict(carried, lifecycle="active"), run, "No SPY close row is available") == []


def running(confirmation, now, earlier, verdict="weakened", declared="SESSION"):
    """The findings on a watch still running at 10:02, New York; `earlier` are the prints it cites, from before."""
    day, clock = "2026-12-15", "2026-12-15T{}:00+00:00".format
    run = dict(run=dict(target_time=clock("15:02"), session=dict(date=day, open=clock("14:30"))), derived=[],
               observations=[dict(id=f"{s}-intraday", topic=s, frequency="intraday", value=v, unit="%",
                                  status="AVAILABLE", observed_at=clock("15:01")) for s, v in now.items()])
    rows = [dict(ref=f"premarket:{s}-intraday", topic=s, value=v, observed_at=clock("14:00"))
            for s, v in earlier.items()]
    carried = watch(confirmation, lifecycle="active", horizon=dict(declared=declared, expires_session=day))
    return found_for(verdict, carried, run, rows=rows)


@pytest.mark.parametrize("verdict, now, earlier, said", [
    ("weakened", dict(MSFT=-0.94, AAPL=-0.42), dict(MSFT=-0.57), True),
    ("reversed", dict(MSFT=-0.94, AAPL=-0.42), dict(MSFT=-0.57), True),
    ("strengthened", dict(MSFT=-0.94, AAPL=-0.42), dict(MSFT=-0.57), False),
    ("weakened", dict(MSFT=-0.94, AAPL=-0.42), dict(MSFT=-1.4), False),  # it did weaken
    ("weakened", dict(MSFT=-0.94, AAPL=-0.42), {}, False),
    ("weakened", dict(MSFT=-0.94, AAPL=-0.1), dict(MSFT=-0.57), False),
    ("weakened", dict(MSFT=-0.94), dict(MSFT=-0.57), False),
])
def test_a_running_watch_called_weaker_while_its_confirmation_is_true(verdict, now, earlier, said):
    found = running("MSFT and AAPL trade lower in the opening hour.", now, earlier, verdict, "OPENING_HOUR")
    assert [f["status"] for f in found] == (["true_so_far"] if said else [])
    if said:
        assert "At 8:01 AM this watch’s stated confirmation" in found[0]["text"]
        assert "was true (MSFT \u22120.94%; AAPL \u22120.42%)." in found[0]["text"]


@pytest.mark.parametrize("confirmation, now, earlier", [
    # Independent review: AAPL alone was cited, NVDA had fallen from +3.0 to +0.3, and the page said "was true".
    ("NVDA and AAPL hold most of their premarket gains", dict(NVDA=0.3, AAPL=0.8), dict(AAPL=0.7)),
    ("GLD turns lower while SLV closes lower", dict(GLD=-0.5, SLV=-0.8), dict(SLV=-0.7)),  # lower from the start
    ("NVDA gives back its gain", dict(NVDA=-0.5), dict(NVDA=-0.3)),
    ("GLD falls while SLV closes lower", dict(GLD=-0.5, SLV=-0.8), dict(SLV=-0.7)),
    ("GLD falls below its prior close while SLV closes lower", dict(GLD=-0.5, SLV=-0.8), dict(SLV=-0.7)),
    # Whether it stayed there needs the first price of each fund it names.
    ("GLD and SLV stay lower", dict(GLD=-0.5, SLV=-0.8), dict(SLV=-0.7)),
    ("GLD reclaims its prior close while SLV closes higher", dict(GLD=0.5, SLV=0.8), dict(SLV=0.7)),
])
def test_nothing_is_said_of_a_running_watch_whose_words_need_more_than_the_price_now(confirmation, now, earlier):
    assert running(confirmation, now, earlier) == []


@pytest.mark.parametrize("confirmation, declared", [
    # The close, or the end of the hour, has not come at 8:01.
    ("NVDA closes higher", "SESSION"), ("NVDA finishes the day higher", "NEXT_CLOSE"),
    ("NVDA is higher by the close", "SESSION"), ("NVDA closes higher in the session", "SESSION"),
    ("NVDA trades higher at the end of the opening hour", "OPENING_HOUR"),
    ("NVDA trades higher", "SESSION"),  # at its horizon, the close
    # The whole way to it has not passed.
    ("NVDA stays higher into the close", "SESSION"), ("NVDA stays higher", "SESSION"),
    ("NVDA holds above its prior close through the session", "SESSION"),
    ("NVDA stays higher through the opening hour", "OPENING_HOUR"),
    ("NVDA stays higher in the session", "SESSION"), ("NVDA trades higher for the session", "SESSION"),
    ("NVDA trades higher in the end of the opening hour", "OPENING_HOUR"),
    ("NVDA trades higher after the release", "EVENT(bls-event-0)"),  # it has not come
    # One part may be true at any moment, the other not.
    ("NVDA trades higher in the session while AAPL closes higher", "SESSION"),
])
@pytest.mark.parametrize("earlier", [dict(NVDA=0.4, AAPL=0.4), dict(NVDA=-0.9, AAPL=-0.9)])  # at 7:31: either side
def test_a_test_whose_time_has_not_come_is_never_said_to_be_true(confirmation, declared, earlier):
    """Step 5 of December 26, 2026, was held for this: "At 8:01 AM this watch's stated confirmation, "NVDA closes
    higher", was true"."""
    assert read_for(declared, confirmation), "it must be the words that keep this silent, not the grammar"
    for verdict in ("weakened", "reversed"):
        assert running(confirmation, dict(NVDA=0.5, AAPL=0.6), earlier, verdict, declared) == []


@pytest.mark.parametrize("text", ["NVDA falls further in the session", "NVDA keeps falling in the session",
                                  # The time at the end is meant for both parts.
                                  "NVDA trades lower while XLRE trades lower in the session"])
def test_a_close_does_not_refute_what_an_earlier_hour_may_have_met(text):
    """Independent check, December 26: "further" was taken for a word of staying, and the close alone was said to have
    failed the test."""
    prices = packet(RETURNS | dict(NVDA=0.4, XLRE=-1.0))
    values = {"NVDA-intraday": dict(topic="NVDA", value=-0.5)}
    assert found_for("strengthened", watch(text, values=values), prices) == []
    assert found_for("reversed", watch("XLRE closes higher", contradiction=text, values=values), prices) == []


@pytest.mark.parametrize("text, marks", [
    ("GLD trades lower while SLV trades higher in the session", ["during", "during"]),
    ("GLD stays lower while SLV stays higher through the session", ["path", "path"]),
    ("GLD stays lower while SLV trades higher in the session", ["path", "during"]),  # each by its own verb
    ("GLD falls below its prior close as SLV trades lower in the opening hour", ["during", "during"]),
    ("GLD trades lower while SLV trades lower alongside GDX in the session", ["during"] * 3),
    # A close, an opening and a race keep the time they have; so does a part with a time of its own.
    ("SPY closes higher while GLD stays higher through the session", ["", "path"]),
    ("GLD opens lower while SLV trades lower in the opening hour", ["", "during"]),
    ("GDX outpaces GLD and SLV holds gains through the session", ["", "path"]),
    ("GLD stays lower into the close while SLV trades higher in the session", ["path", "during"]),
    ("SPY stays positive into the close as NVDA stays lower", ["path", ""]),  # only a time at the end is shared
])
def test_a_time_at_the_end_is_meant_for_the_parts_before_it_too(text, marks):
    assert [next((mark for mark in ("path", "during") if clause[mark]), "") for clause in read_test(text)] == marks


def test_the_opening_half_hour_is_not_read():
    """Our first price is a minute into it and the next from after its end: neither settles what is said of it."""
    text = "NVDA trades higher in the opening half hour"
    assert read_test(text) and not any(read_for(declared, text) for declared in verdict_check.MOMENTS)


@pytest.mark.parametrize("words", ["in the session", "in the opening hour", "within the first hour"])
def test_words_that_one_moment_makes_true_are_still_said_to_be(words):
    declared = "SESSION" if "session" in words else "OPENING_HOUR"
    found, = running(f"NVDA trades higher {words}", dict(NVDA=0.5), dict(NVDA=0.4), declared=declared)
    assert found["status"] == "true_so_far"
    assert f"“NVDA trades higher {words}”, was true (NVDA +0.50%)." in found["text"]


def test_a_change_that_happened_in_part_is_not_said_not_to_have_happened():
    """Independent review: XLRE did close lower, and the page said that it "did not happen"."""
    for returns, words in ((dict(XLRE=-1.0, XLU=1.0), "did not fully happen on Dec 15 (XLU +1.00%)"),
                           (dict(XLRE=1.0, XLU=1.0), "did not happen on Dec 15 (XLRE +1.00%; XLU +1.00%)"),
                           # Of the other half nothing is known here: it is not said to have failed.
                           (dict(XLRE=-0.1, XLU=1.0), "did not fully happen on Dec 15 (XLU +1.00%)")):
        found, = found_for("reversed", watch("XLRE and XLU firm", contradiction="XLRE and XLU close lower"),
                           packet(RETURNS | returns))
        assert found["status"] == "change_not_met" and words in found["text"]


@pytest.mark.parametrize("state, said", [("not_met", 1), ("too_close", 0), ("met", 0)])
def test_what_would_change_a_watch_agrees_with_the_page(state, said):
    """With both switches on: the page left the confirmation open for a payout, and has settled the other side."""
    run = packet()
    run["continuity"] = dict(watch_outcomes=dict(previous=dict(items=[dict(
        id="w", confirmation=dict(state="payout"), contradiction=dict(state=state))])))
    carried = watch("XLRE and XLU stay atop sector returns into the close", **ATOP)
    assert len(found_for("reversed", carried, run)) == said


# --- a test of an average below its line: by price alone (Dec 23, 2026, after an independent review) ----------------

ABOVE = "QQQ closes above its fifty-session average"
FLIP = dict(contradiction="QQQ closes below its fifty-session average")


@pytest.mark.parametrize("verdict, confirmation, distance, said", [
    ("strengthened", ABOVE, -1.35, "this watch\u2019s stated confirmation, \u201c" + ABOVE + "\u201d, was not met"),
    ("unresolved", ABOVE, -1.35, "what this watch said would change it, \u201c" + FLIP["contradiction"]
     + "\u201d, happened"),
    ("weakened", "QQQ closes below its 50DMA", -1.35,
     "this watch\u2019s stated confirmation, \u201cQQQ closes below its 50DMA\u201d, was met"),
    ("reversed", ABOVE, -1.35, None), ("weakened", ABOVE, -1.35, None),  # both agree with the price
    ("strengthened", ABOVE, -0.2, None),  # nearer than SMALL
])
def test_a_close_below_an_average_is_said_by_price_alone_and_says_so(verdict, confirmation, distance, said):
    """Its payout dates are not confirmed, so the check never spoke below the line. The watch and our own page both
    measure price alone there."""
    found = found_for(verdict, watch(confirmation, **FLIP), packet(averages=(("QQQ", distance),)))
    assert [f["text"] for f in found] == ([] if said is None else [
        f"By closing price alone, {said} on Dec 15 (QQQ \u22121.35% from its 50-day average; payouts not counted)."])
    assert all(f["by_price"] is True for f in found)


def test_a_line_a_payout_could_not_have_changed_says_nothing_of_payouts():
    found, = found_for("reversed", watch(ABOVE, **FLIP), packet(averages=(("QQQ", 0.9),)))
    assert found["text"].startswith("On closing prices, ") and "payout" not in found["text"]
    assert "by_price" not in found


@pytest.mark.parametrize("text, returns", [
    ("QQQ closes above its 50DMA while SPY closes higher", dict(SPY=1.0)),  # a price test beside it
    ("QQQ closes lower", dict(QQQ=-1.0)), ("SPY closes ahead of QQQ", dict(QQQ=-2.0)),
])
def test_only_a_test_of_averages_alone_is_read_by_price(text, returns):
    assert status(text, packet(RETURNS | returns, averages=(("QQQ", -1.35),))) == "payout"


@pytest.mark.parametrize("text, written, close", [
    ("QQQ holds above its 50DMA through the session", 0.0, 1.0),  # the way there is still not known
    ("QQQ reclaims its 50DMA", 0.9, 1.0),  # it stood above when this was written
    ("QQQ reclaims its 50DMA", None, 1.0),
])
def test_what_is_open_for_another_reason_stays_open(text, written, close):
    values = {} if written is None else {"QQQ-intraday": dict(topic="QQQ", value=written)}
    assert status(text, packet(RETURNS | dict(QQQ=close), averages=(("QQQ", 0.8),)), values=values) == "undecided"


def test_two_averages_one_below_give_the_one_that_failed():
    text = "QQQ and SPY close above their fifty-session averages"
    found, = found_for("strengthened", watch(text), packet(averages=(("QQQ", -1.35), ("SPY", 1.0))))
    assert found["text"].endswith("was not fully met on Dec 15 (QQQ \u22121.35% from its 50-day average; "
                                  "payouts not counted).")
    # SPY's miss is certain and QQQ's could be a payout: both are named, or the line would read as if QQQ had held.
    found, = found_for("strengthened", watch(text), packet(averages=(("QQQ", -1.35), ("SPY", -1.0))))
    assert found["by_price"] and "partly" not in found
    assert found["text"].startswith("By closing price alone") and found["text"].endswith(
        "was not met on Dec 15 (QQQ \u22121.35% from its 50-day average; SPY \u22121.00% from its 50-day average; "
        "payouts not counted).")
    # One that is certain and one that held need no reserve, nor does one too close to say.
    for other in (1.0, 0.1):
        found, = found_for("strengthened", watch(text), packet(averages=(("QQQ", other), ("SPY", -1.0))))
        assert "by_price" not in found and found["text"].endswith(
            "was not fully met on Dec 15 (SPY \u22121.00% from its 50-day average).")
    found, = found_for("strengthened", watch(text.replace("SPY", "AMZN")),
                       packet(averages=(("QQQ", -1.35), ("AMZN", -1.0))))
    assert "was not met on Dec 15 (QQQ \u22121.35%" in found["text"]


def test_a_reason_that_denies_a_row_we_hold_is_answered_before_a_line_by_price_alone():
    """Nov 3, 2026: the first is a plain fact, the second needs "payouts not counted" beside it."""
    carried = watch("SPY recovers strongly", contradiction="QQQ closes below its fifty-session average")
    run = packet(averages=(("SPY", -2.4), ("QQQ", -1.35)))
    found, = found_for("unresolved", carried, run, "No SPY close row is available.")
    assert found["status"] == "row_held"
    found, = found_for("unresolved", carried, run)
    assert found["status"] == "change_met" and found["by_price"]


@pytest.mark.parametrize("state, said", [("payout", 1), ("not_met", 1), ("met", 0), ("too_close", 0)])
def test_a_line_by_price_stands_beside_a_page_that_leaves_the_test_open_for_a_payout(state, said):
    """With `watch_outcomes` on too: "open, payout dates not held" and "not met by price alone" do not disagree."""
    run = packet(averages=(("QQQ", -1.35),))
    run["continuity"] = dict(watch_outcomes=dict(previous=dict(items=[dict(
        id="w", confirmation=dict(state=state), contradiction=dict(state="payout"))])))
    assert len(found_for("strengthened", watch(ABOVE), run)) == said


@pytest.mark.parametrize("text, returns, words", [
    ("SPY closes higher", {}, "was not met on"), ("SPY and XLK close higher", {}, "was not met on"),
    ("SPY and SLV close higher", {}, "was not fully met on"),
])
def test_a_test_that_failed_whole_is_not_said_to_have_failed_in_part(text, returns, words):
    found, = found_for("strengthened", watch(text), packet(RETURNS | returns))
    assert words in found["text"]
