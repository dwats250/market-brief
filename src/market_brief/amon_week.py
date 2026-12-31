"""A week on one page, drawn from the record of its sessions alone (`session_record`, `amon_day`).

    ready(days, friday) -> bool                 # its last session is closed
    draft(days, friday, served) -> dict         # the page, in the fields of `amon_day.draft`, closed from the start

`days` is `{session: its lines}`, at least those of the week; open questions of earlier weeks are seen when their days
are there too. `friday` may be any day of the week: the page is named after its last session, by the exchange
calendar. The page is drawn once, when that session is closed: everything it says is what was in the record then. What
comes later, an answer that a payout date makes possible or a word of a person, stands below with its own day, and
changes no count above.

It counts what became of the tests our reads set, each once, in the words of the record. It never says how often a read
was right, compares no weeks and gives no cause. A headline of its own would need a writer, so its title is its dates.
"""

from datetime import date, timedelta
from functools import lru_cache

import exchange_calendars as xcals
from jinja2 import Environment, FileSystemLoader, select_autoescape

from .amon_day import (
    COUNTS,
    LATER,
    MINUS,
    REFUSED,
    _Day,
    _stamp,
    begun,
    clock,
    dated,
    day_name,
    day_page,
    moment,
    names,
    signed,
    words_of,
)
from .amon_subject_detail import base_style
from .evidence import ROOT, timestamp
from .outcomes import STOOD, gives_a_result

OPENING = "OPEN_30M"
MET, THEN, NOT, PART, NONE = ("met", "true when written and at the end", "not met",
                              "met in part or with hours unchecked", "not decided")
WORDS = {MET: "Met", THEN: "True when written, and at the end", NOT: "Not met",
         PART: "Met in part, or with hours unchecked", NONE: "No answer"}
SQUARE = {MET: "sdw-met", THEN: "sdw-then", NOT: "sdw-not", PART: "sdw-part", NONE: "sdw-none"}
PAYOUT, UNTOLD, BEYOND = "payout", "untold", "beyond"
REASONS = {  # why a test has no answer, by the record's own `why` for its confirmation: a count and these words
    PAYOUT: "may be blurred by a payout to holders", "words": "worded so that no fixed rule can answer it",
    "direction": "worded so that no fixed rule can answer it", "no_gain": "about a gain or a loss that was not there",
    "extent": "about how much of a move was kept, without saying how much would count",
    "stood": "already so when the read was made", "close": "too close to call",
    "differ": "with two prices that disagree", "missing": "without a price that it needs",
    "start": "without a price from the hour it was set",
    BEYOND: "runs past the week", UNTOLD: "without a result when the week closed"}


# --- which days -------------------------------------------------------------------------------------------------------

def sessions_of(friday):
    """The sessions of the calendar week that holds this day."""
    on = date.fromisoformat(friday)
    monday = on - timedelta(days=on.weekday())
    return [day.date().isoformat() for day in xcals.get_calendar("XNYS").sessions_in_range(
        monday.isoformat(), (monday + timedelta(days=6)).isoformat())]


def last_session(friday):
    return sessions_of(friday)[-1]


def week_page(friday):
    return f"weeks/{last_session(friday)}/index.html"


def _long(on, year=False):
    at = date.fromisoformat(on)
    return f"{at:%B} {at.day}" + (f", {at.year}" if year else "")


def title(friday):
    """`The week of February 8 to 12, 2027`."""
    first, last = (sessions := sessions_of(friday))[0], sessions[-1]
    end = _long(last, True) if first[:7] != last[:7] else _long(last, True).partition(" ")[2]
    return f"The week of {_long(first, first[:4] != last[:4])} to {end}"


def _seal(lines):
    return next((line for line in lines if line["kind"] == "seal"), None)


def ready(days, friday):
    return _seal(days.get(last_session(friday), [])) is not None


# --- what the record held when the week was closed --------------------------------------------------------------------

def group(item):
    """Which count an answer of the record belongs to, None for a test without one: by its state, never by its words.
    "Not true at the close" of a test about any moment is no failure, since hours before it were not checked."""
    if item is None or not gives_a_result(item["state"]):
        return NONE
    level, confirm = item["state"]["level"], item["state"]["confirmation"]
    if level == "confirmation_met":
        return THEN if confirm.get("already") else MET
    if level == "contradiction_met":
        return NOT
    return PART if level == "both_met" or confirm["state"] == "partly_met" or confirm.get("why") in STOOD else NOT


