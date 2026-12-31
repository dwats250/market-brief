"""Does an earlier watch's own test agree with the verdict on it? A strict reading in code (flag `verdict_check`).

This is the one grammar (`read_test`) and the one judge (`weigh`) of a watch's stated tests. `outcomes` settles both
sides of every watch with them; the check below only looks for a verdict that the same reading contradicts.

The validator checks which prints a verdict cites, never what they say, so "strengthened" can stand beside prices that
did not meet the watch's stated confirmation. This module reads the confirmation when, and only when, every word of it
belongs to the small grammar below, and compares it with the completed session. It never judges the hypothesis, never
changes the analyst's words or verdict and never raises: a finding is stored beside the analysis (`verdict_checks`) and
the page prints it under the verdict as a fact about the test.

Silence is the default. No finding is made for: a test with any word outside the grammar ("holds most of its gain",
"near", "sharply", "further"); a session outside every period of the payout table (`config/ex_dates.json`, `covered`),
unless the test is of averages alone (below);
a watch still running, or whose horizon is not a regular close; a missing daily row; a value nearer to the
line than the project's SMALL magnitude (`config/magnitude.json`), or a daily row and horizon print that disagree; a
result a payout could have made (below). "Weakened" and "reversed" are the analyst's choice of strength, so the
contradiction is read for two things only: it was met, and the verdict is "strengthened" or "unresolved"; it was not,
the confirmation is not known to have failed either, and the verdict is "reversed". Two more facts are looked at: a
reason that says an instrument's closing row is missing while this run holds it (`denied`), and "weakened" or
"reversed" on a watch still running whose stated confirmation one moment can make true, and this edition's prices do,
while no price of it the analyst was shown has moved the other way (`so_far`). Of a test whose time has not come, a
close or a whole session, nothing is said. Silence therefore never means that a verdict was found right.

A payout can only lower a price from its ex-date on, so counting it can only raise a return, and, because it lowers
the earlier closes an average is made of, only raise the distance from that average. A fund that may have made one
(`_may_have_paid`) is therefore still above a line it closed above, and still ahead of an instrument that made none;
that it closed below, or behind, decides nothing. Between two funds that may both have made one, nothing is decided.

One test is read all the same, by price alone: that an instrument stands above, or below, its average. The watch and the
pages' own figure measure price there, and silence would leave a wrong verdict on QQQ, whose dates are never confirmed,
without a word for good. Where nothing but a possible payout keeps a test of averages alone open, `judge` takes the
answer of the prices (`by_price`), and the sentence says "by closing price alone" and "payouts not counted".

Some plain words can be decided one way only, and then only that way is ever said. "Holds its gain" is refuted by a
price below the prior close. It is proved only by a gain at least as large as when the watch was written, whatever share
was meant; how much of a smaller one is enough is not stated. "Gives back its gain" is proved by a price below the prior
close and never refuted. Both ask for a gain to begin with: neither is decided unless the price is known to have stood
above the prior close when the watch was written, in the same session. "Turns lower" is proved when the price stood
above the prior close when the watch was written and stands below it at the horizon; anything else depends on what
"lower" is measured from. "Turns higher" is the same the other way round, but not where a payout may have been made:
that alone may be why the price stood below the line before.

A word of change ("falls below", "turns positive", "recovers", "overtakes", "gives up its lead", "back above") also says
that it stood the other way before, and a word of staying ("stays ahead", "remains above", "still", "keeps its lead")
that it stood so already (`_start`: every verb of the grammar is in one class or says only how things end). Each is met
only when the prices of the same session when the watch was written show that; without them it is undecided. That it did
not happen is known from the horizon alone.
"""

import json
import re
from datetime import date

import exchange_calendars as xcals

from . import ex_dates, experiments, payouts
from .evidence import ET, ROOT, SECTOR_ETFS, USABLE, read_json, timestamp
from .metrics import dma_distance

FLAG = "verdict_check"
MINUS = "\u2212"
CLOSING_HORIZONS = ("SESSION", "NEXT_CLOSE")
# The horizons a test's own words may name (`moment`) for each kind of declared horizon; any other mismatch is not read.
# `opening` is the first print of the session, read for the two horizons whose prices follow it within the hour. The
# opening half hour (`half`) is of none: our second price is from after it.
MOMENTS = {"SESSION": {"close"}, "NEXT_CLOSE": {"close"}, "OPENING_HOUR": {"hour", "open", "opening"},
           "NEXT_BRIEF": {"update", "open", "opening"}, "EVENT": {"event"}}
# Trusts that hold metal and pay nothing out. Any other instrument the payout table does not list may have paid.
NO_PAYOUTS = frozenset(("GLD", "SLV"))
NAMES = {"nvidia": "NVDA", "microsoft": "MSFT", "apple": "AAPL", "meta": "META", "amazon": "AMZN", "staples": "XLP",
         "health care": "XLV", "utilities": "XLU"}  # the three funds as the pages' own tables name them

_ONE = r"(?:[A-Z]{2,5}|Nvidia|NVIDIA|Microsoft|Apple|Meta|Amazon|[Ss]taples|[Hh]ealth care|[Uu]tilities)"
_LIST = rf"{_ONE}(?:(?:, and |, | and ){_ONE})*"
_PLAIN = (r"(?:(?:closes?|finish(?:es)?|ends?)(?: the (?:session|day))?|stays?|remains?|trades?|turns?|holds?|falls?|"
          r"moves?|opens?|is|are)")
