"""Does an earlier watch's own test agree with the verdict on it? A strict reading in code (flag `verdict_check`).

This is the one grammar (`read_test`) and the one judge (`weigh`) of a watch's stated tests. `outcomes` settles both
sides of every watch with them; the check below only looks for a verdict that the same reading contradicts.

The validator checks which prints a verdict cites, never what they say, so "strengthened" can stand beside prices that
did not meet the watch's stated confirmation. This module reads the confirmation when, and only when, every word of it
belongs to the small grammar below, and compares it with the completed session. It never judges the hypothesis, never
changes the analyst's words or verdict and never raises: a finding is stored beside the analysis (`verdict_checks`) and
the page prints it under the verdict as a fact about the test.

Silence is the default. No finding is made for: a test with any word outside the grammar ("holds most of its gain",
"near", "sharply", "further"); a session outside every period of the payout table (`config/ex_dates.json`, `covered`);
a watch still running, or whose horizon is not a regular close; a missing daily row; a value nearer to the
line than the project's SMALL magnitude (`config/magnitude.json`), or a daily row and horizon print that disagree; a
result a payout could have made (below). The contradiction is not read: "weakened" and "reversed" are the analyst's
choice of strength. Silence therefore never means that a verdict was found right.

A payout can only lower a price from its ex-date on, so counting it can only raise a return, and, because it lowers
the earlier closes an average is made of, only raise the distance from that average. A fund that may have made one
(`_may_have_paid`) is therefore still above a line it closed above, and still ahead of an instrument that made none;
that it closed below, or behind, decides nothing. Between two funds that may both have made one, nothing is decided.

Some plain words can be decided one way only, and then only that way is ever said. "Holds its gain" is refuted by a
price below the prior close. It is proved only by a gain at least as large as when the watch was written, whatever share
was meant; how much of a smaller one is enough is not stated. "Gives back its gain" is proved by a price below the prior
close and never refuted. Both ask for a gain to begin with: neither is decided unless the price is known to have stood
above the prior close when the watch was written, in the same session. "Turns lower" is proved when the price stood
above the prior close when the watch was written and stands below it at the horizon; anything else depends on what
"lower" is measured from. "Turns higher" is the same the other way round, but not where a payout may have been made:
that alone may be why the price stood below the line before.
"""

import json
import re
from datetime import date

import exchange_calendars as xcals

from . import ex_dates, experiments
from .evidence import ET, ROOT, SECTOR_ETFS, USABLE, read_json, timestamp

FLAG = "verdict_check"
MINUS = "\u2212"
CLOSING_HORIZONS = ("SESSION", "NEXT_CLOSE")
# The horizons a test's own words may name (`moment`) for each kind of declared horizon; any other mismatch is not read.
MOMENTS = {"SESSION": {"close"}, "NEXT_CLOSE": {"close"}, "OPENING_HOUR": {"hour", "open"},
           "NEXT_BRIEF": {"update", "open"}, "EVENT": {"event"}}
# Trusts that hold metal and pay nothing out. Any other instrument the payout table does not list may have paid.
NO_PAYOUTS = frozenset(("GLD", "SLV"))
NAMES = {"nvidia": "NVDA", "microsoft": "MSFT", "apple": "AAPL", "meta": "META", "amazon": "AMZN", "staples": "XLP",
         "health care": "XLV", "utilities": "XLU"}  # the three funds as the pages' own tables name them

_ONE = r"(?:[A-Z]{2,5}|Nvidia|NVIDIA|Microsoft|Apple|Meta|Amazon|[Ss]taples|[Hh]ealth care|[Uu]tilities)"
_LIST = rf"{_ONE}(?:(?:, and |, | and ){_ONE})*"
_PLAIN = (r"(?:(?:closes?|finish(?:es)?|ends?)(?: the (?:session|day))?|stays?|remains?|trades?|turns?|holds?|falls?|"
          r"is|are)")
