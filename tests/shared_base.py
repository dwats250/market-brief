"""Invented packets and tables for the shared base (`own_prints`, `yardstick`, `payout_guard`, `halves`). No price or
print here was ever quoted anywhere."""
import json
from datetime import timedelta

import exchange_calendars as xcals

from market_brief import ex_dates, payouts
from market_brief.evidence import timestamp
from market_brief.halves import EIGHT, THREE
from market_brief.schedule import checkpoint_session

CAL = xcals.get_calendar("XNYS")
FUNDS = ("SPY", *EIGHT, *THREE)
KNOWN = "2026-12-22T02:00:00+00:00"
LATER = "2026-12-23T00:00:00+00:00"  # after every table was made: a study with hindsight


def back(day, count):
    """The `count` sessions ending on `day`."""
    return [s.date().isoformat() for s in CAL.sessions_window(day, -count)]


def before(day):
    return CAL.previous_session(day).date().isoformat()


def clock_of(day, clock):
    return timestamp(checkpoint_session(timestamp(f"{day}T17:00:00+00:00"), clock)["scheduled_at"])


def history(day, closes=None, count=65):
    """Closes for the sessions before `day`: flat at 100, or `{symbol: list}` for the last of them."""
    dates, rows = back(before(day), count), []
    for symbol in dict.fromkeys((*FUNDS, *(closes or {}))):
        own = list((closes or {}).get(symbol, []))
        rows.append(dict(symbol=symbol, dates=dates, closes=[100.0] * (count - len(own)) + own, adjustment="split"))
    return rows


def packet(day, prints, clock="OPEN_30M", late=2, aged=0, closes=None, **run):
    """One edition: `prints` in percent, collected `late` minutes after its clock from trades `aged` minutes older."""
    at = clock_of(day, clock) + timedelta(minutes=late)
    seen, name = (at - timedelta(minutes=aged)).isoformat(), f"{day}-{clock}-{late}"
    rows = [dict(id=f"{s}-intraday", topic=s, metric="premarket return", value=value, unit="%", frequency="intraday",
                 observed_at=seen, status="AVAILABLE",
                 reason=f"feed=IEX; latest trade timestamp; prior close {before(day)} regular session")
            for s, value in prints.items()]
    return dict(run=dict(mode="LIVE", checkpoint=clock, target_time=at.isoformat(), run_id=name,
                         collection_completed_at=(at + timedelta(seconds=5)).isoformat(),
                         session=dict(date=day, trading_day=True, previous_session=before(day))) | run,
                observations=rows, derived=[], history=history(day, closes))


def official(pack):
    """The same packet with its closes from all US exchanges, marked as `collect` marks them."""
    return dict(pack, observations=[dict(row, close_feed="sip") for row in pack["observations"]],
                history=[dict(row, feed="sip") for row in pack["history"]])


def tables(folder, monkeypatch, amounts=None, dates=None, covered=("2026-08-20", "2026-12-31"), known=KNOWN):
    """The two payout tables with invented amounts: `{(fund, ex-date): dollars}` and `{(fund, ex-date): status}`. Every
    amount has its date in the date table too, as in the real ones."""
    amounts = {("SPY", "2026-12-18"): "0.400000"} | {(s, "2026-12-21"): "1.000000" for s in (*EIGHT, *THREE)} \
        if amounts is None else amounts
    dates = {key: "scheduled" for key in amounts} | (dates or {})
    source = dict(kind="issuer_per_share", issuer="I", document="D", url="https://example.com", sha256="0" * 64,
                  retrieved_at="2026-12-17T00:00:00+00:00")
    (folder / "payouts.json").write_text(json.dumps(dict(
        schema=payouts.SCHEMA, funds=list(FUNDS), calendar={"from": "2026-09-22", "through": "2026-12-31"},
        sources=dict(s=source, n=source | dict(kind="issuer_fund_data")),
        records=[dict(symbol=s, ex_date=d, amount=value, known_at=known, source="s",
                      nav=dict(dollars="100", date=before(d), source="n")) for (s, d), value in amounts.items()])))
    (folder / "ex_dates.json").write_text(json.dumps(dict(
        schema=ex_dates.SCHEMA, sources=dict(i=dict(kind="issuer_schedule")),
        records=[dict(symbols=[s], ex_date=d, status=status, admitted_at=known, source="i")
                 for (s, d), status in dates.items()],
        covered=[{"symbols": list(FUNDS), "from": covered[0], "through": covered[1], "sources": ["i"],
                  "admitted_at": known}])))
    monkeypatch.setattr(payouts, "CONFIG", folder / "payouts.json")
    monkeypatch.setattr(ex_dates, "CONFIG", folder / "ex_dates.json")
