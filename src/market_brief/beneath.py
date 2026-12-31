"""Beneath and beside the index: what a few extra funds and companies add to the page's own figures (`beneath.v2`).

Display only. Nothing here enters the evidence packet, continuity or the analyst's context; nothing here may fail a run.
The extra symbols ride on the run's own price requests (`collect.alpaca_collect`), are taken out of the answer before
anything else reads it, and wait in `HELD` until `resolve` measures them. The result is the run folder's own file,
`beneath.json`, which holds percentages and no price.

Four measures and one judge, each behind its own switch in `config/experiments.json`, all off:
- `beneath_prices`: the extra symbols are asked for, and each is measured against its own last 20 daily moves;
- `beneath_participation`: SPY against RSP, the equal-weight fund, and the desk's kept count of about 500 stocks;
- `beneath_contribution`: how many points of SPY's move ten companies account for. An ESTIMATE from the holdings SPY's
  trust filed with the SEC (`config/index_weights.json`), never mixed with a measured figure, refused when too old;
- `beneath_markets`: which markets moved unusually, each at its own clock, and the long-Treasury fund beside the dated
  Treasury curve. A fund's price is never called a yield, and nothing is called spreading;
- `beneath_records`: the rules of `docs/beneath-rules.md`, which decide whether any of it earns space. They were fixed
  before the replay; a change is a new version and a new replay, never an edit.

A payout lowers a fund's price whatever the market does. On a day it is due, possible or simply not known
(`config/beneath.json`), the fund is silent.
"""

import json
import math
import os
import time
from datetime import date, datetime, timedelta

import exchange_calendars as xcals

from . import experiments
from .evidence import ET, ROOT, USABLE, normalize_observation, timestamp

SCHEMA = "mb-beneath/1"
RULE = "beneath.v2"
RECORD_SCHEMA = "subject.v1"
FILE = "beneath.json"
CONFIG = ROOT / "config/beneath.json"
WEIGHTS = ROOT / "config/index_weights.json"
WEIGHTS_SCHEMA = "mb-index-weights/1"

EXTRAS = ("RSP", "IWM", "AVGO", "AMD", "MU", "TSLA", "TLT", "IEF", "HYG", "LQD", "USO", "UUP")
FUNDS = ("SPY", "RSP", "IWM", "TLT", "IEF", "HYG", "LQD", "USO", "UUP", "GLD", "SLV", "GDX")
UNPRINTED = ("AVGO", "AMD", "MU", "TSLA")  # large companies no table of the page prints
NAMES = {
    "SPY": "S&P 500 fund", "RSP": "Equal-weight fund", "IWM": "Small companies", "TLT": "Long Treasuries",
    "IEF": "7 to 10 year Treasuries", "HYG": "High-yield bonds", "LQD": "Investment-grade bonds", "USO": "Oil",
    "UUP": "US dollar", "GLD": "Gold", "SLV": "Silver", "GDX": "Gold miners", "NVDA": "Nvidia", "AAPL": "Apple",
    "MSFT": "Microsoft", "AMZN": "Amazon", "GOOG": "Alphabet", "META": "Meta", "AVGO": "Broadcom", "TSLA": "Tesla",
    "MU": "Micron", "AMD": "AMD"}

SESSIONS = 20      # completed daily moves an instrument is compared with
LINK_SESSIONS = 60  # and the sessions two of them are compared over
# The limits of `beneath.v1`, unchanged in v2 (docs/beneath-rules.md). Never edited: a change is a new version with its
# own replay.
INDEX_MOVED, QUIET_MOVE, GAP_SIZE, GAP_HIGH = 0.25, 0.50, 1.0, 2.0
MARKET_SIZE, COMPANY_SIZE, COMPANY_PULL = 2.0, 3.0, 0.10
CURVE_MOVED, CURVE_UNDONE, CURVE_SIZE = 3, 0.40, 1.0
COUNT_AGREES, LINKED = 0.10, 0.5
LEFT_OUT = {"P2": "left out after the replay: it misled as often as it held",
            "B2": "measured, not drawn: one case in the replay, a move of ordinary size"}
SAME_CLOCK = timedelta(minutes=5)  # prints are compared, or drawn in one figure, only when they are this close
FLAT, TURNED = 0.05, 0.10
SPLIT_ROOM = 0.05  # a filed weight and the same day's closes agree far closer; the smallest usual split is 1.25
CLOSE_LOOKUPS = ("RSP", "TLT", "USO", *UNPRINTED)  # what a rule can name, so what a closing page may have to follow
CLOSE_SECONDS = 8
FILING_DAYS = timedelta(days=7)  # a quarter can end on a weekend: its last session is at most this far back

HELD = {}  # one run is one process: the run's own wider price answers, with the page's symbols and the extra ones


# --- 1. Collection ---------------------------------------------------------------------------------------------------

def extras(symbols):
    """The symbols to add to a price request for `symbols`: none with the switch off, and never one already in it."""
    try:
        on = experiments.enabled("beneath_prices")
    except Exception:  # noqa: BLE001 - an optional measure never costs the prices
        return ()
    return tuple(s for s in EXTRAS if s not in symbols) if on else ()


def widened(params, symbols, extra):
    """The request for `symbols` and `extra` together. With the estimate on, daily bars reach back to the day of the
    weight filing, whose closes `contribution` needs; `split` takes the added days off the page's part again."""
    asked = dict(params, symbols=",".join((*symbols, *extra)))
    if "start" in params and experiments.enabled("beneath_contribution") and (weights := load_weights()):
        asked["start"] = min(params["start"], (date.fromisoformat(weights["as_of"]) - FILING_DAYS).isoformat())
    return asked