_VERB = rf"{_PLAIN}(?: back| still| both)?"
_HOUR = r"(?:the end of )?the (?:opening|first) hour(?:['\u2019]s end)?"
_TIME = (r"(?: (?P<time>(?:at|by|into|to|through) the (?:regular |shortened )?close|on the (?:day|session)|"
         rf"(?:in|for|through|throughout) the session|(?:at|by|into|in|within|for|through|throughout) {_HOUR}|"
         r"in the (?:opening|first) half[- ]hour|on (?:the )?(?:first|opening) prints|at the open(?!ing)|"
         r"at the opening(?:-structure)? update|after the (?:release|call|open)))?")
_PRIOR = r"(?:(?:its|their|the) )?prior closes?"
_AVERAGE = r"(?:its|their|the) (?:50DMAs?|fifty-session averages?|50-day averages?)"
_GAIN = r"(?:(?:its|their|the|a) )?(?:premarket |opening )?gains?"
_END = r"(?=$| (?:while|as|with|and|at|by|on|in|into|to|for|through|throughout|within|after) )"
_LEG = re.compile(
    rf"(?P<who>{_LIST})(?: both| all)? "
    # A change of direction or a further move is measured from where things stood, not from the prior close: "turns
    # lower", "closes still higher", "is back lower". So may "trades higher into the close" be, a rise late in the day.
    r"(?!turns? (?:back|still|both) (?:higher|lower)\b"
    r"|(?:falls?|moves?)(?: back| still| both)? (?:higher|lower)\b|(?:falls?|moves?) still\b"
    rf"|{_PLAIN} back (?:higher|lower)\b"
    r"|(?:closes?|finish(?:es)?|ends?|opens?|trades?|holds?)(?: the (?:session|day))? still "
    r"(?:higher|lower|stronger|weaker)\b"
    r"|(?:trades? )?(?:higher|lower)\b[^.]* (?:into|to) the )(?:"
    r"turns? (?P<turn>higher|lower)"
    rf"|holds? (?P<most>most of )?(?P<held>{_GAIN})|gives? (?:back|up) (?:(?:most|all) of )?(?P<given>{_GAIN})"
    r"|(?:(?:fades?|slips?|recovers?) to|trades?|stays?|holds?) (?:flat|unchanged) or (?P<flat>higher|better|lower)"
    rf"|(?:(?:{_VERB}|still|recovers? to) )?(?P<sign>positive|higher|negative|lower)"
    r"|(?:(?:stays?|remains?|closes?|finish(?:es)?|ends?|is|are)(?: still)?|still) (?P<updown>up|down)"
    rf"|(?:stays?|holds?|trades?|remains?|closes?|finish(?:es)?|ends?|is|are) (?:near|close to) "
    rf"(?P<near>flat|unchanged|{_PRIOR})"
    r"|(?P<since>rises?|climbs?|falls?|drops?|slides?|declines?|keeps? (?:rising|climbing|falling|dropping|sliding))"
    rf"(?: further)?{_END}"
    rf"|(?P<reclaim>reclaims?|recovers?) (?:{_PRIOR}|(?P<reclaimed>{_AVERAGE}))"
    rf"|(?:{_VERB}|(?:slips?|fades?|recovers?|prints?)(?: back| to)?) (?P<side>above|below)"
    rf"(?: (?:(?P<prior>{_PRIOR})|(?P<average>{_AVERAGE})))?(?= |$)(?! {_ONE}\b)"
    rf"|(?:{_VERB} (?P<rel>ahead of|above|behind|below|stronger than|weaker than)|"
    r"(?:keeps? )?(?P<relverb>(?:match(?:es)? or )?beats?|beating|leads?|leading|outperforms?|outperforming|"
    r"outpaces?|outpacing|overtakes?|(?:holds?|keeps?|maintains?) (?:its|their|a|the) lead over|"
    r"(?:gives? (?:back|up)|loses?) (?:its|their|the) lead over|trails?|trailing|lags?|lagging)) "
    # "GDX outpaces GLD and SLV holds gains": SLV begins the next clause. A list ends where a clause can.
    rf"(?P<whom>{_LIST})(?:['\u2019]s (?:session |daily )?return)?"
    rf"{_END}"
    rf"|(?:{_VERB}|ranks?)(?: as)? (?P<rank>atop sector returns|the (?:top|strongest|weakest|bottom) sectors?)"
    rf"){_TIME}")
# "QQQ and XLK turn positive alongside XLC": the companions do the same. Nothing but a time or "while" may follow them,
# so that "with XLK and XLU negative" is never read as XLK being positive.
_BESIDE = re.compile(rf" (?:alongside|along with|together with|with) (?P<others>{_LIST}){_TIME}(?=$| while )")
# "Stays ahead into the close" is about the way there. Only what happens at one moment ("closes", "turns", "reclaims")
# or is a result of the day ("beats") is settled by the closing price whatever came before it. So is "falls below", but
# not "falls into the close": it may have fallen further by two o'clock and risen from there.
_AT_ONCE = re.compile(r" (?:clos|finish|end|turn|fall|slip|fade|reclaim|recover|giv|print|beat|lead|outperform|outpac"
                      r"|trail|lag|los|open|overtak|match)")
_AT_THE_END = re.compile(r"(?: both| all)? (?:clos|finish|end)")
_JOIN = re.compile(r" (?:while|as|with|and) ")
# Which verbs say how it stood when the watch was written. The others ("closes", "trades", "is", "opens", "beats") say
# only how it stands at the horizon. A verb added to the grammar belongs here too (`test_words_of_change`).
_STAYING = re.compile(r" (?:(?:stay|remain|hold|keep|maintain)s?|still|further)\b")
_CHANGING = re.compile(r" (?:(?:turn|fall|move|slip|fade|recover|reclaim|overtake|lose|give)s?|back)\b")
_UP = {"positive", "higher", "better", "above", "ahead of", "stronger than", "beat", "beats", "beating", "lead",
       "leads", "leading", "up", "overtake", "overtakes", "outperform",
       "outperforms", "outperforming", "outpace", "outpaces", "outpacing"}