class _Week:
    def __init__(self, days, friday):
        self.sessions = sessions_of(friday)
        self.last = self.sessions[-1]
        self.seal = _seal(days.get(self.last, []))
        if self.seal is None:
            raise ValueError(f"the week of {self.last} is not over: its last session is not closed")
        self.closing = bool(self.seal.get("closing"))
        self.whole = days
        self.days = {day: [line for line in lines if self.held(line, lines, day)] for day, lines in days.items()}
        self.later = sorted((line for day in self.sessions for line in days.get(day, [])
                             if not self.held(line, days[day], day)), key=lambda line: timestamp(line["known_at"]))
        # A file that no edition has opened is no record of a day.
        self.there = [day for day in self.sessions if begun(self.days.get(day, []))]
        self.day = {day: _Day(self.days[day]) for day in self.there}
        self.tests = [(day, line, test) for day in self.there for line in self.newest(day) for test in line["tests"]]
        self.items = {}
        for line in sorted((line for day in self.there for line in self.days[day]
                            if line["kind"] == "result" and line["by"] == "rule"),
                           key=lambda line: timestamp(line["known_at"])):
            self.items |= {item["test"]: item for item in line["items"]}
        self.ends = self.day[self.last].closes

    def held(self, line, lines, day):
        """Whether the week was closed with this line there: known by then, and in the record by then. What the edition
        that closed an unclosed Friday had to say of its own is no longer of the week."""
        if line is self.seal:
            return True
        if day == self.last:
            return lines.index(line) < lines.index(self.seal)
        return (timestamp(line["known_at"]) <= timestamp(self.seal["known_at"])
                and timestamp(line["out_at"]) <= timestamp(self.seal["out_at"])
                and (self.closing or line["edition"] != self.seal["edition"] or line["kind"] == "seal"))

    def newest(self, day):
        """The reads of a day; one that was made again has its tests from its newest line alone."""
        return {line["edition"]: line for line in self.days[day] if line["kind"] == "read"}.values()

    def item(self, test):
        """The newest answer to a test, None without one."""
        return self.items.get(test["id"])

    def beyond(self, test):
        return bool(test["ends"]) and timestamp(test["ends"]) > self.ends

    def closes(self):
        """`{session: the index's change at its closing edition}`, of the days that have one."""
        found = {}
        for day in self.there:
            seal = _seal(self.days[day])
            if seal and seal.get("closing"):
                found |= {day: row["value"] for row in seal.get("rows") or [] if row["symbol"] == "SPY"}
        return found


# --- the week in one sentence and one drawing -------------------------------------------------------------------------

WIDE, HIGH, LEFT, RIGHT, FLOOR = 358, 236, 34, 340, 176


def _weekdays(days):
    found = [day_name(day) for day in days]
    return found[0] if len(found) == 1 else f"{', '.join(found[:-1])} and {found[-1]}"


def _tenth(value):
    value = round(value, 1)  # before its sign: what is printed as zero has none
    return signed(value)[:1].replace("0", "") + f"{abs(value):.1f}%"


def _path(week, closes):
    """`(the points, spoken)`: the closes, and between them the price at the opening read, since the week before."""
    points, spoken, so_far = [], [], 1.0
    for number, day in enumerate(week.sessions):
        early = next((hour.spy for hour in week.day[day].hours if hour.checkpoint == OPENING), None)
        if early is not None:
            points.append((number + .28, (so_far * (1 + early / 100) - 1) * 100, False))
        so_far *= 1 + closes[day] / 100
        points.append((number + .78, (so_far - 1) * 100, True))
        spoken.append(f"{day_name(day)} {signed(closes[day])}, {_tenth(points[-1][1])} since then")
    return points, "; ".join(spoken)


