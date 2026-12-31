"""A question that is followed over days, and the page of a question (`development-rule/1`, `question/1`).

    reading(rule, facts, earlier) -> line or None      # one completed session of a followed question
    file_of(line, days) -> session                     # the file which that line belongs in
    opening(question, facts) -> line or None           # the edition that raised a question says so
    question(question, lines, served, rule) -> draft   # its page, in the fields of a page that only takes lines

A *rule* is a committed file, named by its hash in every line it makes: how one fund stood against another over 20
sessions, price alone, in points. The question changes on the `in_a_row`th completed session in a row on which the
reading is `limit` or more on the other side of zero from `side`; it ends unchanged at the close of the `at_most`th
session. A payout that may have made such a reading undoes the session: it neither counts nor resets. When the file is
edited after counting began, the count stops and says so. Whoever keeps the files asks for readings; nothing here reads
a file, a clock or the network.

The closes of a session are complete only the next morning. So its reading is a line of the next session's first
edition, with that hour, in the file of the session it speaks of (`of`), below its seal. A session on which no edition
came has no file and gets none: its reading stands in the file of that later edition's own session (`file_of`).

A page of a question says when it was asked and when an answer is due, and is closed once: by a rule's last reading, or
by a line of a person with `as: outcome`. No word here says why anything moved.
"""

import re
from datetime import date
from functools import lru_cache

import exchange_calendars as xcals
from jinja2 import Environment, FileSystemLoader, select_autoescape

from .amon_day import COUNTS, LATER, _stamp, dated, label_width, moment, words_of
from .amon_subject_detail import base_style
from .amon_subjects import SLUG, day, finite, prices
from .beneath import NAMES
from .evidence import ROOT, digest, timestamp
from .session_facts import WINDOW
from .session_record import slug

RULE_SCHEMA, SCHEMA = "development-rule/1", "question/1"
PARTS = ("later", "answer", "added")
ORDINALS = ("", "first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")


def rule_hash(frozen):
    """The name of a committed file, by what it says: spaces and the order of its fields are no change."""
    return digest(frozen)


def _calendar():
    return xcals.get_calendar("XNYS")


def _sessions(first, last):
    return [on.date().isoformat() for on in _calendar().sessions_in_range(first, last)]


# --- the reading ------------------------------------------------------------------------------------------------------

def _checked(rule):
    whole = lambda value, least: type(value) is int and value >= least  # noqa: E731
    good = (isinstance(rule, dict) and rule.get("schema") == RULE_SCHEMA and rule.get("side") in ("behind", "ahead")
            and all(isinstance(rule.get(key), str) and rule[key].strip() for key in ("key", "title", "fund", "against"))
            and isinstance(rule.get("slug"), str) and SLUG.fullmatch(rule["slug"]) and rule.get("window") == WINDOW
            and finite(rule.get("limit")) and rule["limit"] > 0 and whole(rule.get("in_a_row"), 1)
            and whole(rule.get("at_most"), rule["in_a_row"]) and day(rule.get("from_session"))
            and _calendar().is_session(rule["from_session"]))
    if not good:
        raise ValueError("this rule of a followed question cannot be read")
    return rule


def _paid_away(rule, value, on, facts):
    """Whether this reading beyond the limit may be the work of a payout. One of the other fund lowers that fund's
    price, and so may have made it; one of the fund's own can only have made it smaller."""
    sign = 1 if rule["side"] == "behind" else -1
    paid = {fund: dict(facts["followed_payouts"].get(fund, ())).get(on) for fund in (rule["fund"], rule["against"])}
    helped, hindered = (rule["against"], rule["fund"]) if sign > 0 else (rule["fund"], rule["against"])
    if paid[helped] is None:
        return helped
    return helped if round(sign * value - paid[helped] + (paid[hindered] or 0), 1) < rule["limit"] else None


def _the(fund):
    return f"the {NAMES[fund]}" if NAMES.get(fund, "").endswith("fund") else NAMES.get(fund, fund)


def _count(number):
    return COUNTS[number] if 0 < number < len(COUNTS) else str(number)