def split(answer, symbols, field=None, start=None):
    """`(the answer the page's own request would have had, every row of the wider one)`. An answer that is not whole, or
    that lacks any of the page's `symbols`, raises, and the caller then asks for those alone. The extra symbols may be
    absent or damaged: each is judged by itself in `_held_rows`."""
    rows = answer[field] if field else answer
    if not isinstance(rows, dict) or (field and answer.get("next_page_token")):
        raise ValueError("not one whole answer")
    own = {symbol: row for symbol, row in rows.items() if symbol in symbols}
    if start:
        own = {symbol: [bar for bar in row or () if not (isinstance(bar, dict) and str(bar.get("t"))[:10] < start)]
               for symbol, row in own.items()}
    if absent := [symbol for symbol in symbols if not own.get(symbol)]:
        raise ValueError(f"the wider answer lacks {', '.join(absent)}")
    return (dict(answer, **{field: own}) if field else own), rows


# --- 2. Measures -----------------------------------------------------------------------------------------------------

def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def load(path=None):
    """The payout calendar and the rules' stated history; a file that cannot be read gives none, so every fund is
    silent."""
    try:
        table = json.loads((path or CONFIG).read_text())
        if table["schema"] == "mb-beneath-config/1" and isinstance(table["payouts"], dict):
            return table
    except Exception:  # noqa: BLE001
        pass
    return dict(payouts={}, history={})


def payout(symbol, day, table):
    """Why `symbol` may not be read on `day` (ISO), or None when no payout is expected. Companies are read every day:
    their largest payout in two years was 0.30% of the price, far below the size a rule asks of them."""
    if symbol not in FUNDS and symbol not in table["payouts"]:
        return None
    fund = table["payouts"].get(symbol)
    if not isinstance(fund, dict):
        return "its payout dates are not held"
    if fund.get("never"):
        return None
    if status := fund.get("dates", {}).get(day):
        return {"scheduled": "it began trading without a payout today",
                "possible": "a payout is possible today"}.get(status, "a payout is listed for today")
    covered, window = fund.get("covered"), fund.get("window")
    if covered and covered[0] <= day <= covered[1]:
        return None
    # Once an issuer's dates have ended, the usual months say when a payout is likely, never that none falls on a day.
    # They are all there is for a fund no document names a date of (RSP, UUP), and for the days before the first held.
    source = (table.get("sources") or {}).get(fund.get("source")) or {}
    if window is None or (covered and day > covered[1] and source.get("kind") == "issuer_schedule"):
        return "its payout dates are not held for this day"
    if any(int(day[5:7]) in one["months"] and one["days"][0] <= int(day[8:]) <= one["days"][1]
           for one in (window if isinstance(window, list) else [window])):
        return "a payout may fall on this day and its date is not known"
    return None


def moves(symbol, dates, closes, table):
    """`{date: percent}` of the completed daily moves, without the days a payout lowered or may have lowered. A change
    from an older close than the session before's is no daily move, and is left out."""
    neighbours = _neighbours(dates)
    return {after: 100 * (new / old - 1) for before, after, old, new in zip(dates, dates[1:], closes, closes[1:])
            if (before, after) in neighbours and finite(old) and finite(new) and old
            and payout(symbol, after, table) is None}


def _neighbours(dates):
    """Every pair of successive exchange sessions within `dates`."""
    if not dates:
        return set()
    days = [day.date().isoformat() for day in xcals.get_calendar("XNYS").sessions_in_range(dates[0], dates[-1])]
    return set(zip(days, days[1:]))


def deviation(values):
    values = list(values)
    mean = sum(values) / len(values)
    return math.sqrt(sum((v - mean) ** 2 for v in values) / (len(values) - 1))


def instrument(symbol, change, at, history, day, table):
    """One instrument's move against its own last 20 completed daily moves, or why it is silent."""
    found = dict(name=NAMES[symbol], change_pct=None, at=at)
    why = payout(symbol, day, table)
    if not finite(change):
        return dict(found, silent="no current print")
    if why:
        return dict(found, silent=why)
    last = [history[d] for d in sorted(history) if d < day][-SESSIONS:]
    if len(last) < SESSIONS or not deviation(last):
        return dict(found, silent=f"only {len(last)} completed moves held, {SESSIONS} needed")
    typical, change = deviation(last), round(change, 2)
    return dict(found, change_pct=change, typical_pct=round(typical, 2), size=round(change / typical, 2),
                larger_than=sum(abs(change) > abs(v) for v in last), of=SESSIONS)


def participation(rows, histories, session):
    """SPY against RSP. Measured; it says how the average company did, never which company moved the index."""
    spy, rsp = rows.get("SPY") or {}, rows.get("RSP") or {}
    for row in (spy, rsp):
        if row.get("silent") or not finite(row.get("change_pct")):
            return dict(silent=row.get("silent") or "not collected")
    if not near(spy, rsp):
        return dict(silent="the two prints are more than five minutes apart")
    gaps = [histories["RSP"][d] - histories["SPY"][d] for d in sorted(set(histories["RSP"]) & set(histories["SPY"]))
            if d < session][-SESSIONS:]
    if len(gaps) < SESSIONS or not deviation(gaps):
        return dict(silent=f"only {len(gaps)} daily gaps held, {SESSIONS} needed")
    gap = round(rsp["change_pct"] - spy["change_pct"], 2)
    return dict(gap=gap, typical_gap=round(deviation(gaps), 2), gap_size=round(gap / deviation(gaps), 2),
                count=None)


