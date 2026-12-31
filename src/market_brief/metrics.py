"""Small deterministic price-return context; never a trading classifier. The Treasury curve's spreads and the
reader's name for its latest move are derived with it, in `curve.py`."""

from datetime import timedelta
from statistics import fmean

import exchange_calendars as xcals

from .curve import derive_curve
from .evidence import ALL_EXCHANGES, SECTOR_FLOOR, finite, timestamp
from .rates import derive_rates

DEFAULT_MAGNITUDE_THRESHOLDS = {
    "%": {"SMALL": 0.25, "NOTABLE": 1.0},
    "bp": {"SMALL": 3.0, "NOTABLE": 10.0},
    "pp": {"SMALL": 0.25, "NOTABLE": 1.0},
}


def magnitude(value, unit, thresholds=None):
    limits = (thresholds or DEFAULT_MAGNITUDE_THRESHOLDS).get(unit)
    if limits is None or not finite(value):
        return "NEUTRAL"
    absolute = abs(value)
    if absolute < limits["SMALL"]:
        return "SMALL"
    if absolute < limits["NOTABLE"]:
        return "NOTABLE"
    return "LARGE"


def annotate_magnitude(packet, thresholds=None):
    for field in ("observations", "derived"):
        for row in packet[field]:
            row["magnitude"] = magnitude(row.get("value"), row.get("unit"), thresholds)
    return packet


def return_pct(current, baseline):
    if not finite(current) or not finite(baseline) or baseline <= 0:
        raise ValueError("invalid price baseline")
    return 100 * (current / baseline - 1)


def yield_bps(current, baseline):
    if not finite(current) or not finite(baseline):
        raise ValueError("invalid yield")
    return (current - baseline) * 100


def dma_distance(close, average):
    """`100 × (last completed close / SMA50 − 1)`; a current print is never mixed into it."""
    if not finite(close) or not finite(average) or average <= 0:
        raise ValueError("invalid average baseline")
    return 100 * (close / average - 1)


def rank_by_spread(rows, order, counted=None):
    """Strongest to weakest by the labeled twenty-session spread; missing last; stable ties. `counted` gives the
    values that decide instead, by row id, when payouts are counted (`payouts.ranking`)."""
    counted = counted or {}
    present = [row for row in rows if row.get("relative") and row["relative"].get("value") is not None]
    missing = [row for row in rows if row not in present]
    present.sort(key=lambda row: (-counted.get(row["relative"].get("id"), row["relative"]["value"]),
                                order.index(row["symbol"])))
    missing.sort(key=lambda row: order.index(row["symbol"]))
    return present + missing


def history_metrics(closes):
    if not closes or any(not finite(c) or c <= 0 for c in closes):
        raise ValueError("history contains invalid close")
    returns = [return_pct(c, p) for p, c in zip(closes, closes[1:])]
    cross = None
    if len(closes) >= 51:
        previous = closes[-2] - fmean(closes[-51:-1])
        current = closes[-1] - fmean(closes[-50:])
        if previous * current < 0:
            cross = "UP" if current > 0 else "DOWN"
    return dict(daily_returns=returns[-5:],
                return_20=return_pct(closes[-1], closes[-21]) if len(closes) >= 21 else None,
                sma_50=fmean(closes[-50:]) if len(closes) >= 50 else None, cross_50=cross)


