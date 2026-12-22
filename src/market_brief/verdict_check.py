"""Does an earlier watch's own test agree with the verdict on it? A strict reading in code (flag `verdict_check`).

The validator checks which prints a verdict cites, never what they say, so "strengthened" can stand beside prices that
did not meet the watch's stated confirmation. This module reads the confirmation when, and only when, every word of it
belongs to the small grammar below, and compares it with the completed session. It never judges the hypothesis, never
changes the analyst's words or verdict and never raises: a finding is stored beside the analysis (`verdict_checks`) and
the page prints it under the verdict as a fact about the test.

Silence is the default. No finding is made for: a test with any word outside the grammar ("holds most of its gain",
"near", "sharply", "further"); a session outside the period the payout table (`config/ex_dates.json`, `covered`) is
kept for; a watch still running, or whose horizon is not a regular close; a missing daily row; a value nearer to the
line than the project's SMALL magnitude (`config/magnitude.json`), or a daily row and horizon print that disagree; a
result a payout could have made (below). The contradiction is not read: "weakened" and "reversed" are the analyst's
choice of strength. Silence therefore never means that a verdict was found right.

A payout can only lower a price from its ex-date on, so counting it can only raise a return, and, because it lowers
the earlier closes an average is made of, only raise the distance from that average. A fund that may have made one
(`_may_have_paid`) is therefore still above a line it closed above, and still ahead of an instrument that made none;
that it closed below, or behind, decides nothing. Between two funds that may both have made one, nothing is decided.
"""

import json
import re
from datetime import date

import exchange_calendars as xcals

from . import ex_dates, experiments
from .evidence import ROOT, SECTOR_ETFS, USABLE, read_json, timestamp

FLAG = "verdict_check"
MINUS = "\u2212"
CLOSING_HORIZONS = ("SESSION", "NEXT_CLOSE")
# Trusts that hold metal and pay nothing out. Any other instrument the payout table does not list may have paid.
NO_PAYOUTS = frozenset(("GLD", "SLV"))
NAMES = {"nvidia": "NVDA", "microsoft": "MSFT", "apple": "AAPL", "meta": "META"}

_ONE = r"(?:[A-Z]{2,5}|Nvidia|NVIDIA|Microsoft|Apple|Meta)"
_LIST = rf"{_ONE}(?:(?:, and |, | and ){_ONE})*"
_PLAIN = (r"(?:(?:closes?|finish(?:es)?|ends?)(?: the (?:session|day))?|stays?|remains?|trades?|turns?|holds?|falls?|"
          r"is|are)")
_VERB = rf"{_PLAIN}(?: back| still| both)?"
_TIME = (r"(?: (?P<time>(?:at|by|into|to) the (?:regular |shortened )?close|on the (?:day|session)|"
         r"(?:in|for|through|throughout) the session))?")
_PRIOR = r"(?:(?:its|their|the) )?prior closes?"
_AVERAGE = r"(?:its|their|the) (?:50DMAs?|fifty-session averages?|50-day averages?)"
_LEG = re.compile(
    rf"(?P<who>{_LIST}) "
    # A change of direction or a further move is measured from where things stood, not from the prior close: "turns
    # lower", "closes still higher", "is back lower". So may "trades higher into the close" be, a rise late in the day.
    r"(?!(?:turns?|falls?)(?: back| still| both)? (?:higher|lower)\b|falls? still\b"
    rf"|{_PLAIN} back (?:higher|lower)\b"
    r"|(?:closes?|finish(?:es)?|ends?|trades?|holds?)(?: the (?:session|day))? still (?:higher|lower|stronger|weaker)\b"
    r"|(?:trades? )?(?:higher|lower)\b[^.]* (?:into|to) the )(?:"
    rf"(?:(?:{_VERB}|still) )?(?P<sign>positive|higher|negative|lower)"
    rf"|(?P<reclaim>reclaims?) (?:{_PRIOR}|(?P<reclaimed>{_AVERAGE}))"
    rf"|{_VERB} (?P<side>above|below)(?: (?:(?P<prior>{_PRIOR})|(?P<average>{_AVERAGE})))?(?= |$)(?! {_ONE}\b)"
    rf"|(?:{_VERB} (?P<rel>ahead of|above|behind|below|stronger than|weaker than)|"
    rf"(?P<relverb>beats?|outperforms?|outpaces?|trails?|lags?)) (?P<whom>{_LIST})"
    rf"|{_VERB} (?P<rank>atop sector returns|the (?:top|strongest|weakest) sectors?)"
    rf"){_TIME}")