def counted(kept, session, before=None):
    """The desk's kept count of about 500 stocks (`breadth_line.extract`), or None. It exists only where the Market Lab
    record names the close it was measured from."""
    try:
        if (kept["status"] != "measured" or kept["session"] != session
                or (before and kept["previous_session"] != before)):
            return None
        return dict(up_pct=kept["adv_pct"], median_pct=kept["median_pct"], n=kept["n"], of=kept["of"],
                    at=kept["captured_at"])
    except (KeyError, TypeError):
        return None


def load_weights(path=None):
    try:
        table = json.loads((path or WEIGHTS).read_text())
        date.fromisoformat(table["as_of"])
        if (table["schema"] == WEIGHTS_SCHEMA and finite(table["max_age_days"])
                and all(finite(row["per_1000_units"]) and finite(row["weight_pct"]) and row["weight_pct"] > 0
                        for row in table["companies"].values())):
            return table
    except Exception:  # noqa: BLE001
        pass
    return None


def near(one, two):
    """Whether two prints are close enough in time to be compared or drawn together."""
    return abs(timestamp(one["at"]) - timestamp(two["at"])) <= SAME_CLOCK


def filed_closes(bars, as_of):
    """`{symbol: (date, close)}` of the filing's own day, or of the last session in the week before it. The bars are
    split-adjusted when they are asked for, so a split since the filing has changed this close, and only this one."""
    first, out = (date.fromisoformat(as_of) - FILING_DAYS).isoformat(), {}
    for symbol, rows in (bars or {}).items():
        try:
            day, close = max((row["t"][:10], row["c"]) for row in rows if first <= row["t"][:10] <= as_of)
            if finite(close) and close > 0:
                out[symbol] = (day, close)
        except (TypeError, KeyError, ValueError):  # damaged or absent: the company is left out below
            continue
    return out


def refused(symbol, held, filed):
    """Why the filing's shares may not be used for `symbol`: they times that day's closes must give the filing's own
    weight. A company's growth since then is no part of this, so no rise can hide a split."""
    own, spy = filed.get(symbol), filed.get("SPY")
    if not own or not spy or own[0] != spy[0]:
        return "no close held for the day of the filing, so a share split cannot be ruled out"
    if abs(held["per_1000_units"] / 1000 * own[1] / spy[1] * 100 / held["weight_pct"] - 1) > SPLIT_ROOM:
        return "its shares no longer fit the filing; a share split is likely"
    return None


def contribution(rows, closes, day, weights, filed=None):
    """Points of SPY's move by company, ESTIMATED: the company's shares behind one SPY unit in the trust's filing,
    times its previous close over SPY's, times its move. A company without a print, with one more than five minutes from
    SPY's, or whose shares can no longer be checked against the filing is named and left out."""
    if weights is None:
        return dict(silent="no readable weight file")
    age = (date.fromisoformat(day) - date.fromisoformat(weights["as_of"])).days
    told = dict(basis="estimated", weights_as_of=weights["as_of"], age_days=age, source=weights["source"]["document"])
    if not 0 <= age <= weights["max_age_days"]:
        return dict(told, silent=f"the weights are {age} days old; {weights['max_age_days']} is the limit")
    spy = rows.get("SPY") or {}
    if spy.get("silent") or not finite(spy.get("change_pct")) or not finite(closes.get("SPY")):
        return dict(told, silent="no SPY move to explain")
    companies, absent = [], {}
    for symbol, held in weights["companies"].items():
        row, close = rows.get(symbol) or {}, closes.get(symbol)
        if row.get("silent") or not finite(row.get("change_pct")) or not finite(close):
            absent[symbol] = row.get("silent") or "not collected"
        elif not near(row, spy):
            absent[symbol] = "its print is more than five minutes from SPY's"
        elif why := refused(symbol, held, filed or {}):
            absent[symbol] = why
        else:
            weight = held["per_1000_units"] / 1000 * close / closes["SPY"] * 100
            companies.append(dict(symbol=symbol, name=NAMES[symbol], change_pct=row["change_pct"], at=row["at"],
                                  weight_pct=round(weight, 2), points=round(weight * row["change_pct"] / 100, 2),
                                  exact=weight * row["change_pct"] / 100))
    if len(companies) * 2 < len(weights["companies"]):
        return dict(told, silent="fewer than half of the companies can be used", absent=absent)
    companies.sort(key=lambda c: -abs(c["exact"]))
    total, pulled = sum(c["exact"] for c in companies), spy["change_pct"]
    with_index = [c for c in companies if c["exact"] * pulled > 0][:5]
    leading = dict(symbols=[c["symbol"] for c in with_index], points=round(sum(c["exact"] for c in with_index), 2))
    return dict(told, spy=pulled, leading=leading, coverage_pct=round(sum(c["weight_pct"] for c in companies), 1),
                companies=[{k: v for k, v in c.items() if k != "exact"} for c in companies], absent=absent,
                together=round(total, 2), everything_else=round(pulled - total, 2))


def curve(packet):
    """The official 30-year yield and its change, with their own date: a daily figure, never this session's."""
    rows = {row.get("id"): row for row in packet.get("observations", []) if row.get("status") in USABLE}
    level, change = rows.get("treasury-30y"), rows.get("treasury-30y-change")
    if not change or not finite(change.get("value")) or change["observed_at"] != (level or change)["observed_at"]:
        return None
    return dict(tenor="30-year", date=change["observed_at"], change_bp=round(change["value"]),
                level_pct=(level or {}).get("value"))


