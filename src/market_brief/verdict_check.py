"""Does an earlier watch's own test agree with the verdict on it? A strict reading in code (flag `verdict_check`).

The validator checks which prints a verdict cites, never what they say, so "strengthened" can stand beside prices that
did not meet the watch's stated confirmation. This module reads the confirmation when, and only when, every word of it
belongs to the small grammar below, and compares it with the completed session. It never judges the hypothesis, never
changes the analyst's words or verdict and never raises: a finding is stored beside the analysis (`verdict_checks`) and
the page prints it under the verdict as a fact about the test.

Silence is the default. No finding is made for: a test with any word outside the grammar ("holds most of its gain",
"near", "sharply", "further"); a session, or for an average any of its fifty sessions, outside the period the payout
table (`config/ex_dates.json`, `covered`) is kept for, so that a payout nobody listed decides nothing; a watch still
running, or whose horizon is not a regular close; a missing daily row; a value nearer
than `MARGIN` to the line, or a daily row and horizon print that disagree; a fund listed for a payout on that day (for
an average, inside its fifty sessions). The contradiction is not read: "weakened" and "reversed" are the analyst's
choice of strength. Silence therefore never means that a verdict was found right.
"""

import json
import re
from datetime import date

import exchange_calendars as xcals

from . import ex_dates, experiments
from .evidence import SECTOR_ETFS, USABLE, timestamp

FLAG = "verdict_check"
MARGIN = 0.05  # percentage points: a nearer result is not one a reader would call met or missed
MINUS = "\u2212"
CLOSING_HORIZONS = ("SESSION", "NEXT_CLOSE")
NAMES = {"nvidia": "NVDA", "microsoft": "MSFT", "apple": "AAPL", "meta": "META"}

_ONE = r"(?:[A-Z]{2,5}|Nvidia|NVIDIA|Microsoft|Apple|Meta)"
_LIST = rf"{_ONE}(?:(?:, and |, | and ){_ONE})*"
_VERB = (r"(?:(?:closes?|finish(?:es)?|ends?)(?: the (?:session|day))?|stays?|remains?|trades?|turns?|holds?|falls?|"
         r"is|are)(?: back| still| both)?")
_TIME = (r"(?: (?P<time>(?:at|by|into|to) the (?:regular |shortened )?close|on the (?:day|session)|"
         r"(?:in|for|through|throughout) the session))?")
_PRIOR = r"(?:(?:its|their|the) )?prior closes?"
_AVERAGE = r"(?:its|their|the) (?:50DMAs?|fifty-session averages?|50-day averages?)"
_LEG = re.compile(
    rf"(?P<who>{_LIST}) "
    # A change of direction or a further move is measured from where things stood, not from the prior close.
    r"(?!(?:turns?|falls?)(?: back| still| both)? (?:higher|lower)\b|falls? still\b)(?:"
    rf"(?:(?:{_VERB}|still) )?(?P<sign>positive|higher|negative|lower)"
    rf"|(?P<reclaim>reclaims?) (?:{_PRIOR}|(?P<reclaimed>{_AVERAGE}))"
    rf"|{_VERB} (?P<side>above|below)(?: (?:(?P<prior>{_PRIOR})|(?P<average>{_AVERAGE})))?(?= |$)(?! {_ONE}\b)"
    rf"|(?:{_VERB} (?P<rel>ahead of|above|behind|below|stronger than|weaker than)|"
    rf"(?P<relverb>beats?|outperforms?|outpaces?|trails?|lags?)) (?P<whom>{_LIST})"
    rf"|{_VERB} (?P<rank>atop sector returns|the (?:top|strongest|weakest) sectors?)"
    rf"){_TIME}")
_JOIN = re.compile(r" (?:while|as|with|and) ")
_UP = {"positive", "higher", "above", "ahead of", "stronger than", "beat", "beats", "outperform", "outperforms",
       "outpace", "outpaces"}


def _symbols(text):
    return [NAMES.get(name.lower(), name) for name in re.findall(_ONE, text)]


