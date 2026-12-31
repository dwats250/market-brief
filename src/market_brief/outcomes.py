"""How a watch's own two tests ended, settled in code from the prices an edition holds (flag `watch_outcomes`, off).

A watch says what would confirm it and what would change it. Whether that happened is a fact, and until now it was only
told when a later paid analysis was accepted and spoke of it. Here each side is settled once, by the edition that holds
the prices for its horizon, analysis or not, with one grammar and one judge: `verdict_check`'s.

States of one side: `met`; `partly_met` (at least one comparison true and one false; a companion that did its part,
"alongside NVDA", is not a comparison that came true); `not_met` (every part failed); `not_fully_met` (a part failed, so
the test did, and of another it cannot be said); `too_close` (within the project's SMALL
magnitude, or two prices held disagree); `payout` (a possible payout could change the answer); `evidence_missing` (a
price is not held, or the words ask about the time before the horizon, which is not checked); `needs_judgement` (words
no rule can read). A watch whose horizon has not passed is in `pending`; it is `not_due`. `why` keeps the finer reason.
A state is about the words of the test: nothing here says that an idea was right or wrong, or that an analyst was.

Which prices stand for which horizon:

- a session's close, on the close edition: the last trade of the final fifteen minutes, the rule the analyst's own
  verdicts follow. The next morning, up to the 10:02 edition: that session's completed bars, which must agree with the
  closing trades; when they change the answer both are said;
- the opening hour: a price from its last half hour and one after it, because none is held at its end. What the two
  agree on is told as that and is no answer (`end`): between them a price may have crossed its line and come back.
  Without the first, as after a 10:02 edition whose analysis was refused, the price is missing: one from the open says
  nothing of the end;
- the next interpretation: that edition's own regular-session prices; an event: the first prices after it.

A test that one moment is enough for ("trades lower in the opening hour") is met by the first edition after its writing
that saw it true, whatever the prices of the horizon say (`at`). For a test about the whole way those editions prove
nothing, but the page tells what they saw (`along`). A side that was true on the prices the watch was written on has
those too (`already`): the page then says that it was true at both moments, not that something was met, and nothing of
the time between.

Every accepted watch is followed, also one the limit of three carried watches drops. The record travels where
`first_analysis` does: in the evidence (`continuity.watch_outcomes`), which the page prints as stored, and in the
edition state (`observed.watch_outcomes`), so no later page works it out again. The state of a data-only page is not
kept, so after a rejected premarket the next edition settles the same bars again. It is not in the interpretation
record, which Amon Hen works out again itself, and never in the analyst's request; of both only `evidence_hash`, the
seal of the evidence, is another. Any fault leaves the edition as it is without the switch.
"""

import re
from datetime import date, timedelta

import exchange_calendars as xcals

from . import experiments
from .evidence import ET, NEAR_CLOSE_WINDOW, PLACEHOLDER, SECTOR_ETFS, USABLE, finite, timestamp
from .metrics import dma_distance
from .schedule import checkpoint_kind
from .verdict_check import (
    CLOSING_HORIZONS,
    NAMES,
    added_by_payouts,
    already,
    bars,
    before_open,
    named,
    one_moment,
    read_for,
    weigh,
    written_on,
)

FLAG = "watch_outcomes"
RULE = "watch-outcomes.v1"
MORNING = ("PREMARKET", "OPEN_1M", "OPEN_30M")  # the editions that settle the previous session on completed bars
DECIDED = ("met", "partly_met", "not_fully_met", "not_met")
# What is kept of a watch: `written` holds the returns it was written on; `opened` the session's first prints, for a
# test about the opening; `seen` the prices of every later edition before the horizon, for a test about the way there or
# about one moment of it.
KEPT = ("id", "origin_run_id", "first_observed_at", "hypothesis", "confirmation", "contradiction", "values", "horizon",
        "written", "opened", "seen")
AT_THE_OPEN = timedelta(minutes=5)  # how long after the open a print may still be the opening's (the 9:31 edition's)
BEFORE_THE_HOUR = timedelta(minutes=30)  # how long before the opening hour's end a price may still stand for it
UNREAD = "no read judged it after its horizon"  # of a watch without a result; a read before that may have judged it
FIGURES = 5  # at most this many prices behind one watch on the page
BOTH = "True when written, and"  # of a side that was true at both moments (`already`), then the second; never "still"
# Why a side is open, in the order the first is given when a test is open for several reasons. A payout comes after what
# would leave the test open without one; only `path` and `end` follow it, whose words say how things stood at the
# horizon.
OPEN = (("extent", "needs_judgement"), ("no_gain", "needs_judgement"), ("stood", "needs_judgement"),
        ("direction", "needs_judgement"),
        ("missing", "evidence_missing"), ("start", "evidence_missing"), ("differ", "too_close"), ("close", "too_close"),
        ("payout", "payout"), ("path", "evidence_missing"), ("end", "evidence_missing"))
STOOD = ("path", "end")  # those whose words say that
# Words that make the day's move of the instruments they name beside the point, or only a part of it.
NOT_A_PRICE = re.compile(r"yield|curve|inflation|premarket level|session lows?|average|DMA|sectors?\b|mega-?caps?|"
                         r"peers|group|most|others?\b|instruments|defensives?|equities|index|opens?\b|first prints",
                         re.I)


# --- the prices of an edition -------------------------------------------------------------------------------------

def _before(packet):
    """The session before this run's own. After the close `run.session.previous_session` is the day's own session."""
    return xcals.get_calendar("XNYS").previous_session(packet["run"]["session"]["date"]).date().isoformat()


def _prints(packet):
    """`{symbol: dict(value, average, ref, observed_at, status)}` for this run's usable prints of its own session.
    `average` is the distance from the fifty-session average with that trade counted as the day's close."""
    session = packet["run"]["session"]
    # The average's own 49 sessions, none missing: a gap moves it, and may put the price on its other side.
    window = [day.date().isoformat() for day in xcals.get_calendar("XNYS").sessions_window(_before(packet), -49)]
    closes = {row["symbol"]: row for row in packet.get("history", [])}
    found = {}
    for row in packet.get("observations", []):
        if (row.get("frequency") != "intraday" or row.get("status") not in USABLE or not finite(row.get("value"))
                or row.get("unit") != "%" or "T" not in str(row.get("observed_at") or "")
                or timestamp(row["observed_at"]).astimezone(ET).date().isoformat() != session["date"]):
            continue
        found[row["topic"]] = dict(value=row["value"], ref=row["id"], observed_at=row["observed_at"],
                                   status=row["status"])
        held = closes.get(row["topic"]) or {}
        if len(held.get("closes") or []) >= 49 and list(held["dates"][-49:]) == window:
            price = held["closes"][-1] * (1 + row["value"] / 100)
            found[row["topic"]]["average"] = dma_distance(price, (sum(held["closes"][-49:]) + price) / 50)
    return found


