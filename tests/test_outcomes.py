"""`watch_outcomes` (flag, off): how each watch's own two tests ended, settled by the edition that holds the prices.

A result nobody could read out of the words and the prices is worse than none, so every state has its own test. The
words are those of retained watches; the numbers are invented."""

import copy
import json
from datetime import datetime, timedelta

import exchange_calendars as xcals
import pytest
from test_cadence import TUE, Day
from test_data_only_recovery import rejecting
from test_first_analysis import FRI, OPENING

from market_brief import ex_dates, experiments, outcomes, verdict_check
from market_brief.context import analyst_context, edition_profile
from market_brief.continuity import BUNDLE_SCHEMA, CONTINUITY_SCHEMA, _hashed, empty_bundle
from market_brief.evidence import ET, SECTOR_ETFS, digest
from market_brief.render import render
from market_brief.synthesize import construct_prompt

MON, TUES, WED = "2026-12-14", "2026-12-15", "2026-12-16"
CLOCKS = dict(PREMARKET="09:02", OPEN_1M="09:31", OPEN_30M="10:02", HOURLY_1100="11:00", HOURLY_1200="12:00",
              CLOSE_1M="16:01")
CALENDAR = xcals.get_calendar("XNYS")
WORDS = ("invalidated", "wrong", "right")


@pytest.fixture(autouse=True)
def tables(monkeypatch, tmp_path):
    """The flag on; the committed payout dates as if known all year, for every day but where a test says otherwise."""
    table = json.loads(ex_dates.CONFIG.read_text())
    path = tmp_path / "ex_dates.json"
    path.write_text(json.dumps(table | dict(
        covered=[dict(span, **{"from": "2026-01-01", "through": "2027-12-31"}, admitted_at="2026-01-01T00:00:00+00:00")
                 for span in table["covered"]],
        records=[dict(row, admitted_at="2026-01-01T00:00:00+00:00") for row in table["records"]])))
    monkeypatch.setattr(ex_dates, "CONFIG", path)
    real = experiments.load
    monkeypatch.setattr(experiments, "load", lambda path=None: real(path) | {outcomes.FLAG: True})


def at(day, clock):
    return datetime.fromisoformat(f"{day}T{clock}:00").replace(tzinfo=ET)


def edition(day, checkpoint, prints=None, bars=None, *, clock=None, printed=None, status="AVAILABLE", averages=None):
    """The parts of one run's evidence that outcomes read. `prints` are this session's returns, `bars` the completed
    daily returns of the session before, `averages` its distances from the fifty-session average."""
    now, before = at(day, clock or CLOCKS[checkpoint]), CALENDAR.previous_session(day).date().isoformat()
    opened, closed = (moment(day).to_pydatetime() for moment in (CALENDAR.session_open, CALENDAR.session_close))
    seen = at(day, printed).isoformat() if printed else (min(now, closed) - timedelta(seconds=20)).isoformat()
    dates = [s.date().isoformat() for s in CALENDAR.sessions_window(before, -50)]
    rows = [dict(id=f"{s}-{kind}", topic=s, value=v, unit="%", status="BACKGROUND", observed_at=before)
            for kind, values in (("daily", bars), ("dma50", averages)) for s, v in (values or {}).items()]
    return dict(
        run=dict(run_id=f"live-{checkpoint.lower()}-{day}", mode="LIVE", checkpoint=checkpoint,
                 target_time=now.isoformat(),
                 session=dict(date=day, trading_day=True, open=opened.isoformat(), close=closed.isoformat(),
                              previous_session=day if now >= closed else before)),
        observations=[dict(id=f"{s}-intraday", topic=s, frequency="intraday", value=v, unit="%", status=status,
                           observed_at=seen) for s, v in (prints or {}).items()],
        derived=rows, history=[dict(symbol=s, dates=dates, closes=[100.0] * 50) for s in (prints or {})],
        events=[], continuity={})


def written(confirmation, contradiction="NVDA makes new session lows", declared="SESSION", day=TUES, ends="16:00",
            ordinal=1, **more):
    horizon = dict(declared=declared, expires_at=at(day, ends).isoformat(), expires_session=day)
    return dict(dict(id=f"watch-{ordinal}", origin_run_id="r", first_observed_at=at(day, "09:02").isoformat(),
                     hypothesis="h", confirmation=confirmation, contradiction=contradiction, values={},
                     horizon=horizon), **more)


def state(packet, watches=(), kind="edition_state"):
    """The state an accepted edition stores, reduced to what admission and outcomes read."""
    run = packet["run"]
    return _hashed(dict(
        schema_version=CONTINUITY_SCHEMA, kind=kind,
        origin=dict(run_id=run["run_id"], mode="LIVE", checkpoint=run["checkpoint"], target_time=run["target_time"]),
        session=dict(date=run["session"]["date"]), observed=outcomes.kept(packet, watches),
        assessment=dict(watches=list(watches)[:3])))


def bundle(**slots):
    return dict(empty_bundle(), schema_version=BUNDLE_SCHEMA, **slots)


def settled(packet, held):
    outcomes.attach(packet, held)
    return packet["continuity"].get("watch_outcomes")


def day_of(watches, prints, *, day=TUES, first=None, clock=None, **more):
    """A premarket that writes `watches`, then the close."""
    morning = edition(day, "PREMARKET", first)
    return edition(day, "CLOSE_1M", prints, clock=clock, **more), bundle(latest=state(morning, watches))


def closing(confirmation, contradiction, prints, **more):
    """`(confirmation's state, contradiction's state, the reader's line)` on the close edition."""
    packet, held = day_of([written(confirmation, contradiction)], prints, **more)
    item, = settled(packet, held)["today"]
    return item["confirmation"]["state"], item["contradiction"]["state"], item["reader"]


SECTORS = {**{s: -1.5 for s in SECTOR_ETFS}, "XLRE": -0.1, "XLE": -4.0, "XLK": 1.0}


def test_the_committed_flag_is_off_and_leaves_no_trace(monkeypatch):
    monkeypatch.undo()
    assert json.loads(experiments.CONFIG.read_text())["flags"][outcomes.FLAG] is False
    packet, held = day_of([written("SPY closes higher")], dict(SPY=1.0))
    before = copy.deepcopy(packet)
    assert outcomes.attach(packet, held) == before and outcomes.kept(packet, [written("SPY closes higher")]) == {}


# --- every state, in words analysts have written --------------------------------------------------------------------

@pytest.mark.parametrize("confirmation, contradiction, prints, states, label", [
    ("XLP and XLV close lower while XLK closes higher.", "Staples and health care recover to positive by the close.",
     dict(XLP=-1.3, XLV=-0.6, XLK=1.4), ("met", "not_met"), "Confirmation met"),
    ("XLP and XLV outpace XLK in the session", "XLK outpaces XLP and XLV", dict(XLP=-1.0, XLV=-0.4, XLK=1.3),
     ("evidence_missing", "met"), "“Changes it” met"),
    ("SLV stays higher and GLD and GDX trade positive.", "SLV turns lower in the session.",
     dict(SLV=0.6, GLD=-0.4, GDX=0.3), ("partly_met", "evidence_missing"), "Partly met at the close"),
    ("QQQ keeps lagging SPY into the close", "QQQ closes stronger than SPY", dict(QQQ=1.0, SPY=0.4),
     ("not_met", "met"), "“Changes it” met"),
    ("SPY closes higher while GLD closes lower", "SPY closes lower while GLD closes higher", dict(SPY=1.0, GLD=1.0),
     ("partly_met", "partly_met"), "Partly met at the close"),
    ("XLI and XLB turn above the prior close", "XLK outpaces XLI", dict(XLI=-1.0, XLB=-1.0, XLK=-3.0),
     ("not_met", "not_met"), "Neither condition met at the close"),
    ("GLD holds above its prior close into the close", "GLD falls back below its prior close.", dict(GLD=0.15),
     ("too_close", "too_close"), "Not decided"),
    ("XLE is the weakest sector at the close", "XLE recovers to flat or better.", SECTORS,
     ("met", "not_met"), "Confirmation met"),
    ("XLE remains the weakest sector into the close.", "XLE recovers to flat or better.", SECTORS,
     ("evidence_missing", "not_met"), "True at the close"),  # where it stood at noon is not in a closing price
    ("GOOG closes higher", "GOOG closes lower", dict(SPY=1.0), ("evidence_missing", "evidence_missing"), "Not decided"),
    ("NVDA closes with most of its gain intact.", "NVDA fades toward flat", dict(NVDA=2.0),
     ("needs_judgement", "needs_judgement"), "Not decided"),
    ("XLK slips below its prior close", "QQQ sells off sharply", dict(XLK=1.0, QQQ=1.0),
     ("not_met", "needs_judgement"), "Confirmation not met at the close"),
])
def test_each_state(confirmation, contradiction, prints, states, label):
    *found, line = closing(confirmation, contradiction, prints)
    assert tuple(found) == states and line["label"] == label
    text = f"{line['label']} {line['text']}".lower()
    assert not any(word in text.split() for word in WORDS) and "hypothesis" not in text


def test_a_companion_that_did_its_part_is_not_a_part_of_the_test_that_happened():
    """"Alongside NVDA" was true on both sides of the watch when it was written; only GOOG was the question."""
    *found, line = closing("GOOG closes higher", "GOOG turns negative alongside GLD", dict(GOOG=0.6, GLD=-2.9))
    assert found == ["met", "not_met"]
    *found, line = closing("GOOG closes above QQQ", "GOOG turns negative alongside GLD",
                           dict(GOOG=0.6, GLD=-2.9, QQQ=2.0))
    assert found[1] == "not_met" and "GLD did" not in line["text"]
    # A companion that did otherwise is still named, and one that did the same is not counted among what happened.
    confirm, _, line = closing("SPY and SLV turn negative alongside GLD", "", dict(SPY=-0.6, SLV=0.6, GLD=-0.6),
                               first=dict(SPY=0.6))
    assert confirm == "partly_met" and ": SPY did, SLV did not." in line["text"]
    confirm, _, line = closing("SPY closes higher alongside SLV", "", dict(SPY=0.6, SLV=-0.6))
    assert confirm == "partly_met" and ": SPY did, SLV did not." in line["text"]


def test_not_met_is_said_only_when_every_part_failed():
    """Nov 24: SPY did not reclaim its prior close, but QQQ, whose payout dates we do not hold, did stay below."""
    *found, line = closing("SPY reclaims its prior close while QQQ stays below", "", dict(SPY=-0.5, QQQ=-2.0))
    assert found[0] == "not_fully_met" and line["label"] == "Confirmation not fully met at the close"
    *found, line = closing("SPY and GLD close higher", "", dict(SPY=-0.5, GLD=-2.0))
    assert found[0] == "not_met" and line["label"] == "Confirmation not met at the close"
    line = closing("SPY and GLD close higher", "GLD closes higher", dict(SPY=-0.5, GLD=-2.0))[2]
    assert line["label"] == "Neither condition met at the close"
    for confirmation, contradiction in (
            ("SPY reclaims its prior close while QQQ stays below", "SPY closes higher"),
            ("SPY closes higher", "GLD closes higher while SPY closes lower")):
        line = closing(confirmation, contradiction, dict(SPY=-0.5, QQQ=-2.0, GLD=-2.0))[2]
        assert line["label"] == "Neither condition fully met at the close"
    # The companion is the backdrop: what it did leaves a failed test failed.
    assert closing("SPY closes higher alongside GLD", "", dict(SPY=-0.5, GLD=0.6))[2]["label"] == (
        "Confirmation not met at the close")