def markets(rows, dated=None):
    """The held markets, the unusual ones first, each with its own clock. No word on how they relate."""
    listed = [s for s in FUNDS if s in rows and s != "SPY"]
    shown = sorted((s for s in listed if not rows[s].get("silent")), key=lambda s: -abs(rows[s]["size"]))
    return dict(rows=[dict(symbol=s, **rows[s]) for s in shown], curve=dated,
                unusual=[s for s in shown if abs(rows[s]["size"]) >= MARKET_SIZE],
                silent={s: rows[s]["silent"] for s in listed if rows[s].get("silent")})


FIRST_RANK = (("Consumer Price Index", "consumer price report"), ("Employment Situation", "jobs report"),
              ("issues FOMC statement", "Fed statement"))


def release(packet, table=None):
    """The first-rank scheduled release published since the previous close, as `{title, name, at}`, or None."""
    run = packet["run"]
    before, now = run["session"].get("previous_session"), timestamp(run["target_time"])
    if not before:
        return None
    since = datetime.combine(date.fromisoformat(before), datetime.min.time(), ET) + timedelta(hours=16)
    for row in [*packet.get("events", []), *packet.get("context_items", [])]:
        for title, name in FIRST_RANK:
            if title in str(row.get("title") or "") and row.get("published_at"):
                try:
                    at = timestamp(row["published_at"])
                except ValueError:
                    continue
                if since < at <= now:
                    return dict(title=row["title"], name=name, at=row["published_at"])
    return None


def correlation(one, two, day):
    days = [d for d in sorted(set(one) & set(two)) if d < day][-LINK_SESSIONS:]
    if len(days) < LINK_SESSIONS * 3 // 4:
        return None
    a, b = [one[d] for d in days], [two[d] for d in days]
    x, y = sum(a) / len(a), sum(b) / len(b)
    spread = math.sqrt(sum((v - x) ** 2 for v in a) * sum((v - y) ** 2 for v in b))
    return round(sum((p - x) * (q - y) for p, q in zip(a, b)) / spread, 2) if spread else None


def measure(prints, histories, day, *, closes=None, dated=None, came_out=None, table=None, weights=None,
            filed=None):
    """Everything the switches ask for, from `{symbol: (percent, clock)}`, `{symbol: {date: percent}}`, the previous
    closes and those of the weight filing's day (`filed_closes`). No request, no clock of its own: the replay and the
    live run call the same function."""
    table = load() if table is None else table
    rows = {s: instrument(s, *prints[s], histories.get(s, {}), day, table) for s in NAMES if s in prints}
    found = dict(session=day, rows=rows, release=came_out)
    if experiments.enabled("beneath_participation"):
        found["participation"] = participation(rows, histories, day)
    if experiments.enabled("beneath_contribution"):
        found["contribution"] = contribution(rows, closes or {}, day, load_weights() if weights is None else weights,
                                             filed)
    if experiments.enabled("beneath_markets"):
        found["markets"] = markets(rows, dated)
        found["links"] = {f"{a}+{b}": r for a, b in (("RSP", "USO"), ("TLT", "USO"), ("RSP", "TLT"))
                          if (r := correlation(histories.get(a, {}), histories.get(b, {}), day)) is not None}
    return found


# --- 3. The rules ----------------------------------------------------------------------------------------------------

def sign(value):
    return (value > 0) - (value < 0)


def fired(found):
    """`(parts that fired, parts held back and why)`, in the rules' order. Each part is `{rule, key, high, ...}`."""
    out, held = [], {}
    rows, taking, pulls = found["rows"], found.get("participation") or {}, found.get("contribution") or {}
    size = lambda s: (rows.get(s) or {}).get("size") if not (rows.get(s) or {}).get("silent") else None  # noqa: E731
    if taking and not taking.get("silent"):
        spy, rsp = rows["SPY"]["change_pct"], rows["RSP"]["change_pct"]
        rule = ("P1" if abs(spy) >= INDEX_MOVED and rsp * sign(spy) <= 0 else
                "P2" if abs(spy) < INDEX_MOVED and abs(rsp) >= QUIET_MOVE else None)
        if rule and abs(taking["gap_size"]) >= GAP_SIZE:
            count = taking.get("count")
            against = count and (count["median_pct"] * (sign(spy) if rule == "P1" else -sign(rsp)) >= COUNT_AGREES)
            if rule in LEFT_OUT:
                held[rule] = LEFT_OUT[rule]
            elif against:
                held[rule] = "the count of about 500 stocks says otherwise"
            else:
                out.append(dict(rule=rule, key="beneath", high=abs(taking["gap_size"]) >= GAP_HIGH))
    points = {c["symbol"]: c["points"] for c in pulls.get("companies", [])}
    for symbol in UNPRINTED:
        far = size(symbol) is not None and abs(size(symbol)) >= COMPANY_SIZE
        if far and abs(points.get(symbol, 0)) >= COMPANY_PULL:
            out.append(dict(rule="M", key="company", symbol=symbol, high=True))
    beside = found.get("markets")
    if beside is not None and size("TLT") is not None:
        dated, change = beside.get("curve") or {}, rows["TLT"]["change_pct"]
        # Only the previous session's curve is the one this morning can undo; an older one is not named at all.
        undoes = (dated.get("date") is not None and dated["date"] == found.get("previous_session")
                  and abs(dated.get("change_bp") or 0) >= CURVE_MOVED and sign(change) == sign(dated["change_bp"])
                  and abs(change) >= CURVE_UNDONE and abs(size("TLT")) >= CURVE_SIZE)
        if abs(size("TLT")) >= MARKET_SIZE or undoes:
            unusual = abs(size("TLT")) >= MARKET_SIZE
            rule = "B1" if unusual else "B2"
            if rule in LEFT_OUT:
                held[rule] = LEFT_OUT[rule]
            else:
                out.append(dict(rule=rule, key="bonds", high=unusual, undoes=undoes))
    if beside is not None and size("USO") is not None and abs(size("USO")) >= MARKET_SIZE:
        out.append(dict(rule="O", key="oil", high=True))
    return out, held