# "QQQ and XLK turn positive alongside XLC": the companions do the same. Nothing but a time or "while" may follow them,
# so that "with XLK and XLU negative" is never read as XLK being positive.
_BESIDE = re.compile(rf" (?:alongside|along with|together with|with) (?P<others>{_LIST}){_TIME}(?=$| while )")
# "Stays ahead into the close" is about the way there. Only what happens at one moment ("closes", "turns", "reclaims")
# or is a result of the day ("beats") is settled by the closing price whatever came before it.
_AT_ONCE = re.compile(r" (?:clos|finish|end|turn|fall|reclaim|beat|outperform|outpace|trail|lag)")
_JOIN = re.compile(r" (?:while|as|with|and) ")
_UP = {"positive", "higher", "above", "ahead of", "stronger than", "beat", "beats", "outperform", "outperforms",
       "outpace", "outpaces"}


def _symbols(text):
    return [NAMES.get(name.lower(), name) for name in re.findall(_ONE, text)]


def _whole(time, verb=""):
    """Whether the words are about the whole way to the close; `verb` is the text that follows the instruments."""
    time = time or ""
    return time.startswith(("for ", "through")) or (time.startswith(("into ", "to ")) and not _AT_ONCE.match(verb))


def _during(time):
    return (time or "").startswith("in ")


def read_test(text):
    """The clauses of a test, or None unless the whole of it is in the grammar.

    A clause is `dict(kind, who, up, whom, path)`: `sign` (against the prior close), `average` (against the 50-session
    average), `relative` (each of `who` against each of `whom`) or `rank` (`who` are the strongest, or weakest, of the
    eleven sector funds). `path` marks "through the session" and "stays ... into the close", which a closing price can
    refute but not prove, `during`
    "in the session", which an earlier hour may have met, so that a closing price can prove it but not refute it.
    `beside` marks the companions of the clause before it ("alongside XLC"): the test is met only if they did the same,
    but it is not said to have failed on their account."""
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
        verb = text[match.end("who"):]
        word = side or match["sign"] or match["rel"] or match["relverb"] or "above"
        clauses.append(dict(kind=kind, who=_symbols(match["who"]), whom=_symbols(match["whom"] or ""),
                            line=bool(side or match["reclaim"]),
                            up="weakest" not in match["rank"] if match["rank"] else word in _UP,
                            path=_whole(match["time"], verb), during=_during(match["time"]), beside=False))
        at = match.end()
        if match["sign"] and (beside := _BESIDE.match(text, at)):
            clauses[-1]["path"] |= _whole(beside["time"], verb)
            clauses[-1]["during"] |= _during(beside["time"])
            clauses.append(dict(clauses[-1], who=_symbols(beside["others"]), beside=True))
            at = beside.end()
        if at == len(text):
            return [{key: value for key, value in clause.items() if key != "line"} for clause in clauses]
        joined = _JOIN.match(text, at)
        if not joined:
            return None
        at = joined.end()


def _sided(difference, small, may_rise=False, may_fall=False):
    """Whether `difference` is above zero, or None when it is not decided: it is smaller than `small`, or counting a
    possible payout (`may_rise`: of the first instrument, `may_fall`: of the one it is compared with) could undo it."""
    if abs(difference) < small or (may_fall if difference > 0 else may_rise):
        return None
    return difference > 0