def _said(rule, value, count, state, skipped, unread):
    """The words of one reading, as every page prints them."""
    far, side = f"{abs(value):.1f} points", "ahead" if value > 0 else "behind"
    ahead = value if rule["side"] == "behind" else -value
    if count and not skipped:
        nth = ORDINALS[count] if count < len(ORDINALS) else f"{count}th"
        words = f"over {WINDOW} sessions {far} {side}, {nth} session in a row."
        words += " That closes the question: it has changed." if state == "changed" else (
            f" {_count(rule['in_a_row'])} are needed.")
    else:
        words = (f"{far} {side}{' of' if side == 'ahead' else ''}" if value else "level with") + (
            f" {_the(rule['against'])} over {WINDOW} sessions.")
        if skipped:
            words += f" This session is not counted: a payout of {_the(skipped)} may decide it."
            words += f" The row stands at {_count(count).lower()}." if count else ""
        elif 0 < ahead < rule["limit"]:
            words += f" It counts from {rule['limit']:.1f}."
    if unread:
        words += f" No closing prices were held for {', '.join(map(dated, unread))}, so no row goes on over that."
    if state == "unchanged":
        words += f" The {rule['at_most']} sessions are over, and that closes the question: it has not changed."
    return f"{rule['title']}: {words}"


def reading(rule, facts, earlier):
    """The next reading that `earlier` (record lines, those of other kinds included) does not have, as one record line
    for the file that `file_of` names; None when there is none. An edition after a morning that never came has more than
    one to give: ask again, with each line added, until None."""
    _checked(rule)
    mine = [line for line in earlier if line["kind"] == "development" and line["key"] == rule["key"]]
    last = max(mine, key=lambda line: line["of"], default=None)
    if "error" in facts or (last and last["state"] != "open"):
        return None

    def line(of, **fields):
        return dict(id=f"{slug(facts['edition'])}/development/{slug(rule['key'])}/{of}", kind="development",
                    edition=facts["edition"], run=facts["run"], known_at=facts["known_at"], page=True, by="rule",
                    key=rule["key"], of=of, needed=rule["in_a_row"], rules=rule_hash(rule),
                    links=[question_page(rule["slug"])], **{"as": "added"}, **fields)
    if last and last["rules"] != rule_hash(rule):
        if facts["previous"] <= last["of"]:
            return None
        return line(facts["previous"], count=last["count"], state="stopped", rows=[], skipped=None, unread=[], said=(
            f"{rule['title']}: The rule of this count was changed after it began, so the count stops here. "
            f"The last reading was that of {dated(last['of'])}."))
    one, two = (dict(map(tuple, facts.get("followed", {}).get(fund, ()))) for fund in (rule["fund"], rule["against"]))
    of = min((on for on in one if on in two and on >= rule["from_session"] and (not last or on > last["of"])),
             default=None)
    if of is None:
        return None
    value = round(one[of] - two[of], 1) + 0.0
    lead = value if rule["side"] == "behind" else -value
    unread = _sessions(last["of"] if last else rule["from_session"], of)[1 if last else 0:-1]
    skipped = _paid_away(rule, value, of, facts) if lead >= rule["limit"] else None
    row = 0 if unread or not last else last["count"]
    count = row if skipped else row + 1 if lead >= rule["limit"] else 0
    state = "changed" if count >= rule["in_a_row"] else "unchanged" if len(
        _sessions(rule["from_session"], of)) >= rule["at_most"] else "open"
    return line(of, rows=[dict(measure=f"{rule['fund']} minus {rule['against']}, {WINDOW} sessions", value=value,
                               unit="points")],
                count=count, state=state, skipped=skipped, unread=unread,
                said=_said(rule, value, count, state, skipped, unread))


def file_of(line, days):
    """The session whose file takes this reading, given `{session: its lines so far}`: the one it speaks of when an
    edition has opened that, else the one of the edition that knows it. A file never begins with a reading."""
    opened = any(row["kind"] == "open" for row in days.get(line["of"], ()))
    return line["of"] if opened else line["edition"][:10]


# --- a question -------------------------------------------------------------------------------------------------------

def question_page(name):
    return f"questions/{name}/index.html"


def written(on):
    """`Tue, April 6, 2027`."""
    at = date.fromisoformat(on)
    return f"{at:%a}, {at:%B} {at.day}, {at.year}"


def _whole(asked):
    """The committed file of a question, or ValueError: its words are printed for good."""
    texts = lambda rows, *keys: isinstance(rows, list) and all(  # noqa: E731
        isinstance(row, dict) and all(row.get(key) for key in keys) for row in rows)
    good = (isinstance(asked, dict) and asked.get("schema") == SCHEMA
            and all(isinstance(asked.get(key), str) and asked[key].strip() for key in ("key", "title", "dek"))
            and isinstance(asked.get("slug"), str) and SLUG.fullmatch(asked["slug"]) and day(asked.get("asked"))
            and (asked.get("rule") if asked.get("due") is None else day(asked["due"]) and asked["due"] > asked["asked"])
            and texts(asked.get("sections"), "heading", "text") and texts(asked.get("test"), "name", "text")
            and asked["test"] and texts(asked.get("library") or [], "slug", "text"))
    if not good or prices({key: value for key, value in asked.items() if key != "raised_by"}):
        raise ValueError("this question cannot be read, or its words hold a price")
    return asked