_VERB = rf"{_PLAIN}(?: back| still| both)?"
_HOUR = r"(?:the end of )?the (?:opening|first) hour(?:['\u2019]s end)?"
_TIME = (r"(?: (?P<time>(?:at|by|into|to|through) the (?:regular |shortened )?close|on the (?:day|session)|"
         rf"(?:in|for|through|throughout) the session|(?:at|by|into|in|within|for|through|throughout) {_HOUR}|"
         r"at the opening(?:-structure)? update|after the (?:release|call|open)))?")
_PRIOR = r"(?:(?:its|their|the) )?prior closes?"
_AVERAGE = r"(?:its|their|the) (?:50DMAs?|fifty-session averages?|50-day averages?)"
_GAIN = r"(?:(?:its|their|the|a) )?(?:premarket |opening )?gains?"
_LEG = re.compile(
    rf"(?P<who>{_LIST})(?: both| all)? "
    # A change of direction or a further move is measured from where things stood, not from the prior close: "turns
    # lower", "closes still higher", "is back lower". So may "trades higher into the close" be, a rise late in the day.
    r"(?!turns? (?:back|still|both) (?:higher|lower)\b|falls?(?: back| still| both)? (?:higher|lower)\b|falls? still\b"
    rf"|{_PLAIN} back (?:higher|lower)\b"
    r"|(?:closes?|finish(?:es)?|ends?|trades?|holds?)(?: the (?:session|day))? still (?:higher|lower|stronger|weaker)\b"
    r"|(?:trades? )?(?:higher|lower)\b[^.]* (?:into|to) the )(?:"
    r"turns? (?P<turn>higher|lower)"
    rf"|holds? (?:most of )?(?P<held>{_GAIN})|gives? (?:back|up) (?:(?:most|all) of )?(?P<given>{_GAIN})"
    r"|(?:(?:fades?|slips?|recovers?) to|trades?|stays?|holds?) (?:flat|unchanged) or (?P<flat>higher|better|lower)"
    rf"|(?:(?:{_VERB}|still|recovers? to) )?(?P<sign>positive|higher|negative|lower)"
    rf"|(?P<reclaim>reclaims?|recovers?) (?:{_PRIOR}|(?P<reclaimed>{_AVERAGE}))"
    rf"|(?:{_VERB}|(?:slips?|fades?|recovers?|prints?)(?: back| to)?) (?P<side>above|below)"
    rf"(?: (?:(?P<prior>{_PRIOR})|(?P<average>{_AVERAGE})))?(?= |$)(?! {_ONE}\b)"
    rf"|(?:{_VERB} (?P<rel>ahead of|above|behind|below|stronger than|weaker than)|"
    r"(?:keeps? )?(?P<relverb>beats?|beating|leads?|leading|outperforms?|outperforming|outpaces?|outpacing|"
    rf"trails?|trailing|lags?|lagging)) (?P<whom>{_LIST})"
    rf"|{_VERB} (?P<rank>atop sector returns|the (?:top|strongest|weakest|bottom) sectors?)"
    rf"){_TIME}")
# "QQQ and XLK turn positive alongside XLC": the companions do the same. Nothing but a time or "while" may follow them,
# so that "with XLK and XLU negative" is never read as XLK being positive.
_BESIDE = re.compile(rf" (?:alongside|along with|together with|with) (?P<others>{_LIST}){_TIME}(?=$| while )")
# "Stays ahead into the close" is about the way there. Only what happens at one moment ("closes", "turns", "reclaims")
# or is a result of the day ("beats") is settled by the closing price whatever came before it.
_AT_ONCE = re.compile(r" (?:clos|finish|end|turn|fall|slip|fade|reclaim|recover|giv|print|beat|lead|outperform|outpac"
                      r"|trail|lag)")
_JOIN = re.compile(r" (?:while|as|with|and) ")
_UP = {"positive", "higher", "better", "above", "ahead of", "stronger than", "beat", "beats", "beating", "lead",
       "leads", "leading", "outperform", "outperforms", "outperforming", "outpace", "outpaces", "outpacing"}