# The same words in another form, put into the grammar's own before a test is read. Each keeps the meaning whole.
_FINITE = {"turning": "turns", "holding": "holds", "staying": "stays", "remaining": "remains", "closing": "closes",
           "trading": "trades", "giving": "gives", "opening": "opens", "rising": "rises", "falling": "falls",
           "lagging": "lags", "trailing": "trails", "leading": "leads", "ending": "ends", "finishing": "finishes"}
_WITH = re.compile(rf"\b(with {_LIST}) ({'|'.join(_FINITE)})\b")
_FIRST = re.compile(rf"{_LIST}(?= )")


def _reworded(text, other):
    """`text` in the grammar's own words: "again" says only that it was so before; "regular close above" is "closes
    above"; "with NVDA turning higher" is "with NVDA turns higher". "Both" or "it" is the other side's instrument, and
    "below it" the other side's line, when that side names exactly one of its kind."""
    text = re.sub(r" again\b", "", text)
    text = re.sub(r"\bregular[- ]closes? (?=above|below)", "closes ", text)
    text = _WITH.sub(lambda match: f"{match[1]} {_FINITE[match[2]]}", text)
    if (named := _FIRST.match(other)) and (whole := re.match(r"(?:Both|They|It)(?= )", text)):
        several = len(_symbols(named[0]))
        if several == (2 if whole[0] == "Both" else 1 if whole[0] == "It" else max(several, 2)):
            text = named[0] + text[whole.end():]
    if re.search(r"\b(?:above|below) it\b", text):
        lines = [line for line in (_AVERAGE, _PRIOR) if re.search(rf"\b{line}\b", other)]
        if len(lines) == 1 and named and text.startswith(f"{named[0]} "):
            text = re.sub(r"\b(above|below) it\b", "\\1 its " + (
                "50-day average" if lines[0] == _AVERAGE else "prior close"), text)
    return text


def _symbols(text):
    return [NAMES.get(name.lower(), name) for name in re.findall(_ONE, text)]


def _whole(time, verb=""):
    """Whether the words are about the whole way to the close; `verb` is the clause after its instruments."""
    time = time or ""
    return (time.startswith(("for ", "through")) or (time.startswith(("into ", "to ")) and not _AT_ONCE.match(verb))
            or bool(time.startswith(("in ", "within ")) and _STAYING.search(verb)))


def _during(time, verb):
    """Whether one moment inside the time named is enough ("trades lower in the opening hour"). It is not for what is
    said of the end of it ("closes higher in the session") or of the whole of it ("stays higher in the session")."""
    time = time or ""
    return time.startswith(("in ", "within ")) and "the end of" not in time and not (
        _AT_THE_END.match(verb) or _STAYING.search(verb))


def _start(said, only):
    """How it must have stood when the watch was written, by the words after the instruments: `same` for a word of
    staying, `other` for a word of change, `unclear` for both at once ("holds back above"), else None. A gain held or
    given back and "turns lower" (`only`) have their own rule; "falls" is a move from wherever it stood, unless it
    "keeps falling" or "falls further"."""
    if only in ("refute", "prove"):
        return None
    stays, changes = _STAYING.search(said), only != "since" and _CHANGING.search(said)
    return "unclear" if stays and changes else "same" if stays else "other" if changes else None


def _moment(time):
    """The horizon the words name: `close`, `hour` (the opening hour), `update`, `open` (after it) or `event`."""
    for word, moment in (("half", "half"), ("hour", "hour"), ("update", "update"), ("prints", "opening"),
                         ("at the open", "opening"), ("after the open", "open"), ("after ", "event")):
        if word in (time or ""):
            return moment
    return "close" if time else None


def _share(time, clauses):
    """A time at the end of a test is meant for the parts before it too: "GLD trades lower while SLV trades higher in
    the session". Not for a part that has its own, a close, an opening or a race ("outpaces")."""
    for clause in clauses:
        if time and clause["moment"] is None and clause["kind"] not in ("relative", "rank") and not (
                clause["opening"] or clauses[-1]["opening"] or _AT_THE_END.match(clause["how"])):
            clause.update(path=_whole(time, clause["how"]), during=_during(time, clause["how"]), moment=_moment(time))