def opening(asked, facts):
    """The line that a question was raised, for the edition that raised it; for a followed one, the first edition of
    its first day. None at any other edition; whoever keeps the files takes the first that is given. The day's page
    lists the question under "Still open" from this line, which is no line of its own there."""
    _whole(asked)
    here = facts["edition"] == asked["raised_by"] if asked.get("raised_by") else facts["session"] == asked["asked"]
    if not here:
        return None
    return dict(id=f"{slug(facts['edition'])}/question/{slug(asked['key'])}", kind="question", edition=facts["edition"],
                run=facts["run"], known_at=facts["known_at"], page=False, by="person", key=asked["key"],
                said=asked["title"], due=asked.get("due"), rules=rule_hash(asked),
                links=[question_page(asked["slug"])], **{"as": "added"})


def _ends(line):
    return line["state"] != "open" if line["kind"] == "development" else line.get("as") == "outcome"


def _turns(line, before):
    """Whether a reading is a line of its own: the row begins, breaks, stands still for a payout, or it is the last."""
    was = before["count"] if before else 0
    return bool(_ends(line) or line["skipped"] or line["unread"] or (was == 0) != (line["count"] == 0))


def _article(line):
    if line["kind"] == "development":
        word, words = "Outcome" if line["state"] in ("changed", "unchanged") else "Later", (
            f"After the close of {dated(line['of'])}. {words_of(line['said'])}")
    else:
        word = LATER.get(line.get("as"), "Later")
        words = words_of(line["said"])
    when = f"{word} · {moment(timestamp(line['known_at']), '')}"
    return (f'<article data-line="{line["id"]}" class="sdq-line"><p class="sdq-when">{_stamp(line, when)}</p>'
            f"<p>{words}</p></article>")


def _state(asked, readings, end):
    if end is None:
        about = f" After the close of {dated(readings[-1]['of'])}." if readings else ""
        return f'<p class="sdq-state"><b class="sdq-pill">Open</b>{about}</p>'
    word = {"changed": "Closed, changed", "unchanged": "Closed, not changed", "stopped": "Stopped"}.get(
        end.get("state"), "Answered")
    on = moment(timestamp(end["known_at"]), "").rpartition(", ")[0]
    return f'<p class="sdq-state"><b class="sdq-pill">{word} {on}</b></p>'


WIDE, HIGH, ROOM = 358, 132, 62


def _drawing(rule, readings):
    """Every reading so far on the room of all sessions there may be, with zero and the limit; a payout's is hollow."""
    values = [(line["of"], line["rows"][0]["value"], line["skipped"]) for line in readings if line["rows"]]
    bound = rule["limit"] if rule["side"] == "behind" else -rule["limit"]
    low = min(0, bound, *(value for _, value, _ in values)) - .4
    high = max(0, bound, *(value for _, value, _ in values)) + .4
    places = {on: number for number, on in enumerate(_sessions(rule["from_session"], values[-1][0]))}

    def x(on):
        return 6 + places[on] / max(1, rule["at_most"] - 1) * (WIDE - ROOM - 12)

    def y(value):
        return 12 + (high - value) / (high - low) * (HIGH - 24)
    points = [(x(on), y(value)) for on, value, _ in values]
    marks = "".join(f'<circle class="sdq-out" cx="{a:.1f}" cy="{b:.1f}" r="3.5"/>'
                    for (a, b), (_, _, skipped) in zip(points, values) if skipped)
    (a, b), last = points[-1], values[-1]
    figure = f"{last[1]:+.1f}".replace("-", "−") if last[1] else "0.0"
    edge = f"{bound:+.1f}".replace("-", "−")
    svg = (f'<path class="sdq-zero" d="M0 {y(0):.1f}H{WIDE - ROOM}"/><path class="sdq-limit" d="M0 {y(bound):.1f}'
           f'H{WIDE - ROOM}"/><text x="{WIDE - ROOM + 5}" y="{y(0) + 4.5:.1f}">level</text>'
           f'<text x="{WIDE - ROOM + 5}" y="{y(bound) + 4.5:.1f}">{edge}</text>'
           + (f'<path class="sdq-path" d="M{"L".join(f"{p:.1f} {q:.1f}" for p, q in points)}"/>' if len(points) > 1
              else "") + marks + f'<circle class="sdq-now" cx="{a:.1f}" cy="{b:.1f}" r="4.5"/>')
    if a + 12 + label_width(figure) < WIDE - ROOM - 4 and min(abs(b - y(0)), abs(b - y(bound))) > 11:
        svg += f'<text class="sdq-last" x="{a + 9:.1f}" y="{b + 5:.1f}">{figure}</text>'
    told = [f"{value:+.1f} points on {dated(on)}".replace("-", "−") for on, value, _ in (values[0], values[-1])]
    spoken = f"from {told[0]} to {told[1]}" if len(values) > 1 else told[0]
    hollow = " Hollow: not counted, a payout may decide it." if marks else ""
    return (f'<svg class="sdq-draw" viewBox="0 0 {WIDE} {HIGH}" role="img" aria-label="{words_of(rule["title"])}, '
            f'points over {WINDOW} sessions, {spoken}; it counts from {edge}">'
            f"{svg}</svg><p class=\"sdq-key\">Each closing price since {dated(rule['from_session'])}: the fund’s "
            f"last {WINDOW} sessions minus those of {words_of(_the(rule['against']))}, in points, payouts not counted. "
            f"Dashed: where the count begins.{hollow}</p>")