def _between(prints, first, last):
    return {symbol: row for symbol, row in prints.items() if first <= timestamp(row["observed_at"]) <= last}


def _as_shown(prints, averages=True):
    """`(returns, averages)` as `verdict_check.weigh` reads them."""
    return ({symbol: row["value"] for symbol, row in prints.items()},
            {symbol: row["average"] for symbol, row in prints.items() if "average" in row} if averages else {})


def _mentioned(text):
    return [NAMES.get(word.lower(), word) for word in
            re.findall(r"\b(?:[A-Z]{2,5}|" + "|".join(f"(?i:{name})" for name in NAMES) + r")\b", text)]


def _happened(part):
    """A part of a test that came true. A companion ("alongside NVDA") that did its part is not one: it is the backdrop,
    often there already when the watch was written, and the question was whether the others joined it."""
    return not part["beside"] and bool(part["answer"])


def _failed(part):
    """A part that did not happen. A companion that did otherwise is one, though it never refutes the test."""
    return part["answer"] is False or part["why"] == "companion"


def _halves(found):
    """`(those that did, those that did not)`, the parts of one side. Where all that is known is how things stood at the
    horizon (`STOOD`), it is those that did there."""
    if found["why"] not in STOOD:
        return [part for part in found["parts"] if _happened(part)], [part for part in found["parts"] if _failed(part)]
    stood = [part for part in found["parts"] if part["why"] in STOOD]
    return ([part for part in stood if part["holds"] and not part["beside"]],
            [part for part in found["parts"] if part["why"] == "companion" or part in stood and part["holds"] is False])


def _partly(found):
    """Whether some of a side did and some did not: of the test, or of how it stood at the horizon."""
    return all(_halves(found)) and (found["state"] == "partly_met" or found["why"] in STOOD)


def _all_failed(found):
    """Whether every part of a side is known to have failed, whatever its companions did."""
    return found["state"] == "not_met"


# --- one watch ----------------------------------------------------------------------------------------------------

def side(watch, key, shown, day, as_of, packet=None):
    """The outcome of one side of a watch: `dict(state, why, parts)`; `shown` is empty when no price is held at all.
    `packet` gives the closes by which a payout of known amount is counted, at the horizon and on the way to it.
    `stays` marks a side that is true by words of staying without a time ("stays lower"): nothing is said of the way."""
    other = "contradiction" if key == "confirmation" else "confirmation"
    clauses = read_for(watch["horizon"]["declared"], watch.get(key), watch.get(other))
    if not clauses:
        return dict(state="needs_judgement", why="words", parts=[])
    opened, wrote, shown = watch.get("opened"), written_on(watch, watch.get("written")), shown or [({}, {})]

    def counted(returns):
        return packet and added_by_payouts(packet, named(clauses), day, as_of, returns)
    added = counted(shown[-1][0])
    parts = weigh(clauses, shown, day, as_of, wrote, opened=opened and [_as_shown(opened), shown[0]],
                  premarket=before_open(watch), added=added, unseen=watch["horizon"]["declared"] == "OPENING_HOUR")
    found = (None if all(part["answer"] for part in parts)
             else _at_one_moment(clauses, watch, day, as_of, counted)) or _state(
                 parts, clauses, watch, day, as_of, counted)
    if found["state"] == "met" or found["why"] == "end" and not _halves(found)[1]:
        if then := already(clauses, shown, day, as_of, wrote, added, before_open(watch)):
            found["already"] = _evidence(found, {(symbol, measure): dict(value=value) for measure, values in zip(
                ("return", "average"), then, strict=True) for symbol, value in values.items()})
        if any(clause["moment"] is None and (clause["start"] == "same" or clause["only"] == "refute")
               for clause in clauses):
            found["stays"] = True
    return found


def _state(parts, clauses, watch, day, as_of, counted):
    """`dict(state, why, parts)` of one side, from its parts at the horizon."""
    false = [part for part in parts if _failed(part)]
    true = [part for part in parts if _happened(part)]
    if false and true:
        return dict(state="partly_met", why=None, parts=parts)
    if any(part["answer"] is False for part in parts):
        whole = all(part["answer"] is False for part in parts if not part["beside"])
        return dict(state="not_met" if whole else "not_fully_met", why=None, parts=parts)
    if all(part["answer"] for part in parts):
        return dict(state="met", why=None, parts=parts)
    # A part the prices speak against is the reason before one they speak for.
    against = [part for part in parts if part["why"] in dict(OPEN) and False in (part["holds"], part["on_price"])]
    reasons = {part["why"] for part in against or parts}
    why, state = next(pair for pair in OPEN if pair[0] in reasons)
    found = dict(state=state, why=why, parts=parts)
    stood = not _halves(found)[1]
    along = _along(clauses, watch, day, as_of, counted) if why == "path" and (stood or one_moment(clauses)) else None
    return dict(found, along=along) if along else found


def _way(watch, since_written=False):
    """The prices of the editions on the way to a watch's horizon, in their order. The one it was written on is among
    them where the time it asks about had begun (`_followed`)."""
    wrote = timestamp(watch["first_observed_at"]) if since_written else None
    return sorted((row for row in watch.get("seen") or [] if not wrote or timestamp(row["at"]) > wrote),
                  key=lambda row: timestamp(row["at"]))


def _at_one_moment(clauses, watch, day, as_of, counted):
    """A side met by the first edition after its writing at which the whole of it was true, where one moment is enough
    (`one_moment`); `at` is that edition's time. None when no edition saw it, which says nothing of the time between."""
    if one_moment(clauses):
        for row in _way(watch, since_written=True):
            prices = _as_shown(row["prints"])
            parts = weigh(clauses, [prices], day, as_of, written_on(watch, watch.get("written")),
                          premarket=before_open(watch), added=counted(prices[0]))
            if all(part["answer"] for part in parts):
                return dict(state="met", why=None, parts=parts, at=row["at"])
    return None