def read_test(text):
    """The clauses of a test, or None unless the whole of it is in the grammar.

    A clause is `dict(kind, who, up, whom, path)`: `sign` (against the prior close), `average` (against the 50-session
    average), `relative` (each of `who` against each of `whom`) or `rank` (`who` are the strongest, or weakest, of the
    eleven sector funds). `path` marks "through the session", which a closing price can refute but not prove."""
    text, at, clauses = (text or "").strip().removesuffix("."), 0, []
    while True:
        match = _LEG.match(text, at)
        if not match:
            return None
        side = match["side"]
        if side and not match["prior"] and not match["average"]:
            # "SPY stays above the prior close as NVDA stays below": only the prior clause's own line is meant.
            if not clauses or clauses[-1]["kind"] not in ("sign", "average") or not clauses[-1]["line"]:
                return None
            kind = clauses[-1]["kind"]
        else:
            kind = ("average" if match["average"] or match["reclaimed"]
                    else "sign" if side or match["sign"] or match["reclaim"]
                    else "rank" if match["rank"] else "relative")
        word = side or match["sign"] or match["rel"] or match["relverb"] or "above"
        clauses.append(dict(kind=kind, who=_symbols(match["who"]), whom=_symbols(match["whom"] or ""),
                            line=bool(side or match["reclaim"]),
                            up="weakest" not in match["rank"] if match["rank"] else word in _UP,
                            path="through" in (match["time"] or "")))
        at = match.end()
        if at == len(text):
            return [{key: value for key, value in clause.items() if key != "line"} for clause in clauses]
        joined = _JOIN.match(text, at)
        if not joined:
            return None
        at = joined.end()


def _sided(difference):
    return None if abs(difference) < MARGIN else difference > 0


def _holds(clause, returns, averages):
    """`{symbol: True, False or None}` for each named instrument of one clause; None is not decided."""
    who, up = clause["who"], clause["up"]

    def sided(value):
        above = None if value is None else _sided(value)
        return None if above is None else above == up

    if clause["kind"] in ("sign", "average"):
        values = returns if clause["kind"] == "sign" else averages
        return {symbol: sided(values.get(symbol)) for symbol in who}
    if clause["kind"] == "relative":
        others = clause["whom"]
    else:
        if not set(who) <= SECTOR_ETFS or not SECTOR_ETFS <= set(returns):
            return {symbol: None for symbol in who}
        others = sorted(SECTOR_ETFS - set(who))
    found = {}
    for symbol in who:
        each = [sided(returns[symbol] - returns[other]) if symbol in returns and other in returns else None
                for other in others]
        found[symbol] = False if False in each else None if None in each else True
    return found


def _together(results):
    results = list(results)
    return False if False in results else None if None in results else True


def _first_session(day, sessions):
    """The first of the `sessions` sessions ending on `day`."""
    return xcals.get_calendar("XNYS").sessions_window(day, -sessions)[0].date().isoformat()


def _covered(first, day):
    """Whether every day from `first` to `day` is inside the period the payout table is kept for. No usable table or
    period means no: outside it a fund's payout would look like a price that met or missed a test."""
    try:
        if not ex_dates.load()[0]:
            return False
        span = json.loads(ex_dates.CONFIG.read_text())["covered"]
        return span["from"] <= first and day <= span["through"]
    except Exception:  # any at all
        return False


def _payout(symbols, day, as_of, sessions=1):
    """Whether one of `symbols` is listed for a payout in the `sessions` sessions ending on `day`."""
    records, _ = ex_dates.load()
    first = _first_session(day, sessions)
    return any(first <= row["ex_date"] <= day and set(row["symbols"]) & set(symbols)
               and timestamp(row["admitted_at"]) <= as_of for row in records)