def read_test(text, other=""):
    """The clauses of a test, or None unless the whole of it is in the grammar.

    A clause is `dict(kind, who, up, whom, path)`: `sign` (against the prior close), `average` (against the 50-session
    average), `relative` (each of `who` against each of `whom`) or `rank` (`who` are the strongest, or weakest, of the
    eleven sector funds). `path` marks "through the session" and "stays ... into the close", which a closing price can
    refute but not prove, `during` "turns lower in the session", which an earlier hour may have met, so that a closing
    price can prove it but not refute it.
    `beside` marks the companions of the clause before it ("alongside XLC"): the test is met only if they did the same,
    but it is not said to have failed on their account. `only` marks words a price can decide one way: `refute` ("holds
    its gain") or `prove` ("gives back its gain", "turns lower"), `kept` that the gain meant is the one the price had
    when the watch was written (not "its opening gain" or "its premarket gain"), `turn` that the price must have crossed
    the prior close since. `start` marks words that say how it stood when the watch was written (`_start`): `other`
    ("falls below", "overtakes", "back above"), that it stood on the other side, `same` ("stays above", "keeps its
    lead"), that it stood on this one, or `unclear`. `moment` is the horizon the words name. `other` is the watch's
    other side: "the average" is read when that side says which."""
    text, at, clauses = (text or "").strip().removesuffix("."), 0, []
    text = _reworded(text, (other or "").strip())
    if other and re.search(_AVERAGE, other):
        text = re.sub(r"\bthe average\b", "the 50-day average", text)
    who = None
    while True:
        match = _LEG.match(text, at)
        if not match and who and text[:at].endswith(" and "):  # "QQQ gives back its gain and trails SPY"
            text = f"{text[:at]}{who} {text[at:]}"
            match = _LEG.match(text, at)
        if not match:
            return None
        who, side = match["who"], match["side"]
        since = match["since"] and ("higher" if re.search("ris|climb", match["since"]) else "lower")
        sign = (match["sign"] or match["turn"] or match["flat"] or match["updown"] or since
                or (match["held"] and "higher") or (match["given"] and "lower"))
        if side and not match["prior"] and not match["average"]:
            # "SPY stays above the prior close as NVDA stays below": only the prior clause's own line is meant.
            if not clauses or clauses[-1]["kind"] not in ("sign", "average") or not clauses[-1]["line"]:
                return None
            kind = clauses[-1]["kind"]
        else:
            kind = ("flat" if match["near"] else "average" if match["average"] or match["reclaimed"]
                    else "sign" if side or sign or match["reclaim"]
                    else "rank" if match["rank"] else "relative")
        verb = text[match.end("who"):match.end()]
        how = "" if since else verb  # "falls further" and "keeps falling" move: they are no words of staying
        word = side or sign or match["rel"] or match["relverb"] or "above"
        up = not re.search("weakest|bottom", match["rank"]) if match["rank"] else word in _UP or bool(
            re.search("or beat|(?:hold|keep|maintain)s? .* lead over", word))
        one_way = ("refute" if match["held"] else "prove" if match["given"] or match["turn"] else
                   "since" if since else None)
        start = _start(verb, one_way)
        opening = verb.startswith((" open ", " opens ")) or _moment(match["time"]) == "opening"
        clauses.append(dict(kind=kind, who=_symbols(match["who"]), whom=_symbols(match["whom"] or ""),
                            line=bool(side or match["reclaim"]),
                            up=up, opening=opening, most=bool(match["most"]),
                            path=_whole(match["time"], how), during=_during(match["time"], how), how=how,
                            beside=False, only=one_way, turn=bool(match["turn"]), start=start,
                            moment="opening" if opening and not match["time"] else _moment(match["time"]),
                            kept=bool(match["held"]) and not re.search("premarket|opening", match["held"]),
                            premarket="premarket" in (match["held"] or "")))
        at, time = match.end(), match["time"]
        if (match["sign"] or match["turn"]) and (beside := _BESIDE.match(text, at)):
            time = time or beside["time"]
            clauses[-1]["path"] |= _whole(beside["time"], verb)
            clauses[-1]["during"] |= _during(beside["time"], verb)
            clauses[-1]["moment"] = clauses[-1]["moment"] or _moment(beside["time"])
            # "AMZN and META turn lower alongside NVDA": the companion has to be lower too, not to turn. "Stay higher
            # alongside" says that it was there with them.
            clauses.append(dict(clauses[-1], who=_symbols(beside["others"]), beside=True, only=None, turn=False,
                                start=None if start == "other" else start))
            at = beside.end()
        if at == len(text):
            _share(time, clauses)
            return [{key: value for key, value in clause.items() if key not in ("line", "how")} for clause in clauses]
        joined = _JOIN.match(text, at)
        if not joined:
            return None
        at = joined.end()


def read_for(declared, text, other=""):
    """`read_test`, for a watch's declared horizon: None too when the words name another one."""
    clauses = read_test(text, other)
    known = MOMENTS.get(str(declared).split("(")[0], set()) | {None}
    return clauses if clauses and all(clause["moment"] in known for clause in clauses) else None


def one_moment(clauses):
    """Whether one moment inside the time a test names is enough for the whole of it ("trades lower in the opening
    hour"). A race ("outpaces") is decided at its end."""
    return bool(clauses) and all(clause["kind"] == "sign" and clause["during"] and not clause["opening"]
                                 for clause in clauses)


def _sided(difference, small, may_rise=False, may_fall=False):
    """Whether `difference` is above zero, or None when it is not decided: it is smaller than `small`, or counting a
    possible payout (`may_rise`: of the first instrument, `may_fall`: of the one it is compared with) could undo it."""
    if abs(difference) < small or (may_fall if difference > 0 else may_rise):
        return None
    return difference > 0


def _holds(clause, returns, averages, small, paid=frozenset(), paid_in_average=frozenset(), notable=None):
    """`{symbol: True, False or None}` for each named instrument of one clause; None is not decided. `paid` may have
    made a payout on the day, `paid_in_average` inside the average's fifty sessions."""
    who, up = clause["who"], clause["up"]

    def sided(value, *may):
        above = None if value is None else _sided(value, small, *may)
        return None if above is None else above == up

    if clause["kind"] == "flat":
        # Near is within the project's SMALL; what it calls NOTABLE is not near. Between the two nothing is decided. A
        # payout may be why a price stands below: then neither is, and a price above only stands further off.
        found = {}
        for symbol in who:
            value = returns.get(symbol)
            found[symbol] = (None if value is None or (symbol in paid and value < small) else
                             True if abs(value) < small else False if notable and abs(value) >= notable else None)
        return found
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


