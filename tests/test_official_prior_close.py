"""The close a move is measured from is the one all US exchanges report, not IEX's own last trade (MI-CHRISTMAS-04).

Fault (2026-11-20 to 12-01, and in small on every day): daily bars were asked for with `feed=iex`, so the "previous
regular close" was the last trade on one small exchange before 4:00 PM and never the closing auction. Switch:
`analysis.official_prior_close`, off. All prices here are invented."""

import json
from datetime import datetime, timedelta, timezone

import pandas as pd
import pytest
import test_beneath  # its invented run

from market_brief import (
    analysis_depth,
    beneath,
    collect,
    continuity,
    distribution_gate,
    editorial,
    evidence,
    experiments,
    memory,
    metrics,
    observation_contract,
    render,
    state,
)
from market_brief.collect import SourceError, alpaca_collect
from market_brief.schedule import prior_session_date

NOW = datetime(2026, 12, 1, 15, 2, tzinfo=timezone.utc)  # Tue 10:02 ET; the prior session is Mon Nov 30
DAYS = ("2026-11-25", "2026-11-27", "2026-11-30")
IEX = {"SPY": (100.0, 101.0, 100.0), "QQQ": (200.0, 202.0, 204.0)}
SIP = {"SPY": (100.0, 101.0, 100.4), "QQQ": (200.0, 202.0, 204.1)}  # SPY's auction 0.40% above IEX's last trade


def bars(table, days=DAYS):
    return {"bars": {s: [{"t": f"{d}T05:00:00Z", "o": c, "h": c, "l": c, "c": c} for d, c in zip(days, closes)]
                     for s, closes in table.items()}, "next_page_token": None}


def snapshot(symbol, price):
    return {"latestTrade": {"t": "2026-12-01T15:01:50Z", "p": price},
            "dailyBar": {"t": "2026-12-01T05:00:00Z", "c": price},
            "prevDailyBar": {"t": "2026-11-30T05:00:00Z", "c": IEX[symbol][-1]}}


@pytest.fixture
def run(monkeypatch, tmp_path):
    def go(on, sip=SIP, price=None):
        config = tmp_path / "experiments.json"
        config.write_text(json.dumps({"flags": {}, "analysis": {"official_prior_close": on}}))
        monkeypatch.setattr(experiments, "CONFIG", config)
        asked = []

        def fake(path, params, deadline, key_id, secret_key):
            asked.append((path, dict(params)))
            if path.endswith("snapshots"):
                return {s: snapshot(s, (price or {"SPY": 101.0, "QQQ": 205.0})[s]) for s in IEX}
            if params["feed"] == "sip":
                if isinstance(sip, Exception):
                    raise sip
                return bars(sip) if isinstance(sip, dict) and "bars" not in sip else sip
            return bars(IEX)

        class Clock(datetime):
            @classmethod
            def now(cls, tz=None):
                return NOW + timedelta(seconds=4)
        monkeypatch.setattr(collect, "_alpaca_request", fake)
        monkeypatch.setattr(collect, "datetime", Clock)
        found = alpaca_collect(NOW, ("SPY", "QQQ"), "id", "secret")
        return found, asked, {row["topic"]: row for row in found["observations"]}, found["sources"][0]
    return go


def test_the_switch_is_known_and_off():
    assert "official_prior_close" in experiments.ANALYSIS_FLAGS
    assert json.loads(experiments.CONFIG.read_text())["analysis"]["official_prior_close"] is False


def test_off_the_request_and_the_rows_are_as_before(run):
    found, asked, rows, daily = run(False)
    assert [(path, params["feed"]) for path, params in asked] == [("/v2/stocks/bars", "iex"),
                                                                  ("/v2/stocks/snapshots", "iex")]
    assert asked[0][1]["end"] == "2026-12-01"
    assert round(rows["SPY"]["value"], 6) == 1.0 and rows["SPY"]["baseline"] == collect.PRICE_ONLY
    assert daily["feed"] == "IEX" and daily["name"].endswith("IEX feed") and "feed" not in found["history"][0]