def _along(clauses, watch, day, as_of, counted):
    """What the earlier editions' prices say of a test about the way to its horizon: how many were held, at how many the
    whole test was true, why it could not be said at others (`open`, a reason for each), where a part that asks for all
    of the way was not true (`against`), and whether another part ever did otherwise (`apart`), which its words allow.
    It was not true at the rest. An edition without one of the prices is left out, unless another speaks against the
    test. All this never makes it met, for nothing is held between two editions, and a contrary price is told as it is,
    beside the horizon's answer."""
    told = dict(editions=0, true=0, open=[], first=None, against=[], apart=False)
    for row in _way(watch, since_written=one_moment(clauses)):
        returns, averages = _as_shown(row["prints"])
        whole, rest = ([part for clause in clauses if not clause["opening"] and chosen is (
            clause["path"] and not clause["beside"]) for part in weigh(
                [dict(clause, path=False, start=None)], [(returns, averages)], day, as_of,
                written_on(watch, watch.get("written")), premarket=before_open(watch), added=counted(returns))]
            for chosen in (True, False))
        parts, false = [*whole, *rest], [part for part in whole if part["answer"] is False]
        if not false and any(part["why"] == "missing" for part in parts):
            continue
        told["editions"] += 1
        told["first"] = told["first"] or row["at"]
        told["apart"] |= any(map(_failed, rest))
        if all(part["answer"] for part in parts):
            told["true"] += 1
        elif not any(part["holds"] is False for part in parts):
            reasons = {part["why"] for part in parts if part["why"]}
            told["open"].append(reasons.pop() if len(reasons) == 1 else "several")
        if false:
            values = averages if false[0]["test"] == "average" else returns
            told["against"].append(dict(at=row["at"], prices=[
                dict(symbol=symbol, value=values[symbol], measure="average" if values is averages else "return")
                for symbol in (false[0]["symbol"], false[0]["other"]) if symbol]))
    return told if told["editions"] else None


def _level(confirmation, contradiction):
    """The watch as a whole, from the states of its two sides."""
    if confirmation == contradiction == "met":
        return "both_met"
    if "met" in (confirmation, contradiction):
        return "confirmation_met" if confirmation == "met" else "contradiction_met"
    if confirmation == contradiction == "partly_met":
        return "both_partly"
    if {confirmation, contradiction} <= {"partly_met", "not_fully_met", "not_met"}:
        return "neither_met"
    return "not_decided"


def settle(watch, shown, rows, basis, packet):
    """One watch with both sides settled. `rows` are the prices behind it, `{(symbol, measure): row}`."""
    run, horizon = packet["run"], watch["horizon"]
    day, as_of = horizon["expires_session"], timestamp(run["target_time"])
    item = {key: watch[key] for key in KEPT if key in watch}  # its two sides are replaced below
    for symbol, row in (watch.get("opened") or {}).items():
        base = {key: row[key] for key in ("ref", "observed_at", "status")}
        rows = rows | {(symbol, "open"): dict(base, value=row["value"])} | (
            {(symbol, "open_average"): dict(base, value=row["average"])} if "average" in row else {})
    item.update({key: dict(words=words(watch, key), **side(watch, key, shown, day, as_of, packet))
                 for key in ("confirmation", "contradiction")})
    item.update(basis=basis, level=_level(item["confirmation"]["state"], item["contradiction"]["state"]),
                settled=dict(run_id=run.get("run_id"), checkpoint=run["checkpoint"], at=run["target_time"]))
    for key in ("confirmation", "contradiction"):
        then = next((row["prints"] for row in _way(watch) if row["at"] == item[key].get("at")), None)
        item[key]["evidence"] = _evidence(item[key], rows if then is None else _as_rows(then))
    item["reader"] = reader_line(item)
    return item


def _as_rows(prints, measure="return"):
    """Prices of one moment as rows behind a watch: `{(symbol, measure): row}`, with the distances from the average."""
    rows = {(symbol, measure): {key: row[key] for key in ("value", "ref", "observed_at", "status")}
            for symbol, row in prints.items()}
    return rows | {(symbol, "average"): dict(rows[symbol, measure], value=row["average"])
                   for symbol, row in prints.items() if "average" in row}


def _evidence(found, rows):
    """The prices the page shows for one side, each with its row and clock: those its test compares and, for words no
    rule can read, those of the instruments they name, when they are few and a price is what the words are about."""
    wanted = []
    for part in found["parts"]:
        measure = "average" if part["test"] == "average" else "return"
        if part["opening"]:
            measure = "open_average" if measure == "average" else "open"
        names = [name for name in (part["symbol"], part["other"]) if name]
        # What is said of the prices on both sides of an unseen end shows both.
        wanted += [(name, "before") for name in names if found["why"] in (*STOOD, "differ") and not part["opening"]]
        wanted += [(name, measure) for name in names]
    rivals, ranked = [], [part for part in found["parts"] if part["test"] == "rank"]
    for measure in ("before", "return") if ranked else ():  # what a rank is decided by: the best or weakest other fund
        up = ranked[0]["up"]
        others = sorted((rows[symbol, measure]["value"], symbol)
                        for symbol in SECTOR_ETFS - {part["symbol"] for part in ranked} if (symbol, measure) in rows)
        if others and any(kind == measure for _, kind in wanted):
            rivals.append((others[-1 if up else 0][1], measure))
    wanted += rivals
    if not found["parts"] and not NOT_A_PRICE.search(found["words"]):
        symbols = list(dict.fromkeys(_mentioned(found["words"])))
        if len(symbols) <= 3 and all((symbol, "return") in rows for symbol in symbols):
            wanted = [(symbol, "return") for symbol in symbols]
    return [dict(rows[key], symbol=key[0], measure=key[1],
                 **(dict(rival=f"{'best' if up else 'weakest'} other sector fund") if key in rivals else {}))
            for key in dict.fromkeys(wanted) if key in rows]


# --- the reader's words -------------------------------------------------------------------------------------------

def words(watch, key):
    """One side's own words, at the values its author saw."""
    from .render import formatted  # render imports this module's caller
    values = watch.get("values") or {}

    def value(match):
        row = values.get(match[1])
        return formatted(row) if row and "value" in row and "unit" in row else "the stated value"
    return PLACEHOLDER.sub(value, str(watch.get(key) or "")).strip().rstrip(".")


def _names(symbols, word="and"):
    symbols = list(dict.fromkeys(symbols))
    return symbols[0] if len(symbols) == 1 else ", ".join(symbols[:-1]) + f" {word} " + symbols[-1]


def _figure(row):
    from .render import formatted
    text = formatted(dict(value=row["value"], unit="%"))
    name = f"{row['rival']} {row['symbol']}" if row.get("rival") else row["symbol"]
    return f"{name} {text}" + (" from its 50-day average" if row["measure"].endswith("average") else "") + (
        " at the open" if row["measure"].startswith("open") else "")


def _did(found):
    """"XLP did, XLV did not" for a test of which some was true."""
    done, not_done = ([part["symbol"] for part in half] for half in _halves(found))
    if set(done) & set(not_done):
        return "part of it happened"  # one fund on both sides: "XLK did, XLK did not" would say nothing
    return f"{_names(done)} did, {_names(not_done)} did not"