def added_by_payouts(packet, symbols, day, as_of, returns):
    """`(returns, averages)`: for each of `symbols` whose every payout in question has a known amount (`payouts`), the
    percentage points it adds to the day's return, and to the distance from the fifty-session average, on the closes
    this run holds. An instrument with a date but no amount, or dates that are not kept, is in neither."""
    try:
        table = payouts.load()
        if not table:
            return {}, {}
        known = payouts._Known(table, as_of, packet.get("history", []))
        days = [found.date().isoformat() for found in xcals.get_calendar("XNYS").sessions_window(day, -51)]
        added = {}, {}
        for symbol in symbols:
            closes, value = known.closes.get(symbol, {}), returns.get(symbol)
            for at, sessions in enumerate((1, 50)):
                window = days[-sessions:]
                listed = {key for key in known.listed | set(known.records) if key[0] == symbol and key[1] in window}
                if not listed or symbol not in _kept(window[0], day, as_of) or value is None or any(
                        key not in known.records or not known._same_shares(known.records[key]) for key in listed):
                    continue
                paid = {ex: float(known.records[symbol, ex]["amount"]) for _, ex in listed}
                if any(before not in closes for before in days[-sessions - 1:-1]):
                    continue
                if not at:
                    added[0][symbol] = 100 * paid[day] / closes[days[-2]]
                    continue
                plain = [*(closes[before] for before in window[:-1]), closes[days[-2]] * (1 + value / 100)]
                full = [close + sum(amount for ex, amount in paid.items() if ex <= before and ex != window[0])
                        for close, before in zip(plain, window, strict=True)]
                added[1][symbol] = dma_distance(full[-1], sum(full) / 50) - dma_distance(plain[-1], sum(plain) / 50)
        return added
    except Exception:  # any at all: without an amount a payout is as open as it was
        return {}, {}


def _stood(clause, symbol, other, written, shown, small):
    """How the first instrument of a part stood when the watch was written: above (more than zero) or below the line the
    part is about, in percentage points; None when a price of then is not held. "Near flat" is more than zero while it
    was near, and a rank is taken against the best, or the weakest, of the other sector funds of then. The distance from
    the average follows from the return of then and the prices at the horizon: the other forty-nine closes are the
    same."""
    written = written or {}
    started, against = written.get(symbol), written.get(other)
    if started is None or (other and against is None):
        return None
    if clause["kind"] == "flat":
        return small - abs(started)
    if clause["kind"] == "rank":
        others = SECTOR_ETFS - set(clause["who"])
        if not others <= set(written):
            return None
        return started - (max if clause["up"] else min)(written[name] for name in others)
    if clause["kind"] != "average":
        return started - (against if other else 0)
    returns, averages = shown[0]
    if symbol not in returns or symbol not in averages:
        return None
    then, now = 1 + started / 100, 1 + returns[symbol] / 100
    return dma_distance(then, now / (1 + averages[symbol] / 100) + (then - now) / 50)


def _began(clause, symbol, other, written, shown, small, paid=(), added=None):
    """Why the state before does not fit words that ask for one (`start`), or None when it does. `paid` may have made a
    payout by then and `added` is what one of known amount adds: a price that stood lower for a payout alone was not
    lower, so the state must be the same with it counted."""
    if clause["start"] == "unclear":
        return "direction"
    average = clause["kind"] == "average"
    plain = _stood(clause, symbol, other, written, shown, small)
    if plain is None:
        return "start"
    if plain == 0 and clause["start"] == "other":
        return "direction"
    above = clause["up"] is (clause["start"] == "same")
    if plain == 0 or (plain > 0) != above:
        return "stood"
    if not paid or clause["kind"] == "flat":
        return None
    # What a payout may have pushed to the side the words ask for: the first instrument down, or the others.
    pushed = {symbol} if not above else {other} if other else (
        SECTOR_ETFS - set(clause["who"]) if clause["kind"] == "rank" else set())
    known = (added or ({}, {}))[average]
    if pushed & set(paid) - set(known):
        return "payout"
    counted = (plain + known.get(symbol, 0) if average else _stood(
        clause, symbol, other, {name: value + known.get(name, 0) for name, value in written.items()}, shown, small))
    return None if counted and (counted > 0) == above else "payout"


def _parts(clause):
    """One clause as single comparisons: `(symbol, other, clause)`, `other` None unless it names one instrument."""
    if clause["kind"] == "relative":
        return [(who, whom, dict(clause, who=[who], whom=[whom])) for who in clause["who"] for whom in clause["whom"]]
    return [(who, None, clause) for who in clause["who"]]


def named(clauses):
    """The instruments a test is about; all eleven sector funds when it ranks one among them."""
    found = {symbol for clause in clauses for symbol in [*clause["who"], *clause["whom"]]}
    return found | SECTOR_ETFS if any(clause["kind"] == "rank" for clause in clauses) else found