@pytest.mark.parametrize("text, before, after, state", [
    ("XLK holds its gain", 1.5, 2.5, "met"),
    ("XLK holds its gain", 1.5, 1.5, "met"),
    ("XLK holds most of its gain", 1.5, 2.5, "met"),
    ("XLK holds its gain", 1.5, 1.4, "needs_judgement"),
    ("XLK holds its gain", None, 2.5, "evidence_missing"),
    ("XLK holds its gain", -0.4, 2.5, "needs_judgement"),  # there was no gain to hold
    # The opening's gain, or the premarket's, need not be the one it had when the words were written.
    ("XLK holds its opening gain", 1.5, 2.5, "needs_judgement"),
    # The way there is still not in a closing price.
    ("XLK holds its gain through the session", 1.5, 2.5, "evidence_missing"),
    ("XLK holds its gain into the close", 1.5, 2.5, "evidence_missing"),
])
def test_a_gain_at_least_as_large_as_when_the_watch_was_written_is_held(text, before, after, state):
    assert closing(text, "", dict(XLK=after), first={} if before is None else dict(XLK=before))[0] == state


def test_a_gain_that_was_held_is_a_part_that_happened():
    """Dec 1: MSFT and AAPL did not turn positive, and XLK's gain had grown."""
    confirm, _, line = closing("SPY and GLD turn positive while XLK holds its gain", "",
                               dict(SPY=-0.9, GLD=-0.4, XLK=2.4), first=dict(SPY=-0.5, GLD=-0.5, XLK=1.4))
    assert confirm == "partly_met" and "XLK did, SPY and GLD did not" in line["text"]


def test_a_gain_is_not_compared_with_another_sessions():
    watch = written("XLK holds its gain", first_observed_at=at(MON, "10:02").isoformat())
    close = edition(TUES, "CLOSE_1M", dict(XLK=2.0))
    monday = edition(MON, "OPEN_30M", dict(XLK=1.0))
    before = state(monday, [watch])
    item, = settled(close, bundle(latest=before))["today"]
    assert item["confirmation"]["state"] == "evidence_missing"


@pytest.mark.parametrize("text", ["XLE gives back its gain", "XLE gives back its opening gain", "XLE holds its gain"])
@pytest.mark.parametrize("before, after, said", [
    (-1.0, -0.6, "XLE had no gain when this was written"), (-1.0, 0.6, "XLE had no gain when this was written"),
    (0.0, -0.6, "XLE had no gain when this was written"),
    (None, -0.6, "we hold no XLE price of that session from when this was written"),
])
def test_a_gain_that_was_not_there_is_neither_held_nor_given_back(text, before, after, said):
    """Written on -1.00% and closing at -0.60%, "XLE gives back its gain" read "Confirmation met"."""
    confirm, _, line = closing(text, "", dict(XLE=after), first={} if before is None else dict(XLE=before))
    assert confirm in ("needs_judgement", "evidence_missing") and line["label"] == "Not decided"
    assert f"”: {said}. XLE" in line["text"]


def test_a_gain_of_the_day_before_is_not_given_back_by_a_small_loss_of_the_next():
    """NVDA +3.00% on Dec 14 and -0.30% after the release of Dec 15 read "“Changes it” met": nine tenths of it stood."""
    watch = written("GLD holds its gain after the release", "GLD gives back its gain after the release",
                    declared="EVENT(us-cpi)", ends="08:30", first_observed_at=at(MON, "09:02").isoformat())
    close = edition(MON, "CLOSE_1M", dict(GLD=3.0))
    outcomes.attach(close, bundle(latest=state(edition(MON, "PREMARKET", dict(GLD=3.0)), [watch])))
    held = bundle(latest=state(close), close=state(close, kind="session_handoff"))
    item, = settled(edition(TUES, "OPEN_30M", dict(GLD=-0.3)), held)["today"]
    assert item["level"] == "not_decided" and item["contradiction"]["why"] == "start"
    assert "we hold no GLD price of that session from when this was written" in item["reader"]["text"]


def test_a_failed_part_still_fails_a_test_that_also_asks_for_a_gain_that_was_not_there():
    confirm, _, line = closing("SPY closes higher while XLE holds its gain", "", dict(SPY=-1.0, XLE=-0.6),
                               first=dict(SPY=0.5, XLE=-1.0))
    assert confirm == "not_fully_met" and line["label"] == "Confirmation not fully met at the close"


def test_a_partly_met_test_names_both_halves():
    *_, line = closing("GLD and SLV finish above prior closes", "", dict(GLD=0.9, SLV=-0.8))
    assert line["text"] == ("“GLD and SLV finish above prior closes”: GLD did, SLV did not. GLD +0.90%, SLV −0.80%.")


def test_a_missing_price_is_named_and_is_not_a_failed_test():
    confirm, _, line = closing("GLD and GDX stay below prior closes into the close", "", dict(GLD=-3.0))
    assert confirm == "evidence_missing" and "no GDX price in the last 15 minutes" in line["text"]
    # One that failed on the price that is held has failed, whatever the other did.
    assert closing("GLD and GDX stay below prior closes into the close", "", dict(GLD=3.0))[0] == "not_fully_met"


@pytest.mark.parametrize("text, before, after, state", [
    # Decided one way only: what would have to remain of a gain, or be lost of it, is not stated.
    ("GDX holds its premarket gain into the close", 2.0, -0.6, "not_met"),
    ("GDX holds its premarket gain into the close", 2.0, 0.6, "needs_judgement"),
    ("NVDA gives back most of its gain by the close.", 2.0, -0.6, "met"),
    ("NVDA gives back most of its gain by the close.", 2.0, 0.6, "needs_judgement"),
    # "Turns lower" is measured from where the price stood when the words were written.
    ("GDX turns lower", 2.0, -0.6, "met"),
    ("GDX turns lower", -0.2, -0.6, "needs_judgement"),
    ("GDX turns lower", 2.0, 0.6, "evidence_missing"),
    ("GDX turns lower", None, -0.6, "needs_judgement"),
    # The hours before the close are not checked, so "through the session" is refuted by the close, never proved.
    ("NVDA holds above its prior close through the session", 1.0, 3.0, "evidence_missing"),
    ("GDX holds above its prior close through the session", 1.0, -3.0, "not_met"),
    ("NVDA turns positive in the session", -1.0, 3.0, "met"),
])
def test_words_a_price_decides_one_way(text, before, after, state):
    symbol = "NVDA" if "NVDA" in text else "GDX"
    if symbol == "NVDA" and after < 0:  # an individual share may always have made a payout
        symbol, text = "GLD", text.replace("NVDA", "GLD")
    first = {symbol: before} if before is not None else {}
    assert closing(text, "", {symbol: after}, first=first)[0] == state


def test_true_at_the_close_is_said_without_claiming_the_hours_before():
    *_, line = closing("XLK beats SPY through the session", "", dict(XLK=2.0, SPY=0.5))
    assert line == dict(label="True at the close", text="“XLK beats SPY through the session”: the time before was not "
                                                       "checked. XLK +2.00%, SPY +0.50%.")


def test_the_average_is_read_when_the_other_side_names_it():
    prints = dict(SPY=2.0, QQQ=2.0)
    assert closing("SPY trades back above its fifty-session average", "SPY stays below the average into the close",
                   prints, first=dict(SPY=-1.0))[:2] == ("met", "not_met")
    assert closing("QQQ trades higher", "QQQ stays below the average into the close", prints)[1] == "needs_judgement"


@pytest.mark.parametrize("text, before, after, said", [
    ("XLP overtakes XLK", dict(XLP=1.0, XLK=-1.0), dict(XLP=1.0, XLK=0.2),
     "XLP was already ahead of XLK when this was written"),
    ("NVDA gives up its lead over GLD", dict(NVDA=-2.0, GLD=0.5), dict(NVDA=-1.0, GLD=0.5),
     "NVDA was already behind GLD when this was written"),
    ("GDX keeps its lead over GLD", dict(GDX=-1.0, GLD=0.0), dict(GDX=1.0, GLD=0.0),
     "GDX had no lead over GLD when this was written"),
    ("SPY reclaims its prior close", dict(SPY=1.0), dict(SPY=1.0),
     "SPY already stood above its prior close when this was written"),
    ("SPY reclaims its 50DMA", dict(SPY=1.0), dict(SPY=1.0),
     "SPY already stood above its 50-day average when this was written"),
    ("XLP overtakes XLK", dict(XLP=-1.0), dict(XLP=1.0, XLK=0.2),
     "we hold no XLK price of that session from when this was written"),
])
def test_a_change_that_never_happened_is_not_met_and_the_line_says_how_it_stood(text, before, after, said):
    state, _, line = closing(text, "", after, first=before)
    assert state in ("needs_judgement", "evidence_missing") and line["label"] == "Not decided"
    assert f"“{text}”: {said}" in line["text"]


def test_a_payout_before_a_change_of_places_is_told_for_the_side_it_favours():
    first, last = dict(GDX=-1.0, GLD=0.0), dict(GDX=1.0, GLD=0.0)
    for text, said in (("GDX overtakes GLD", "a payout alone may be why GDX stood behind before"),
                       ("GLD gives up its lead over GDX", "a payout alone may be why GLD stood ahead before")):
        packet, held = day_of([written(text, "", day=PAID)], last, day=PAID, first=first)
        item, = settled(packet, held)["today"]
        assert item["confirmation"]["state"] == "payout" and said in item["reader"]["text"]


def test_the_part_the_prices_speak_against_gives_the_reason():
    gain, more = " while NVDA holds its gain", dict(NVDA=4.0)
    confirm, _, line = closing("AMZN closes higher" + gain, "", dict(AMZN=-1.7, NVDA=3.0), first=more)
    assert confirm == "payout" and "we hold no confirmed payout dates for AMZN that cover Dec 15" in line["text"]
    # It may have turned higher and back: not true at the close is all the close can say.
    for text, start in (("GLD turns higher" + gain, 4.0), ("NVDA turns higher and GLD turns higher", -2.0)):
        confirm, _, line = closing(text, "", dict(GLD=-1.7, NVDA=3.0), first=dict(GLD=-0.5, NVDA=start))
        assert confirm == "evidence_missing" and line["label"] == "Not true at the close"
        assert "the time before was not checked" in line["text"]
    confirm, _, line = closing("NVDA holds its gain", "", dict(NVDA=3.0), first=more)
    assert confirm == "needs_judgement" and "some gain remains, and it does not say how much is enough" in line["text"]