def joined(found, one, two):
    """Why two findings are one record, or None."""
    if {one["key"], two["key"]} <= {"beneath", "company"}:
        return "one subject"
    clock = {"beneath": "SPY", "company": "SPY", "bonds": "TLT", "oil": "USO"}
    if not near(found["rows"][clock[one["key"]]], found["rows"][clock[two["key"]]]):
        return None  # one record is one figure
    if found.get("release"):
        return "the same morning as the " + found["release"]["name"]
    rows, keys = found["rows"], {one["key"], two["key"]}
    if keys == {"beneath", "bonds"}:
        return "both on one side" if sign(rows["TLT"]["change_pct"]) == sign(rows["RSP"]["change_pct"]) else None
    pair = {"beneath": "RSP", "bonds": "TLT", "oil": "USO"}
    if keys <= set(pair):
        a, b = sorted((pair[one["key"]], pair[two["key"]]))
        usual = (found.get("links") or {}).get(f"{a}+{b}")
        if usual is not None and abs(usual) >= LINKED and sign(usual) == sign(
                rows[a]["change_pct"] * rows[b]["change_pct"]):
            return "they usually move together"
    return None


def groups(found, parts):
    out = []
    for part in parts:
        home = next(((g, why) for g in out for other in g["parts"] if (why := joined(found, other, part))), None)
        if home:
            home[0]["parts"].append(part)
            if home[1] not in home[0]["why"]:
                home[0]["why"].append(home[1])
        else:
            out.append(dict(parts=[part], why=[]))
    return out


# --- 4. Records: the words and figures a page may print --------------------------------------------------------------

def percent(value):
    return f"{abs(value):.2f}%"


def verb(value):
    return "rose" if value > 0 else "fell" if value < 0 else "was unchanged"


def times(size):
    return f"{abs(size):.1f} times its typical daily move"


def words(found, part):
    """The sentence and the limit for one part."""
    rows = found["rows"]
    if part["key"] == "beneath":
        spy, rsp = rows["SPY"]["change_pct"], rows["RSP"]["change_pct"]
        average = "barely moved" if abs(rsp) < 0.10 else f"{verb(rsp)} {percent(rsp)}"
        text = (f"The index {verb(spy)} {percent(spy)}, but its average company {average}." if part["rule"] == "P1"
                else f"The index barely moved, but its average company {verb(rsp)} {percent(rsp)}.")
        return text, ("The average company is an equal-weight fund, read near the open. "
                      "It does not show which companies moved the index.")
    if part["key"] == "company":
        row = rows[part["symbol"]]
        points = next(c["points"] for c in found["contribution"]["companies"] if c["symbol"] == part["symbol"])
        effect = "added roughly {} points to" if points > 0 else "took roughly {} points off"
        return (f"{row['name']}, not in this page’s tables, {verb(row['change_pct'])} {percent(row['change_pct'])}, "
                f"{times(row['size'])}, and {effect.format(f'{abs(points):.2f}')} the index.",
                "The move is measured. The points are our estimate. No cause is measured here.")
    if part["key"] == "bonds":
        row, dated = rows["TLT"], (found.get("markets") or {}).get("curve") or {}
        text = f"A long-Treasury fund {verb(row['change_pct'])} {percent(row['change_pct'])}"
        if part.get("undoes"):
            on = date.fromisoformat(dated["date"])
            text += (f", after the official 30-year yield {verb(dated['change_bp'])} {abs(dated['change_bp'])} bp "
                     f"on {on:%A}.")
        else:
            text += f", {times(row['size'])}."
        return text, "A fund’s price, not a yield. The Treasury’s own figures for today come out after the close."
    row = rows["USO"]
    return (f"An oil fund {verb(row['change_pct'])} {percent(row['change_pct'])}, {times(row['size'])}.",
            "A fund’s price, not a crude quote. No cause is measured here.")


def figure_rows(found, part):
    """Measured rows only; the estimate is a figure of its own (`estimate`)."""
    symbols = dict(beneath=("SPY", "RSP"), company=("SPY", part.get("symbol")), bonds=("TLT",),
                   oil=("USO",))[part["key"]]
    return [dict(symbol=s, label=found["rows"][s]["name"], value=found["rows"][s]["change_pct"], unit="%",
                 at=found["rows"][s]["at"], horizon="today", basis="measured") for s in symbols]


def estimate(found):
    """The companies' points, as a figure apart: always marked, with its weight date and coverage."""
    pulls = found.get("contribution") or {}
    if pulls.get("silent") or not pulls.get("companies"):
        return None
    note = (f"Estimated from the holdings SPY’s trust filed for {date.fromisoformat(pulls['weights_as_of']):%b %-d}. "
            f"{len(pulls['companies'])} companies, about {pulls['coverage_pct']:.0f}% of the index.")
    leaders, drawn, text = pulls["leading"], pulls["companies"][:5], None
    if len(leaders["symbols"]) >= 3 and abs(leaders["points"]) >= 0.1:
        drawn = [c for c in pulls["companies"] if c["symbol"] in leaders["symbols"]]  # the figure shows what is said
        many = ("Three", "Four", "Five")[len(leaders["symbols"]) - 3]
        way, amount = "rise" if pulls["spy"] > 0 else "fall", f"{abs(leaders['points']):.1f}"
        # Their pull can exceed the index's own move, when the other companies went the other way.
        text = (f"{many} large companies account for more than the whole {way}: roughly {amount} points."
                if abs(leaders["points"]) > abs(pulls["spy"]) else
                f"{many} large companies account for roughly {amount} points of the {way}.")
    rows = [dict(symbol=c["symbol"], label=c["name"], value=c["points"], unit="points", at=c["at"], horizon="today",
                 basis="estimated") for c in drawn]
    return dict(label="Our estimate", sentence=text, note=note, rows=rows, weights_as_of=pulls["weights_as_of"],
                coverage_pct=pulls["coverage_pct"], everything_else=pulls["everything_else"])