def derive(packet, universe, thresholds=None):
    packet["derived"], packet["attention"], packet["history_errors"] = [], [], []
    packet["lookback"] = {}
    histories = {}
    seen = set()
    cal = xcals.get_calendar("XNYS")
    now = timestamp(packet["run"]["target_time"])
    session = packet["run"]["session"]
    accepted_last = {session["previous_session"]}
    lagged_session = None
    if session.get("trading_day") and session["previous_session"] == session["date"]:
        # The session completed today; the provider may not have published its daily
        # bar yet. Admit history through exactly the prior session, and only today.
        lagged_session = cal.previous_session(session["date"]).date().isoformat()
        accepted_last.add(lagged_session)
    for h in packet["history"]:
        sym = h["symbol"]
        try:
            if sym in seen or sym not in universe["benchmarks"]:
                raise ValueError("duplicate or out-of-universe symbol")
            seen.add(sym)
            if h["session"] != "regular_close" or h["adjustment"] != "split":
                raise ValueError("unsupported session or adjustment basis")
            dates, closes = h["dates"], h["closes"]
            if not 2 <= len(closes) <= 65 or len(dates) != len(closes):
                raise ValueError("history must contain two to sixty-five aligned closes")
            if dates[-1] not in accepted_last:
                raise ValueError("history is not through the last completed exchange session")
            if lagged_session and dates[-1] == lagged_session:
                packet["history_lag"] = dict(completed_session=session["date"],
                                             history_through=lagged_session)
            expected = [s.date().isoformat() for s in cal.sessions_in_range(dates[0], dates[-1])]
            if dates != expected:
                raise ValueError("history dates duplicate, unsorted, or missing sessions")
            retrieved = timestamp(h["retrieved_at"])
            if (retrieved > now + timedelta(minutes=5)
                    or retrieved < cal.session_close(dates[-1]).to_pydatetime()):
                raise ValueError("history retrieval clock inconsistent")
            m = history_metrics(closes)
            histories[sym] = (h, m)
            packet["lookback"][sym] = dict(sessions=len(closes),
                r20="available" if len(closes) >= 21 else "n/a",
                sma50="available" if len(closes) >= 50 else "n/a")
        except (ValueError, TypeError, KeyError) as exc:
            packet["history_errors"].append(f"{sym}: invalid/incomplete historical context ({exc})")
    def add(sym, suffix, metric, value, unit, baseline, h, inputs=None):
        # Closes of all US exchanges are another basis than IEX's own: in the row's words and in its identity.
        official = h.get("feed") == ALL_EXCHANGES
        baseline += ", closes of all US exchanges" if official else ""
        row = dict(id=f"{sym}-{suffix}", topic=sym, metric=metric, value=round(value, 6),
                   unit=unit, baseline=baseline, observed_at=h["dates"][-1],
                   retrieved_at=h["retrieved_at"], source_id=h["source_id"],
                   frequency="daily", status="BACKGROUND", reason="", formula_version="v0",
                   input_ids=inputs or [h["id"]], adjustment=h["adjustment"],
                   freshness="PRIOR_CLOSE", expected_freshness="PRIOR_CLOSE",
                   magnitude=magnitude(value, unit, thresholds),
                   **(dict(close_feed=ALL_EXCHANGES) if official else {}))
        packet["derived"].append(row)
        return row["id"]
    for sym, (h, m) in histories.items():
        add(sym, "daily", "daily return", m["daily_returns"][-1], "%",
            "prior regular close / price return", h)
        if m["return_20"] is not None:
            add(sym, "r20", "twenty-session return", m["return_20"], "%",
                "twenty completed sessions / price return", h)
        if m["sma_50"] is not None:
            avg_id = add(sym, "sma50", "fifty-session average", m["sma_50"], "USD",
                         "fifty completed regular closes", h)
            # Reader-facing distance, from the same admitted history and adjustment as the average.
            add(sym, "dma50", "distance from 50DMA", dma_distance(h["closes"][-1], m["sma_50"]), "%",
                "last completed close versus fifty-session average", h)
            if m["cross_50"]:
                close_id = add(sym, "close", "regular close", h["closes"][-1], "USD",
                               "last completed session", h)
                packet["attention"].append(dict(id=f"attention-{sym}-cross", symbol=sym,
                    reason=f"Daily close crossed {m['cross_50'].lower()} through its moving average",
                    evidence_ids=[avg_id, close_id], horizon="daily", date=h["dates"][-1]))
        benchmark = universe["benchmarks"][sym]
        if benchmark in histories and m["return_20"] is not None:
            bh, bm = histories[benchmark]
            if (bm["return_20"] is not None and h["dates"][-21:] == bh["dates"][-21:]
                    and h["source_id"] == bh["source_id"]):
                spread = m["return_20"] - bm["return_20"]
                ident = add(sym, "spread20", f"relative to {benchmark}", spread, "pp",
                            f"twenty-session price return minus {benchmark}", h,
                            [h["id"], bh["id"]])
                if abs(spread) >= 3:
                    packet["attention"].append(dict(id=f"attention-{sym}-spread", symbol=sym,
                        reason=f"Material twenty-session return spread versus {benchmark}",
                    evidence_ids=[ident], horizon="daily", date=h["dates"][-1]))
    sectors = set(universe.get("groups", {}).get("SECTORS", []))
    sector_rows = [r for r in packet["derived"] if r["topic"] in sectors
                   and r["metric"] == "relative to SPY"]
    sector_rows.sort(key=lambda row: row["value"], reverse=True)
    if len(sector_rows) < SECTOR_FLOOR:
        sector_rows = []  # the best and weakest of a few are not the leaders and laggards of the market
    packet["sector_leadership"] = dict(top=sector_rows[:3], bottom=list(reversed(sector_rows[-3:])))
    derive_curve(packet, thresholds)
    derive_rates(packet, (thresholds or DEFAULT_MAGNITUDE_THRESHOLDS)["bp"]["SMALL"])
    for row in packet["derived"]:
        if "magnitude" not in row:
            row["magnitude"] = magnitude(row.get("value"), row.get("unit"), thresholds)
    return packet