def test_words_for_another_horizon_are_not_read():
    assert closing("QQQ stays above its prior close at the end of the opening hour", "", dict(QQQ=2.0))[0] \
        == "needs_judgement"


def test_figures_without_a_result_only_where_a_days_move_is_what_the_words_are_about():
    assert "AAPL −1.40%, QQQ −6.00%" in closing(
        "AAPL stays near flat while QQQ remains sharply lower.", "", dict(AAPL=-1.4, QQQ=-6.0))[2]["text"]
    for text in ("NVDA closes the session above its premarket level", "SPY and most sector ETFs firm",
                 "The 2-year yield rises again", "GLD firms alongside most peers."):
        line = closing(text, "", dict(NVDA=1.0, SPY=1.0, GLD=1.0, SLV=1.0))[2]
        assert line["text"].endswith("not a test a rule can read.")


def test_watches_nothing_can_be_said_of_are_counted_in_one_line():
    unread = [written(f"{s} firms alongside most peers", "", ordinal=i) for i, s in enumerate(("GLD", "SLV"), 2)]
    packet, held = day_of([written("SPY closes higher", ""), *unread], dict(SPY=1.0, GLD=1.0, SLV=1.0))
    record = settled(packet, held)
    assert [line["label"] for line in record["groups"][0]["lines"]] == ["Confirmation met", "Not decided"]
    assert record["groups"][0]["lines"][1]["text"] == "2 other watches: not tests a rule can read."
    assert len(record["today"]) == 3  # the record names them all
    packet, held = day_of(unread[:1], dict(SPY=1.0))
    assert settled(packet, held)["groups"][0]["lines"] == [
        dict(label="Not decided", text="1 watch: not a test a rule can read.")]
    assert packet["continuity"]["watch_outcomes"]["groups"][0]["note"] == (
        "This is about each stated test, not the idea behind it.")  # no price is named that no line rests on


def test_quoted_values_are_those_the_author_saw():
    watch = written("SPY closes above {{SPY-sma50}}", values={"SPY-sma50": dict(value=601.5, unit="USD")})
    packet, held = day_of([watch], dict(SPY=1.0))
    assert "“SPY closes above 601.50 USD”" in settled(packet, held)["today"][0]["reader"]["text"]


# --- clocks -------------------------------------------------------------------------------------------------------

def test_only_the_close_edition_settles_a_close_and_only_on_its_last_fifteen_minutes():
    held = bundle(latest=state(edition(TUES, "PREMARKET"), [written("SPY closes higher")]))
    for checkpoint in ("OPEN_30M", "HOURLY_1200"):
        record = settled(edition(TUES, checkpoint, dict(SPY=1.0)), held)
        assert record["today"] == [] and len(record["pending"]) == 1 and record["groups"] == []
    for printed, found in (("15:59", "met"), ("15:45", "met"), ("15:44", "evidence_missing")):
        item, = settled(edition(TUES, "CLOSE_1M", dict(SPY=1.0), printed=printed), held)["today"]
        assert item["confirmation"]["state"] == found


def test_an_early_close_is_the_calendars():
    eve = "2026-12-24"
    watch = written("SPY closes higher", day=eve, ends="13:00")
    held = bundle(latest=state(edition(eve, "PREMARKET"), [watch]))
    assert settled(edition(eve, "HOURLY_1200", dict(SPY=1.0)), held)["today"] == []
    record = settled(edition(eve, "CLOSE_1M", dict(SPY=1.0), clock="13:01"), held)
    assert record["today"][0]["confirmation"]["state"] == "met"
    assert record["groups"][0]["heading"] == "How this session’s watches ended"
    # The next session is Monday Dec 28; its editions settle Thursday's watches on Thursday's bars.
    close = edition(eve, "CLOSE_1M", dict(SPY=1.0), clock="13:01")
    outcomes.attach(close, held)
    record = settled(edition("2026-12-28", "PREMARKET", bars=dict(SPY=1.0)), bundle(
        close=state(close, kind="session_handoff"), latest=state(close)))
    assert record["previous"]["session"] == eve and record["previous"]["items"][0]["basis"] == "completed_bars"
    assert record["groups"][0]["heading"] == "How Thursday’s watches ended"


def test_delayed_prints_are_called_that():
    held = bundle(latest=state(edition(TUES, "PREMARKET"), [written("SPY closes higher")]))
    note = settled(edition(TUES, "CLOSE_1M", dict(SPY=1.0), status="DELAYED"), held)["groups"][0]["note"]
    assert "(delayed)" in note and "not official closing prices" in note and "not the idea behind it" in note
    assert "(delayed)" not in settled(edition(TUES, "CLOSE_1M", dict(SPY=1.0)), held)["groups"][0]["note"]


def hour(first, last, text="SPY trades above its prior close at the end of the opening hour"):
    """An opening-hour watch written before the open, then the 10:02 and the 11:00 edition."""
    watch = written(text, declared="OPENING_HOUR", ends="10:30")
    opening = edition(TUES, "OPEN_30M", first)
    outcomes.attach(opening, bundle(latest=state(edition(TUES, "PREMARKET"), [watch])))
    assert opening["continuity"]["watch_outcomes"]["today"] == []
    return settled(edition(TUES, "HOURLY_1100", last), bundle(latest=state(opening)))


@pytest.mark.parametrize("first, last, found, said", [
    (dict(SPY=1.0), dict(SPY=0.8), "evidence_missing", "At 8:01 AM: SPY +1.00%. At 8:59 AM: SPY +0.80%."),
    (dict(SPY=1.0), dict(SPY=-0.8), "too_close", "it changed around the end of the hour"),
    (dict(SPY=1.0), dict(SPY=0.1), "too_close", "SPY too close to call"),
    ({}, dict(SPY=0.8), "evidence_missing", 
     "hour”: we hold no SPY price from the last half hour of the opening hour. At 8:59 AM: SPY +0.80%"),
    (dict(SPY=1.0), {}, "evidence_missing", "hour”: we hold no SPY price from after the opening hour."),
    ({}, {}, "evidence_missing",
     "we hold no SPY price from the last half hour of the opening hour or from after it."),
])
def test_an_opening_hour_needs_a_price_on_either_side_of_its_end(first, last, found, said):
    record = hour(first, last)
    item, = record["today"]
    assert item["confirmation"]["state"] == found and said in item["reader"]["text"]
    assert item["basis"] == "either_side" and record["pending"] == []


def test_a_distance_that_is_not_held_is_not_called_a_missing_price():
    line = hour(dict(SPY=1.0), dict(SPY=0.8), "SPY stays higher and SPY stays above its 50-day average")
    text = line["today"][0]["reader"]["text"]
    assert "we hold no distance of SPY from its 50-day average at that time" in text and "no SPY price" not in text


def test_two_instruments_may_lack_a_price_on_different_sides():
    line = hour(dict(SPY=1.0), dict(XLF=-0.6), "SPY and XLF trade lower by the end of the opening hour")
    assert ("we hold no SPY price from after the opening hour and no XLF price from the last half hour of the opening "
            "hour. At 8:59 AM: XLF −0.60%.") in line["today"][0]["reader"]["text"]


def test_prices_none_of_which_is_held_are_joined_by_or():
    line = hour({}, dict(SPY=-0.6, XLF=-0.6), "SPY and XLF trade lower by the end of the opening hour")
    assert "we hold no SPY or XLF price from the last half hour" in line["today"][0]["reader"]["text"]


def test_a_price_from_the_open_does_not_stand_for_the_end_of_the_opening_hour():
    """A 10:02 edition without an analysis stores nothing, and the 11:00 page then held only the 9:31 prices: it said
    "True just before and after the hour ended" of an instrument the 10:02 page had shown a percent lower."""
    through = written("SPY stays above its prior close through the opening hour", declared="OPENING_HOUR",
                      ends="10:30")
    ended = written("QQQ stays above its prior close", declared="OPENING_HOUR", ends="10:30", ordinal=2)
    held = bundle(latest=state(edition(TUES, "PREMARKET"), [through, ended]))
    first = edition(TUES, "OPEN_1M", dict(SPY=1.0, QQQ=1.0))
    outcomes.attach(first, held)
    held = bundle(latest=state(first))
    assert "before" not in held["latest"]["observed"]["watch_outcomes"]["pending"][0]
    rejected = edition(TUES, "OPEN_30M", dict(SPY=-1.0, QQQ=-1.0))
    outcomes.attach(rejected, held)  # published without an analysis: its state is not kept
    record = settled(edition(TUES, "HOURLY_1100", dict(SPY=1.0, QQQ=1.0)), held)
    for item in record["today"]:
        assert item["confirmation"]["state"] == "evidence_missing" and item["reader"]["label"] == "Not decided"
        assert "price from the last half hour of the opening hour. At 8:59 AM: " in item["reader"]["text"]
    assert "clocks" not in record["today"][0] and "either side of its end" not in record["groups"][0]["note"]
    assert "Opening hour: prices at 8:59 AM Vancouver time, after its end" in record["groups"][0]["note"]


def test_the_opening_hours_prices_are_not_said_to_be_from_just_beside_its_end():
    line = hour(dict(SPY=1.0), dict(SPY=0.8), "SPY stays above its prior close through the opening hour")
    line = line["today"][0]["reader"]
    assert line["label"] == "True at every price held" and "just" not in str(line)


def test_an_opening_hours_two_clocks_are_shown_and_a_premarket_print_is_not_one_of_them():
    record = hour(dict(SPY=1.0), dict(SPY=0.8))
    assert "prices at 8:01 AM and 8:59 AM Vancouver time" in record["groups"][0]["note"]
    assert record["groups"][0]["heading"] == "This session’s watches that have ended"
    watch = written("QQQ stays above its prior close", declared="OPENING_HOUR", ends="10:30")
    held = bundle(latest=state(edition(TUES, "PREMARKET", dict(QQQ=1.0)), [watch]))
    item, = settled(edition(TUES, "HOURLY_1100", dict(QQQ=0.8)), held)["today"]
    assert item["confirmation"]["state"] == "evidence_missing"


def test_the_next_interpretation_settles_what_was_set_for_it_even_when_it_is_rejected():
    watch = written("XLP outperforms XLK at the opening update", declared="NEXT_BRIEF", ends="10:00")
    held = bundle(latest=state(edition(TUES, "PREMARKET"), [watch]))
    packet = edition(TUES, "OPEN_30M", dict(XLP=1.0, XLK=-1.0))
    assert settled(packet, held)["today"][0]["confirmation"]["state"] == "met"