def _symbols(text):
    return [NAMES.get(name.lower(), name) for name in re.findall(_ONE, text)]


def _whole(time, verb=""):
    """Whether the words are about the whole way to the close; `verb` is the text that follows the instruments."""
    time = time or ""
    return time.startswith(("for ", "through")) or (time.startswith(("into ", "to ")) and not _AT_ONCE.match(verb))


def _during(time):
    return (time or "").startswith(("in ", "within "))


def _moment(time):
    """The horizon the words name: `close`, `hour` (the opening hour), `update`, `open` (after it) or `event`."""
    for word, moment in (("hour", "hour"), ("update", "update"), ("after the open", "open"), ("after ", "event")):
        if word in (time or ""):
            return moment
    return "close" if time else None


def read_test(text, other=""):
    """The clauses of a test, or None unless the whole of it is in the grammar.

    A clause is `dict(kind, who, up, whom, path)`: `sign` (against the prior close), `average` (against the 50-session
    average), `relative` (each of `who` against each of `whom`) or `rank` (`who` are the strongest, or weakest, of the
    eleven sector funds). `path` marks "through the session" and "stays ... into the close", which a closing price can
    refute but not prove, `during` "in the session", which an earlier hour may have met, so that a closing price can
    prove it but not refute it.
    `beside` marks the companions of the clause before it ("alongside XLC"): the test is met only if they did the same,
    but it is not said to have failed on their account. `only` marks words a price can decide one way: `refute` ("holds
    its gain") or `prove` ("gives back its gain", "turns lower"), `kept` that the gain meant is the one the price had
    when the watch was written (not "its opening gain" or "its premarket gain"), `turn` that the price must have crossed
    the prior close since. `moment` is the horizon the words name. `other` is the watch's other side: "the average" is
    read when that side says which."""
    text, at, clauses = (text or "").strip().removesuffix("."), 0, []
    if other and re.search(_AVERAGE, other):
        text = re.sub(r"\bthe average\b", "the 50-day average", text)
    while True:
        match = _LEG.match(text, at)
        if not match:
            return None
        side = match["side"]
        sign = (match["sign"] or match["turn"] or match["flat"] or (match["held"] and "higher")
                or (match["given"] and "lower"))
        if side and not match["prior"] and not match["average"]:
            # "SPY stays above the prior close as NVDA stays below": only the prior clause's own line is meant.
            if not clauses or clauses[-1]["kind"] not in ("sign", "average") or not clauses[-1]["line"]:
                return None
            kind = clauses[-1]["kind"]
        else:
            kind = ("average" if match["average"] or match["reclaimed"]
                    else "sign" if side or sign or match["reclaim"]
                    else "rank" if match["rank"] else "relative")
        verb = text[match.end("who"):]
        word = side or sign or match["rel"] or match["relverb"] or "above"
        one_way = "refute" if match["held"] else "prove" if match["given"] or match["turn"] else None
        clauses.append(dict(kind=kind, who=_symbols(match["who"]), whom=_symbols(match["whom"] or ""),
                            line=bool(side or match["reclaim"]),
                            up=not re.search("weakest|bottom", match["rank"]) if match["rank"] else word in _UP,
                            path=_whole(match["time"], verb), during=_during(match["time"]), beside=False,
                            only=one_way, turn=bool(match["turn"]), moment=_moment(match["time"]),
                            kept=bool(match["held"]) and not re.search("premarket|opening", match["held"])))
        at = match.end()
        if (match["sign"] or match["turn"]) and (beside := _BESIDE.match(text, at)):
            clauses[-1]["path"] |= _whole(beside["time"], verb)
            clauses[-1]["during"] |= _during(beside["time"])
            clauses[-1]["moment"] = clauses[-1]["moment"] or _moment(beside["time"])
            # "AMZN and META turn lower alongside NVDA": the companion has to be lower too, not to turn.
            clauses.append(dict(clauses[-1], who=_symbols(beside["others"]), beside=True, only=None, turn=False))
            at = beside.end()
        if at == len(text):
            return [{key: value for key, value in clause.items() if key != "line"} for clause in clauses]
        joined = _JOIN.match(text, at)
        if not joined:
            return None
        at = joined.end()