def test_on_a_move_is_measured_from_the_close_of_all_exchanges(run):
    found, asked, rows, daily = run(True)
    assert [(path, params["feed"]) for path, params in asked] == [("/v2/stocks/bars", "sip"),
                                                                  ("/v2/stocks/snapshots", "iex")]
    assert rows["SPY"]["value"] == pytest.approx(100 * (101.0 / 100.4 - 1))
    # The print is still an IEX trade, and says so; the close it is measured from is another basis.
    assert rows["SPY"]["reason"].startswith("feed=IEX") and "all US exchanges" in rows["SPY"]["reason"]
    assert rows["SPY"]["baseline"] == collect.PRICE_OFFICIAL != collect.PRICE_ONLY
    assert daily["feed"] == "SIP" and "all US exchanges" in daily["name"] and daily["status"] == "AVAILABLE"
    assert found["sources"][1]["feed"] == "IEX"


def test_the_request_ends_before_the_providers_fifteen_minutes(run):
    _, asked, _, _ = run(True)
    end = datetime.fromisoformat(asked[0][1]["end"].replace("Z", "+00:00"))
    assert end == NOW - timedelta(minutes=16) and asked[0][1]["adjustment"] == "split"


def test_a_print_is_kept_where_the_two_closes_differ_by_more_than_a_thousandth(run):
    """The old cross-check compares the snapshot's IEX bar with the history: on Nov 30 it would have cost SPY, Apple,
    Amazon and others their print the next day."""
    _, _, rows, _ = run(True)
    assert set(rows) == {"SPY", "QQQ"}


def test_a_different_share_basis_is_still_refused(run):
    _, _, rows, _ = run(True, sip={"SPY": (50.0, 50.5, 50.2), "QQQ": SIP["QQQ"]})
    assert set(rows) == {"QQQ"}
    _, _, rows, _ = run(True, sip={"SPY": (98.0, 99.0, 98.4), "QQQ": SIP["QQQ"]})
    assert set(rows) == {"QQQ"}


@pytest.mark.parametrize("sip", [
    SourceError("Alpaca HTTP 403"), {"bars": {}}, {"bars": None}, {"message": "no"}, {"bars": {"SPY": 5, "QQQ": 5}},
    bars(SIP, ("2026-11-24", "2026-11-25", "2026-11-27")),                              # not yet through the session
    {"bars": {"SPY": bars(SIP)["bars"]["SPY"]}},                                        # one symbol short
    dict(bars(SIP), next_page_token="more"),
])
def test_a_refused_or_short_answer_falls_back_in_the_open_for_every_symbol(run, sip):
    found, asked, rows, daily = run(True, sip=sip)
    assert [params["feed"] for path, params in asked if path.endswith("bars")] == ["sip", "iex"]
    assert round(rows["SPY"]["value"], 6) == 1.0 and {row["baseline"] for row in rows.values()} == {collect.PRICE_ONLY}
    assert daily["status"] == "DEGRADED" and daily["feed"] == "IEX" and "IEX's own last trades" in daily["reason"]
    assert all("feed" not in row for row in found["history"])


def test_both_requests_failing_reads_unavailable(run, monkeypatch):
    run(True)

    def dead(path, params, deadline, key_id, secret_key):
        raise SourceError("Alpaca HTTP 401")
    monkeypatch.setattr(collect, "_alpaca_request", dead)
    found = alpaca_collect(NOW, ("SPY", "QQQ"), "id", "secret")
    assert found["sources"][0]["status"] == "UNAVAILABLE" and not found["history"]


def test_the_two_bases_are_never_compared_as_one_measurement(run):
    _, _, on, _ = run(True)
    _, _, off, _ = run(False)
    keys = [evidence.metric_identity(rows["SPY"])["key"] for rows in (on, off)]
    assert keys[0] != keys[1]


def test_the_extra_funds_use_the_same_closes(run, monkeypatch):
    monkeypatch.setattr(beneath, "HELD", {})
    run(True)
    row = bars(SIP)["bars"]["SPY"]
    beneath.HELD.update(now=NOW, extra=("SPY",), bars={"SPY": row}, retrieved=NOW + timedelta(seconds=4), feed="sip",
                        snapshots={"SPY": snapshot("SPY", 101.0)}, snapped=NOW + timedelta(seconds=4))
    packet = dict(run=dict(session=dict(close="2026-12-01T21:00:00+00:00")))
    prints, _, _ = beneath._held_rows(packet, "OPEN_30M", NOW)
    assert prints["SPY"]["value"] == pytest.approx(100 * (101.0 / 100.4 - 1))


def test_prior_session_is_the_day_the_answer_must_reach():
    assert prior_session_date(NOW) == DAYS[-1]