def test_a_result_of_the_opening_update_keeps_its_time_on_every_later_page():
    """The close page of Nov 19 said "XLK +2.75%" in one line and "XLK -1.85%" in another, without a time in either."""
    early = written("XLK prints above its prior close", declared="NEXT_BRIEF", ends="10:00")
    noon = written("XLK trades higher after the release", declared="EVENT(x)", ends="11:30", ordinal=2)
    late = written("XLK closes lower", ordinal=3)
    held = bundle(latest=state(edition(TUES, "PREMARKET"), [early, noon, late]))
    for checkpoint, move in (("OPEN_30M", 2.75), ("HOURLY_1200", 1.5), ("CLOSE_1M", -1.85)):
        packet = edition(TUES, checkpoint, dict(XLK=move))
        record = settled(packet, held)
        held = bundle(latest=state(packet))
    group, = record["groups"]
    assert [line["text"].partition("”. ")[2] for line in group["lines"]] == [
        "At 8:01 AM: XLK +2.75%.", "At 9:59 AM: XLK +1.50%.", "XLK −1.85%."]
    assert ("Other horizons: the first prices collected after them, at 8:01 AM and 9:59 AM Vancouver time"
            in group["note"])


def test_an_event_is_settled_on_the_first_prices_after_it():
    watch = written("QQQ stays higher after the release", declared="EVENT(bls-event-0)", ends="10:00")
    held = bundle(latest=state(edition(TUES, "PREMARKET", dict(QQQ=1.0)), [watch]))
    assert settled(edition(TUES, "OPEN_1M", dict(QQQ=1.0)), held)["today"] == []
    assert settled(edition(TUES, "OPEN_30M", dict(QQQ=1.0)), held)["today"][0]["confirmation"]["state"] == "met"


# --- the next morning ----------------------------------------------------------------------------------------------

def after_the_close(watches, prints, day=TUES, **more):
    close, held = day_of(watches, prints, day=day, **more)
    outcomes.attach(close, held)
    return bundle(close=state(close, kind="session_handoff"), latest=state(close))


def test_a_rejected_premarket_and_a_second_rejection_leave_every_page_the_answer():
    """Nothing of a data-only page is stored, so each edition settles the same bars again, and in the same words."""
    held = after_the_close([written("XLK beats SPY into the close")], dict(XLK=1.0, SPY=0.2))
    before, pages = digest(held), []
    for checkpoint in ("PREMARKET", "OPEN_1M", "OPEN_30M"):
        record = settled(edition(WED, checkpoint, dict(SPY=-2.0, XLK=-9.0), bars=dict(XLK=1.01, SPY=0.21)), held)
        pages.append(record["groups"])
        item, = record["previous"]["items"]
        assert item["basis"] == "completed_bars" and item["confirmation"]["state"] == "met" and "earlier" not in item
    assert pages[0] == pages[1] == pages[2] and digest(held) == before
    assert pages[0][0]["heading"] == "How Tuesday’s watches ended" and "Dec 15" in pages[0][0]["note"]
    assert settled(edition(WED, "HOURLY_1100", bars=dict(XLK=1.01, SPY=0.21)), held) is None


def test_after_an_accepted_premarket_the_stored_answer_is_carried_and_not_worked_out_again(monkeypatch):
    held = after_the_close([written("XLK beats SPY into the close")], dict(XLK=1.0, SPY=0.2))
    morning = edition(WED, "PREMARKET", bars=dict(XLK=1.0, SPY=0.2))
    outcomes.attach(morning, held)
    held = dict(held, latest=state(morning, [written("SPY closes higher", day=WED, ordinal=2)]))
    monkeypatch.setattr(outcomes, "weigh", lambda *a, **k: pytest.fail("settled twice"))
    record = settled(edition(WED, "OPEN_30M", bars=dict(XLK=-5.0, SPY=5.0)), held)
    assert record["previous"] == morning["continuity"]["watch_outcomes"]["previous"]
    assert [watch["id"] for watch in record["pending"]] == ["watch-2"]
    later = settled(edition(WED, "HOURLY_1100"), held)
    assert later["previous"] is None and later["groups"] == []


def test_a_completed_bar_that_changes_the_answer_is_said_beside_the_first_one():
    held = after_the_close([written("SPY closes higher", "SPY closes lower")], dict(SPY=0.24))
    item, = settled(edition(WED, "PREMARKET", bars=dict(SPY=0.27)), held)["previous"]["items"]
    # The bar alone would say met; the last trade, which the close page used, is still inside the margin.
    assert item["confirmation"]["state"] == "too_close" and "earlier" not in item
    held = after_the_close([written("SPY closes higher", "SPY closes lower")], dict(SPY=0.5))
    item, = settled(edition(WED, "PREMARKET", bars=dict(SPY=-0.5)), held)["previous"]["items"]
    assert item["confirmation"]["state"] == "too_close" and item["confirmation"]["why"] == "differ"
    assert item["earlier"]["level"] == "confirmation_met" and item["earlier"]["settled"]["checkpoint"] == "CLOSE_1M"
    assert "On the last trades before the close the confirmation was met" in item["reader"]["text"]


def test_a_bar_answers_what_the_close_had_no_price_for():
    held = after_the_close([written("GLD and GDX close below prior closes")], dict(GLD=-3.0))
    item, = settled(edition(WED, "PREMARKET", bars=dict(GLD=-3.0, GDX=-5.0)), held)["previous"]["items"]
    assert item["confirmation"]["state"] == "met" and "earlier" not in item


def test_a_price_missing_at_the_close_is_no_changed_answer_even_when_a_payout_was_the_first_reason():
    held = after_the_close([written("GLD and QQQ hold above prior closes into the close")], dict(QQQ=-3.0))
    assert held["close"]["observed"]["watch_outcomes"]["today"][0]["confirmation"]["why"] == "payout"
    item, = settled(edition(WED, "PREMARKET", bars=dict(GLD=-1.8, QQQ=-3.0)), held)["previous"]["items"]
    assert item["confirmation"]["state"] == "not_fully_met" and "earlier" not in item


def test_a_morning_without_bars_keeps_the_closes_answer_and_a_later_one_tries_again():
    held = after_the_close([written("SPY closes higher")], dict(SPY=1.0))
    morning = edition(WED, "PREMARKET")
    record = settled(morning, held)
    assert record["previous"]["items"][0]["basis"] == "closing_prints"
    assert "otherwise on the last trades before the close" in record["groups"][0]["note"]
    held = dict(held, latest=state(morning))
    record = settled(edition(WED, "OPEN_30M", bars=dict(SPY=1.0)), held)
    assert record["previous"]["items"][0]["basis"] == "completed_bars"


def test_without_a_close_edition_the_bars_still_settle_the_day():
    held = bundle(latest=state(edition(TUES, "HOURLY_1200"), [written("SPY closes higher")]))
    item, = settled(edition(WED, "PREMARKET", bars=dict(SPY=1.0)), held)["previous"]["items"]
    assert item["confirmation"]["state"] == "met" and item["basis"] == "completed_bars"
    # Two sessions later they are no longer the previous session's.
    assert settled(edition("2026-12-17", "PREMARKET", bars=dict(SPY=1.0)), held) is None


# --- payouts ------------------------------------------------------------------------------------------------------

PAID = "2026-12-21"  # the committed table lists the sector funds, GDX and (unconfirmed) QQQ for this day


@pytest.mark.parametrize("text, prints, found", [
    ("XLK closes lower", dict(XLK=-0.6), "payout"),
    ("XLK closes higher", dict(XLK=0.6), "met"),
    ("XLK closes higher and SPY closes lower", dict(XLK=-0.6, SPY=1.0), "not_fully_met"),
    ("SPY closes lower", dict(SPY=-0.6), "met"),
    ("XLU closes ahead of XLK", dict(XLU=1.0, XLK=-1.0), "payout"),
])
def test_a_payout_day(text, prints, found):
    packet, held = day_of([written(text, day=PAID)], prints, day=PAID)
    item, = settled(packet, held)["today"]
    assert item["confirmation"]["state"] == found
    text = item["reader"]["text"]
    # These funds are listed for the day, so to say that no date is held would be untrue.
    assert ("may have begun trading without a payout on Dec 21" in text) == (found == "payout")
    assert "cannot be ruled out" not in text and "we hold no" not in text
    note = packet["continuity"]["watch_outcomes"]["groups"][0]["note"]
    assert ("A payout lowers a price" in note) == (found == "payout")


@pytest.mark.parametrize("day, state", [(PAID, "payout"), (TUES, "met")])
def test_a_price_that_turned_higher_may_have_stood_lower_for_a_payout_alone(day, state):
    """GDX -0.30% before the open of its payout day and +0.40% at the close read "Confirmation met"."""
    def ended(text, prints, first):
        packet, held = day_of([written(text, "", day=day)], prints, day=day, first=first)
        return settled(packet, held)["today"][0]
    item = ended("GDX turns higher", dict(GDX=0.4), dict(GDX=-0.3))
    assert item["confirmation"]["state"] == state
    if state == "payout":
        assert item["reader"] == dict(label="Not decided", text=(
            "“GDX turns higher”: GDX may have begun trading without a payout on Dec 21, and a payout alone may be why "
            "GDX stood lower before. GDX +0.40%."))
    # What a payout cannot have made still stands: a close above the line, and a price that never turned.
    assert ended("GDX closes higher", dict(GDX=0.4), dict(GDX=-0.3))["confirmation"]["state"] == "met"
    assert ended("GDX turns higher", dict(GDX=0.4), dict(GDX=0.3))["confirmation"]["why"] == "direction"


def test_what_would_stay_open_without_a_payout_is_the_reason_given():
    """Dec 2: SPY -0.04% left "SPY stays positive ... as NVDA stays lower" open, and the page named NVDA's payout."""
    def ended(text, prints, first=None):
        packet, held = day_of([written(text, "", day=PAID)], prints, day=PAID, first=first)
        item = settled(packet, held)["today"][0]
        return item["confirmation"]["why"], item["reader"]["text"]
    why, text = ended("SPY stays positive as XLK stays lower", dict(SPY=-0.04, XLK=-3.14))
    assert why == "close" and "”: SPY too close to call. SPY −0.04%, XLK −3.14%." in text
    # Without a payout XLK would be known to have failed, and the test with it: there the payout is the reason.
    why, text = ended("SPY stays positive as XLK stays higher", dict(SPY=-0.04, XLK=-3.14))
    assert why == "payout" and "”: XLK may have begun trading without a payout on Dec 21. SPY" in text
    # The time before the horizon is open either way, but "true at the close" cannot be said beside a possible payout.
    for text in ("SPY stays higher through the session as XLK stays lower",
                 "SPY closes higher as XLK stays lower into the close"):
        why, text = ended(text, dict(SPY=1.0, XLK=-3.14), dict(SPY=0.5, XLK=-0.5))
        assert why == "payout" and ("”: the time before was not checked, and XLK may have begun trading without a "
                                    "payout on Dec 21. SPY") in text
    # A companion's words ask about the close alone; a part that would have failed leaves the payout as the one reason.
    for text in ("SPY closes higher alongside XLK", "SPY stays higher through the session as XLK stays higher"):
        why, text = ended(text, dict(SPY=1.0, XLK=-3.0))
        assert why == "payout" and "”: XLK may have begun trading without a payout on Dec 21. SPY" in text
    # Whether it had turned is open with or without one.
    assert ended("XLK turns lower", dict(XLK=-0.6), dict(XLK=-0.2))[0] == "direction"
    assert ended("XLK turns lower", dict(XLK=-0.6), dict(XLK=0.2))[0] == "payout"