def read_for(declared, text, other=""):
    """`read_test`, for a watch's declared horizon: None too when the words name another one."""
    clauses = read_test(text, other)
    known = MOMENTS.get(str(declared).split("(")[0], set()) | {None}
    return clauses if clauses and all(clause["moment"] in known for clause in clauses) else None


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


def _kept(first, day, as_of):
    """The instruments whose every payout from `first` to `day` is in the payout table, by one of its periods that was
    added before the run began. No usable table or period means none: outside it an instrument's payout would look like
    a price that met or missed a test."""
    try:
        if not ex_dates.load()[0]:
            return set()
        spans = json.loads(ex_dates.CONFIG.read_text())["covered"]
        # All are read, so that one malformed entry silences the table and not only its own instruments.
        spans = [(span["symbols"], span["from"], span["through"], timestamp(span["admitted_at"])) for span in spans]
        return {symbol for symbols, start, end, added in spans
                if added <= as_of and start <= first and day <= end for symbol in symbols}
    except Exception:  # any at all
        return set()


def _may_have_paid(symbols, day, as_of, sessions=1):
    """Those of `symbols` that may have made a payout in the `sessions` sessions ending on `day`, each with why:
    `listed` for one, with any status; or `unknown`, when no period of the table names it for all those sessions, as
    never for QQQ, whose dates come from vendors and may be another day's."""
    records = [row for row in ex_dates.load()[0] if timestamp(row["admitted_at"]) <= as_of]
    first = _first_session(day, sessions)
    kept = _kept(first, day, as_of)
    listed = {symbol for row in records if first <= row["ex_date"] <= day for symbol in row["symbols"]}
    return {symbol: "listed" if symbol in listed else "unknown" for symbol in sorted(symbols)
            if symbol not in NO_PAYOUTS and (symbol in listed or symbol not in kept)}


def _parts(clause):
    """One clause as single comparisons: `(symbol, other, clause)`, `other` None unless it names one instrument."""
    if clause["kind"] == "relative":
        return [(who, whom, dict(clause, who=[who], whom=[whom])) for who in clause["who"] for whom in clause["whom"]]
    return [(who, None, clause) for who in clause["who"]]


def named(clauses):
    """The instruments a test is about; all eleven sector funds when it ranks one among them."""
    found = {symbol for clause in clauses for symbol in [*clause["who"], *clause["whom"]]}
    return found | SECTOR_ETFS if any(clause["kind"] == "rank" for clause in clauses) else found