def _holds(clause, returns, averages, small, paid=frozenset(), paid_in_average=frozenset()):
    """`{symbol: True, False or None}` for each named instrument of one clause; None is not decided. `paid` may have
    made a payout on the day, `paid_in_average` inside the average's fifty sessions."""
    who, up = clause["who"], clause["up"]

    def sided(value, *may):
        above = None if value is None else _sided(value, small, *may)
        return None if above is None else above == up

    if clause["kind"] in ("sign", "average"):
        values, payers = (returns, paid) if clause["kind"] == "sign" else (averages, paid_in_average)
        return {symbol: sided(values.get(symbol), symbol in payers) for symbol in who}
    if clause["kind"] == "relative":
        others = clause["whom"]
    else:
        if not set(who) <= SECTOR_ETFS or not SECTOR_ETFS <= set(returns):
            return {symbol: None for symbol in who}
        others = sorted(SECTOR_ETFS - set(who))
    found = {}
    for symbol in who:
        each = [sided(returns[symbol] - returns[other], symbol in paid, other in paid)
                if symbol in returns and other in returns else None for other in others]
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


def _may_have_paid(symbols, day, as_of, sessions=1):
    """Those of `symbols` that may have made a payout in the `sessions` sessions ending on `day`: listed for one, with
    any status; not in the table from an issuer's schedule, as individual shares are not, nor QQQ, whose one date comes
    from vendors and may be another day's; or any, when a session is outside its period."""
    records = [row for row in ex_dates.load()[0] if timestamp(row["admitted_at"]) <= as_of]
    first = _first_session(day, sessions)
    kept = {symbol for row in records if row["status"] != "unconfirmed" for symbol in row["symbols"]} \
        if _covered(first, day) else set()
    listed = {symbol for row in records if first <= row["ex_date"] <= day for symbol in row["symbols"]}
    return {symbol for symbol in symbols if symbol not in NO_PAYOUTS and (symbol in listed or symbol not in kept)}


def _agreed(clause, daily, prints, averages, small, *payers):
    """`_holds` where the completed bars and the last prints before the close, which the analyst was shown, give the
    same answer. Where they differ, neither is held against its verdict."""
    found, shown = (_holds(clause, returns, averages, small, *payers) for returns in (daily, {**daily, **prints}))
    return {symbol: value if value == shown[symbol] else None for symbol, value in found.items()}


def _answer(clause, found):
    """One clause's part in the test: what a closing price cannot prove or refute, or a companion refute, is None."""
    met = _together(found.values())
    return None if (met and clause["path"]) or (met is False and (clause["beside"] or clause["during"])) else met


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
    if not _covered(day, day):
        return dict(status="uncovered", session=day)
    small = read_json(ROOT / "config/magnitude.json")["%"]["SMALL"]
    averaged = {symbol for clause in clauses if clause["kind"] == "average" for symbol in clause["who"]}
    payers = _may_have_paid(named, day, as_of), _may_have_paid(averaged, day, as_of, 50)
    results, on_price, facts = [], [], []
    for clause in clauses:
        found = _agreed(clause, daily, prints, averages, small, *payers)
        results.append(_answer(clause, found))
        on_price.append(_answer(clause, _agreed(clause, daily, prints, averages, small)))
        kind = "dma50" if clause["kind"] == "average" else "daily"
        # A companion's miss is not what refuted the test, so it is not given as a reason.
        facts += [dict(symbol=symbol, holds=value, test=clause["kind"], up=clause["up"],
                       than=[dict(symbol=other, value=daily[other]) for other in clause["whom"] if other in daily],
                       value=rows[f"{symbol}-{kind}"]["value"], ref=f"{symbol}-{kind}")
                  for symbol, value in found.items() if f"{symbol}-{kind}" in rows
                  and (value or not clause["beside"])]
    result = _together(results)
    if result is None:
        return dict(status="undecided" if _together(on_price) is None else "payout", session=day)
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