def _payout(parts, day):
    """Why a payout leaves a test open: dates are listed, or, more often, none are held. How large one could have been
    is not known here, so nothing is said of whether it was the reason. Where the prices say yes, a word more is needed:
    what a payout puts in doubt is how it stood when the watch was written."""
    said = []
    for known, words, spell in (
            ("listed", "{} may have begun trading without a payout {}", "inside the average’s 50 sessions"),
            ("unknown", "we hold no confirmed payout dates for {} that cover {}", "the average’s 50 sessions")):
        for average in (False, True):
            names = sorted({name for part in parts if (part["test"] == "average") is average
                            for name, why in part["payers"].items() if why == known})
            if names:
                names = "some sector funds" if len(names) > 3 and set(names) <= SECTOR_ETFS else _names(names)
                said.append(words.format(names, spell if average else f"on {_day(day)}" if known == "listed"
                                         else _day(day)))
    before = {}
    for part in parts:
        if part["holds"]:
            # A word of staying asks for its own side before, every other word for the other side.
            above = part["up"] is (part.get("start") == "same")
            stood = ("ahead" if above else "behind") if part["other"] else "higher" if above else "lower"
            before.setdefault(stood, []).append(part["symbol"])
    for stood, turned in before.items():
        said[-1] += f", and a payout alone may be why {_names(turned)} stood {stood} before"
    return " and ".join(said)


HOUR_PLACES = {(0,): "the last half hour of the opening hour", (1,): "after the opening hour",
               (0, 1): "the last half hour of the opening hour or from after it"}


def _missing_hour(parts):
    """Which of an opening hour's two prices is not held: the line may well show the other one."""
    places = {}
    for part in parts:
        for symbol, gone in part["missing"].items():
            places.setdefault(symbol, set()).update(gone)
    grouped = {}
    for symbol, gone in places.items():
        grouped.setdefault(tuple(sorted(gone)), []).append(symbol)
    return "we hold " + " and ".join(f"no {_names(symbols, 'or')} price from {HOUR_PLACES[gone]}"
                                     for gone, symbols in grouped.items())


def _reason(found, item):
    """Why one side is open, in a few words."""
    basis = item["basis"]
    parts = [part for part in found["parts"] if part["why"] == found["why"]]
    if found["why"] == "missing":
        if first := [symbol for part in parts if part["opening"] for symbol in part["missing"]]:
            return f"we hold no {_names(first, 'or')} price from the open"
        if averages := [part["symbol"] for part in parts if part["test"] == "average"]:
            return f"we hold no distance of {_names(averages, 'or')} from its 50-day average at that time"
        if basis == "either_side":
            return _missing_hour(parts)
        gone = _names((symbol for part in parts for symbol in part["missing"]), "or")
        return {"closing_prints": f"no {gone} price in the last 15 minutes",
                "completed_bars": f"no closing price of {gone} is held", "edition": f"no {gone} price is held"}[basis]
    if found["why"] in STOOD:
        return _stood_and_before(found, item)
    if found["why"] == "differ" and basis == "either_side":
        return "it changed around the end of the hour"
    if found["why"] == "close":
        tight = [name for part in parts for name in (part["symbol"], part["other"]) if name]
        return f"{_names(tight)} too close to call"
    if found["why"] == "payout":
        # What would leave it open without a payout is said first: then only the time before the horizon is left.
        # Not where a part would have failed without the payout: then the payout is the only reason. Nor for a companion
        # that did otherwise, whose words do not ask about the time before.
        failed = any(part["on_price"] is False for part in found["parts"])
        began = [part for part in parts if part.get("besides") == "start"]
        beside = any(part["why"] == "path" or part["why"] == "payout" and part["on_price"] is None
                     and part not in began and not part["beside"] for part in found["parts"])
        first = "" if failed else (_unwritten(began, item) + ", and " if began else "") + (
            "the time before was not checked, and " if beside else "")
        return first + _payout(parts, item["horizon"]["expires_session"])
    if found["why"] == "no_gain":
        return f"{_names(part['symbol'] for part in parts)} had no gain when this was written"
    if found["why"] == "stood":
        return f"{_names(map(_stood, parts))} when this was written"
    if found["why"] == "start":
        return _unwritten(parts, item)
    return dict(words="not a test a rule can read", extent="some gain remains, and it does not say how much is enough",
                direction="not a test a rule can read", differ="the prices held disagree")[found["why"]]


def _unwritten(parts, item):
    """Which price is missing where the words say how it stood when the watch was written."""
    held = written_on(item, item.get("written") or {})
    gone = [name for part in parts for name in (part["symbol"], part["other"]) if name and name not in held]
    names = f"{_names(gone, 'or')} price" if gone else (
        "price of every sector fund" if any(part["test"] == "rank" for part in parts) else "price")
    return f"we hold no {names} of that session from when this was written"


def _stood(part):
    """How one part whose words say how it stood when the watch was written did stand then."""
    symbol, other, up, stays = part["symbol"], part["other"], part["up"], part["start"] == "same"
    if other and up is stays:
        return f"{symbol} had no lead over {other}" if up else f"{symbol} was already behind {other}"
    if other:
        return f"{symbol} was not behind {other}" if stays else f"{symbol} was already ahead of {other}"
    was = "was not" if stays else "was already"
    if part["test"] == "rank":
        return f"{symbol} {was} the {'strongest' if up else 'weakest'} sector fund"
    if part["test"] == "flat":
        return f"{symbol} {was} near its prior close"
    return (f"{symbol} {'was not' if stays else 'already stood'} {'above' if up else 'below'} its "
            f"{'50-day average' if part['test'] == 'average' else 'prior close'}")


def _where(item):
    """The prices that stand for a watch's horizon, in words."""
    return {"either_side": "at the prices before and after the hour ended", "edition": f"at {_clock(item)}"}[
        item["basis"]] if item["basis"] in ("either_side", "edition") else "at the close"


def _stands(found):
    """What can still be told of a test whose words ask for more than its horizon's prices show (`STOOD`): whether it
    was true at them."""
    done, not_done = _halves(found)
    return "true" if not not_done else "partly true" if done else "not true"


def _at_horizon(found, item):
    return f"{_stands(found)} {_where(item)}"


def _looked(along, basis):
    """At how many of the earlier editions a test was true, and at how many it could not be said, and why not."""
    count, true, left = along["editions"], along["true"], along["open"]
    before = "before the hour ended" if basis == "either_side" else "before"
    unsaid = {"close": "too close to call", "payout": "left open by a possible payout"}.get(
        left[0] if len(set(left)) == 1 else None, "undecided")
    if true:
        since = before if basis == "either_side" else f"since {_time(along['first'])}"
        rest = "the rest" if true + len(left) == count else f"{len(left)} of them"
        return f"also true at {true} of the {count} editions {since}" + (f", and {unsaid} at {rest}" if left else "")
    if left:
        some = "all" if len(left) == count else f"{len(left)} of the"
        return f"{unsaid} at {'the one edition' if count == 1 else f'{some} {count} editions'} {before}"
    return f"{'not true at the one edition' if count == 1 else f'true at none of the {count} editions'} {before}"