def weigh(clauses, shown, day, as_of, written=None):
    """Every single comparison of a test, answered from prices: the one judge.

    `shown` holds one or more `(returns, averages)` for the horizon, each `{symbol: percent}`. An answer stands only
    when all of them give it: the completed bar and the print before the close, or the prints either side of an opening
    hour's end. `written` are the returns when the watch was written, of the same session: for "turns lower", "holds
    its gain" and "gives back its gain" alone.

    Each part is `dict(symbol, other, test, up, beside, holds, answer, on_price, why)`. `holds` is what the prices show;
    `answer` is what that says of the words, None when it decides nothing, and `why` then gives the reason: `missing`,
    `payout`, `close` (smaller than the project's SMALL), `differ` (the prices shown disagree), `path` (true at the
    horizon, or not, where the words ask about the time before it), `extent` (how much of a gain is left), `start` (no
    price from when the watch was written), `no_gain` (it had none then), `direction` (whether it had turned; also where
    a payout was possible, since it would be open without one) or `companion`. `on_price` is the answer if no payout is
    considered; `payers` are, for `payout`, the instruments that may have made one (`_may_have_paid`); `missing` gives,
    for each instrument without a price, the places in `shown` that lack it."""
    small = read_json(ROOT / "config/magnitude.json")["%"]["SMALL"]
    averaged = {symbol for clause in clauses if clause["kind"] == "average" for symbol in clause["who"]}
    payers = _may_have_paid(named(clauses), day, as_of), _may_have_paid(averaged, day, as_of, 50)
    parts = []
    for whole in clauses:
        for symbol, other, clause in _parts(whole):
            def seen(*paid):
                each = {_holds(clause, returns, averages, small, *paid)[symbol] for returns, averages in shown}
                return "differ" if {True, False} <= each else None if None in each else each.pop()

            def said(holds, paid=()):
                """`(answer, why)` of one reading of the prices."""
                started = (written or {}).get(symbol)
                if clause["only"] and not clause["turn"] and (started is None or started <= 0):
                    return None, "start" if started is None else "no_gain"
                if holds is None or holds == "differ":
                    return None, "differ" if holds else "close"
                if holds and clause["only"] == "refute" and not (
                        clause["kept"] and all(returns[symbol] >= started for returns, _ in shown)):
                    return None, "extent"
                if holds and clause["path"]:
                    return None, "path"
                if holds and clause["turn"]:
                    crossed = started is not None and started != 0 and (started > 0) != clause["up"]
                    if crossed and clause["up"] and symbol in paid:
                        return None, "payout"  # it alone may be why the price stood below the line before
                    return (True, None) if crossed else (None, "direction")
                if not holds and (clause["during"] or clause["only"] == "prove" or clause["beside"]):
                    return None, ("companion" if clause["beside"]
                                  else "extent" if clause["only"] and not clause["turn"] else "path")
                return holds, None

            holds, priced = seen(*payers), seen()
            answer, why = said(holds, payers[0])
            on_price, unpaid = said(priced)
            need = {symbol} | ({other} if other else SECTOR_ETFS if clause["kind"] == "rank" else set())
            held = [set(values[clause["kind"] == "average"]) for values in shown]
            gone = {name: places for name in sorted(need)
                    if (places := [at for at, names in enumerate(held) if name not in names])}
            if gone and holds is None:
                why = "missing"
            elif why in ("close", "differ") and isinstance(priced, bool):
                why = "direction" if unpaid == "direction" else "payout"
            parts.append(dict(symbol=symbol, other=other, test=clause["kind"], up=clause["up"], beside=clause["beside"],
                              holds=holds if isinstance(holds, bool) else None, answer=answer, on_price=on_price,
                              why=why, **(dict(missing=gone) if why == "missing" else {}),
                              **(dict(payers={name: known for name, known in
                                              payers[clause["kind"] == "average"].items() if name in need})
                                 if why == "payout" else {})))
    return parts


def written_on(watch, returns):
    """`returns`, those a watch was written on, when that was the session its test is about: another session's are
    measured from another close, so they say nothing of a gain held or a turn made on this one."""
    seen = watch.get("first_observed_at")
    same = not seen or timestamp(seen).astimezone(ET).date().isoformat() == watch["horizon"]["expires_session"]
    return returns if same else {}