@pytest.mark.parametrize("text, prints, said", [
    ("QQQ closes lower", dict(QQQ=-5.4), 
     "we hold no confirmed payout dates for QQQ that cover Dec 15. QQQ −5.40%."),
    ("QQQ closes behind SPY", dict(QQQ=-5.4, SPY=-3.4),
     "we hold no confirmed payout dates for QQQ that cover Dec 15."),
    ("AMZN closes below its 50-day average", dict(AMZN=-6.0),
     "we hold no confirmed payout dates for AMZN that cover the average’s 50 sessions."),
])
def test_what_an_open_payout_means_is_that_we_hold_no_dates(text, prints, said):
    """"A payout cannot be ruled out as the reason" was not true in plain words of a fall of more than five percent."""
    confirm, _, line = closing(text, "", prints)
    assert confirm == "payout" and said in line["text"] and "ruled out" not in line["text"]


def test_a_payout_listed_inside_the_average_is_said_so():
    watch = written("XLK closes below its 50-day average", day="2026-12-23")
    packet, held = day_of([watch], dict(XLK=-6.0), day="2026-12-23")
    text = settled(packet, held)["today"][0]["reader"]["text"]
    assert "XLK may have begun trading without a payout inside the average’s 50 sessions" in text


def test_outside_the_payout_tables_period_only_what_stands_in_spite_of_one_is_said(monkeypatch, tmp_path):
    table = json.loads(ex_dates.CONFIG.read_text())
    path = tmp_path / "narrow.json"
    path.write_text(json.dumps(table | dict(covered=[
        dict(span, **{"from": PAID, "through": PAID}) for span in table["covered"]])))
    monkeypatch.setattr(ex_dates, "CONFIG", path)
    assert closing("SPY closes higher", "SPY closes lower", dict(SPY=1.0))[:2] == ("met", "not_met")
    assert closing("SPY closes higher", "SPY closes lower", dict(SPY=-1.0))[:2] == ("payout", "payout")


def test_the_first_sessions_of_2027_are_still_settled(monkeypatch):
    """With no period after Dec 31, four of five watches would read "Not decided"."""
    monkeypatch.setattr(ex_dates, "CONFIG", experiments.ROOT / "config/ex_dates.json")
    day = "2027-01-05"
    for text, found in (("SPY closes lower", "met"), ("SPY closes higher", "not_met"),
                        ("QQQ closes lower", "payout")):
        packet, held = day_of([written(text, day=day)], dict(XLK=-2.0, SPY=-1.0, QQQ=-1.0), day=day)
        assert settled(packet, held)["today"][0]["confirmation"]["state"] == found


# --- what is kept -------------------------------------------------------------------------------------------------

def test_every_accepted_watch_is_followed_also_the_ones_the_carry_limit_drops():
    watches = [written(f"{s} closes higher", ordinal=i) for i, s in enumerate(("SPY", "QQQ", "GLD", "SLV", "XLK"))]
    packet, held = day_of(watches, dict(SPY=1.0, QQQ=1.0, GLD=1.0, SLV=1.0, XLK=1.0))
    assert len(held["latest"]["assessment"]["watches"]) == 3
    assert [item["level"] for item in settled(packet, held)["today"]] == ["confirmation_met"] * 5


def test_a_state_from_before_the_switch_gives_its_carried_watches():
    old = state(edition(TUES, "PREMARKET"), [written("SPY closes higher")])
    old = _hashed(dict(old, observed={}))
    packet = edition(TUES, "CLOSE_1M", dict(SPY=1.0))
    assert settled(packet, bundle(latest=old))["today"][0]["level"] == "confirmation_met"


def test_a_rerun_of_the_close_repeats_the_first_answer():
    watches = [written("SPY closes higher")]
    held = after_the_close(watches, dict(SPY=1.0))
    first = held["latest"]["observed"]["watch_outcomes"]
    again = edition(TUES, "CLOSE_1M", dict(SPY=-1.0), clock="16:09")
    record = settled(again, held)
    assert record["today"] == first["today"] and record["pending"] == []


def test_another_sessions_or_a_damaged_state_gives_nothing():
    held = after_the_close([written("SPY closes higher", day=MON)], dict(SPY=1.0), day=MON)
    assert settled(edition(WED, "PREMARKET", bars=dict(SPY=1.0)), held) is None
    broken = dict(after_the_close([written("SPY closes higher")], dict(SPY=1.0)))
    broken = {slot: record and dict(record, content_hash="0") for slot, record in broken.items() if slot in (
        "close", "latest")}
    assert settled(edition(WED, "PREMARKET", bars=dict(SPY=1.0)), bundle(**broken)) is None


@pytest.mark.parametrize("damage", [
    lambda w: w.pop("horizon"), lambda w: w["horizon"].update(expires_at="soon"), lambda w: w.update(confirmation=7),
    lambda w: w.update(values=None), lambda w: w.update(values=[1]),
])
def test_no_fault_costs_the_edition(damage, capsys):
    watch = written("SPY closes higher than {{x}}")
    damage(watch)
    packet = edition(TUES, "CLOSE_1M", dict(SPY=1.0))
    outcomes.attach(packet, bundle(latest=state(edition(TUES, "PREMARKET"), [watch])))
    assert outcomes.attach(edition(TUES, "CLOSE_1M"), dict(latest=[1])) is not None
    out = capsys.readouterr().out
    assert "closes higher" not in out  # the public log: the kind of fault, no text


# --- the production path and the pages ------------------------------------------------------------------------------

def set_watches(live):
    live["watches"][0].update(horizon="SESSION", evidence_ids=["SPY-intraday"], confirmation="SPY closes higher",
                              contradiction="SPY closes below its prior close")


@pytest.fixture
def friday(monkeypatch, tmp_path):
    """Friday's premarket sets a test for its close, and the close settles it on 15:59 prints."""
    day = Day(monkeypatch, tmp_path)
    assert day.run(f"{FRI}T13:01:00+00:00", "PREMARKET", last_history_date="2026-09-03", mutate=set_watches) == 0
    assert day.run(f"{FRI}T20:03:00+00:00", "CLOSE_1M", last_history_date="2026-09-03",
                   print_at=f"{FRI}T19:59:00+00:00", prints=(("SPY", 0.9), ("QQQ", 0.4))) == 0
    return day


def record_of(day, checkpoint, session=TUE):
    return json.loads((day.folder(checkpoint, session) / "evidence.json").read_text())["continuity"].get(
        "watch_outcomes")


def test_the_close_edition_answers_and_the_state_keeps_it(friday):
    page, markdown = friday.page("CLOSE_1M", FRI), (friday.folder("CLOSE_1M", FRI) / "brief.md").read_text()
    for text in ("How this session’s watches ended", "Confirmation met", "“SPY closes higher”. SPY +0.90%"):
        assert text in page and text in markdown
    held = friday.bundle()
    assert held["close"]["observed"]["watch_outcomes"] == held["latest"]["observed"]["watch_outcomes"]
    assert "groups" not in held["close"]["observed"]["watch_outcomes"]
    assert "watch_outcomes" not in json.dumps(held["interpretation"])  # Amon Hen works that record out again


def test_a_data_only_morning_says_how_fridays_watches_ended(friday):
    before = friday.bundle()
    rejecting(friday)  # a response the validator refuses, so that the premarket publishes its observations alone
    assert friday.run(f"{TUE}T13:01:00+00:00", "PREMARKET", wire=True, command="schedule") == 0
    friday.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule")
    for checkpoint in ("PREMARKET", "OPEN_1M"):
        page = friday.page(checkpoint)
        assert 'data-analysis="unavailable"' in page and "How Friday’s watches ended" in page
        assert "On completed closing prices of Sep 4" in page
    assert friday.bundle() == before  # a page without an analysis stores nothing, so nothing of it can be lost
    assert friday.run(OPENING, "OPEN_30M", command="schedule") == 0
    assert "How Friday’s watches ended" in friday.page("OPEN_30M")
    assert friday.run(f"{TUE}T15:00:00+00:00", "HOURLY_1100", command="schedule") == 0
    assert "How Friday’s watches ended" not in friday.page("HOURLY_1100")
    context = (friday.folder("OPEN_30M") / "analyst_context.json").read_text()
    assert "watch_outcomes" not in context and "Confirmation met" not in context


def test_the_request_is_the_same_but_for_the_seal_of_the_evidence(friday):
    assert friday.run(f"{TUE}T13:01:00+00:00", "PREMARKET") == 0
    context = json.loads((friday.folder("PREMARKET") / "analyst_context.json").read_text())
    packet = json.loads((friday.folder("PREMARKET") / "evidence.json").read_text())
    plain = copy.deepcopy(packet)
    assert plain["continuity"].pop("watch_outcomes")["groups"]
    system, user = construct_prompt(packet, context=context)
    assert context["evidence_hash"] == digest(packet) and (system + user).count(digest(packet)) == 1
    assert construct_prompt(plain, context=dict(context, evidence_hash=digest(plain))) == (
        system, user.replace(digest(packet), digest(plain)))
    bare = analyst_context(plain, edition_profile("PREMARKET"), [], {})
    full = analyst_context(packet, edition_profile("PREMARKET"), [], {})
    assert dict(full, evidence_hash="") == dict(bare, evidence_hash="")


def test_the_page_prints_the_stored_words_on_every_surface_and_nothing_else_moves(friday, monkeypatch):
    packet = json.loads((friday.folder("CLOSE_1M", FRI) / "evidence.json").read_text())
    frozen = friday.bundle()["interpretation"]
    plain = copy.deepcopy(packet)
    group, = plain["continuity"].pop("watch_outcomes")["groups"]
    monkeypatch.undo()  # a page is written from the stored record, whatever the flag says by then
    for target in ("legacy", "amon_hen"):
        markdown, page = render(packet, interpretation=frozen, target=target)
        markdown_off, page_off = render(plain, interpretation=frozen, target=target)
        start = page.index('<section class="since ended">' if target == "legacy"
                           else '<section class="since changed ended">')
        end = page.index("</section>", start) + len("</section>")
        assert page.count(group["heading"]) == 1
        text = markdown.replace(markdown[markdown.index(f"## {group['heading']}"):markdown.index(group["note"])]
                                + group["note"] + "\n\n", "").replace(group["note"] + "\n", "")
        assert group["heading"] not in markdown_off and text.count("## ") == markdown_off.count("## ")
        if target == "legacy":  # the native page also marks each ticker where it is first read
            assert page[:start] + page[end:] == page_off