def _unchecked(found, basis):
    """What stays unknown of a test about the time before its horizon, after what the earlier editions saw of it."""
    if not (along := found.get("along")):
        return "the time before was not checked"
    # The prices before and after the hour's end, which the line has named, are most of what an opening hour has.
    seen = f"{_looked(along, basis)}; " if basis != "either_side" or along["open"] else ""
    return f"{seen}the time between was not checked"


def _time(at):
    """A clock on the page's own time."""
    from .render import pacific_time
    return pacific_time(at).split(" Vancouver")[0]


def _way_there(along, label, basis):
    """`(label, words)` for a test about the whole way to a horizon at which it was true."""
    count, first, hour = along["editions"], _time(along["first"]), basis == "either_side"
    if along["against"]:
        told = "; ".join(f"{_time(row['at'])}: " + " against ".join(map(_figure, row["prices"]))
                         for row in along["against"][:2])
        return f"{label}, not all the way", f"it was not true at {told}"
    ended = " before the hour ended" if hour else " before"
    before = (f"at the one edition{ended}, {first}" if count == 1
              else f"at {'both' if count == 2 else f'all {count}'} editions{ended}, from {first}")
    if along["true"] == count:
        return "True at every price held", "true " + (
            f"{before}, and at the prices after it" if hour else f"at the end and {before}") + (
            "; the time between was not checked")
    return label, f"{_looked(along, basis)}; the time between was not checked"


def _stood_and_before(found, item):
    """How a "changes it" stood that asks for more than its horizon's prices show (`STOOD`), and what the earlier
    editions saw of it: what the label and the line of a confirmation say, in one."""
    stood, some = _at_horizon(found, item), f": {_did(found)}" if _partly(found) else ""
    if found["why"] == "end":
        return f"{stood}{some}{_then(found)}"
    if (along := found.get("along")) and not _halves(found)[1]:
        label, words = _way_there(along, stood, item["basis"])
        return words if along["true"] == along["editions"] else f"{label}{':' if along['against'] else ';'} {words}"
    return f"{stood}{some}; {_unchecked(found, item['basis'])}"


def _change(item):
    """What the line of an open watch says of its "changes it", if some of it came true or stood so on both sides of the
    hour's end; else ""."""
    change = item["contradiction"]
    if change["state"] == "partly_met":
        return f". Changes it: “{change['words']}”, of which {_did(change)}"
    if change["why"] in STOOD and _halves(change)[0]:
        return f". Changes it: “{change['words']}”, {_stood_and_before(change, item)}"
    return ""


def _on_the_way(found):
    """That nothing is said of the way to the horizon, for words of staying without a time ("stays lower")."""
    return f"; the time {'between' if found.get('already') else 'before'} was not checked" if found.get("stays") else ""


def _by_then(item, *sides):
    """The moment a side is told of that failed, or half failed: its words may allow an earlier hour at which it was so
    ("trades positive"). "" for an opening, which is over by then, and for a whole opening hour, refuted inside it."""
    return "" if item["basis"] == "either_side" or any(
        part["opening"] for found in sides for part in found["parts"]) else f" {_where(item)}"


def _then(found):
    """That a side was true already when its watch was written, where the label does not say it; else ""."""
    return ", true already when written" if found.get("already") else ""


def reader_line(item):
    """`dict(label, text)`: one watch as the page says it. The contradiction is always the watch's own "changes it"."""
    confirm, change = item["confirmation"], item["contradiction"]
    asked, turned = (f"“{found['words']}”" for found in (confirm, change))
    level, basis, told = item["level"], item["basis"], [confirm, change]
    if level == "confirmation_met":
        label, text, told = "Confirmation met", asked + _on_the_way(confirm), [confirm]
        if confirm.get("already"):
            label = f"{BOTH} {_where(item) if 'at' not in confirm else 'at ' + _latest(confirm['evidence'])}"
    elif level == "contradiction_met":
        label, text, told = "“Changes it” met", turned + _then(change) + _on_the_way(change), [change]
    elif level == "both_met":
        label, text = "Both conditions met", (f"{asked}{_then(confirm)}; changes it: {turned}{_then(change)}"
                                              f"{_on_the_way(confirm) or _on_the_way(change)}")
    elif confirm["state"] == "partly_met":
        label, text, told = f"Partly met{_by_then(item, confirm)}", f"{asked}: {_did(confirm)}", [confirm]
        if change["state"] == "partly_met":
            text += f". Changes it: {turned}, of which {_did(change)}"
            told = [confirm, change]
    elif level == "neither_met":
        label = (f"Neither condition {'met' if _all_failed(confirm) and _all_failed(change) else 'fully met'}"
                 + _by_then(item, confirm, change))
        text = f"{asked}; changes it: {turned}"
        if change["state"] == "partly_met":
            text += f", of which {_did(change)}"
    elif confirm["state"] in ("not_met", "not_fully_met"):
        label = f"Confirmation not {'met' if _all_failed(confirm) else 'fully met'}{_by_then(item, confirm)}"
        text = f"{asked}. Changes it: {turned}, {_reason(change, item)}"
    else:
        label, text, told = "Not decided", f"{asked}: {_reason(confirm, item)}", [confirm]
        if confirm["why"] in STOOD:  # the part that is known comes first
            label = _at_horizon(confirm, item)
            label = f"{BOTH} {_where(item)}" if confirm.get("already") else label[0].upper() + label[1:]
            said = [_did(confirm)] if _partly(confirm) else []
            if confirm["why"] == "path":
                said.append(_unchecked(confirm, basis))
            text = f"{asked}: {'; '.join(said)}" if said else asked + _on_the_way(confirm)
            if (along := confirm.get("along")) and not _halves(confirm)[1]:
                label, words = _way_there(along, label, basis)
                text = f"{asked}: {words}"
        if changed := _change(item):
            text, told = text + changed, [confirm, change]
    prices = {}  # those of one moment together: when it was written, the opening's, earlier ones, the horizon's
    for row in (row for found in told for row in found.get("already") or ()):
        prices.setdefault(f"At {_time(item['first_observed_at'])}, when written: ", {})[_figure(row)] = None
    for _, row, found in sorted(((
            0 if row["measure"].startswith("open") else 1 if row["measure"] == "before" or "at" in found else 2,
            row, found) for found in told for row in found["evidence"]), key=lambda each: each[0]):
        prices.setdefault(_when(row, found, item), {})[_figure(row)] = None
    closing = basis in ("closing_prints", "completed_bars") and len(prices) > 1
    for when, figures in prices.items():
        text += f". {when or 'At the close: ' * closing}" + ", ".join([*figures][:FIGURES])
    if earlier := item.get("earlier"):
        said = {"confirmation_met": "the confirmation was met", "contradiction_met": "“changes it” was met",
                "both_met": "both conditions were met", "neither_met": "neither condition was fully met",
                "both_partly": "both conditions were partly met"}.get(earlier["level"], "it was not decided")
        text += f". On the last trades before the close {said}"
    return dict(label=label, text=text + ".")


