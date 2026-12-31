"""Too little data must not give a number: a close of the wrong session, a session missing from a window, a ranking of
a few funds. Every case here gave a figure before 30 December 2026. The Market Lab's own case was 23 December, when one
S&P 500 member of 503 gave "100% advancing" and a daily file without 22 December gave two-session changes."""

import copy
import json
from datetime import datetime, timedelta, timezone

import exchange_calendars as xcals
import pytest
from test_mi_conv_05_wp2_participation import GOOD, packet

from market_brief import beneath, glance, metrics, outcomes, participation
from market_brief.evidence import ROOT, SECTOR_ETFS

NOW = datetime(2026, 12, 23, 15, 2, 30, tzinfo=timezone.utc)
SESSION = dict(date="2026-12-23", open="2026-12-23T14:30:00+00:00", close="2026-12-23T21:00:00+00:00")


def sessions(last, count):
    return [day.date().isoformat() for day in xcals.get_calendar("XNYS").sessions_window(last, -count)]


def snapshot(price, bar_day, close):
    return {"latestTrade": {"t": (NOW - timedelta(seconds=20)).isoformat(), "p": price},
            "dailyBar": {"t": "2026-12-23T05:00:00Z", "c": price},
            "prevDailyBar": {"t": f"{bar_day}T05:00:00Z", "c": close}}


# --- the Global Equity Proxies line ---------------------------------------------------------------------------------

def test_a_close_two_sessions_back_is_not_the_previous_close():
    # 100 on the 21st, 97 on the 22nd, 97.3 now: up 0.31% today, and down 2.70% against the older close.
    good = {code: snapshot(97.3, "2026-12-22", 97.0) for code in glance.CODES}
    older = snapshot(97.3, "2026-12-21", 100.0)
    record = glance.resolve(NOW, SESSION, "OPEN_30M", lambda codes: {**good, "EWH": older}, lambda: NOW)
    assert record["markets"]["EWY"]["change_pct"] == 0.31
    assert record["markets"]["EWH"] == dict(
        change_pct=None, reason="the last close held is of 2026-12-21, not of the prior session, 2026-12-22")
    shown = {row["code"]: row for row in glance.view(record)["markets"]}
    assert shown["EWH"]["text"] == "—" and "2026-12-21" in shown["EWH"]["rank"]


# --- the sector ranking given to the analyst -------------------------------------------------------------------------

def ranked(funds):
    """`sector_leadership` when only `funds` have a history."""
    universe = json.loads((ROOT / "config/universe.json").read_text())
    days = sessions("2026-12-22", 60)
    rows = [dict(id=f"history-{symbol}", symbol=symbol, dates=days, adjustment="split", session="regular_close",
                 source_id="alpaca-daily", retrieved_at="2026-12-23T14:00:00+00:00",
                 closes=[100 + number * day / 60 for day in range(60)])
            for number, symbol in enumerate(["SPY", *sorted(funds)])]
    run = dict(session=dict(date="2026-12-23", previous_session="2026-12-22", trading_day=True),
               target_time="2026-12-23T15:01:00+00:00")
    found = dict(run=run, history=rows, observations=[])
    metrics.derive(found, universe)
    return {end: [row["topic"] for row in rows_] for end, rows_ in found["sector_leadership"].items()}


@pytest.mark.parametrize("count", [1, 3, 4, 8])
def test_a_few_sector_funds_are_not_ranked(count):
    assert ranked(sorted(SECTOR_ETFS)[:count]) == dict(top=[], bottom=[])


@pytest.mark.parametrize("count", [9, 11])
def test_nearly_all_sector_funds_are_ranked_and_none_is_at_both_ends(count):
    found = ranked(sorted(SECTOR_ETFS)[:count])
    assert len(found["top"]) == len(found["bottom"]) == 3 and not set(found["top"]) & set(found["bottom"])


# --- a session missing from a window ---------------------------------------------------------------------------------

def test_a_change_over_a_missing_session_is_no_daily_move():
    days, table = sessions("2026-12-22", 5), dict(payouts={"SPY": dict(never=True)})
    whole = beneath.moves("SPY", days, [100, 101, 91, 92, 93], table)
    assert list(whole) == days[1:]
    gone = beneath.moves("SPY", days[:2] + days[3:], [100, 101, 92, 93], table)
    assert gone == {days[1]: whole[days[1]], days[4]: whole[days[4]]}  # not 101 to 92 as one day's fall


def test_a_watch_is_not_settled_on_an_average_with_a_missing_session():
    days = sessions("2026-12-22", 60)
    closes = [100.0 + day for day in range(60)]
    run = dict(session=dict(date="2026-12-23", previous_session="2026-12-22"), target_time="2026-12-23T21:01:00+00:00")
    row = dict(id="SPY-intraday", topic="SPY", frequency="intraday", status="AVAILABLE", value=1.0, unit="%",
               observed_at="2026-12-23T20:59:00+00:00")

    def average(drop):
        kept = [(day, close) for day, close in zip(days, closes) if day not in drop]
        history = dict(symbol="SPY", dates=[day for day, _ in kept], closes=[close for _, close in kept])
        return outcomes._prints(dict(run=run, observations=[row], history=[history]))["SPY"].get("average")
    assert average(()) is not None
    assert average(days[-8:-5]) is None
    assert average(days[:3]) == average(())  # before the average's own sessions


# --- the Market Lab's digest -----------------------------------------------------------------------------------------

def test_a_digest_measured_from_an_older_close_is_not_measured():
    assert participation.section(GOOD, packet())["status"] == "measured"
    older = copy.deepcopy(GOOD)
    older["basis"]["baseline"] = older["basis"]["baseline"].replace("2026-12-07", "2026-12-04")
    assert older != GOOD
    view = participation.section(older, packet())
    assert view["status"] == "not_measured" and view["codes"] == ["E_BASELINE_DATE"] and not view["values"]
    assert view["reason"] == "Its changes are not measured from the prior session's close."