def test_a_faulty_engine_never_costs_the_run(monkeypatch, tmp_path):
    def broken(*args):
        raise RuntimeError("SPY closes higher")
    monkeypatch.setattr(outcomes, "_record", broken)
    day = Day(monkeypatch, tmp_path)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET") == 0
    assert record_of(day, "PREMARKET") is None


# --- the opening, and the way to the horizon (Dec 22, 2026) --------------------------------------------------------

def morning_of(text, first, second, declared="NEXT_BRIEF", ends="10:00", checkpoint="OPEN_30M", other="", third=None):
    """A premarket watch carried over the 9:31 edition (with `third`, the 10:02 one too) to the edition that ends it."""
    held = bundle(latest=state(edition(TUES, "PREMARKET", {}), [written(text, other, declared, ends=ends)]))
    later = [("OPEN_30M", second), ("HOURLY_1100", third)] if third else [(checkpoint, second)]
    editions = [("OPEN_1M", first), *later]
    for name, prints in editions:
        packet = edition(TUES, name, prints)
        settled(packet, held)
        held = bundle(latest=state(packet))
    item, = packet["continuity"]["watch_outcomes"]["today"]
    return item


@pytest.mark.parametrize("text, first, second, state", [
    ("GLD opens lower alongside GDX", dict(GLD=-0.6, GDX=-1.0), dict(GLD=-0.9, GDX=-1.1), "met"),
    ("GLD opens lower", dict(GLD=0.6), dict(GLD=0.9), "not_met"),
    ("GLD opens lower", dict(GLD=-0.6), dict(GLD=0.9), "too_close"),  # the first print alone does not decide it
    ("GLD opens lower", dict(SLV=1.0), dict(GLD=-0.9), "evidence_missing"),
    ("XLP beats XLK on first prints", dict(XLP=0.9, XLK=0.1), dict(XLP=0.9, XLK=0.1), "met"),
])
def test_an_opening_is_settled_on_the_first_prints_and_the_next_editions(text, first, second, state):
    item = morning_of(text, first, second)
    assert item["confirmation"]["state"] == state
    if state == "met":
        assert "at the open" in item["reader"]["text"] and "At 8:01 AM" not in item["reader"]["text"]
    if state == "evidence_missing":
        assert "we hold no GLD price from the open" in item["reader"]["text"]


def test_a_test_that_failed_in_part_and_is_open_in_part_is_not_fully_met():
    found, _, line = closing("GLD closes higher while SLV firms", "", dict(GLD=-1.0, SLV=1.0))
    assert found == "needs_judgement"
    found, _, line = closing("GLD closes higher while SLV stays near flat", "", dict(GLD=-1.0, SLV=0.6))
    assert found == "not_fully_met" and line["label"] == "Confirmation not fully met at the close"


@pytest.mark.parametrize("hours, label, said", [
    ((0.8, 0.9), "True at every price held", "true at the end and at both editions before, from 8:02 AM"),
    ((0.8, 0.1), "True at the close",
     "also true at 1 of the 2 editions since 8:02 AM, and too close to call at the rest"),
    ((0.8, -0.7), "True at the close, not all the way", "it was not true at 9:00 AM: GLD \u22120.70%"),
])
def test_the_way_to_the_close_is_told_from_every_edition_and_never_called_met(hours, label, said):
    held = bundle(latest=state(edition(TUES, "PREMARKET", {}), [written("GLD stays higher into the close", "")]))
    for name, value in zip(("OPEN_30M", "HOURLY_1100", "CLOSE_1M"), (*hours, 1.0), strict=True):
        packet = edition(TUES, name, dict(GLD=value))
        settled(packet, held)
        held = bundle(latest=state(packet))
    item, = packet["continuity"]["watch_outcomes"]["today"]
    assert (item["confirmation"]["state"], item["level"]) == ("evidence_missing", "not_decided")
    assert item["reader"]["label"] == label and said in item["reader"]["text"]
    next_day = edition(WED, "PREMARKET", {}, dict(GLD=1.0))
    assert settled(next_day, held)["previous"]["items"][0]["reader"]["label"] == label  # kept for the next morning


def test_prices_on_the_way_are_kept_only_for_a_watch_that_asks_about_the_way():
    held = bundle(latest=state(edition(TUES, "PREMARKET", {}), [written("GLD closes higher", "")]))
    packet = edition(TUES, "OPEN_30M", dict(GLD=1.0))
    assert not {"seen", "opened"} & set(settled(packet, held)["pending"][0])


# --- only what was seen (Dec 26, 2026) -----------------------------------------------------------------------------

HOUR = "at the prices before and after the hour ended"


@pytest.mark.parametrize("text, first, last, label, said", [
    ("SPY trades above its prior close at the end of the opening hour", dict(SPY=1.0), dict(SPY=0.8), "True", ""),
    ("SPY trades above its prior close at the end of the opening hour", dict(SPY=-1.0), dict(SPY=-0.8), "Not true", ""),
    ("SPY and XLF trade higher by the end of the opening hour", dict(SPY=1.0, XLF=-0.6), dict(SPY=0.8, XLF=-0.7),
     "Partly true", "SPY did, XLF did not"),
    ("SPY outpaces GLD", dict(SPY=1.0, GLD=0.1), dict(SPY=0.8, GLD=-0.2), "True", "GLD +0.10%"),
    ("SPY trades lower in the opening hour", dict(SPY=1.0), dict(SPY=0.8), "Not true", ""),
])
def test_prices_on_both_sides_of_the_opening_hours_end_are_told_and_are_no_answer(text, first, last, label, said):
    """None is held at 8:30: between 8:01 and 8:59 a price may have crossed its line and come back."""
    item, = hour(first, last, text)["today"]
    assert item["confirmation"]["state"] == "evidence_missing" and item["level"] == "not_decided"
    assert item["reader"]["label"] == f"{label} {HOUR}" and said in item["reader"]["text"]
    assert "At 8:01 AM: SPY " in item["reader"]["text"] and "At 8:59 AM: SPY " in item["reader"]["text"]
    assert outcomes.gives_a_result(item)


def test_both_sides_of_an_opening_hour_are_told_the_same_way():
    watch = written("QQQ and XLK trade higher with MSFT turning positive", "NVDA holds gains while QQQ turns lower",
                    declared="OPENING_HOUR", ends="10:30")
    opening = edition(TUES, "OPEN_30M", dict(QQQ=0.9, XLK=1.4, MSFT=-1.0, NVDA=4.0))
    outcomes.attach(opening, bundle(latest=state(edition(TUES, "PREMARKET", dict(MSFT=-0.3, NVDA=3.9)), [watch])))
    item, = settled(edition(TUES, "HOURLY_1100", dict(QQQ=1.2, XLK=1.8, MSFT=-1.6, NVDA=4.1)),
                    bundle(latest=state(opening)))["today"]
    assert {item[key]["state"] for key in ("confirmation", "contradiction")} == {"evidence_missing"}
    assert item["reader"]["label"] == f"Partly true {HOUR}"
    assert "QQQ and XLK did, MSFT did not" in item["reader"]["text"]


def test_a_price_inside_the_opening_hour_refutes_a_test_of_the_whole_of_it():
    item, = hour(dict(SPY=-0.8), dict(SPY=-0.9), "SPY stays above its prior close through the opening hour")["today"]
    assert item["confirmation"]["state"] == "not_met"


def test_the_whole_opening_hour_is_not_said_to_be_true_at_its_end():
    item, = hour(dict(SPY=1.0), dict(SPY=0.8), "SPY stays above its prior close through the opening hour")["today"]
    assert item["reader"]["label"] == "True at every price held" and "at the end" not in item["reader"]["text"]
    assert ("true at the one edition before the hour ended, 8:02 AM, and at the prices after it; the time between was "
            "not checked") in item["reader"]["text"]


def test_one_moment_inside_the_opening_hour_meets_a_test_that_asks_for_one():
    """December 11: both were lower at 8:01, and at 9:01, when the hour was over, one of them was not."""
    text = "MSFT and AAPL trade lower in the opening hour"
    watch = written(text, declared="OPENING_HOUR", ends="10:30")
    held = bundle(latest=state(edition(TUES, "PREMARKET", dict(MSFT=-0.68, AAPL=-0.04)), [watch]))
    for name, prints in (("OPEN_1M", dict(MSFT=-0.73, AAPL=-0.24)), ("OPEN_30M", dict(MSFT=-0.85, AAPL=-0.29)),
                         ("HOURLY_1100", dict(MSFT=0.15, AAPL=-0.5))):
        packet = edition(TUES, name, prints)
        record = settled(packet, held)
        held = bundle(latest=state(packet))
    item, = record["today"]
    assert (item["confirmation"]["state"], item["level"]) == ("met", "confirmation_met")
    assert item["reader"] == dict(label="Confirmation met",
                                  text=f"“{text}”. At 8:01 AM: MSFT −0.85%, AAPL −0.29%.")
    assert [(row["symbol"], row["value"], row["ref"]) for row in item["confirmation"]["evidence"]] == [
        ("MSFT", -0.85, "MSFT-intraday"), ("AAPL", -0.29, "AAPL-intraday")]


@pytest.mark.parametrize("text, first, second", [
    ("MSFT and AAPL trade lower in the opening hour", dict(MSFT=-0.8, AAPL=0.4), dict(MSFT=0.4, AAPL=-0.8)),
    ("XLP outpaces XLK in the opening hour", dict(XLP=1.0, XLK=0.1), dict(XLP=0.1, XLK=1.0)),  # a race has an end
    ("MSFT trades lower in the opening half hour", dict(MSFT=0.4), dict(MSFT=-0.8)),  # it was over at 8:00
])
def test_what_no_single_moment_shows_is_not_met(text, first, second):
    third = {symbol: 1.0 for symbol in first} | dict(XLK=2.0)
    item = morning_of(text, first, second, "OPENING_HOUR", "10:30", third=third)
    assert item["confirmation"]["state"] != "met"


def test_a_watch_is_not_met_by_the_price_it_was_written_on():
    text = "MSFT trades lower in the opening hour"
    watch = written(text, declared="OPENING_HOUR", ends="10:30", first_observed_at=at(TUES, "10:02").isoformat())
    held = bundle(latest=state(edition(TUES, "OPEN_30M", dict(MSFT=-0.8)), [watch]))
    item, = settled(edition(TUES, "HOURLY_1100", dict(MSFT=0.9)), held)["today"]
    assert item["confirmation"]["state"] == "too_close" and item["reader"]["text"] == (
        f"“{text}”: it changed around the end of the hour. At 8:01 AM: MSFT −0.80%. At 8:59 AM: MSFT +0.90%.")


