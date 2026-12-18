"""MI-FOUNDATION-02-R1 (Astra, "Clocks"): each response is stamped when it is received, never earlier.

`collect.alpaca_collect` stamped the daily history before asking for the bars, and gave every historical trade recovered
after the close the snapshot's time, although that trade was looked up afterwards (46 such trades in 16 runs; in run
50156749600 QQQ carries 21:02:16.257881Z, before its lookup). Here the provider's clock moves only when a response
arrives, so a stamp taken before a request is visibly earlier than its response.
"""

from datetime import datetime, timedelta, timezone

import market_brief.collect as collect
from market_brief import distribution_gate

CLOSE = datetime(2026, 12, 17, 21, 0, tzinfo=timezone.utc)
START = CLOSE + timedelta(seconds=65)


def iso(moment):
    return moment.isoformat().replace("+00:00", "Z")


class Clock(datetime):
    current = START

    @classmethod
    def now(cls, tz=None):
        return cls.current if tz else cls.current.replace(tzinfo=None)


def drive(monkeypatch, distributions=None):
    """SPY's snapshot trade is regular-session; QQQ's is after hours, so QQQ is looked up. Each response arrives one
    second after the one before it: bars START+1s, snapshot +2s, QQQ lookup +3s, corporate actions +4s."""
    bars = [{"t": f"2026-12-{d}T05:00:00Z", "c": 100.0} for d in (14, 15, 16)]
    received = {}

    def fake(path, params, *args):
        Clock.current += timedelta(seconds=1)
        received[path] = Clock.current
        if path == "/v2/stocks/bars":
            return {"bars": {"SPY": bars, "QQQ": bars}}
        if path == "/v2/stocks/snapshots":
            return {s: {"latestTrade": {"t": iso(t), "p": 101.0}, "prevDailyBar": bars[-1]}
                    for s, t in (("SPY", CLOSE - timedelta(seconds=1)), ("QQQ", CLOSE + timedelta(seconds=30)))}
        if path == "/v1/corporate-actions":
            return distributions
        return {"symbol": "QQQ", "trades": [{"t": iso(CLOSE - timedelta(seconds=2)), "p": 102.0}]}

    Clock.current = START
    monkeypatch.setattr(collect, "datetime", Clock)
    monkeypatch.setattr(collect, "_alpaca_request", fake)
    collect.DISTRIBUTION_ANSWER.clear()
    try:
        return collect.alpaca_collect(START, ("SPY", "QQQ"), "k", "s"), received
    finally:
        collect.DISTRIBUTION_ANSWER.clear()


def test_daily_history_is_stamped_when_the_bars_arrive(monkeypatch):
    result, received = drive(monkeypatch)
    bars_at = received["/v2/stocks/bars"].isoformat()
    assert {h["retrieved_at"] for h in result["history"]} == {bars_at}
    assert result["sources"][0]["retrieved_at"] == bars_at


def test_a_recovered_trade_is_stamped_by_its_own_lookup_and_the_source_by_its_last_input(monkeypatch):
    result, received = drive(monkeypatch)
    rows = {o["topic"]: o for o in result["observations"]}
    assert rows["SPY"]["retrieved_at"] == received["/v2/stocks/snapshots"].isoformat()
    lookup = received["/v2/stocks/QQQ/trades"]
    assert rows["QQQ"]["retrieved_at"] == lookup.isoformat()  # was the snapshot's earlier time
    assert result["sources"][1]["retrieved_at"] == lookup.isoformat()
    for row in rows.values():  # never stamped before the trade it carries
        assert collect.timestamp(row["observed_at"]) <= collect.timestamp(row["retrieved_at"])


def test_an_adjusted_print_is_stamped_no_earlier_than_the_distribution_answer(monkeypatch):
    answer = {"corporate_actions": {"cash_dividends": [dict(id="cd-spy", symbol="SPY", ex_date="2026-12-17",
                                                            process_date="2027-01-29", payable_date="2027-01-29",
                                                            rate=1.0)]}, "next_page_token": None}
    record = dict(symbol="SPY", ex_date="2026-12-17", payable_date="2027-01-29", currency="USD", total=1.0,
                  components=dict(income=1.0, return_of_capital=0, capital_gain_short=0, capital_gain_long=0),
                  split=None, revision=1, supersedes=None, admitted_at="2026-12-17T12:00:00Z", synthetic=True,
                  source=dict(issuer="SYNTHETIC", document="SYNTHETIC", kind="issuer_per_share",
                              retrieved_at="2026-12-17T12:00:00Z", sha256="0" * 64))
    monkeypatch.setattr(distribution_gate, "load_records", lambda *a, **k: [dict(record)])
    monkeypatch.setattr(collect.experiments, "analysis_enabled", lambda name: name == "distribution_adjusted_prints")
    result, received = drive(monkeypatch, answer)
    rows = {o["topic"]: o for o in result["observations"]}
    actions = received["/v1/corporate-actions"].isoformat()
    assert rows["SPY"]["adjustment"] == "split_dividend" and rows["SPY"]["retrieved_at"] == actions
    assert rows["QQQ"]["retrieved_at"] == received["/v2/stocks/QQQ/trades"].isoformat()  # price only: its own lookup
    assert result["sources"][1]["retrieved_at"] == actions