def together(found, parts):
    """One sentence for a joined record, or None when the parts' own sentences serve better."""
    keys, rows = {p["key"] for p in parts}, found["rows"]
    if keys >= {"beneath", "bonds"}:
        spy, rsp = rows["SPY"]["change_pct"], rows["RSP"]["change_pct"]
        if sign(rows["TLT"]["change_pct"]) == sign(rsp):
            start = f"The index {verb(spy)}" if abs(spy) >= INDEX_MOVED else "The index barely moved"
            return f"{start} while its average company and a long-Treasury fund both {verb(rsp)}."
    return None


def base_rate(rules, history):
    """How often these rules fired in the test on past mornings. What stood at the close stays in the config: on so few
    mornings it would read as a hit rate."""
    fires = history.get("rules") or {}
    return [dict(rule=rule, fired=fires[rule]["fired"], of=history["sessions"], since=history["from"],
                 through=history["through"], basis="a test on past mornings") for rule in rules if fires.get(rule)]


def history_line(rates):
    """The first part's own rule, said as what it is: a count from a replay, not from what readers were shown."""
    if not rates:
        return None
    row = rates[0]
    return (f"In a test on past mornings, {date.fromisoformat(row['since']):%b %-d} to "
            f"{date.fromisoformat(row['through']):%b %-d}, this was seen on {row['fired']} of {row['of']}.")


def record(found, group, table):
    parts, key = group["parts"], group["parts"][0]["key"]
    keys = [p["key"] for p in parts]
    inside, beside = {"beneath", "company"} & set(keys), {"bonds", "oil"} & set(keys)
    title = ("Beneath and beside the index" if inside and beside else "Beneath the index" if inside else
             "Bonds and oil" if len(beside) > 1 else "Long Treasuries" if "bonds" in beside else "Oil")
    told = [dict(zip(("sentence", "limit"), words(found, p)), rule=p["rule"], key=p["key"],
                 symbol=p.get("symbol"), rows=figure_rows(found, p)) for p in parts]
    rows = []
    for part in told:
        rows += [row for row in part["rows"] if row["symbol"] not in {r["symbol"] for r in rows}]
    sentence = together(found, parts) or told[0]["sentence"]
    drawn = "; ".join(f"{row['label']} " + (f"{'up' if row['value'] > 0 else 'down'} {abs(row['value']):.2f} percent"
                                            if row["value"] else "unchanged") for row in rows)
    guess = estimate(found) if inside else None
    count = (found.get("participation") or {}).get("count") if "beneath" in keys else None
    rates = base_rate([p["rule"] for p in parts], table.get("history") or {})
    came = found.get("release")
    return dict(
        schema=RECORD_SCHEMA, rule=RULE, key="beneath" if inside else key, status="qualified",
        bar="higher" if any(p["high"] for p in parts) else "ordinary",
        as_of=max((row["at"] for row in rows), key=timestamp), kind="intraday",
        baseline=f"{found['previous_session']} close" if found.get("previous_session") else "previous close",
        source=dict(id="alpaca-iex", rights=experiments.section("beneath").get("rights", "private")),
        links=dict(instrument=rows[-1]["symbol"], sign=sign(rows[-1]["value"]), contains=keys, why=group["why"],
                   release_id=came["title"] if came else None),
        title=title, sentence=sentence, limit=told[0]["limit"],
        basis=dict(figures="measured", sentence="both" if "company" in keys[:1] else "measured"),
        figure=dict(type="signed_rows", alt=f"Today, from the previous close: {drawn}.",
                    rows=[{k: v for k, v in row.items() if k != "symbol"} for row in rows]),
        parts=told, estimate=guess, count=count, release=came, history=rates, history_line=history_line(rates),
        detail=dict(slug=f"beneath-{found['session']}", exists=False),
        library=dict(slug="reading-a-market-claim" if inside else None, exists=False))


def judge(found, kept=None, table=None):
    """`{records, fired, withheld}` for one opening edition. `kept`: the desk's count of about 500 stocks."""
    table = load() if table is None else table
    if (found.get("participation") or {}).get("gap") is not None and kept is not None:
        count = counted(kept, found["session"], found.get("previous_session"))
        found = dict(found, participation=dict(found["participation"], count=count))
    parts, held = fired(found)
    return dict(rule=RULE, records=[record(found, g, table) for g in groups(found, parts)],
                fired=[p["rule"] for p in parts], withheld=held)


def index_turned(then, now):
    """Whether the index itself is now on the other side of its opening reading, by more than 0.10%."""
    return now * sign(then) < -TURNED


STATES = ("turned", "reversed", "faded", "holds")  # the worst first