def session_of(text, *prices, other="", first=None):
    """A premarket watch over the 9:31, 10:02 and 11:00 editions to the close, then the morning after with the bars."""
    held = bundle(latest=state(edition(TUES, "PREMARKET", first or {}), [written(text, other)]))
    for name, prints in zip(("OPEN_1M", "OPEN_30M", "HOURLY_1100", "CLOSE_1M"), prices, strict=True):
        packet = edition(TUES, name, prints)
        settled(packet, held)
        held = bundle(latest=state(packet))
    after = settled(edition(WED, "PREMARKET", {}, prices[-1]), held)
    return packet["continuity"]["watch_outcomes"]["today"][0], after["previous"]["items"][0]


def test_one_moment_of_the_session_meets_a_test_that_asks_for_one_and_the_morning_after_agrees():
    for item in session_of("XLK trades lower in the session", *(dict(XLK=value) for value in (0.4, -0.7, 0.5, 1.0))):
        assert item["confirmation"]["state"] == "met" and "earlier" not in item
        assert item["reader"]["text"] == "“XLK trades lower in the session”. At 8:01 AM: XLK −0.70%."


def test_a_moment_that_no_edition_saw_is_told_with_the_editions_that_looked():
    for item in session_of("SPY closes lower", *(dict(SPY=1.0, SLV=value) for value in (0.6, 1.4, 0.6, 0.9)),
                           other="SLV turns negative in the session", first=dict(SLV=1.8)):
        assert item["contradiction"]["state"] == "evidence_missing"
        assert ("not true at the close; true at none of the 3 editions before; the time between was not checked"
                in item["reader"]["text"])


@pytest.mark.parametrize("text, values, label, said", [
    # A price that a possible payout may have made, or within SMALL, is not "not true" (independent check, Dec 26).
    ("QQQ trades lower in the session", (-1.0, -1.5, 0.6, 0.9), "Not true at the close",
     "left open by a possible payout at 2 of the 3 editions before; the time between was not checked"),
    ("SLV trades lower in the session", (0.5, -0.1, -0.2, 0.9), "Not true at the close",
     "too close to call at 2 of the 3 editions before; the time between was not checked"),
    ("SLV trades lower in the session", (-0.1, -0.1, -0.2, 0.9), "Not true at the close",
     "too close to call at all 3 editions before; the time between was not checked"),
    ("QQQ trades lower in the session", (-1.0, -0.1, 0.6, 0.9), "Not true at the close",
     "undecided at 2 of the 3 editions before; the time between was not checked"),
    # Nor is one below the gain it had when written, or one that a payout may have made, "too close to call".
    ("GLD holds its gain into the close", (2.9, 2.0, 2.1, 3.1), "True at the close",
     "undecided at all 3 editions before; the time between was not checked"),
    ("QQQ stays higher into the close", (1.0, -1.5, 0.8, 0.9), "True at the close",
     "also true at 2 of the 3 editions since 7:31 AM, and left open by a possible payout at the rest"),
])
def test_what_an_earlier_edition_left_open_is_told_as_open_and_with_its_reason(text, values, label, said):
    symbol = text.partition(" ")[0]
    for item in session_of(text, *({symbol: value} for value in values), first={symbol: 3.0}):
        assert item["reader"]["label"] == label and said in item["reader"]["text"]
        assert "nor at any" not in item["reader"]["text"]


def test_an_open_price_of_the_opening_hour_is_told_too():
    item = morning_of("QQQ trades lower in the opening hour", dict(QQQ=-1.0), dict(QQQ=0.5), "OPENING_HOUR", "10:30",
                      third=dict(QQQ=0.8))
    assert item["reader"]["label"] == f"Not true {HOUR}"
    assert ("left open by a possible payout at 1 of the 2 editions before the hour ended; the time between was not "
            "checked") in item["reader"]["text"]


def test_a_contrary_price_counts_though_another_fund_has_none_at_that_edition():
    text, day = "GLD and SLV stay higher into the close", [dict(GLD=0.9, SLV=0.9), dict(GLD=-1.8), dict(GLD=0.6)]
    for item in session_of(text, *day, dict(GLD=0.9, SLV=0.9)):
        assert item["reader"]["label"] == "True at the close, not all the way"
        assert "it was not true at 8:02 AM: GLD −1.80%" in item["reader"]["text"]


@pytest.mark.parametrize("values, said", [
    ((-0.5, -0.8, -0.9, -1.4), "true at the end and at all 3 editions before, from 7:31 AM; the time between was not"),
    ((-0.5, -0.1, -0.9, -1.4), "true at the close; also true at 2 of the 3 editions since 7:31 AM, and too close to"),
    ((-0.5, 0.8, -0.9, -1.4), "true at the close, not all the way: it was not true at 8:02 AM: GLD +0.80%"),
])
@pytest.mark.parametrize("confirmation, label", [("GLD closes higher", "Confirmation not met at the close"),
                                                 ("AMZN gets its footing", "Not decided")])
def test_a_change_about_the_whole_way_is_told_like_a_confirmation(confirmation, label, values, said):
    """It was true at all three, and the page said "nor at any of the 3 editions before" (independent check, Dec 26)."""
    for item in session_of(confirmation, *(dict(GLD=value) for value in values), first=dict(GLD=-0.4),
                           other="GLD stays below its prior close into the close"):
        assert item["reader"]["label"] == label
        assert f"hanges it: “GLD stays below its prior close into the close”, {said}" in item["reader"]["text"]


def test_a_known_payout_is_counted_at_the_earlier_editions_too(monkeypatch):
    """December 21: the funds' payout and its amount are on file, and only the close was read with it."""
    monkeypatch.setattr(outcomes, "added_by_payouts", lambda packet, symbols, *_: ({"XLK": 0.2}, {}))
    monkeypatch.setattr(verdict_check, "_may_have_paid", lambda symbols, day, as_of, sessions=1: {"XLK": "listed"})
    item, _ = session_of("XLK stays lower into the close", *(dict(XLK=value) for value in (-1.6, -2.0, -2.2, -2.3)))
    assert item["reader"]["label"] == "True at every price held"
    item, _ = session_of("XLK trades lower in the session", *(dict(XLK=value) for value in (0.5, -2.0, 0.6, 0.9)))
    assert item["reader"] == dict(label="Confirmation met", text=(
        "“XLK trades lower in the session”. At 8:01 AM: XLK −2.00%."))


def test_a_move_further_down_in_the_session_is_not_refuted_by_the_close():
    """"Further" is no word of staying: at 8:01 it had fallen further (independent check, Dec 26)."""
    for text in ("GLD falls further in the session", "GLD keeps falling in the session"):
        for item in session_of(text, *(dict(GLD=value) for value in (-0.6, -2.5, -0.4, 0.4)), first=dict(GLD=-0.5)):
            assert item["confirmation"]["state"] == "met" and "At 8:01 AM: GLD −2.50%" in item["reader"]["text"]
        for item in session_of(text, *(dict(GLD=value) for value in (-0.6, -0.4, -0.4, 0.4)), first=dict(GLD=-0.5)):
            assert item["reader"]["label"] in ("Not true at the close", "Not decided")


@pytest.mark.parametrize("text, declared", [("MSFT trades lower in the opening half hour", "NEXT_BRIEF"),
                                            ("XLE trades as the weakest sector in the first half hour", "NEXT_BRIEF")])
def test_the_opening_half_hour_is_over_before_our_next_price(text, declared):
    item = morning_of(text, dict(MSFT=0.5, **SECTORS), dict(MSFT=-1.5, **SECTORS), declared)
    assert item["confirmation"]["why"] == "words" and item["reader"]["label"] == "Not decided"


def test_a_failure_names_the_moment_it_is_told_of():
    """December 1: "GLD did not" trade positive, said of a day on which it stood at +0.36% at 8:01."""
    prices = [dict(SLV=1.0, GLD=value) for value in (0.4, 0.4, 0.6, -0.4)]
    for item in session_of("SLV stays higher and GLD trades positive", *prices, first=dict(SLV=1.0)):
        assert item["reader"]["label"] == "Partly met at the close"
    item = morning_of("GLD trades lower", dict(GLD=-0.9), dict(GLD=0.9))
    assert item["reader"]["label"] == "Confirmation not met at 8:01 AM"
    item = morning_of("GLD opens lower", dict(GLD=0.6), dict(GLD=0.9))
    assert item["reader"]["label"] == "Confirmation not met"  # the opening is over
    item, = hour(dict(SPY=-0.8), dict(SPY=-0.9), "SPY stays above its prior close through the opening hour")["today"]
    assert item["reader"]["label"] == "Confirmation not met"  # of the whole hour


def test_a_close_does_not_say_that_a_gain_was_held_through_the_session():
    """December 8: "XLK did, NVDA did not" said of XLK what only its close had shown."""
    found, _, line = closing("Nvidia and XLK hold gains through the session", "", dict(NVDA=-0.76, XLK=1.48),
                             first=dict(NVDA=0.5, XLK=0.4))
    assert found == "not_fully_met" and line["label"] == "Confirmation not fully met at the close"
    assert " did" not in line["text"]


def test_a_test_is_true_at_every_price_held_only_with_all_of_its_parts():
    """November 12: gold was lower at all seven editions, the index beside it was not."""
    editions = [dict(GLD=-2.2, SPY=-0.7), dict(GLD=-3.0, SPY=0.1), dict(GLD=-2.6, SPY=-0.4), dict(GLD=-2.8, SPY=-0.4)]
    item, _ = session_of("GLD stays lower with SPY into the close", *editions)
    assert item["reader"]["label"] == "True at the close"
    assert "also true at 2 of the 3 editions since 7:31 AM, and too close to call at the rest" in (
        item["reader"]["text"])
    editions[1]["SPY"] = 0.9  # a companion that did otherwise at noon is not "too close to call"
    item, _ = session_of("GLD stays lower with SPY into the close", *editions)
    assert "also true at 2 of the 3 editions since 7:31 AM; the time between" in item["reader"]["text"]


def test_prices_of_two_moments_stand_in_their_order():
    watch = written("QQQ trades higher with MSFT turning positive", "NVDA holds gains while XLK trades lower",
                    declared="OPENING_HOUR", ends="10:30")  # QQQ's payout dates are never confirmed
    opening = edition(TUES, "OPEN_30M", dict(QQQ=-0.9, XLK=1.4, NVDA=4.0, MSFT=0.1))
    outcomes.attach(opening, bundle(latest=state(edition(TUES, "PREMARKET", dict(NVDA=3.9, MSFT=-1.0)), [watch])))
    item, = settled(edition(TUES, "HOURLY_1100", dict(QQQ=-1.2, XLK=1.8, NVDA=4.1, MSFT=0.1)),
                    bundle(latest=state(opening)))["today"]
    assert item["reader"]["label"] == "Not decided"
    assert item["reader"]["text"].endswith(
        f"partly true {HOUR}: NVDA did, XLK did not. At 8:01 AM: NVDA +4.00%, XLK +1.40%. "
        "At 8:59 AM: QQQ −1.20%, MSFT +0.10%, NVDA +4.10%, XLK +1.80%.")