def judge(watch, packet, prior_rows):
    """`dict(status, ...)` for one carried watch's confirmation: `met`, `not_met`, or why there is no answer
    (`running`, `horizon`, `unread`, `payout`, `uncovered`, `undecided`). `prior_rows` are the saved prints the analyst
    was given."""
    horizon = watch.get("horizon") or {}
    if watch.get("lifecycle") != "expired":
        return dict(status="running")
    if horizon.get("declared") not in CLOSING_HORIZONS:
        return dict(status="horizon")
    clauses = read_test(watch.get("confirmation"))
    if not clauses:
        return dict(status="unread")
    day, as_of = horizon["expires_session"], timestamp(packet["run"]["target_time"])
    rows = {row["id"]: row for row in packet.get("derived", []) if row.get("status") in USABLE
            and row.get("observed_at") == day and isinstance(row.get("value"), (int, float))}
    daily, averages = ({name.removesuffix(end): row["value"] for name, row in rows.items() if name.endswith(end)}
                       for end in ("-daily", "-dma50"))
    prints = {row["topic"]: row["value"] for ref in [*watch.get("horizon_refs", []), *watch.get("comparator_refs", [])]
              if (row := prior_rows.get(ref)) and ref.endswith("-intraday")}
    named = {symbol for clause in clauses for symbol in [*clause["who"], *clause["whom"]]}
    if any(clause["kind"] == "rank" for clause in clauses):
        named |= SECTOR_ETFS
    if (_payout(named, day, as_of) or
            _payout([s for c in clauses if c["kind"] == "average" for s in c["who"]], day, as_of, 50)):
        return dict(status="payout", session=day)
    sessions = 50 if any(clause["kind"] == "average" for clause in clauses) else 1
    if not _covered(_first_session(day, sessions), day):
        return dict(status="uncovered", session=day)
    results, facts = [], []
    for clause in clauses:
        found = _holds(clause, daily, averages)
        # The analyst was shown the last prints before the close. Where they and the completed bar differ, neither is
        # held against its verdict.
        shown = _holds(clause, {**daily, **prints}, averages)
        found = {symbol: value if value == shown[symbol] else None for symbol, value in found.items()}
        met = _together(found.values())
        results.append(None if met and clause["path"] else met)
        kind = "dma50" if clause["kind"] == "average" else "daily"
        facts += [dict(symbol=symbol, holds=value, test=clause["kind"], up=clause["up"],
                       than=[dict(symbol=other, value=daily[other]) for other in clause["whom"] if other in daily],
                       value=rows[f"{symbol}-{kind}"]["value"], ref=f"{symbol}-{kind}")
                  for symbol, value in found.items() if f"{symbol}-{kind}" in rows]
    result = _together(results)
    if result is None:
        return dict(status="undecided", session=day)
    return dict(status="met" if result else "not_met", session=day,
                facts=[fact for fact in facts if fact["holds"] is result])


def findings(packet, narrative, context, enabled=None):
    """The verdicts whose watch's stated confirmation the completed session contradicts; none while the flag is off."""
    if not (experiments.enabled(FLAG) if enabled is None else enabled):
        return []
    prior = (context or {}).get("prior_state") or {}
    watches = {watch["id"]: watch for watch in prior.get("watches", [])}
    prior_rows = {row["ref"]: row for row in prior.get("snapshots", [])}
    found = []
    for index, update in enumerate(narrative.get("watch_updates") or []):
        try:
            watch = watches[update["carried_id"]]
            if watch["evaluability"] != "assessable":
                continue  # the rules allowed only "unresolved": not a verdict that prices could contradict
            result = judge(watch, packet, prior_rows)
        except Exception:  # any at all: a second look at a verdict must never cost an accepted analysis
            continue
        if result["status"] == ("not_met" if update["assessment"] == "strengthened" else "met"):
            finding = dict(path=f"watch_updates[{index}]", carried_id=update["carried_id"],
                           assessment=update["assessment"], **result)
            # The words are stored too: every later page prints these, whatever this module says by then.
            found.append(dict(finding, text=sentence(finding, watch["confirmation"])))
    return found


def sentence(finding, confirmation):
    """The page's words for one finding: what the session did to the stated test, never that the analyst is wrong."""
    def pct(value):
        return f"{'+' if value > 0 else MINUS if value < 0 else ''}{abs(value):.2f}%"

    parts = []
    for fact in finding["facts"]:
        if fact["test"] == "average":
            parts.append(f"{fact['symbol']} {pct(fact['value'])} from its 50-day average")
        elif fact["test"] == "relative":
            parts.append(f"{fact['symbol']} {pct(fact['value'])} against "
                         + " and ".join(f"{other['symbol']} {pct(other['value'])}" for other in fact["than"]))
        else:
            parts.append(f"{fact['symbol']} {pct(fact['value'])}")
    day = date.fromisoformat(finding["session"])
    ranked = any(fact["test"] == "rank" for fact in finding["facts"])
    return (f"On closing prices, this watch’s stated confirmation, “{confirmation.strip().rstrip('.')}”, "
            f"was {'met' if finding['status'] == 'met' else 'not fully met'} on {day:%b} {day.day} ("
            + "; ".join(parts) + ("; compared with all eleven sector funds" if ranked else "") + ").")