def _rows(item):
    """The prices of its horizon behind a watch: a side that an earlier moment met (`at`) has only those of that."""
    return [row for key in ("confirmation", "contradiction") for row in item[key]["evidence"]
            if "at" not in item[key] and row["measure"] != "before"]


def _latest(rows):
    return _time(max((row["observed_at"] for row in rows), key=timestamp))


def _clock(item):
    """The clock of the latest price of its horizon behind a watch."""
    return _latest(_rows(item))


def _when(row, found, item):
    """The clock that a price is shown behind, "" for none: those of the close need none while no others stand beside
    them, and the opening's say so themselves. Those of any other moment stay on the page all day beside later ones."""
    if row["measure"].startswith("open"):
        return ""
    if "at" in found or row["measure"] == "before":
        return f"At {_latest(other for other in found['evidence'] if other['measure'] == row['measure'])}: "
    return f"At {_clock(item)}: " if item["basis"] in ("either_side", "edition") else ""


def _day(day):
    return f"{date.fromisoformat(day):%b} {date.fromisoformat(day).day}"


def _told(items):
    """The watches something can be said of: a result, a figure or a reason other than words no rule reads."""
    return [item for item in items if item["level"] != "not_decided" or item["confirmation"]["why"] != "words"
            or item["confirmation"]["evidence"] or _change(item)]


def _payout_note(told):
    """What the reason "payout" leaves unsaid, once for a group of lines."""
    return ["A payout lowers a price, so a fall or a lag is left open where our dates do not rule one out"
            ] if any("payout" in item["reader"]["text"] for item in told) else []


def _lines(items):
    """One line a watch; those nothing can be said of are only counted, at the end."""
    said = [item["reader"] for item in _told(items)]
    if left := len(items) - len(said):
        more = "other " if said else ""
        said.append(dict(label="Not decided", text=f"{left} {more}{'watch' if left == 1 else 'watches'}: "
                         + ("not a test a rule can read." if left == 1 else "not tests a rule can read.")))
    return said


def groups(record, packet):
    """What the page prints, in its order: a heading, one line a watch, and which prices were used."""
    from .render import pacific_time
    found = []
    if previous := record.get("previous"):
        told, note = _told(previous["items"]), f"On completed closing prices of {_day(previous['session'])}"
        if any(item["basis"] != "completed_bars" for item in told):
            note = (f"On completed closing prices of {_day(previous['session'])} where held, otherwise on the last "
                    "trades before the close")
        found.append((f"How {date.fromisoformat(previous['session']):%A}’s watches ended", previous["items"],
                      [note, *_payout_note(told)] if told else []))
    if items := record.get("today"):
        notes, told = [], _told(items)
        rows = [row for item in told if item["basis"] == "closing_prints" for row in _rows(item)]
        if any(item["basis"] == "closing_prints" for item in told):
            delayed = " (delayed)" if any(row["status"] != "AVAILABLE" for row in rows) else ""
            notes.append(f"Close: the last trades before it{delayed}, not official closing prices")
        if hour := next((item for item in told if item["basis"] == "either_side" and item.get("clocks")), None):
            first, last = (pacific_time(clock).split(" Vancouver")[0] for clock in hour["clocks"])
            notes.append(f"Opening hour: prices at {first} and {last} Vancouver time, either side of its end")
        elif hour := next((item for item in told if item["basis"] == "either_side" and _rows(item)), None):
            notes.append(f"Opening hour: prices at {_clock(hour)} Vancouver time, after its end")
        if later := [item for item in told if item["basis"] == "edition"]:
            clocks = [_clock(item) for item in later if _rows(item)]
            notes.append("Other horizons: the first prices collected after them"
                         + (f", at {_names(clocks)} Vancouver time" if clocks else ""))
        notes += _payout_note(told)
        done = checkpoint_kind(packet["run"]["checkpoint"]) == "close"
        found.append(("How this session’s watches ended" if done else "This session’s watches that have ended",
                      items, notes))
    return [dict(heading=heading, lines=_lines(items),
                 note=". ".join([*notes, "This is about each stated test, not the idea behind it"]) + ".")
            for heading, items, notes in found]


def gives_a_result(item):
    """Whether the page's line for one watch is a result: only "Not decided" is none. "True at every price held" and
    "True at the close" say how a test stood at its horizon (`STOOD`), though never that it was met."""
    confirm = item["confirmation"]
    return item["level"] != "not_decided" or confirm["state"] in DECIDED or confirm.get("why") in STOOD


def answer(item):
    """One watch's answer without the page's words, for a record that keeps and counts it: its level, which prices gave
    it (`basis`), and of each side the state, the reason, how it stood where only that is known, and whether it was true
    `already` when the watch was written."""
    def side(found):
        return {key: value for key, value in dict(
            state=found["state"], why=found["why"], stood=_stands(found) if found["why"] in STOOD else None,
            already=bool(found.get("already"))).items() if value}
    return dict(level=item["level"], basis=item["basis"], confirmation=side(item["confirmation"]),
                contradiction=side(item["contradiction"]))


def told_apart(packet):
    """Whether this edition ran with the switch on, told by the key in its evidence: later pages are drawn from it."""
    return FLAG in (packet.get("continuity") or {})


def _ended(packet):
    """The watches of the outcome record whose horizon has passed, decided or not: `{id: item}`."""
    record = (packet.get("continuity") or {}).get(FLAG) or {}
    return {item["id"]: item for item in [*((record.get("previous") or {}).get("items") or []),
                                          *(record.get("today") or [])]}


def _settled(packet):
    """Those this page gives a result of ours."""
    return {ident: item for ident, item in _ended(packet).items() if gives_a_result(item)}