def _drawing(week, closes, before):
    points, spoken = _path(week, closes)
    values = [0, *(value for _, value, _ in points)]
    low, high = min(values), max(values)
    room = max(high - low, .5)
    step = next(step for step in (.25, .5, 1, 2, 5, 10, 25) if room / step <= 4)
    top, bottom = high + room * .1, low - room * .1

    def x(at):
        return LEFT + at * (RIGHT - LEFT) / len(week.sessions)

    def y(value):
        return 14 + (top - value) / (top - bottom) * (FLOOR - 14)
    lines = ""
    for number in range(round(-25 / step), round(25 / step) + 1):
        if bottom < (value := number * step) < top:
            words = f"{MINUS if value < 0 else ''}{abs(value):g}{'%' if value else ''}"
            lines += (f'<path class="sdw-{"grid" if value else "zero"}" d="M{LEFT} {y(value):.1f}H{RIGHT}"/>'
                      f'<text x="{LEFT - 6}" y="{y(value) + 4.5:.1f}" text-anchor="end">{words}</text>')
    drawn = [(float(LEFT), y(0)), *((x(at), y(value)) for at, value, _ in points)]
    marks = "".join(f'<circle class="sdw-{"close" if close else "read"}" cx="{x(at):.1f}" cy="{y(value):.1f}" '
                    f'r="{5.5 if close else 4.5}"/>' for at, value, close in points)
    (_, was), (_, end) = drawn[-2:]
    beside = end + 22 if was < end and end + 26 < FLOOR else end - 12
    under = "".join(
        f'<text class="sdw-day" x="{x(number + .5):.1f}" y="{FLOOR + 20}" text-anchor="middle">'
        f'{day_name(day)[:3]}</text>'
        f'<text x="{x(number + .5):.1f}" y="{FLOOR + 36}" text-anchor="middle">{dated(day).partition(", ")[2]}</text>'
        f'<text class="sdw-{"down" if closes[day] < 0 else "up"}" x="{x(number + .5):.1f}" y="{FLOOR + 54}" '
        f'text-anchor="middle">{signed(closes[day])}</text>' for number, day in enumerate(week.sessions))
    line = "L".join(f"{a:.1f} {b:.1f}" for a, b in drawn)
    hollow = " Open dot: the price at our opening read." if any(not close for *_, close in points) else ""
    return (f'<figure><svg class="sdw-path" viewBox="0 0 {WIDE} {HIGH}" role="img" aria-label="SPY since the close '
            f'of {dated(before)}: {spoken}">{lines}<path class="sdw-line" d="M{line}"/>{marks}'
            f'<text class="sdw-total" x="{WIDE - 3}" y="{beside:.1f}" text-anchor="end">{_tenth(points[-1][1])}</text>'
            f'{under}</svg><figcaption>SPY in percent since the close of {dated(before)}. Solid dot: the price at our '
            f"closing edition, delayed, not an official close.{hollow} Payouts to holders are not counted."
            f"</figcaption></figure>")


def _shape(week):
    """The first sentence, and the drawing; without every closing price of the week there is neither."""
    closes = week.closes()
    gone = [day for day in week.sessions if day not in closes]
    if gone:
        return f"No figure for the whole week: we hold no closing price of {_weekdays(gone)}.", ""
    before = week.day[week.sessions[0]].before
    total = _path(week, closes)[0][-1][1]
    end = f"{day_name(week.last)}’s close"
    words = (f"The S&amp;P 500 fund ended almost where it stood at the close of {dated(before)}."
             if abs(total) < .1 else
             f"The S&amp;P 500 fund {'rose' if total > 0 else 'fell'} {abs(total):.1f}% from the close of "
             f"{dated(before)} to {end}.")
    far = max(week.sessions, key=lambda day: abs(closes[day]))
    return (f"{words} The largest move of a day was {day_name(far)}’s, {signed(closes[far])}.",
            _drawing(week, closes, before))


# --- the days ---------------------------------------------------------------------------------------------------------