def weigh(clauses, shown, day, as_of, written=None, opened=None, premarket=False, added=None, unseen=False):
    """Every single comparison of a test, answered from prices: the one judge.

    `shown` holds one or more `(returns, averages)` for the horizon, each `{symbol: percent}`. An answer stands only
    when all of them give it: the completed bar and the print before the close. `unseen` says that they stand on either
    side of a horizon at which none is held, an opening hour's end: what they agree on is then no answer (`end`), but
    that a test of the whole hour failed is one, for the first of them lies inside it. `written` are the returns when
    the watch was written, of the same session: for "turns lower", "holds its gain", "gives back its gain", "rises" and
    every word of change or staying (`_start`); `premarket` says that this was before the open, so that "its premarket
    gain" is the one it had then. `opened` are the `(returns, averages)` a clause about the opening ("opens lower") is
    judged on: the session's first prints and those of the next edition, which must say the same, because one print a
    minute after the open may be a stray. Without them it is missing.
    `added` is what payouts whose amounts are known add to a return and to a distance from the average
    (`added_by_payouts`): such an instrument is
    judged on its price and with the payout counted, and only an answer both give stands.

    Each part is `dict(symbol, other, test, up, beside, holds, answer, on_price, why)`. `holds` is what the prices show;
    `answer` is what that says of the words, None when it decides nothing, and `why` then gives the reason: `missing`,
    `payout`, `close` (smaller than the project's SMALL), `differ` (the prices shown disagree), `path` (true at the
    horizon, or not, where the words ask about the time before it), `end` (the same at the prices on either side of a
    horizon that no price is held of), `extent` (how much of a gain is left), `start` (no price from when the watch was
    written), `no_gain` (it had none then), `direction` (whether it had turned; also where a payout was possible, since
    it would be open without one), `stood` (it stood there already when the watch was written, or not, where the words
    say it did) or `companion`. `on_price` is the answer if no payout is considered; `payers` are, for `payout`, the
    instruments that may have made one (`_may_have_paid`); `missing` gives, for each instrument without a price, the
    places in `shown` that lack it."""
    sizes = read_json(ROOT / "config/magnitude.json")["%"]
    small, notable = sizes["SMALL"], sizes["NOTABLE"]
    averaged = {symbol for clause in clauses if clause["kind"] == "average" for symbol in clause["who"]}
    payers = _may_have_paid(named(clauses), day, as_of), _may_have_paid(averaged, day, as_of, 50)
    added = added or ({}, {})
    unknown = [{symbol: why for symbol, why in found.items() if symbol not in known}
               for found, known in zip(payers, added, strict=True)]
    parts = []
    everywhere = shown
    for whole in clauses:
        shown = opened or [({}, {})] if whole["opening"] else everywhere
        for symbol, other, clause in _parts(whole):
            def seen(paid=frozenset(), paid_in_average=frozenset(), counted=()):
                each = {_holds(clause, returns, averages, small, paid, paid_in_average, notable)[symbol]
                        for returns, averages in [*shown, *counted]}
                return "differ" if {True, False} <= each else None if None in each else each.pop()

            def said(holds, paid=(), known=None):
                """`(answer, why)` of one reading of the prices."""
                started = (written or {}).get(symbol)
                if clause["only"] == "since" and started is None:
                    return None, "start"
                if clause["only"] in ("refute", "prove") and not clause["turn"] and (started is None or started <= 0):
                    return None, "start" if started is None else "no_gain"
                if holds is None or holds == "differ":
                    return None, "differ" if holds else "close"
                if clause["only"] == "since":
                    # "Rises" may be measured from the prior close or from where the price stood: both must say so.
                    moved = {_sided(returns[symbol] - started, small) for returns, _ in shown}
                    if moved != {holds == clause["up"]}:
                        return None, "direction"
                if holds and clause["only"] == "refute" and not (
                        (clause["kept"] or (clause["premarket"] and premarket)) and all(
                            returns[symbol] >= (started / 2 + small if clause["most"] else started)
                            for returns, _ in shown)):
                    return None, "extent"
                if holds and clause["start"]:
                    why = _began(clause, symbol, other, written, shown, small, paid, known)
                    if why and not (why == "start" and clause["path"]):
                        return None, why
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

            holds, priced = seen(*unknown, [tuple(
                {name: value + known.get(name, 0) for name, value in values.items()}
                for values, known in zip(both, added, strict=True)) for both in shown] if any(added) else ()), seen()
            answer, why = said(holds, payers[clause["kind"] == "average"], added)
            if unseen and not clause["opening"] and answer is not None and (answer or not clause["path"]):
                answer, why = None, "end"
            on_price, unpaid = said(priced)
            need = {symbol} | ({other} if other else SECTOR_ETFS if clause["kind"] == "rank" else set())
            held = [set(values[clause["kind"] == "average"]) for values in shown]
            gone = {name: places for name in sorted(need)
                    if (places := [at for at, names in enumerate(held) if name not in names])}
            if gone and holds is None:
                why = "missing"
            elif why in ("close", "differ") and isinstance(priced, bool):
                why = unpaid if unpaid in ("direction", "stood") else "payout"
            parts.append(dict(symbol=symbol, other=other, test=clause["kind"], up=clause["up"], beside=clause["beside"],
                              holds=holds if isinstance(holds, bool) else None, answer=answer, on_price=on_price,
                              why=why, opening=clause["opening"],
                              **(dict(start=clause["start"]) if why in ("stood", "payout") else {}),
                              **(dict(missing=gone) if why == "missing" else {}),
                              # Why it would be open without a payout too, where nobody needs one to say so.
                              **(dict(besides=unpaid) if why == "payout" and unpaid == "start" else {}),
                              **(dict(payers={name: known for name, known in
                                              payers[clause["kind"] == "average"].items() if name in need})
                                 if why == "payout" else {})))
    return parts


def already(clauses, shown, day, as_of, written, added=None, premarket=False):
    """The `(returns, averages)` a watch was written on, when they made the whole of a test true then already: that it
    is true at its horizon is then nothing new. Whether it lasted, two moments do not say. None when a part was not,
    stood closer to its line than SMALL or has no price of then, and for words about what can only come later ("falls
    further", "opens lower") or a time that had not begun ("after the release", "in the session" before the open).
    The distances from an average follow from the prices at the horizon (`_stood`)."""
    if not written or any(clause["opening"] or clause["only"] == "since" or clause["moment"] == "event" or (
            premarket and (clause["during"] or clause["path"] or clause["moment"] == "open")) for clause in clauses):
        return None
    averages = {symbol: value for clause in clauses if clause["kind"] == "average" for symbol in clause["who"]
                if (value := _stood(clause, symbol, None, written, shown, 0)) is not None}
    plain = [dict(clause, path=False, during=False, start=None, only=None, turn=False) for clause in clauses]
    parts = weigh(plain, [(written, averages)], day, as_of, added=added)
    return (written, averages) if all(part["answer"] for part in parts) else None


def before_open(watch):
    """Whether a watch was written before the regular open of its own day (09:30 New York)."""
    seen = watch.get("first_observed_at")
    return bool(seen) and timestamp(seen).astimezone(ET).strftime("%H:%M") < "09:30"