def depth_beside(depth, packet):
    """The view of the detailed record (`analysis_depth`) on a page with our own results: the same words apart, and
    nothing that calls a watch unjudged whose result stands above, nor a read's "unresolved" of one that has ended
    (`without_read`). Its rows know a watch by its question alone."""
    ended, told = ({item["hypothesis"] for item in found(packet).values()} for found in (_ended, _settled))

    def beside(row):
        if row["detail"] == "ended without a verdict":
            row = dict(row, detail=UNREAD)
        if row["kind"] != "watch" or row["text"] not in ended:
            return row
        row = dict(row, history=[found for found in row["history"] if found["status"] != "unresolved"])
        if row["text"] not in told:
            return row
        row = dict(row, prints=[])  # the page says "not judged" beside them
        return dict(row, outcome="our result stands above", detail="") if row["outcome"] == "no verdict" else row
    depth = dict(depth or {})
    if calls := depth.get("earlier_calls"):
        depth["earlier_calls"] = dict(calls, rows=[beside(row) for row in calls["rows"]])
    if prints := depth.get("watch_prints"):
        depth["watch_prints"] = dict(prints, entries=[row for row in prints["entries"] if row["raw"] not in told])
    return depth or None


def without_read(watches, packet):
    """Earlier watches as the page shows them. What the read said of one it left "unresolved" is no ending, and mostly
    from before the horizon ("the session test runs to the close"). Once our block has a line on the watch, a result or
    "Not decided", it would be a second ending or call an ended watch running, so it goes. A verdict of the read stays
    (`said_before_the_end`), and so does every word on a watch we have no line on."""
    ended = _ended(packet)
    return [dict(watch, assessment="", reason="", check="")
            if watch["id"] in ended and watch["assessment"] == "unresolved" else watch for watch in watches]


def said_before_the_end(ident, packet, said_at):
    """What stands before the words of a verdict beside our line on the same watch, when the read gave it before the
    horizon had passed: whose words they are and of what hour. That its test was still ahead was true then. Every such
    verdict is named, because no list of phrases would find them all; "" for any other."""
    from .render import pacific_time
    watch = _ended(packet).get(ident)
    if not watch or timestamp(said_at) >= timestamp(watch["horizon"]["expires_at"]):
        return ""
    return f"our {pacific_time(said_at).split(' Vancouver')[0]} read, before the watch ended: "


def retired_groups(retired, packet):
    """The earlier watches a read carried no further, as the page's drawer counts them: `dict(watches, ended, short)`.
    Its old words, "ended without a verdict", mean that no read judged the watch once it had ended (one may well have
    called it weakened before), which is not so of a watch whose result this page prints, nor of one that was over the
    limit of three while its horizon was still ahead. So with an outcome record in the evidence, even an empty one, the
    three are told apart; without its key every page stays as it was."""
    if not retired:
        return []
    if not told_apart(packet):
        return [dict(watches=retired, ended="ended without a verdict", short="ended without a verdict")]
    settled, found = _settled(packet), []
    left = [watch for watch in retired if watch["id"] not in settled]
    for watches, ended, one, several in (
            ([watch for watch in retired if watch["id"] in settled], "ended; ", "its result stands above",
             "their results stand above"),
            ([watch for watch in left if watch["expired"]], "ended; ", UNREAD,
             "no read judged them after their horizons"),
            ([watch for watch in left if not watch["expired"]], "", "set aside before the horizon",
             "set aside before their horizons")):
        if watches:
            short = one if len(watches) == 1 else several
            found.append(dict(watches=watches, ended=ended + short, short=short))
    return found


# --- the record of an edition -------------------------------------------------------------------------------------

def _stored(record, kind, packet, day):
    """A stored state's own outcomes record when it is a sound one of session `day`, else None; and its watches."""
    from .continuity import _origin_reason
    if _origin_reason(record, packet, kind) or record["session"]["date"] != day:
        return None
    held = record["observed"].get("watch_outcomes") or {}
    # A state written before the switch was turned on has no record: its carried watches are what is known.
    pending = held.get("pending", [{key: watch[key] for key in KEPT if key in watch}
                                   for watch in record["assessment"]["watches"]])
    return dict(previous=held.get("previous"), today=held.get("today", []), pending=pending)


def _load(bundle, packet):
    """`(this session's record or None, the previous session's or None)`."""
    session = packet["run"]["session"]
    mine = [found for slot in ("latest", "premarket")
            if (found := _stored(bundle.get(slot), "edition_state", packet, session["date"]))]
    before = [found for slot, kind in (("close", "session_handoff"), ("latest", "edition_state"))
              if (found := _stored(bundle.get(slot), kind, packet, _before(packet)))]
    return next(iter(mine), None), next(iter(before), None)


def _closing(watch):
    return watch["horizon"].get("declared") in CLOSING_HORIZONS


def _previous(before, packet):
    """The previous session's watches that ended at its close, on the completed bars this run holds."""
    day = _before(packet)
    due = [item for item in [*before["today"], *before["pending"]]
           if _closing(item) and item["horizon"].get("expires_session") == day]
    return dict(session=day, items=[_on_bars(item, day, packet) for item in due]) if due else None


def _lacks_a_price(found):
    return any(part["why"] == "missing" for part in found["parts"])


def _on_bars(item, day, packet):
    """One watch on the completed bars of `day`; as it was when they are not held or it was already settled on them."""
    if item.get("basis") == "completed_bars":
        return item
    rows, returns, averages = bars(packet, day)
    known = {(symbol, measure): dict(value=values[symbol], ref=f"{symbol}-{end}", observed_at=day,
                                     status=rows[f"{symbol}-{end}"]["status"])
             for measure, end, values in (("return", "daily", returns), ("average", "dma50", averages))
             for symbol in values}
    watch = {key: item[key] for key in KEPT if key in item}
    trades = {}
    if item.get("basis"):
        watch.update({key: item[key]["words"] for key in ("confirmation", "contradiction")})
        trades = {row["symbol"]: row["value"] for row in _rows(item) if row["measure"] == "return"}
    new = settle(watch, [(returns, averages), ({**returns, **trades}, averages)], known, "completed_bars", packet)
    if not item.get("basis"):
        return new  # no edition settled it at the close
    before, after = ([found[key]["state"] for key in ("confirmation", "contradiction")] for found in (item, new))
    if any(was in DECIDED and now not in DECIDED and _lacks_a_price(new[key])
           for key, was, now in zip(("confirmation", "contradiction"), before, after)):
        return item
    # A price that was not held at the close is no answer to change; a different answer is said beside the new one.
    if before != after and not any(_lacks_a_price(item[key]) for key in ("confirmation", "contradiction")):
        new["earlier"] = dict(level=item["level"], confirmation=before[0], contradiction=before[1],
                              basis=item["basis"], settled=item["settled"])
        if item["level"] != new["level"]:
            new["reader"] = reader_line(new)
    return new