def follow(kept_record, found):
    """The opening record read again from a later edition's measures: `{rows, state, sentence, parts}`, or None when it
    cannot be read now. `state` is the worst of its parts': `turned` (the index itself has gone the other way),
    `reversed`, `faded` (no longer as far, not the other way) or `holds`. The record itself is never rewritten. A turned
    index is told even when the other print is missing: it alone undoes what the page said."""
    rows, parts = [], []
    for part in kept_record["parts"]:
        then = {row["symbol"]: row["value"] for row in part["rows"]}
        now = {s: row for s in then if (row := found["rows"].get(s)) and not row.get("silent")
               and finite(row.get("change_pct"))}
        if "SPY" in now:
            now = {s: row for s, row in now.items() if near(row, now["SPY"])}
        turned = "SPY" in now and index_turned(then["SPY"], now["SPY"]["change_pct"])
        if set(now) == set(then):
            state = standing(part["rule"], then, found, part["rows"][-1]["symbol"])
        elif turned and part["rule"] == "P1":
            state = "turned"
        else:
            return None
        parts.append(dict(rule=part["rule"], key=part["key"], state=state,
                          sentence=followed_words(part, state, then, now, turned)))
        rows += [dict(symbol=row["symbol"], label=row["label"], then=row["value"], then_at=row["at"],
                      now=now[row["symbol"]]["change_pct"], now_at=now[row["symbol"]]["at"], horizon="since_read",
                      basis="measured") for row in part["rows"]
                 if row["symbol"] in now and row["symbol"] not in {r["symbol"] for r in rows}]
    parts.sort(key=lambda p: STATES.index(p["state"]))
    return dict(rows=rows, state=parts[0]["state"], sentence=parts[0]["sentence"], parts=parts)


def followed_words(part, state, then, now, turned):
    """What a later page says under the opening record. No cause, and no verdict on the morning's sentence."""
    signed = lambda v: "unchanged" if not v else f"{'up' if v > 0 else 'down'} {percent(v)}"  # noqa: E731
    index = (f"The index has since turned: {signed(then['SPY'])} at the opening reading, now "
             f"{signed(now['SPY']['change_pct'])}.") if turned else None
    if part["rule"] in ("P1", "P2"):
        opposite = state == "holds" and now["SPY"]["change_pct"] * now["RSP"]["change_pct"] < 0
        return (index if state == "turned" else "The average company has since turned." if state == "reversed" else
                "The two now point the same way." if state == "faded" else "The difference still stands." if opposite
                else "The two no longer point opposite ways: one is about unchanged.")
    whose = {"bonds": "The long-Treasury fund", "oil": "The oil fund"}.get(part["key"]) or NAMES[part["symbol"]]
    move = (f"{whose}’s move " + dict(holds="still stands.", faded="has since faded.",
                                      reversed="has since reversed.")[state])
    return f"{move} {index}" if index else move


def standing(rule, then, found, symbol, official=None):
    """One rule's finding later in the day. `official`: that day's own 30-year change in bp, once the Treasury has
    published it (the replay only)."""
    now = found["rows"][symbol]
    change, start = now["change_pct"], sign(then[symbol])
    if rule in ("P1", "P2"):
        spy, gap = found["rows"]["SPY"]["change_pct"], (found.get("participation") or {}).get("gap_size")
        if rule == "P1":
            if index_turned(then["SPY"], spy):
                return "turned"
            if change * sign(then["SPY"]) > 0.10:
                return "reversed"
            return "holds" if change * spy <= 0 or abs(change) <= FLAT or abs(spy) <= FLAT else "faded"
        if change * start < -0.10:
            return "reversed"
        side = sign(then["RSP"] - then["SPY"])
        return "holds" if change * start > 0 and gap is not None and gap * side >= GAP_SIZE else "faded"
    if change * start < -0.10 or (official is not None and official * start >= 2):
        return "reversed"
    if rule in ("B1", "B2"):
        return "holds" if change * start > 0 and (official is None or official * start <= 0) else "faded"
    return "holds" if change * start > 0 and abs(now["size"]) >= MARKET_SIZE else "faded"


# --- 5. The live run and its file ------------------------------------------------------------------------------------

def _held_rows(packet, checkpoint, target):
    """`(prints, histories, close lookups)` of the extra symbols, under the page's own admission rules. Each symbol is
    read by itself: a null or damaged one is absent and the others stand."""
    from . import collect  # collect imports this module
    if not HELD:
        return {}, {}, None
    close = timestamp(packet["run"]["session"]["close"]) if packet["run"]["session"].get("close") else None
    keys = os.environ.get("APCA_API_KEY_ID"), os.environ.get("APCA_API_SECRET_KEY")
    began, looked = time.monotonic(), dict(asked=0, answered=0)
    prints, histories = {}, {}
    for symbol in HELD["extra"]:
        try:
            snapshots, recovered = {symbol: HELD["snapshots"][symbol]}, {}
            if checkpoint == "CLOSE_1M" and all(keys) and symbol in CLOSE_LOOKUPS:
                snapshots, recovered, failed = collect._regular_session_trades(
                    snapshots, HELD["snapped"], began + CLOSE_SECONDS, *keys)
                looked["asked"] += len(recovered) + len(failed)
                looked["answered"] += len(recovered)
            series = collect._alpaca_history(dict(bars={symbol: HELD["bars"][symbol]}), HELD["now"], HELD["retrieved"],
                                             "alpaca-daily", HELD.get("feed"))
            row, = collect._alpaca_intraday(snapshots, series, HELD["now"], HELD["snapped"], "alpaca-iex", {},
                                            prior_session=collect.prior_session_date(HELD["now"]),
                                            recovered=set(recovered), received=recovered)
            prints[symbol] = normalize_observation(row, max([target, *recovered.values()]),
                                                   close if checkpoint == "CLOSE_1M" else None, close)
            histories[symbol] = series[0]
        except Exception:  # noqa: BLE001 - one bad row is one silent symbol
            continue
    return prints, histories, dict(looked, seconds=round(time.monotonic() - began, 1)) if looked["asked"] else None