def test_a_change_that_stood_on_both_sides_of_the_hours_end_is_told_beside_words_no_rule_reads():
    watch = written("AMZN gets its footing", "NVDA trades lower", declared="OPENING_HOUR", ends="10:30")
    opening = edition(TUES, "OPEN_30M", dict(NVDA=-2.0))
    outcomes.attach(opening, bundle(latest=state(edition(TUES, "PREMARKET", {}), [watch])))
    record = settled(edition(TUES, "HOURLY_1100", dict(NVDA=-3.0)), bundle(latest=state(opening)))
    line, = record["groups"][0]["lines"]
    assert line == dict(label="Not decided", text=(
        "“AMZN gets its footing”: not a test a rule can read. Changes it: “NVDA trades lower”, true "
        f"{HOUR}. At 8:01 AM: NVDA −2.00%. At 8:59 AM: NVDA −3.00%."))


def test_a_moment_of_the_day_stands_before_the_close():
    for item in session_of("SPY closes higher", *(dict(SPY=value) for value in (0.4, -0.7, 0.5, 1.0)),
                           other="SPY trades lower in the session"):
        assert item["reader"] == dict(label="Both conditions met", text=(
            "“SPY closes higher”; changes it: “SPY trades lower in the session”. At 8:01 AM: SPY −0.70%. "
            "At the close: SPY +1.00%."))


# --- what lasted is not what happened ------------------------------------------------------------------------------

@pytest.mark.parametrize("text, first, prints, said", [
    ("GLD remains lower at the close", dict(GLD=-2.34), dict(GLD=-4.12), "GLD −2.34%"),
    ("SPY closes higher", dict(SPY=0.6), dict(SPY=1.1), "SPY +0.60%"),  # plain words too: nothing new came true
    ("SLV and GDX stay ahead of GLD", dict(SLV=2.06, GDX=1.51, GLD=0.81), dict(SLV=4.44, GDX=3.42, GLD=2.36),
     "SLV +2.06%, GLD +0.81%, GDX +1.51%"),
    ("GLD trades lower alongside SLV", dict(GLD=-1.0, SLV=-2.0), dict(GLD=-0.9, SLV=-0.8), "GLD −1.00%, SLV −2.00%"),
    ("XLE is the weakest sector at the close", {**SECTORS, "XLE": -3.0}, SECTORS,
     "XLE −3.00%, weakest other sector fund XLB −1.50%"),
    ("SPY holds its gain", dict(SPY=0.6), dict(SPY=0.7), "SPY +0.60%"),
])
def test_what_was_true_when_the_watch_was_written_is_not_said_to_be_met(text, first, prints, said):
    found, _, line = closing(text, "", prints, first=first)
    assert found == "met" and line["label"] == "True when written, and at the close"
    way = "; the time between was not checked" * any(word in text for word in (" stay ahead", " holds its"))
    assert line["text"].startswith(f"“{text}”{way}. At 7:02 AM, when written: {said}. At the close: ")


def test_true_at_both_ends_is_not_said_to_have_lasted():
    """December 9: silver and the miners were ahead of gold at 8:02 and at the close, and not at 12:02."""
    for item in session_of("GLD stays lower", *(dict(GLD=value) for value in (-1.1, 0.7, 0.5, -1.0)),
                           first=dict(GLD=-0.9)):
        assert item["reader"] == dict(label="True when written, and at the close", text=(
            "“GLD stays lower”; the time between was not checked. At 7:02 AM, when written: GLD −0.90%. "
            "At the close: GLD −1.00%."))


@pytest.mark.parametrize("text, first, prints", [
    ("SPY closes higher", dict(SPY=0.17), dict(SPY=1.1)),  # within the project's SMALL of its line
    ("NVDA finishes the session higher with XLK positive", dict(NVDA=1.53), dict(NVDA=2.4, XLK=0.75)),  # XLK not held
    ("GLD trades lower alongside SLV", dict(GLD=-1.0, SLV=0.5), dict(GLD=-0.9, SLV=-0.8)),
    ("GLD turns lower", dict(GLD=0.5), dict(GLD=-0.9)),
    ("GLD falls further by the close", dict(GLD=-0.5), dict(GLD=-1.5)),  # it did fall further
])
def test_what_was_not_known_to_be_true_when_written_is_met(text, first, prints):
    found, _, line = closing(text, "", prints, first=first)
    assert (found, line["label"]) == ("met", "Confirmation met") and "when written" not in line["text"]


def test_an_average_is_read_at_the_price_the_watch_was_written_on():
    """The distance of then is not stored: it follows from the return of then and the other forty-nine closes."""
    text = "SPY closes above its fifty-session average"
    for first, label in ((2.0, "True when written, and at the close"), (0.1, "Confirmation met")):
        _, _, line = closing(text, "", dict(SPY=3.0), first=dict(SPY=first))
        assert line["label"] == label
    _, _, line = closing(text, "", dict(SPY=3.0), first=dict(SPY=2.0))
    assert "At 7:02 AM, when written: SPY +1.96% from its 50-day average. At the close: SPY +2.94%" in line["text"]


@pytest.mark.parametrize("text, declared, ends, told", [
    ("GLD trades lower in the opening hour", "OPENING_HOUR", "10:30", "7:30 AM: GLD −0.50%"),
    ("GLD trades lower in the session", "SESSION", "16:00", "7:30 AM: GLD −0.50%"),
    ("GLD stays lower after the release", "EVENT(bls-event-0)", "10:00", "8:01 AM: GLD −0.60%"),
])
def test_nothing_was_true_already_of_a_time_that_had_not_begun(text, declared, ends, told):
    """November 3: "after the release" was called true already at 7:01, an hour before it (independent check)."""
    watch = written(text, declared=declared, ends=ends)
    held = bundle(latest=state(edition(TUES, "PREMARKET", dict(GLD=-0.6)), [watch]))
    for name, value in (("OPEN_1M", -0.5), ("OPEN_30M", -0.6), ("HOURLY_1100", 1.1), ("CLOSE_1M", 1.0)):
        packet = edition(TUES, name, dict(GLD=value))
        settled(packet, held)
        held = bundle(latest=state(packet))
    item, = packet["continuity"]["watch_outcomes"]["today"]
    assert item["reader"] == dict(label="Confirmation met", text=f"“{text}”. At {told}.")


def test_a_word_of_staying_without_a_time_says_that_the_way_was_not_checked():
    """December 9: "stay ahead", and at 12:02 one of them was behind."""
    for first, label, way in ((-0.9, "True when written, and at the close", "between"),
                              (-0.1, "Confirmation met", "before")):
        found, _, line = closing("GLD stays lower", "", dict(GLD=-0.9), first=dict(GLD=first))
        assert found == "met" and line["label"] == label
        assert line["text"].startswith(f"“GLD stays lower”; the time {way} was not checked. ")
    for text in ("GLD closes lower", "GLD stays lower at the close"):  # they ask about the close alone
        assert "not checked" not in closing(text, "", dict(GLD=-0.9), first=dict(GLD=-0.9))[2]["text"]


def test_a_change_that_was_there_already_says_so():
    _, found, line = closing("GLD closes higher", "GLD closes lower", dict(GLD=-0.9), first=dict(GLD=-1.0))
    assert found == "met" and line == dict(label="“Changes it” met", text=(
        "“GLD closes lower”, true already when written. At 7:02 AM, when written: GLD −1.00%. "
        "At the close: GLD −0.90%."))


def test_a_change_that_was_there_already_says_so_beside_a_confirmation_that_failed():
    held = bundle(latest=state(edition(TUES, "PREMARKET", dict(SPY=-1.0)), [
        written("GLD opens higher", "SPY stays lower", "OPENING_HOUR", ends="10:30")]))
    for name, prints in (("OPEN_1M", dict(GLD=-0.9, SPY=-1.1)), ("OPEN_30M", dict(GLD=-0.9, SPY=-1.2)),
                         ("HOURLY_1100", dict(GLD=-0.8, SPY=-1.5))):
        packet = edition(TUES, name, prints)
        settled(packet, held)
        held = bundle(latest=state(packet))
    item, = packet["continuity"]["watch_outcomes"]["today"]
    assert item["reader"] == dict(label="Confirmation not met", text=(
        f"“GLD opens higher”. Changes it: “SPY stays lower”, true {HOUR}, true already when written. "
        "At 7:02 AM, when written: SPY −1.00%. GLD −0.90% at the open. At 8:01 AM: SPY −1.20%. "
        "At 8:59 AM: SPY −1.50%."))


def test_an_opening_is_not_true_before_the_open():
    watch = written("GLD opens lower", "", declared="NEXT_BRIEF", ends="10:00")
    held = bundle(latest=state(edition(TUES, "PREMARKET", dict(GLD=-0.8)), [watch]))
    for name in ("OPEN_1M", "OPEN_30M"):
        packet = edition(TUES, name, dict(GLD=-0.6))
        settled(packet, held)
        held = bundle(latest=state(packet))
    item, = packet["continuity"]["watch_outcomes"]["today"]
    assert item["reader"]["label"] == "Confirmation met"


def test_the_label_names_the_moment_that_stands_for_the_horizon():
    watch = written("QQQ stays higher at the opening-structure update", declared="NEXT_BRIEF", ends="10:00")
    held = bundle(latest=state(edition(TUES, "PREMARKET", dict(QQQ=1.0)), [watch]))
    item, = settled(edition(TUES, "OPEN_30M", dict(QQQ=0.9)), held)["today"]
    assert item["reader"] == dict(label="True when written, and at 8:01 AM", text=(
        "“QQQ stays higher at the opening-structure update”. At 7:02 AM, when written: QQQ +1.00%. "
        "At 8:01 AM: QQQ +0.90%."))
    watch = written("GLD stays lower", declared="OPENING_HOUR", ends="10:30")
    opening = edition(TUES, "OPEN_30M", dict(GLD=-2.0))
    outcomes.attach(opening, bundle(latest=state(edition(TUES, "PREMARKET", dict(GLD=-1.0)), [watch])))
    item, = settled(edition(TUES, "HOURLY_1100", dict(GLD=-3.0)), bundle(latest=state(opening)))["today"]
    assert item["confirmation"]["state"] == "evidence_missing" and item["reader"] == dict(
        label=f"True when written, and {HOUR}", text="“GLD stays lower”; the time between was not checked. "
                                                     "At 7:02 AM, when written: GLD −1.00%. "
                                                     "At 8:01 AM: GLD −2.00%. At 8:59 AM: GLD −3.00%.")


def test_the_morning_after_says_what_the_close_said():
    for item in session_of("GLD closes lower", *(dict(GLD=value) for value in (-1.1, -0.7, -0.5, -1.0)),
                           first=dict(GLD=-0.9)):
        assert item["reader"]["label"] == "True when written, and at the close" and "earlier" not in item