def _due(watch, packet, prints):
    """This session's watch settled on this edition, or None while it is not due or this edition cannot do it."""
    run, session, horizon = packet["run"], packet["run"]["session"], watch["horizon"]
    now, ends = timestamp(run["target_time"]), timestamp(horizon["expires_at"])
    declared, kind = str(horizon.get("declared")).split("(")[0], checkpoint_kind(run["checkpoint"])
    if horizon["expires_session"] != session["date"] or ends > now:
        return None
    clocks = None
    if declared in CLOSING_HORIZONS:
        if kind != "close":
            return None
        used, basis = _between(prints, ends - NEAR_CLOSE_WINDOW, ends), "closing_prints"
        shown = [_as_shown(used)]
    elif declared == "OPENING_HOUR":
        used, basis = _between(prints, ends, now), "either_side"
        before = watch.get("before") or {}
        shown = [_as_shown(before, averages=False), _as_shown(used, averages=False)]
        if before and used:
            # The latest price before the end and the earliest after it are the honest width of the gap.
            symbols = (set(_mentioned(f"{watch['confirmation']} {watch['contradiction']}"))
                       & set(before) & set(used)) or set(before) & set(used)
            if symbols:
                clocks = [min(before[symbol]["observed_at"] for symbol in symbols),
                          max(used[symbol]["observed_at"] for symbol in symbols)]
    else:
        if declared == "NEXT_BRIEF" and kind != "synthesis":
            return None
        opened = timestamp(session["open"]) if declared == "NEXT_BRIEF" else ends
        used, basis = _between(prints, opened, now), "edition"
        shown = [_as_shown(used, averages=False)]
    rows = _as_rows(used)
    if basis == "either_side":
        rows |= _as_rows(before, "before")
    item = settle(watch, shown, rows, basis, packet)
    return dict(item, clocks=clocks) if clocks else item


def _followed(watch, packet, prints, new=False):
    """A watch still open, with what its tests will need of this edition: the opening's prints for a test about the
    opening, this edition's for one about the way to the horizon, all of it or one moment (those a `new` watch was
    written on only for an opening hour, which has no other), and the prices held from the last half hour of its opening
    hour."""
    horizon, session = watch["horizon"], packet["run"]["session"]
    clauses = [clause for key, other in (("confirmation", "contradiction"), ("contradiction", "confirmation"))
               for clause in read_for(horizon.get("declared"), watch[key], watch[other]) or []]
    if horizon.get("expires_session") == session["date"] and clauses:
        opened, wanted = timestamp(session["open"]), named(clauses)
        if any(clause["opening"] for clause in clauses) and (
                first := _between(prints, opened, opened + AT_THE_OPEN)):
            watch = dict(watch, opened={**{symbol: row for symbol, row in first.items() if symbol in wanted},
                                        **(watch.get("opened") or {})})
        held = {symbol: row for symbol, row in _between(prints, opened, timestamp(horizon["expires_at"])).items()
                if symbol in wanted}
        if held and any(clause["path"] or clause["during"] for clause in clauses) and (
                not new or horizon["declared"] == "OPENING_HOUR"):
            watch = dict(watch, seen=[*(watch.get("seen") or []), dict(at=packet["run"]["target_time"], prints=held)])
    if horizon.get("declared") != "OPENING_HOUR" or horizon["expires_session"] != packet["run"]["session"]["date"]:
        return watch
    ends = timestamp(horizon["expires_at"])
    held = _between(prints, ends - BEFORE_THE_HOUR, ends)
    wanted = _instruments(watch)
    now = {symbol: {key: row[key] for key in ("value", "ref", "observed_at", "status")}
           for symbol, row in held.items() if symbol in wanted}
    return dict(watch, before={**(watch.get("before") or {}), **now}) if now else watch


def _instruments(watch):
    found = set(_mentioned(f"{watch['confirmation']} {watch['contradiction']}"))
    for key, other in (("confirmation", "contradiction"), ("contradiction", "confirmation")):
        found |= named(read_for(watch["horizon"].get("declared"), watch[key], watch[other]) or [])
    return found


def _record(bundle, packet):
    run = packet["run"]
    if not run["session"].get("trading_day"):
        return None
    prints = _prints(packet)
    mine, before = _load(bundle, packet)
    morning = run["checkpoint"] in MORNING
    previous = None
    if morning and mine and mine["previous"]:
        previous = dict(mine["previous"], items=[_on_bars(item, mine["previous"]["session"], packet)
                                                 for item in mine["previous"]["items"]])
    elif morning and before:
        previous = _previous(before, packet)
    # What the previous session left open and still falls due comes along until this session has a state of its own.
    known = mine or dict(today=[], pending=(before or {}).get("pending", []))
    today, pending = list(known["today"]), []
    for watch in known["pending"]:
        if watch["horizon"].get("expires_session", "") < run["session"]["date"]:
            continue
        item = _due(watch, packet, prints)
        if item:
            today.append(item)
        else:
            pending.append(_followed(watch, packet, prints))
    record = dict(rule=RULE, previous=previous, today=today, pending=pending)
    if not (previous or today or pending):
        return None
    return dict(record, groups=groups(record, packet))


def attach(packet, bundle, enabled=None):
    """Settle what this edition can and keep it in the evidence; the packet is untouched while the flag is off. With
    nothing to tell the key is there and empty, so that the page's other lines know (`retired_groups`)."""
    if not (experiments.enabled(FLAG) if enabled is None else enabled):
        return packet
    try:
        record = _record(bundle, packet)
    except Exception as exc:  # any at all: how a watch ended must never cost an edition
        print(f"Watch outcomes are not shown: {type(exc).__name__}", flush=True)
        record = None
    packet["continuity"]["watch_outcomes"] = record
    return packet


def kept(packet, new=(), enabled=None):
    """`observed.watch_outcomes` for the state written from this packet: its record without the page's words, and the
    watches of the analysis it accepts, all of them, with the prices they were written on. No key while there is
    neither."""
    record = (packet.get("continuity") or {}).get("watch_outcomes")
    if not record and not (new and (experiments.enabled(FLAG) if enabled is None else enabled)):
        return {}
    try:
        record = record or dict(rule=RULE, previous=None, today=[], pending=[])
        prints = _prints(packet) if new else {}
        written = []
        for watch in new:
            watch = {key: watch[key] for key in KEPT if key in watch}
            values = {symbol: prints[symbol]["value"] for symbol in sorted(_instruments(watch)) if symbol in prints}
            written.append(_followed(dict(watch, written=values), packet, prints, new=True))
        return dict(watch_outcomes={key: value for key, value in dict(
            record, pending=[*record["pending"], *written]).items() if key != "groups"})
    except Exception as exc:  # any at all, as above
        print(f"Watch outcomes are not kept: {type(exc).__name__}", flush=True)
        return {}