def resolve(packet, checkpoint):
    """The run's measures, and on the opening analysis its records; None with the switch off. Never raises, and never
    changes the packet."""
    try:
        if not experiments.enabled("beneath_prices"):
            return None
        run = packet["run"]
        session, target = run["session"], timestamp(run["target_time"])
        head = dict(schema=SCHEMA, rule=RULE, session=session["date"], previous_session=session.get("previous_session"),
                    checkpoint=checkpoint, target_time=run["target_time"])
        if not session.get("trading_day") or checkpoint == "PREMARKET":
            return dict(head, status="not_measured", reason="no regular session to measure")
        table = load()
        extra, series, looked = _held_rows(packet, checkpoint, target)
        own = {row["topic"]: row for row in packet.get("observations", [])
               if row.get("frequency") == "intraday" and row.get("id") == f"{row.get('topic')}-intraday"}
        series = {**{row["symbol"]: row for row in packet.get("history", [])}, **series}
        prints = {symbol: (row["value"], row["observed_at"]) if row.get("status") in USABLE and finite(row.get("value"))
                  else (None, None) for symbol, row in {**own, **extra}.items() if symbol in NAMES}
        prints.update({symbol: (None, None) for symbol in NAMES if symbol not in prints})
        histories = {symbol: moves(symbol, series[symbol]["dates"], series[symbol]["closes"], table)
                     for symbol in NAMES if symbol in series}
        before = session.get("previous_session")
        closes = {symbol: row["closes"][row["dates"].index(before)] for symbol, row in series.items()
                  if symbol in NAMES and before in row["dates"]}
        weights = load_weights()
        filed = filed_closes(HELD.get("bars"), weights["as_of"]) if weights else {}
        found = dict(measure(prints, histories, session["date"], closes=closes, dated=curve(packet),
                             came_out=release(packet), table=table, weights=weights, filed=filed),
                     previous_session=before, **(dict(close_feed=HELD["feed"]) if HELD.get("feed") else {}))
        record_ = dict(head, status="measured", measures=found, close_lookups=looked)
        if checkpoint == "OPEN_30M" and experiments.enabled("beneath_records"):
            # The counts a record quotes are kept with the run, so a page rebuilt later says what it said that day.
            record_.update(judged=judge(found, table=table), replay=table.get("history") or {})
        return record_
    except Exception as exc:  # noqa: BLE001 - optional data: any failure is a quiet state
        return dict(schema=SCHEMA, rule=RULE, status="unavailable", reason=type(exc).__name__)


def write(folder, metadata, found):
    """`beneath.json` beside the run, named by its digest in the metadata. Nothing with the switch off. Never raises."""
    if found is None:
        return
    try:
        from .evidence import digest
        text = json.dumps(found, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
        (folder / FILE).write_text(text)
        metadata["beneath"] = dict(file=FILE, sha256=digest(found), status=found["status"])
    except Exception as exc:  # noqa: BLE001
        metadata["beneath"] = dict(status="unavailable", reason=type(exc).__name__)


# --- 6. The reading desk ---------------------------------------------------------------------------------------------

def starts():
    """The first session whose pages may carry a record, or None."""
    if not experiments.enabled("beneath_records"):
        return None
    start = experiments.section("beneath").get("from_session")
    try:
        return start if date.fromisoformat(start).isoformat() == start else None
    except (TypeError, ValueError):
        return None


def read(archive):
    """The stored measures of one archived run (a zip path), or None: absent, damaged, or not the file its metadata
    names. Never raises."""
    try:
        from zipfile import ZipFile

        from .evidence import digest
        with ZipFile(archive) as held:
            meta_name, = [n for n in held.namelist() if n.rsplit("/", 1)[-1] == "metadata.json"]
            meta = json.loads(held.read(meta_name))
            found = json.loads(held.read(meta_name[:-len("metadata.json")] + FILE))
        same = digest(found) == meta["beneath"]["sha256"] and found["schema"] == SCHEMA and found["rule"] == RULE
        return found if same and found["status"] == "measured" else None
    except Exception:  # noqa: BLE001
        return None


def desk(stored, opening=None, kept=None, failed=None):
    """What one page may draw: `records` on the opening analysis, `followed` on a later page of the same session.
    `stored` and `opening` are `read` results; `kept` is the desk's count of about 500 stocks. Never raises: a fault is
    no block, and its name is added to the list `failed` when one is given."""
    try:
        start = starts()
        if start is None or stored is None or stored["session"] < start:
            return None
        if stored["checkpoint"] == "OPEN_30M":
            records = judge(stored["measures"], kept, dict(history=stored.get("replay") or {}))["records"]
            return dict(records=records, followed=[]) if records else None
        if opening is None or opening["session"] != stored["session"] or opening["checkpoint"] != "OPEN_30M":
            return None
        if opening["measures"].get("close_feed") != stored["measures"].get("close_feed"):
            return None  # one was measured from the close of all US exchanges, the other from IEX's own (a refusal)
        records = judge(opening["measures"], kept, dict(history=opening.get("replay") or {}))["records"]
        later = [dict(record=r, now=now) for r in records if (now := follow(r, stored["measures"]))]
        return dict(records=[], followed=later) if later else None
    except Exception as exc:  # noqa: BLE001 - a page never fails for an optional block
        if failed is not None:
            failed.append(type(exc).__name__)
        return None