def _days(week, served):
    rows, closes, whole = "", week.closes(), len(week.closes()) == len(week.sessions)
    for day in week.sessions:
        reads = len(week.newest(day)) if day in week.day else 0
        said = names(week.days[day])[:1] if day in week.day else ["no record"]
        said = words_of(said[0]) if said else ("no read", "one read", "our two reads")[min(reads, 2)]
        if not whole and day in closes:
            said = f"{signed(closes[day])} · {said}"
        body = f'<span class="sdw-d">{day_name(day)[:3]} {date.fromisoformat(day).day}</span><span>{said}</span>'
        rows += (f'<li><a href="../../{day_page(day)}">{body}</a></li>' if day in week.day and served(day_page(day))
                 else f"<li><div>{body}</div></li>")
    lost = [day for day in week.sessions if day not in week.day]
    open_ = [day for day in week.there if not week.day[day].finished]
    told = [*([f"We hold no record of {_weekdays(lost)}."] if lost else []),
            *([f"No closing edition on {_weekdays(open_)}."] if open_ else [])]
    return (f"<section><h2>The {COUNTS[len(week.sessions)].lower()} days</h2><ul class=\"sdw-days\">{rows}</ul>"
            + (f'<p class="sdw-fine">{" ".join(told)}</p>' if told else "") + "</section>")


# --- our own account --------------------------------------------------------------------------------------------------

def _lost_mornings(week):
    rows = []
    for day in week.there:
        read = {line["edition"] for line in week.newest(day)}
        for line in {line["of"]: line for line in week.days[day] if line["kind"] == "no_read"}.values():
            if line["of"] in read:
                continue  # made after all
            due = week.day[day].due(line["of"][11:])
            at = clock((due + timedelta(minutes=not due.minute % 30)).isoformat())
            why = "No edition came at this hour." if line["of"] != line["edition"] else REFUSED.get(
                line.get("basis"), "")
            rows.append((due, f"{dated(day)}: no {at} read{'; ' + why[0].lower() + why[1:] if why else '.'}"))
    return f'<p class="sdw-fine">Lost mornings: {" ".join(words for _, words in sorted(rows))}</p>' if rows else ""


def _account(week):
    if not week.tests:
        return ("<section><h2>Our own account</h2><p>The reads of this week set no test that we recorded.</p>"
                f"{_lost_mornings(week)}</section>")
    counted, reasons = {name: 0 for name in WORDS}, {}
    for _, _, test in week.tests:
        counted[found := group(item := week.item(test))] += 1
        if found == NONE:
            why = BEYOND if week.beyond(test) else item["state"]["confirmation"]["why"] if item else UNTOLD
            words = REASONS.get(why, REASONS[UNTOLD])
            reasons[words] = reasons.get(words, 0) + 1
    shown = [name for name in WORDS if counted[name] or name not in (THEN, PART)]
    rows = "".join(f'<div><dt>{WORDS[name]}</dt><dd><span class="sdw-sq {SQUARE[name]}" aria-hidden="true">'
                   f'{"<i></i>" * counted[name]}</span><b>{counted[name]}</b></dd></div>' for name in shown)
    by = f"By {day_name(week.last)}’s {'close' if week.closing else 'last edition'}"
    total = len(week.tests)
    out = (f'<section><h2>Our own account</h2><h3>{total} {"test" if total == 1 else "tests"} we set</h3>'
           f'<dl class="sdw-count">{rows}</dl>'
           f"<p>{by}: {', '.join(f'{counted[name]} {name}' for name in shown)}.</p>")
    if reasons:
        out += '<p class="sdw-fine">Those without an answer:</p><ul class="sdw-why">' + "".join(
            f"<li><b>{count}</b> <span>{words}</span></li>"
            for words, count in sorted(reasons.items(), key=lambda row: -row[1])) + "</ul>"
        out += '<p class="sdw-fine">No answer does not mean that nothing happened.'
        out += " A payout lowers a price, so without its date a fall proves little.</p>" if (
            REASONS[PAYOUT] in reasons) else "</p>"
    return (out + '<p class="sdw-fine">Each count is about a stated test, not about the idea behind it. “Not met” '
            "includes the tests where what would change the idea happened instead.</p>"
            f"{_lost_mornings(week)}</section>")


def _answered(week):
    """Every test with an answer, in the record's words, one after another."""
    rows = "".join(
        f'<li><span class="sdw-when">{dated(day)} · {clock(read["known_at"])}</span>'
        f'<b>{words_of(week.item(test)["label"])}</b> {words_of(week.item(test)["said"])}</li>'
        for day, read, test in week.tests if group(week.item(test)) != NONE)
    return f'<section><h2>The tests with an answer</h2><ul class="sdw-items">{rows}</ul></section>' if rows else ""


# --- what stays open --------------------------------------------------------------------------------------------------

def _to(page, words, served):
    return f'<a href="../../{page}">{words}</a>' if served(page) else words