# --- Review of 2026-12-23: rows of the two feeds are never one measurement --------------------------------------------
# Their daily rows shared the key `split/regular_close`, and prints less a payout shared `split_dividend/regular_close`:
# turned on between two sessions, or refused on one, the move from one feed's close to the other's read as a change.

UNIVERSE = json.loads((evidence.ROOT / "config/universe.json").read_text())
SESSIONS = [day.date().isoformat() for day in pd.bdate_range("2026-08-24", "2026-11-30")
            if day.date().isoformat() not in ("2026-09-07", "2026-11-26")]
PAID = dict(removed=2.0, verified=True, record=dict(schema=distribution_gate.CHECK_SCHEMA),
            components=dict(income=2.0, return_of_capital=0, capital_gain_short=0, capital_gain_long=0))


def page(feed, through="2026-11-30", at=None, price=101.0, paid=(), auction=0.4, symbols=("SPY", "QQQ")):
    """One run's packet, its rows admitted, derived and named by the product: IEX's closes, or for `sip` the same with
    `auction` dollars more in the last one."""
    at = at or datetime.fromisoformat(f"{through}T15:02:00+00:00") + timedelta(days=1)
    days = [day for day in SESSIONS if day <= through][-65:]
    closes = [100 + SESSIONS.index(day) ** 2 % 11 * 0.1 for day in days]
    held = {s: [{"t": f"{d}T05:00:00Z", "c": c + (auction if feed and d == days[-1] else 0)}
                for d, c in zip(days, closes)] for s in symbols}
    histories = collect._alpaca_history({"bars": held}, at, at, "alpaca-daily", feed)
    snaps = {s: {"latestTrade": {"t": (at - timedelta(seconds=10)).strftime("%Y-%m-%dT%H:%M:%SZ"), "p": price},
                 "prevDailyBar": {"t": f"{days[-1]}T05:00:00Z", "c": closes[-1]}} for s in symbols}
    rows = collect._alpaca_intraday(snaps, histories, at, at, "alpaca-iex", {}, prior_session=days[-1],
                                    adjustments={s: PAID for s in paid})
    sources = [collect.source(ident, ident, "prices", "https://example.com/" + ident, at, "AVAILABLE")
               for ident in ("alpaca-daily", "alpaca-iex")]
    raw = dict(mode="LIVE", sources=sources, observations=rows, history=histories, events=[], context_items=[])
    packet = evidence.normalize_packet(raw, at + timedelta(seconds=5), "LIVE", "OPEN_30M")
    metrics.derive(packet, UNIVERSE)
    assert not packet["history_errors"]
    return evidence.annotate_identity(packet)


def compared(before, now):
    rows = {row["id"]: dict(row, run_id="earlier") for row in [*before["observations"], *before["derived"]]}
    return {row["prior_ref"].split(":")[1]: row for row in continuity.compare_anchor("previous_close", rows, now)}


DAILY = {f"SPY-{name}" for name in ("daily", "r20", "sma50", "dma50")} | {"QQQ-spread20"}


@pytest.mark.parametrize("before, now", [(None, "sip"), ("sip", None)])
def test_daily_rows_of_two_feeds_are_never_a_change(before, now):
    """The switch goes on between two sessions, and the reverse: one later day's request is refused."""
    found = compared(page(before, "2026-11-27"), page(now))
    assert DAILY <= set(found)
    assert {found[ref]["status"] for ref in DAILY} == {"unavailable"}
    assert all(row["delta"] is None for row in found.values())


@pytest.mark.parametrize("feed", [None, "sip"])
def test_daily_rows_of_one_feed_are_still_compared(feed):
    found = compared(page(feed, "2026-11-27"), page(feed))
    assert {found[ref]["status"] for ref in ("SPY-dma50", "SPY-sma50", "SPY-daily")} == {"changed"}


@pytest.mark.parametrize("first, second", [("sip", None), (None, "sip")])
def test_prints_less_a_payout_of_two_feeds_are_never_a_change(first, second):
    """10:02 on all exchanges, 11:01 refused: the same price is no move."""
    ten, eleven = page(first, paid=("SPY",)), page(second, at=NOW + timedelta(minutes=59), paid=("SPY",))
    held = {row["topic"]: row for row in ten["observations"]}
    assert held["SPY"]["status"] == "AVAILABLE" and held["SPY"]["adjustment"] == "split_dividend"
    found = compared(ten, eleven)["SPY-intraday"]
    assert (found["status"], found["delta"]) == ("unavailable", None)