def _count_part(rule, readings):
    if rule is None:
        return ""
    if not readings:
        return (f"<h2>The count</h2><p>The count begins with the close of {dated(rule['from_session'])}, "
                f"{rule['from_session'][:4]}.</p>")
    drawn = _drawing(rule, readings) if any(line["rows"] for line in readings) else ""
    alone = _turns(readings[-1], readings[-2] if len(readings) > 1 else None)  # a line of its own has said it
    said = "" if alone else f"<p>{words_of(readings[-1]['said'])}</p>"
    return f"<h2>The count</h2>{said}{drawn}"


@lru_cache(maxsize=1)
def _template():
    found = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    return found.get_template("_amon_question.html.j2")


def question(asked, lines, served, rule=None):
    """The page of one question as its lines stand, in the fields of `amon_day.draft`. `lines` are the record's about
    this question, in order: its readings, and what a person said of it. `served(path)` tells whether the site has a
    page there. `rule`: of a followed question."""
    from .render import LIBRARY_ROUTES, library_links
    _whole(asked)
    lines = [line for line in lines if line["kind"] in ("development", "question", "note") and line["page"]]
    ended = next((number for number, line in enumerate(lines) if _ends(line)), None)
    # Once it is answered, by a person too, no further reading belongs to it.
    lines = [line for number, line in enumerate(lines) if ended is None or number <= ended
             or line["kind"] != "development"]
    above = lines if ended is None else lines[:ended + 1]
    readings = [line for line in above if line["kind"] == "development"]
    inserts, before = [], None
    for number, line in enumerate(lines):
        if line["kind"] == "development":
            shown, before = _turns(line, before), line
            if not shown:
                continue
        part = "added" if ended is not None and number > ended else "answer" if number == ended else "later"
        inserts.append((line["id"], part, None, _article(line)))
    due = asked.get("due")
    if due is None:
        _checked(rule)
        due = _calendar().sessions_window(  # the last reading comes a morning later
            rule["from_session"], rule["at_most"] + 1)[-1].date().isoformat()
    known = {stable: library_links()[key] for key, (stable, _) in LIBRARY_ROUTES.items()}
    links = "".join(f'<span>How it works <a href="../../{known[row["slug"]]}">{words_of(row["text"])}</a></span>'
                    for row in asked.get("library") or [] if row["slug"] in known and served("research/index.html"))
    first = _template().render(asked=asked, rule=rule, on=_long(asked["asked"]), short=_short(asked["asked"]),
                               due=written(due), due_long=f"{date.fromisoformat(due):%A}, {_long(due)}",
                               base_style=base_style(), site_root="../..")
    return dict(name=question_page(asked["slug"]), first=first, inserts=inserts, near="", seal=ended is not None,
                now=dict(state=_state(asked, readings, None if ended is None else lines[ended]),
                         count=_count_part(rule, readings), links=f'<p class="look">{links}</p>' if links else ""))


def _long(on):
    at = date.fromisoformat(on)
    return f"{at:%B} {at.day}, {at.year}"


def _short(on):
    at = date.fromisoformat(on)
    return re.sub(r"^\w+", f"{at:%b}", _long(on))