def _beyond(week):
    return "".join(
        f'<li><span class="sdw-when">Test of {dated(day)}, {clock(read["known_at"])} · runs to '
        f'{dated(timestamp(test["ends"]).date().isoformat())}</span>“{words_of(test["confirm"])}”</li>'
        for day, read, test in week.tests if week.beyond(test) and group(week.item(test)) == NONE)


def _questions(week, served):
    """The questions that were open when the week closed, next due first, and where each followed one stood."""
    lines = [line for day in sorted(week.days) for line in week.days[day]]
    ended = {line["about"] for line in lines if line["kind"] == "note" and line.get("as") == "outcome"}
    readings = {}
    for line in lines:
        if line["kind"] == "development":
            readings.setdefault(line["key"], []).append(line)
    asked = {line["key"]: line for line in lines if line["kind"] == "question" and line["id"] not in ended}
    closed = {line["key"] for line in lines if line["kind"] == "question" and line["id"] in ended}
    rows = "".join(
        '<li><span class="sdw-when">Open question'
        f'{" · answer due " + _long(line["due"], True) if line.get("due") else ""}'
        f'</span>{_to(line["links"][0], words_of(line["said"]), served)}</li>'
        for line in sorted(asked.values(), key=lambda line: line.get("due") or "9") if line["key"] not in readings)
    for found in (found for key, found in readings.items() if key not in closed):
        first, last = (pick(found, key=lambda line: line["of"]) for pick in (min, max))
        if last["state"] != "open" and last["of"] < week.sessions[0]:
            continue  # it ended in an earlier week
        rows += (f'<li><span class="sdw-when">Followed since {_long(first["of"])} · after the close of '
                 f'{dated(last["of"])}</span>{words_of(last["said"])}'
                 + (f'<p>{_to(last["links"][0], "The question", served)}</p>' if served(last["links"][0]) else "")
                 + "</li>")
    return rows


def _open(week, served):
    after = xcals.get_calendar("XNYS").next_session(week.last).date().isoformat()
    rows = _beyond(week) + _questions(week, served)
    return f'<section><h2>What stays open for {day_name(after)}</h2><ul class="sdw-items">{rows}</ul></section>' if (
        rows) else ""


# --- below the seal ---------------------------------------------------------------------------------------------------

def _additions(week):
    """`(id, part, after, html)` of what came after the week was closed: an answer to one of its tests (the record tells
    none twice), and a word of a person on one of its days."""
    out = []
    mine = {test["id"]: day for day, _, test in week.tests}
    for line in week.later:
        if line["kind"] == "result" and line["by"] == "rule":
            new = [item for item in line["items"] if item["test"] in mine and group(item) != NONE]
            words = " ".join(f'Set on {dated(mine[item["test"]])}: <b>{words_of(item["label"])}</b> '
                             f'{words_of(item["said"])}' for item in new)
        elif line["kind"] == "note":
            day = next(day for day in week.sessions if line in week.whole[day])
            words = f'On {dated(day)}: {words_of(line["said"])}'
        else:
            continue
        if words and line["page"]:
            when = f'{LATER.get(line.get("as"), "Later")} · {_stamp(line, moment(timestamp(line["known_at"]), ""))}'
            out.append((line["id"], "added", None, f'<article data-line="{line["id"]}" class="sdw-later">'
                        f'<p class="sdw-w">{when}</p><p>{words}</p></article>'))
    return out


@lru_cache(maxsize=1)
def _template():
    found = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    return found.get_template("_amon_week.html.j2")


def draft(days, friday, served):
    """The page of one week. `served(path)` tells whether the site has a page there."""
    week = _Week(days, friday)
    dek, figure = _shape(week)
    ends = (f"Closed after {day_name(week.last)}’s closing edition." if week.closing
            else f"Closed by the next session’s first edition, {moment(timestamp(week.seal['known_at']), '')}.")
    first = _template().render(title=title(friday), dek=dek, base_style=base_style(), site_root="../..", body="".join((
        figure, _days(week, served), _account(week), _answered(week), _open(week, served))))
    return dict(name=week_page(friday), first=first, inserts=_additions(week), near="", seal=True,
                now=dict(foot=f'<p class="sdw-shut"><b>{ends}</b> Nothing above changes.</p>'))