@pytest.mark.parametrize("feed", [None, "sip"])
def test_prints_less_a_payout_of_one_feed_are_still_compared(feed):
    later = page(feed, at=NOW + timedelta(minutes=59), price=101.5, paid=("SPY",))
    assert compared(page(feed, paid=("SPY",)), later)["SPY-intraday"]["status"] == "changed"


def test_iex_rows_keep_their_names_their_words_and_no_mark():
    """Off, and on every run already kept, nothing about a row is new."""
    packet = page(None, paid=("QQQ",))
    rows = {row["id"]: row for row in [*packet["observations"], *packet["derived"]]}
    assert rows["SPY-dma50"]["identity"]["key"] == "SPY|distance from 50DMA|50s|-|split/regular_close"
    assert rows["QQQ-intraday"]["identity"]["key"] == "QQQ|premarket return|intraday|-|split_dividend/regular_close"
    assert rows["SPY-daily"]["baseline"] == "prior regular close / price return"
    assert not any("close_feed" in row for row in rows.values()) and "feed" not in packet["history"][0]


def test_every_other_comparison_of_a_daily_row_sees_the_two_feeds():
    """The page's "since the analysis" line, the depth tables and the observation contract compare by a row's words."""
    old, new = page(None, "2026-11-27"), page("sip")
    then, now = ({row["id"]: row for row in packet["derived"]} for packet in (old, new))
    assert "all US exchanges" in now["SPY-daily"]["baseline"]
    line = render.since_analysis(["SPY-daily"], then, now)
    assert not line["rows"] and line["gaps"][0]["reason"] == "this page measures it on a different basis"
    session = new["run"]["session"]
    assert analysis_depth._pair(then["SPY-daily"], now["SPY-daily"], session) == (None, "measured on a different basis")
    for ref in ("SPY-daily", "SPY-dma50", "SPY-sma50"):
        a, b = (observation_contract.price_basis(rows[ref]) for rows in (then, now))
        assert a == "alpaca_regular_close_split_adjusted" != b


def test_a_session_record_can_still_name_the_row_it_kept():
    for packet in (page(None), page("sip", paid=("SPY",))):
        for row in [*packet["observations"], *packet["derived"]]:
            assert evidence.metric_identity(memory._lineage(row)) == row["identity"]


@pytest.mark.parametrize("first, second", [("sip", None), (None, "sip")])
def test_a_shift_across_the_sectors_is_not_read_between_two_feeds(first, second):
    """`state`: the market now against the market at the analysis. With one feed the same prints are compared."""
    names = tuple(sorted(evidence.SECTOR_ETFS)) + ("SPY",)
    ten = state.snapshot(page(first, symbols=names, auction=0.9))
    packet = page(second, at=NOW + timedelta(minutes=70), symbols=names, auction=0.9)
    found = state.divergence(ten, state.snapshot(packet))
    assert found["status"] == "insufficient" and "different prior closes" in found["reason"]
    packet["continuity"] = dict(market_state=ten)
    assert editorial._breadth_part(packet) == ("breadth not comparable", [])
    same = page(first, at=NOW + timedelta(minutes=70), symbols=names, auction=0.9)
    assert state.divergence(ten, state.snapshot(same))["status"] == "quiet"


def test_an_opening_record_is_not_read_again_from_the_other_feed(monkeypatch):
    """`beneath`: "the index has since turned" needs both readings from one close."""
    test_beneath.switch(monkeypatch, *test_beneath.MEASURES)
    result, _, _ = test_beneath.collected(monkeypatch, on=True, moves=dict(SPY=-0.6, RSP=0.6))
    plain = beneath.resolve(test_beneath.packet(result), "OPEN_30M")
    monkeypatch.setitem(beneath.HELD, "feed", "sip")
    marked = beneath.resolve(test_beneath.packet(result), "OPEN_30M")
    assert "close_feed" not in plain["measures"] and marked["measures"]["close_feed"] == "sip"
    monkeypatch.setattr(experiments, "section",
                        lambda name, path=None: dict(from_session=test_beneath.DAY) if name == "beneath" else {})
    later = [dict(run, checkpoint="CLOSE_1M") for run in (plain, marked)]
    assert [[bool(beneath.desk(now, first)) for now in later] for first in (plain, marked)] == [
        [True, False], [False, True]]