def judge(watch, packet, prior_rows):
    """`dict(status, ...)` for one carried watch's confirmation: `met`, `not_met`, or why there is no answer
    (`running`, `horizon`, `unread`, `payout`, `uncovered`, `undecided`). `prior_rows` are the saved prints the analyst
    was given."""
    horizon = watch.get("horizon") or {}
    if watch.get("lifecycle") != "expired":
        return dict(status="running")
    if horizon.get("declared") not in CLOSING_HORIZONS:
        return dict(status="horizon")
    clauses = read_for(horizon["declared"], watch.get("confirmation"), watch.get("contradiction"))
    if not clauses:
        return dict(status="unread")
    day, as_of = horizon["expires_session"], timestamp(packet["run"]["target_time"])
    rows, daily, averages = bars(packet, day)
    prints = {row["topic"]: row["value"] for ref in [*watch.get("horizon_refs", []), *watch.get("comparator_refs", [])]
              if (row := prior_rows.get(ref)) and ref.endswith("-intraday")}
    if not _kept(day, day, as_of):
        return dict(status="uncovered", session=day)
    # The completed bars and the last prints before the close, which the analyst was shown, must give the same answer.
    parts = weigh(clauses, [(daily, averages), ({**daily, **prints}, averages)], day, as_of,
                  written_on(watch, {row.get("topic"): row.get("value") for ident, row in (
                      watch.get("values") or {}).items() if ident.endswith("-intraday")}))
    result = _together(part["answer"] for part in parts)
    if result is None:
        on_price = _together(part["on_price"] for part in parts)
        return dict(status="undecided" if on_price is None else "payout", session=day)
    facts = {}
    for at, part in enumerate(parts):
        kind = "dma50" if part["test"] == "average" else "daily"
        # A companion's miss is not what refuted the test, so it is not given as a reason.
        if f"{part['symbol']}-{kind}" not in rows or (part["beside"] and not part["holds"]):
            continue
        fact = facts.setdefault((part["symbol"], part["test"], part["up"], "" if part["other"] else at), dict(
            symbol=part["symbol"], holds=[], test=part["test"], up=part["up"], than=[],
            value=rows[f"{part['symbol']}-{kind}"]["value"], ref=f"{part['symbol']}-{kind}"))
        fact["holds"].append(part["holds"])
        if part["other"] in daily:
            fact["than"].append(dict(symbol=part["other"], value=daily[part["other"]]))
    facts = [dict(fact, holds=_together(fact["holds"])) for fact in facts.values()]
    return dict(status="met" if result else "not_met", session=day,
                facts=[fact for fact in facts if fact["holds"] is result])


def bars(packet, day):
    """The completed daily rows of `day` this run holds: the rows by id, the returns, the distances from the average."""
    rows = {row["id"]: row for row in packet.get("derived", []) if row.get("status") in USABLE
            and row.get("observed_at") == day and isinstance(row.get("value"), (int, float))}
    return rows, *({name.removesuffix(end): row["value"] for name, row in rows.items() if name.endswith(end)}
                   for end in ("-daily", "-dma50"))


def _settled(packet):
    """`{watch id: met, not_met or undecided}` for the confirmations `outcomes` has settled on this edition."""
    held = ((packet.get("continuity") or {}).get("watch_outcomes") or {}).get("previous") or {}
    return {item["id"]: {"met": "met", "not_met": "not_met", "partly_met": "not_met"}.get(
        item["confirmation"]["state"], "undecided") for item in held.get("items", [])}


def findings(packet, narrative, context, enabled=None):
    """The verdicts whose watch's stated confirmation the completed session contradicts; none while the flag is off."""
    if not (experiments.enabled(FLAG) if enabled is None else enabled):
        return []
    found = []
    try:
        prior = (context or {}).get("prior_state") or {}
        watches = {watch["id"]: watch for watch in prior.get("watches", [])}
        prior_rows = {row["ref"]: row for row in prior.get("snapshots", [])}
        settled, updates = _settled(packet), list(enumerate(narrative.get("watch_updates") or []))
    except Exception as exc:  # any at all, as below
        print(f"Verdict check left out ({type(exc).__name__})", flush=True)
        return found
    for index, update in updates:
        try:
            watch = watches[update["carried_id"]]
            if watch["evaluability"] != "assessable":
                continue  # the rules allowed only "unresolved": not a verdict that prices could contradict
            result = judge(watch, packet, prior_rows)
            if settled.get(update["carried_id"], result["status"]) != result["status"]:
                continue  # this page already says how the test ended (`outcomes`), and on more prices than these
            if result["status"] == ("not_met" if update["assessment"] == "strengthened" else "met"):
                finding = dict(path=f"watch_updates[{index}]", carried_id=update["carried_id"],
                               assessment=update["assessment"], **result)
                # The words are stored too: every later page prints these, whatever this module says by then.
                found.append(dict(finding, text=sentence(finding, watch["confirmation"])))
        except Exception as exc:  # any at all: a second look at a verdict must never cost an accepted analysis
            print(f"Verdict check: watch_updates[{index}] left out ({type(exc).__name__})", flush=True)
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