def written_on(watch, returns):
    """`returns`, those a watch was written on, when that was the session its test is about: another session's are
    measured from another close, so they say nothing of a gain held or a turn made on this one."""
    seen = watch.get("first_observed_at")
    same = not seen or timestamp(seen).astimezone(ET).date().isoformat() == watch["horizon"]["expires_session"]
    return returns if same else {}


# A reason that says an instrument's closing row is not there: "No SPY close row is available".
_DENIED = re.compile(rf"\bno (?P<who>{_ONE}) (?:close|closing|daily)(?: (?:row|price|print|bar|value))? "
                     r"(?:is|was) (?:available|held|supplied|given)", re.I)


def denied(update, watch, packet):
    """`dict(status="row_held", ...)` when the verdict's reason says a closing row is missing that this run holds."""
    day = (watch.get("horizon") or {}).get("expires_session")
    said = _DENIED.search(update.get("reason") or "")
    if not said or watch.get("lifecycle") != "expired" or (watch["horizon"].get("declared") not in CLOSING_HORIZONS):
        return None
    symbol, = _symbols(said["who"])
    rows, daily, averages = bars(packet, day)
    if symbol not in daily:
        return None
    facts = [dict(symbol=symbol, test=test, value=values[symbol], ref=f"{symbol}-{end}", than=[])
             for test, end, values in (("sign", "daily", daily), ("average", "dma50", averages)) if symbol in values]
    return dict(status="row_held", session=day, facts=facts)


def so_far(watch, packet, prior_rows):
    """`dict(status="true_so_far", ...)` when a watch still running has a stated confirmation that one moment makes true
    ("trades lower in the opening hour", `during`), this edition's regular-session prices make it so, and no price of
    it that the analyst was shown has moved against it since the session's first one; else None. An instrument the
    watch names but does not cite has no earlier price here, so one at least must."""
    from .outcomes import _between, _prints  # outcomes reads this module

    horizon, session = watch.get("horizon") or {}, packet["run"]["session"]
    if watch.get("lifecycle") != "active" or horizon.get("expires_session") != session["date"]:
        return None
    clauses = read_for(horizon.get("declared"), watch.get("confirmation"), watch.get("contradiction"))
    # "Closes higher" waits for the close, "stays higher" and "through the session" for all of the way to it, "after the
    # release" for that. "Holds its gain" and "turns lower" are not true for the price standing where it does: how it
    # stood before is needed too.
    if not one_moment(clauses) or any(clause["beside"] or clause["only"] or clause["start"] for clause in clauses):
        return None
    now = timestamp(packet["run"]["target_time"])
    prints = _between(_prints(packet), timestamp(session["open"]), now)
    values = {symbol: row["value"] for symbol, row in prints.items()}
    wrote = {row["topic"]: row["value"] for row in sorted((row for ref, row in prior_rows.items() if (
        ref.endswith("-intraday") and isinstance(row.get("value"), (int, float))
        and timestamp(row["observed_at"]).astimezone(ET).date().isoformat() == session["date"])),
        key=lambda row: timestamp(row["observed_at"]), reverse=True)}  # the earliest one stays
    parts = weigh(clauses, [(values, {})], session["date"], now, wrote)
    if not {part["symbol"] for part in parts} & set(wrote) or not all(part["answer"] for part in parts) or any(
            (values[part["symbol"]] - wrote[part["symbol"]] >= 0) is not part["up"]
            for part in parts if part["symbol"] in wrote):
        return None
    return dict(status="true_so_far", session=session["date"],
                at=max((prints[part["symbol"]]["observed_at"] for part in parts), key=timestamp),
                facts=[dict(symbol=part["symbol"], test="sign", value=values[part["symbol"]],
                            ref=prints[part["symbol"]]["ref"], than=[]) for part in parts])


def judge(watch, packet, prior_rows, key="confirmation"):
    """`dict(status, ...)` for one carried watch's confirmation, or the other side with `key`: `met`, `not_met`, or why
    there is no answer (`running`, `horizon`, `unread`, `payout`, `uncovered`, `undecided`). `by_price` marks an answer
    that counts no payout, given only where one may have been made and every clause is about an average. `prior_rows`
    are the saved prints the analyst was given."""
    horizon = watch.get("horizon") or {}
    if watch.get("lifecycle") != "expired":
        return dict(status="running")
    if horizon.get("declared") not in CLOSING_HORIZONS:
        return dict(status="horizon")
    other = "contradiction" if key == "confirmation" else "confirmation"
    clauses = read_for(horizon["declared"], watch.get(key), watch.get(other))
    if not clauses:
        return dict(status="unread")
    day, as_of = horizon["expires_session"], timestamp(packet["run"]["target_time"])
    rows, daily, averages = bars(packet, day)
    prints = {row["topic"]: row["value"] for ref in [*watch.get("horizon_refs", []), *watch.get("comparator_refs", [])]
              if (row := prior_rows.get(ref)) and ref.endswith("-intraday")}
    averages_alone = all(clause["kind"] == "average" for clause in clauses)
    if not _kept(day, day, as_of) and not averages_alone:
        return dict(status="uncovered", session=day)
    # The completed bars and the last prints before the close, which the analyst was shown, must give the same answer.
    parts = weigh(clauses, [(daily, averages), ({**daily, **prints}, averages)], day, as_of,
                  written_on(watch, {row.get("topic"): row.get("value") for ident, row in (
                      watch.get("values") or {}).items() if ident.endswith("-intraday")}), premarket=before_open(watch),
                  added=added_by_payouts(packet, named(clauses), day, as_of, daily))
    result = _together(part["answer"] for part in parts)
    by_price = False
    # Also when one average's miss is certain and another's may be a payout: the first named alone reads as if the
    # second had held.
    if result is None or (averages_alone and result is False and any(
            part["answer"] is None and part["on_price"] is False for part in parts)):
        result = _together(part["on_price"] for part in parts)
        if result is None or not averages_alone:
            return dict(status="undecided" if result is None else "payout", session=day)
        by_price, parts = True, [dict(part, answer=part["on_price"], holds=part["on_price"]) for part in parts]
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
    # A test fails with one of its parts; `partly` says that not every one is known to have failed.
    partly = result is False and not all(part["answer"] is False for part in parts if not part["beside"])
    return dict(status="met" if result else "not_met", session=day, **(dict(partly=True) if partly else {}),
                **(dict(by_price=True) if by_price else {}),
                facts=[fact for fact in facts if fact["holds"] is result])


def bars(packet, day):
    """The completed daily rows of `day` this run holds: the rows by id, the returns, the distances from the average."""
    rows = {row["id"]: row for row in packet.get("derived", []) if row.get("status") in USABLE
            and row.get("observed_at") == day and isinstance(row.get("value"), (int, float))}
    return rows, *({name.removesuffix(end): row["value"] for name, row in rows.items() if name.endswith(end)}
                   for end in ("-daily", "-dma50"))


def _agrees(settled, ident, result):
    """Whether `result` says no other than what `outcomes` has settled of that side, if it has. A side it leaves open
    for a payout alone is no other than an answer that counts none and says so."""
    status = result["status"] if result["status"] in ("met", "not_met") else "undecided"
    held = settled.get(ident, status)
    return held == status or (held == "payout" and (status == "undecided" or bool(result.get("by_price"))))


def _settled(packet, key="confirmation"):
    """`{watch id: met, not_met, payout or undecided}` for the confirmations (or the other sides) `outcomes` has
    settled on this edition."""
    held = ((packet.get("continuity") or {}).get("watch_outcomes") or {}).get("previous") or {}
    return {item["id"]: {"met": "met", "not_met": "not_met", "partly_met": "not_met",
                         "not_fully_met": "not_met", "payout": "payout"}.get(
        item[key]["state"], "undecided") for item in held.get("items", [])}


def findings(packet, narrative, context, enabled=None):
    """The verdicts whose watch's stated confirmation the completed session contradicts; none while the flag is off."""
    if not (experiments.enabled(FLAG) if enabled is None else enabled):
        return []
    found = []
    try:
        prior = (context or {}).get("prior_state") or {}
        watches = {watch["id"]: watch for watch in prior.get("watches", [])}
        prior_rows = {row["ref"]: row for row in prior.get("snapshots", [])}
        settled, changed = _settled(packet), _settled(packet, "contradiction")
        updates = list(enumerate(narrative.get("watch_updates") or []))
    except Exception as exc:  # any at all, as below
        print(f"Verdict check left out ({type(exc).__name__})", flush=True)
        return found
    for index, update in updates:
        try:
            watch = watches[update["carried_id"]]
            if watch["evaluability"] != "assessable":
                continue  # the rules allowed only "unresolved": not a verdict that prices could contradict
            result = judge(watch, packet, prior_rows)
            if not _agrees(settled, update["carried_id"], result):
                continue  # this page already says how the test ended (`outcomes`), and on more prices than these
            said = update["assessment"]
            if result["status"] != ("not_met" if said == "strengthened" else "met"):
                change = judge(watch, packet, prior_rows, "contradiction")
                if not _agrees(changed, update["carried_id"], change):
                    change = dict(status="undecided")
                if change["status"] == "met" and said in ("strengthened", "unresolved"):
                    result = dict(change, status="change_met")
                elif change["status"] == "not_met" and said == "reversed" and result["status"] != "not_met":
                    result = dict(change, status="change_not_met")
                else:
                    result = denied(update, watch, packet) or (
                        so_far(watch, packet, prior_rows) if said in ("weakened", "reversed") else None)
            if result and result.get("by_price"):  # a row the reason calls missing needs no such reserve
                result = denied(update, watch, packet) or result
            if result:
                finding = dict(path=f"watch_updates[{index}]", carried_id=update["carried_id"],
                               assessment=update["assessment"], **result)
                # The words are stored too: every later page prints these, whatever this module says by then.
                found.append(dict(finding, text=sentence(finding, watch[
                    "contradiction" if finding["status"] in CHANGE else "confirmation"])))
        except Exception as exc:  # any at all: a second look at a verdict must never cost an accepted analysis
            print(f"Verdict check: watch_updates[{index}] left out ({type(exc).__name__})", flush=True)
    return found


CHANGE = ("change_met", "change_not_met")  # findings about what the watch said would change it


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
    status, words = finding["status"], f"“{confirmation.strip().rstrip('.')}”"
    basis, reserve = (("By closing price alone", "; payouts not counted") if finding.get("by_price")
                      else ("On closing prices", ""))
    if status == "row_held":
        return f"This edition does hold the close of {day:%b} {day.day}: " + "; ".join(parts) + "."
    if status == "true_so_far":
        from .render import pacific_time
        return (f"At {pacific_time(finding['at']).split(' Vancouver')[0]} this watch’s stated confirmation, {words}, "
                "was true (" + "; ".join(parts) + ").")
    if status in CHANGE:
        did = ("happened" if status == "change_met" else
               "did not fully happen" if finding.get("partly") else "did not happen")
        return (f"{basis}, what this watch said would change it, {words}, "
                f"{did} on {day:%b} {day.day} ("
                + "; ".join(parts) + f"{reserve}).")
    did = "met" if status == "met" else "not fully met" if finding.get("partly") else "not met"
    return (f"{basis}, this watch’s stated confirmation, {words}, was {did} on {day:%b} {day.day} ("
            + "; ".join(parts) + ("; compared with all eleven sector funds" if ranked else "") + f"{reserve}).")
