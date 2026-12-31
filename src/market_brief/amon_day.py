"""One session on one page, drawn from its record alone (`session_record`): where it stands, its path, what is open.

Every function takes the lines of one session and gives HTML text. Nothing else is read: no packet, no clock, no file,
no network. So the same lines give the same bytes on any day, and a check can draw a day again years later.

What a closed day says of itself ends at its `seal`: the lines above it, never those below, so that an edition run again
or one that comes late changes no word that has been read. Hours are Vancouver's; the axis, the hours that are missing
and the end of the day come from the `open` line, which has them from the exchange calendar. "At the close" is said only
of the prices of a closing edition.
"""

from datetime import date, datetime, timedelta, timezone
from functools import lru_cache, partial
from html import escape

from jinja2 import Environment, FileSystemLoader, select_autoescape

from .amon_figures import text_width
from .amon_subject_detail import base_style
from .beneath import NAMES
from .evidence import ET, ROOT, timestamp
from .render import MINUS, PACIFIC, TICKER_NAMES, pacific_time
from .schedule import CHECKPOINTS, OPEN_OFFSETS, SESSION_HOURS
from .session_record import CLOSE, EACH, INDEX, UNDECIDED, slug

OPENING = "OPEN_30M"  # its analysis is the last of the day, and it is the hour at which the rules choose a subject
COUNTS = ("None", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine", "Ten", "Eleven")
SECTORS = {  # as short as a phone needs them, in the order of the edition's table
    "XLK": "Technology", "XLF": "Financials", "XLE": "Energy", "XLI": "Industrials", "XLY": "Discretionary",
    "XLP": "Staples", "XLV": "Health Care", "XLU": "Utilities", "XLB": "Materials", "XLRE": "Real Estate",
    "XLC": "Communication"}
# How the second line of a day's name calls a release; another one has its own name there.
CALLED = {"Consumer Price Index": "Consumer prices", "Producer Price Index": "Producer prices",
          "Employment Situation": "The jobs report", "FOMC statement": "The Fed’s statement",
          "FOMC target range": "The Fed’s statement"}
words_of = partial(escape, quote=False)


# --- the day ----------------------------------------------------------------------------------------------------------

class _Hour:
    """One edition as its newest line has it: a checkpoint that was run again is one hour, the later run's, unless that
    run came without the prices the page had already (`_Day`)."""

    def __init__(self, line):
        self.name, self.run, self.at = line["edition"], line["run"], timestamp(line["known_at"])
        self.clock, self.checkpoint = clock(line["known_at"]), line["edition"][11:]
        self.rows = {row["symbol"]: row for row in line.get("rows") or []}
        self.prices = {symbol: row["value"] for symbol, row in self.rows.items()}
        self.rates = {row["id"]: row for row in line.get("rates") or []}
        self.closing = self.checkpoint == CLOSE
        self.spy = self.prices.get("SPY")


def _held(line):
    """How much an edition's line knows: the index's price, or any price at all."""
    symbols = {row["symbol"] for row in line.get("rows") or []}
    return "SPY" in symbols, bool(symbols)


class _Day:
    def __init__(self, lines):
        sealed = next((number for number, line in enumerate(lines) if line["kind"] == "seal"), None)
        self.seal = None if sealed is None else lines[sealed]
        self.above = lines if sealed is None else lines[:sealed]
        self.head = next(line for line in lines if line["kind"] == "open")
        self.session, self.before = self.head["session"], self.head["previous"]
        self.opens, self.closes = timestamp(self.head["opens"]), timestamp(self.head["closes"])
        newest = {}
        for line in self.of("edition"):
            if _held(line) >= _held(newest.get(line["edition"], {})):
                newest[line["edition"]] = line
        self.hours = sorted(map(_Hour, newest.values()), key=lambda hour: hour.at)
        self.last = self.hours[-1]
        self.priced = [hour for hour in self.hours if hour.spy is not None]
        self.reads = self.of("read")
        self.finished = bool(self.seal and self.seal.get("closing"))  # by its closing edition, with or without prices

    def of(self, kind):
        return [line for line in self.above if line["kind"] == kind]

    def hour(self, name):
        return next(hour for hour in self.hours if hour.name == name)

    def due(self, checkpoint):
        """The minute at which this session's edition was due, from its own opening and closing."""
        if checkpoint == CLOSE:
            return self.closes + timedelta(minutes=1)
        if checkpoint in OPEN_OFFSETS:
            return self.opens + OPEN_OFFSETS[checkpoint]
        return datetime.combine(date.fromisoformat(self.session), datetime.min.time(), ET).replace(
            hour=SESSION_HOURS[checkpoint][0], minute=SESSION_HOURS[checkpoint][1])

    def missing(self):
        """The hours without an edition: before the newest one, and on a closed day all of them."""
        came = {hour.name[11:] for hour in self.hours}
        upto = len(CHECKPOINTS) if self.seal else CHECKPOINTS.index(self.last.checkpoint)
        return [checkpoint for checkpoint in self.head["expected"]
                if checkpoint not in came and CHECKPOINTS.index(checkpoint) < upto]


def begun(lines):
    """Whether an edition has opened this session. Without one a file may hold a word of a person, and no day."""
    return {"open", "edition"} <= {line["kind"] for line in lines}


def clock(known_at):
    """`9:01 AM`, in Vancouver."""
    return pacific_time(known_at).rpartition(" Vancouver")[0]


def day_name(session):
    """`Wednesday`."""
    return f"{date.fromisoformat(session):%A}"


def heading(session):
    """`Wednesday, Feb 10`."""
    day = date.fromisoformat(session)
    return f"{day:%A}, {day:%b} {day.day}"


def dated(session, year=False):
    """`Wednesday, February 10, 2027`, or `Wed, Feb 10`."""
    day = date.fromisoformat(session)
    return f"{day:%A}, {day:%B} {day.day}, {day.year}" if year else f"{day:%a}, {day:%b} {day.day}"


def short(hour):
    """An hour of this day without AM and PM: within one session none comes twice."""
    return hour[:-3]


def moment(at, session):
    """`2:01 PM`, or with its day when that is another one than the session's."""
    on = at.astimezone(PACIFIC).date().isoformat()
    return clock(at.isoformat()) if on == session else f"{dated(on)}, {clock(at.isoformat())}"


def signed(value):
    """`+0.40%`, `−1.60%`, `0.00%`."""
    value = round(value, 2)
    return f"{MINUS if value < 0 else '+' if value > 0 else ''}{abs(value):.2f}%"


def names_of(items, last):
    return items[0] if len(items) == 1 else f"{', '.join(items[:-1])} {last} {items[-1]}"


def day_page(session):
    return f"sessions/{session}/index.html"


def edition_page(name):
    return f"editions/{slug(name)}/index.html"


def link(name, words, served, more=""):
    """`words` as a link from a day's page to the edition `name`, where that page is served; else the words alone."""
    return (f'<a href="../../{edition_page(name)}"{more}>{words}</a>' if served(edition_page(name))
            else f"<span{more}>{words}</span>")


# --- where it stands --------------------------------------------------------------------------------------------------

def state(lines):
    """The one sentence of a day: the index at the last hour that has a price for it."""
    day = _Day(lines)
    if not day.priced:
        return f"No index price up to {day.last.clock}"
    last = day.priced[-1]
    at = "at the close" if last.closing else f"at {last.clock}"
    if abs(last.spy) < 0.1:
        return f"S&amp;P 500 almost flat {at}"
    return f"S&amp;P 500 {'up' if last.spy > 0 else 'down'} {abs(last.spy):.2f}% {at}"


def breadth(lines):
    """How many of the eleven sector funds stood higher at that hour; "" when one of them has no price."""
    day = _Day(lines)
    moves = [round(day.priced[-1].prices[symbol], 2) for symbol in SECTORS if symbol in day.priced[-1].prices
             ] if day.priced else []
    if len(moves) < len(SECTORS):
        return ""
    for word, same in (("higher", all(move > 0 for move in moves)), ("lower", all(move < 0 for move in moves))):
        if same:
            return f"All eleven sector funds {word}."
    count = COUNTS[sum(move > 0 for move in moves)]
    return f"{count} of eleven sector funds higher."


def leads(lines):
    """Whether the day may stand on home: from the edition after the opening analysis on."""
    last = _Day(lines).last
    return CHECKPOINTS.index(last.checkpoint) > CHECKPOINTS.index(OPENING)


# --- the path ---------------------------------------------------------------------------------------------------------

WIDE, HIGH, SIZE = 358, 108, 13.4
ROOM = 56  # to the right of the axis, for the last figure


def label_width(words):
    """A little generous: another phone has another letter. In a column of figures a 1 and a minus are as wide as any
    digit, which `text_width` does not know."""
    return text_width(words.replace("1", "0").replace(MINUS, "0"), SIZE) * 1.1


def _crosses(a, b, box):
    """Whether the piece of line from `a` to `b` touches the box."""
    steps = max(2, int(abs(b[0] - a[0]) + abs(b[1] - a[1])))
    return any(box[0] <= a[0] + (b[0] - a[0]) * step / steps <= box[2]
               and box[1] <= a[1] + (b[1] - a[1]) * step / steps <= box[3] for step in range(steps + 1))


def place(words, x, y, line, taken, right, zero, floor):
    """A free place for a label near its point: on no line, no mark and no other label, and not across the dotted line.
    `(left, baseline, box)`, or None."""
    width, best = label_width(words), None
    for above in (True, False):
        for far in range(9, 30, 3):
            for aside in (0, .22, -.22, .42, -.42, .5, -.5):
                left = min(max(1, x - width / 2 + aside * width), right - width)
                base = y - far if above else y + far + SIZE * .74
                box = (left, base - SIZE * .78, left + width, base + 2)
                if box[1] < 1 or box[3] > floor or box[1] - 1 < zero < box[3] + 1 or not box[0] - 12 < x < box[2] + 12:
                    continue
                if any(box[0] < other[2] + 5 and other[0] < box[2] + 5 and box[1] < other[3] + 2
                       and other[1] < box[3] + 2 for other in taken):
                    continue
                near = (box[0] - 3, box[1] - 2, box[2] + 3, box[3] + 2)
                if any(_crosses(a, b, near) for a, b in zip(line, line[1:])):
                    continue
                cost = far + abs(aside) * 14 + (0 if box[0] <= x <= box[2] else 6)
                if best is None or cost < best[0]:
                    best = (cost, left, base, box)
    return best and best[1:]


class _Mark:
    """One `index` line: where the index stood far from the last line that states it."""

    def __init__(self, line, day):
        since = next(row for row in day.above if row["id"] == line["since"]["id"])
        self.value, self.was = line["rows"][0]["value"], line["since"]["value"]
        self.edition, self.run, self.clock = line["edition"], line["run"], clock(line["known_at"])
        self.since, self.since_run, self.since_clock = since["edition"], since["run"], clock(since["known_at"])
        self.far = abs(round(self.value - self.was, 2)) >= INDEX
        self.turned = self.value * self.was < 0 and min(abs(self.value), abs(self.was)) >= EACH

    def sentence(self, day):
        side = f", the other side of {day_name(day.before)}’s close" if self.turned else ""
        return (f"S&amp;P 500 from {signed(self.was)} at {short(self.since_clock)} to {signed(self.value)} at "
                f"{short(self.clock)}{side}.")


def _diamond(x, y, size):
    return (f'<path class="sdp-move" d="M{x:.1f} {y - size:.1f}l{size} {size}l-{size} {size}l-{size} -{size}z"/>')


def _axis(day):
    """`(moment, words)` of the hours named under the path, counted back from the close."""
    whole = round((day.closes - day.opens + timedelta(minutes=30)) / timedelta(hours=1))
    after = [n for n in range(whole, 0, -2 if whole > 5 else -1)][::-1]
    for n in after:
        at = day.closes - timedelta(hours=whole - n)
        local = at.astimezone(PACIFIC)
        words = "noon" if local.hour == 12 else f"{local:%-I %p}" if n in (after[0], after[-1]) else f"{local:%-I}"
        yield at, words


def _early(day):
    left = 16 - day.closes.astimezone(ET).hour
    if left < 1:
        return ""
    hours = "one hour" if left == 1 else f"{COUNTS[left].lower()} hours"
    return f" The exchange close{'d' if day.seal else 's'} {hours} early."


def path(lines):
    """`(the drawing with its key, the index marks that found no place on it, each as a sentence)`. The marks are those
    of the record, no other; a mark stands on the drawing only with its hour and figure beside it."""
    day = _Day(lines)
    points, marks = day.priced, [_Mark(line, day) for line in day.of("index")]
    if len(points) < 2:
        return "", [mark.sentence(day) for mark in marks]
    start, end = day.opens - timedelta(minutes=30), day.closes + timedelta(minutes=3)
    values = [hour.spy for hour in points]
    low, high = min(0, *values), max(0, *values)
    if high - low < 1.5:  # the smallest scale: a quiet day must look quiet
        middle = (high + low) / 2
        low, high = min(low, middle - .75), max(high, middle + .75)

    def x(at):
        return 6 + (min(max(at, start), end) - start) / (end - start) * (WIDE - 68)

    def y(value):
        return 22 + (high - value) / (high - low) * (HIGH - 62)
    at = {hour.name: (x(hour.at), y(hour.spy)) for hour in points}
    runs, zero, last = {hour.name: hour.run for hour in points}, y(0), points[-1]
    drawn = {mark.edition: mark for mark in marks if runs.get(mark.edition) == mark.run}
    lost = [mark for mark in marks if drawn.get(mark.edition) is not mark]
    read = [hour for hour in points if hour.name in {line["edition"] for line in day.reads}]
    line, (last_x, last_y) = list(at.values()), at[last.name]
    taken = [(a - 5, b - 5, a + 5, b + 5) for name, (a, b) in at.items()
             if name in drawn or name == last.name or name in {hour.name for hour in read}]
    figure = signed(last.spy)
    base = (last_y + 5 if last_x + 9 > WIDE - ROOM or abs(last_y - zero) > 9
            else zero - 5 if last.spy >= 0 else zero + 15)  # the last figure stands never on the dotted line either
    taken.append((last_x + 6, base - 17, last_x + 9 + label_width(figure), base + (17 if last.name in drawn else 4)))
    # First the marks, then the hours they are counted from, then the last read; without a read, the hour farthest off.
    want = [*drawn, *(mark.since for mark in drawn.values() if runs.get(mark.since) == mark.since_run),
            *(hour.name for hour in read[-1:])]
    if not read:
        far = max(points, key=lambda hour: abs(hour.spy - last.spy))
        want += [far.name] if abs(far.spy - last.spy) >= 1 else []
    labels, diamonds = "", ""
    for name in dict.fromkeys(want):
        if name == last.name:
            continue
        hour = day.hour(name)
        words = f"{short(hour.clock)} {signed(hour.spy)}"
        found = place(words, *at[name], line, taken, WIDE - 30, zero, HIGH - 17)
        if found:
            taken.append(found[2])
            labels += (f'<text class="sdp-halo" x="{(found[2][0] + found[2][2]) / 2:.1f}" y="{found[1]:.1f}" '
                       f'text-anchor="middle">{words}</text>')
            diamonds += _diamond(*at[name], 4.6) if name in drawn else ""
        elif name in drawn:
            lost.append(drawn.pop(name))
    moved = last.name in drawn
    end_mark = _diamond(last_x, last_y, 6) if moved else (
        f'<circle class="sdp-now" cx="{last_x:.1f}" cy="{last_y:.1f}" r="4.5"/>')
    end_mark += f'<text class="sdp-last" x="{last_x + 9:.1f}" y="{base:.1f}">{figure}</text>'
    if moved:
        end_mark += f'<text x="{last_x + 9:.1f}" y="{base + 15:.1f}">{short(last.clock)}</text>'
    svg = (f'<path class="sdp-zero" d="M0 {zero:.1f}H{WIDE - ROOM}"/><path class="sdp-line" d="M'
           + "L".join(f"{a:.1f} {b:.1f}" for a, b in line) + '"/>'
           + "".join(f'<circle class="sdp-read" cx="{at[hour.name][0]:.1f}" cy="{at[hour.name][1]:.1f}" r="4.5"/>'
                     for hour in read) + diamonds + labels + end_mark
           + "".join(f'<text class="sdp-axis" x="{x(when):.1f}" y="{HIGH - 3}" text-anchor="middle">{words}</text>'
                     for when, words in _axis(day)))
    spoken = "; ".join(f"{hour.clock} {signed(hour.spy)}" for hour in points)
    kinds = [words for words, there in (
        ("moved a point or more", any(mark.far for mark in drawn.values())),
        ("clearly on the other side", any(not mark.far for mark in drawn.values()))) if there]
    key = (f"SPY at our editions, delayed{', not official closes' if day.finished else ''}. Dotted: "
           f"{day_name(day.before)}’s close"
           + (f"; ○&nbsp;our&nbsp;read{'s' if len(read) > 1 else ''}" if read else "")
           + (f"; ◆&nbsp;{' or '.join(kinds)}" if kinds else "") + "." + _early(day))
    lost.sort(key=lambda mark: next(n for n, row in enumerate(day.above) if row["kind"] == "index"
                                    and (row["edition"], row["run"]) == (mark.edition, mark.run)))
    return (f'<svg class="sdp-path" viewBox="0 0 {WIDE} {HIGH}" role="img" aria-label="S&amp;P 500 fund at each '
            f'edition: {spoken}">{svg}</svg><p class="sdp-key">{key}</p>', [mark.sentence(day) for mark in lost])


# --- what is not there, what is open, the hours, the foot -------------------------------------------------------------

def quiet(lines):
    """The one sentence of a day on which nothing was found. It is left out wherever it could be untrue: when a rule was
    off or failed at one hour or could not be asked, and when one found something that no page may show."""
    day = _Day(lines)
    asked = day.of("edition")
    if (any(line.get("subject_rules") != "ran" for line in asked) or day.of("subject") or day.of("standout")
            or OPENING in day.missing()):
        return ""
    reads = len({line["edition"] for line in day.reads})
    beside = [["our read"], ["our two reads"]][reads - 1] if reads else []
    if day.of("index") or day.of("official"):
        beside = [*beside, "what is marked above"]
    ours = f"Beyond {' and '.join(beside)}, our" if beside else "Our"
    words = (f"{ours} rules marked nothing on {day_name(day.session)}." if day.finished
             else f"{ours} rules have marked nothing up to {day.last.clock}.")
    return f'<p class="sdp-quiet">{words}</p>'


def _run_to(ends, day):
    """Until when these watches run, in the order in which they end."""
    def named(end):
        hour = day.opens + timedelta(hours=1)
        return "the close" if end == day.closes else "the end of the first hour" if end == hour else moment(
            end, day.session)
    return " or to ".join(named(end) for end in sorted(set(ends)))


def open_part(lines, served):
    """The watches of our reads whose end had not come at the last hour with figures, folded, in their own words; ""
    when there is none. An hour whose figures could not be taken answered none of them, and a read that was made again
    has its watches from its newest line alone."""
    day = _Day(lines)
    last = next((hour for hour in reversed(day.hours) if hour.rows), day.last)
    running = [(read, found) for read in {read["edition"]: read for read in day.reads}.values() if (found := [
        test for test in read["tests"] if test["ends"] and timestamp(test["ends"]) > last.at])]
    if not running:
        return ""
    count = sum(len(found) for _, found in running)
    verb = "run" if count > 1 else "runs"
    whose = (f"The {short(clock(running[0][0]['known_at']))} read’s watch{'es' if count > 1 else ''}"
             if len(running) == 1 else "The watches of our two reads" if len(running) == 2 else
             "The watches of our reads")
    body = ""
    for read, found in running:
        if len(running) > 1:
            hour = link(read["edition"], short(clock(read["known_at"])), served)
            body += f'<p class="sdp-by">{hour}</p>'
        for test in found:
            body += (f'<div class="sdp-watch"><h3>{words_of(test["condition"])}</h3><p>{words_of(test["phrase"])}</p>'
                     f'<dl><dt>Confirm</dt><dd>{words_of(test["confirm"])}</dd><dt>Changes it</dt>'
                     f'<dd>{words_of(test["changes"])}</dd></dl></div>')
    ends = [timestamp(test["ends"]) for _, found in running for test in found]
    return (f'<h2>Still open<small>as of {last.clock}</small></h2>'
            + fold(whose, f"{verb} to {_run_to(ends, day)}", body))


def fold(title, about, body):
    return (f'<details class="ah-disclosure sdp-fold"><summary>{title}<small>{about}</small></summary>'
            f'<div>{body}</div></details>')


def hours(lines, served):
    """Every edition of the day, each a way to its page, and the hours that have none."""
    day = _Day(lines)
    read = {line["edition"] for line in day.reads}
    row = "".join(link(hour.name, short(hour.clock), served, ' class="sdp-new"' if hour.name in read else "")
                  for hour in day.hours)
    gone = []
    for checkpoint in day.missing():
        due = day.due(checkpoint)  # an edition of a full hour is known a minute after it, and is called so
        gone.append(short(clock((due + timedelta(minutes=not due.minute % 30)).isoformat())))
    key = "Each edition, sealed at its hour, Vancouver time." + (" Bold: a new read." if read else "")
    if gone:  # a closed page keeps its words, also when a missing edition comes after all
        key += f" {'When the day closed there was' if day.seal else 'There is'} no {names_of(gone, 'or')} edition."
    return f'<h2>The records of the hours</h2><p class="sdp-key">{key}</p><p class="sdp-hours">{row}</p>'


def foot(lines):
    """How the day ended, or until when it grows."""
    day = _Day(lines)
    prices = f" Last prices {day.priced[-1].clock}." if day.priced and not day.priced[-1].closing else ""
    if not day.seal:
        last = day.closes.astimezone(PACIFIC)
        return (f'<p class="sdp-shut sdp-running">This page grows with each edition and closes after the last, about '
                f"{last:%-I %p}. A line is added, never rewritten; only the figures up to now move.</p>")
    if day.finished:
        words = f"<b>Closed after the {clock(day.seal['known_at'])} edition.</b>{prices}"
    else:
        words = (f"<b>No closing edition.</b>{prices} Closed by the next session’s first edition, "
                 f"{moment(timestamp(day.seal['known_at']), day.session)}.")
    return f'<p class="sdp-shut">{words} Nothing above changes.</p>'


# --- the two lines that name a day on home ----------------------------------------------------------------------------

NAMING = ("display:flex;flex-direction:column;justify-content:center;margin:12px 0 0;padding:2px 0 2px 12px;"
          "border-left:3px solid var(--teal);text-decoration:none;color:var(--ink);font:600 min(15px,3.9vw)/1.4 "
          "var(--sans);max-width:var(--measure);min-height:44px")
NAMING_SMALL = "display:block;font:400 13.5px/1.45 var(--sans);color:var(--muted)"


def names(lines):
    """What a day is remembered by, in a few words each: what its rules found and a page may show, else its releases."""
    day = _Day(lines)
    found = [line["said"].rstrip(".") for line in day.of("subject") if line["page"] and line.get("as") != "later"]
    return found or [next((called for name, called in CALLED.items() if name in line["said"]), line["said"])
                     for line in day.of("official")]


def naming(lines, href):
    """The block above home's edition that names a day and leads to it. It carries its style in itself, because home
    wears the styles of its edition."""
    day = _Day(lines)
    second = [*(["No closing edition"] if day.seal and not day.finished else []), *(
        words_of(words) for words in names(lines)[:1])]
    small = f'<small style="{NAMING_SMALL}">{" · ".join(second)}</small>' if second else ""
    return (f'<a style="{NAMING}" href="{escape(href)}">{day_name(day.session)}{"" if day.seal else " so far"}: '
            f"{state(lines)}{small}</a>")


# --- the free parts of the page ---------------------------------------------------------------------------------------

def _called(symbol):
    if symbol in SECTORS:
        return SECTORS[symbol]
    return {"SPY": "S&P 500", "QQQ": "Nasdaq-100", "GLD": "Gold", "SLV": "Silver", "GDX": "Gold miners",
            "META": "Meta", "GOOG": "Alphabet"}.get(symbol) or TICKER_NAMES.get(symbol) or NAMES.get(symbol, symbol)


def _tone(value):
    value = round(value, 2)
    return "positive" if value > 0 else "negative" if value < 0 else "neutral"


def pill(lines):
    """What stands beside the date."""
    day = _Day(lines)
    words = (f"So far, to {day.last.clock}" if not day.seal else f"Closed {clock(day.seal['known_at'])}" if day.finished
             else "No closing edition")
    return f'<span class="sdp-pill">{words}</span>'


def _stands(lines):
    drawing, no_room = path(lines)
    under = breadth(lines)
    return (f'<p class="sdp-state">{state(lines)}</p>' + (f'<p class="sdp-under">{under}</p>' if under else "")
            + drawing + "".join(f'<p class="sdp-out">{words}</p>' for words in no_room))


def since(lines):
    """The last read's index and what it cites, at the read and now: only prices that compare, and only when there is
    more to see than the path shows already."""
    day = _Day(lines)
    if not day.reads or not day.priced:
        return ""
    read, now = max(day.reads, key=lambda line: timestamp(line["known_at"])), day.priced[-1]
    if now.at <= timestamp(read["known_at"]):
        return ""
    then, rows = {row["symbol"]: row for row in read.get("rows") or []}, []
    for symbol in dict.fromkeys(["SPY", *read["cites"]]):
        one, other = then.get(symbol), now.rows.get(symbol)
        if one and other and all(one[key] == other[key] for key in ("unit", "baseline", "source")):
            rows.append((_called(symbol), one["value"], other["value"]))
    if len(rows) < 2:
        return ""
    ends = [0, *(value for _, *pair in rows for value in pair)]
    low, wide = min(ends), (max(ends) - min(ends)) or 1

    def at(value):
        return 4 + (value - low) / wide * 92
    when = "the close" if now.closing else f"at {now.clock}"
    drawn = "".join(
        f'<div class="sdp-row"><span class="sdp-who">{words_of(name)}</span><span class="sdp-track">'
        f'<i class="sdp-zeroed" style="left:{at(0):.1f}%"></i><i class="sdp-join" '
        f'style="left:{min(at(was), at(value)):.1f}%;width:{abs(at(was) - at(value)):.1f}%"></i>'
        f'<i class="sdp-was" style="left:{at(was):.1f}%"></i>'
        f'<i class="sdp-is{" sdp-below" if value < 0 else ""}" style="left:{at(value):.1f}%"></i></span>'
        f'<span class="sdp-vals">{signed(was)} → <b class="direction-{_tone(value)}">{signed(value)}</b></span></div>'
        for name, was, value in rows)
    spoken = "; ".join(f"{words_of(name)} {signed(was)} at the read, {signed(value)} at {when.removeprefix('at ')}"
                       for name, was, value in rows)
    return (f'<figure class="sdp-since"><div role="img" aria-label="{spoken}"><p class="sdp-ends">○ at the read &nbsp; '
            f"● {when}</p>{drawn}</div></figure>")


def _sector_rows(hour):
    rows = sorted(((round(hour.prices[symbol], 2), symbol) for symbol in SECTORS if symbol in hour.prices),
                  key=lambda row: -row[0])
    if not rows:
        return ""
    low, wide = min(0, rows[-1][0]), (max(0, rows[0][0]) - min(0, rows[-1][0])) or 1
    zero = -low / wide * 100
    return "<h3>Sectors</h3>" + "".join(
        f'<div class="sdp-row sdp-sector"><span class="sdp-who">{SECTORS[symbol]}</span><span class="sdp-track">'
        f'<i class="sdp-zeroed" style="left:{zero:.1f}%"></i><i class="sdp-bar{" sdp-below" if value < 0 else ""}" '
        f'style="left:{zero + min(value, 0) / wide * 100:.1f}%;width:{abs(value) / wide * 100:.1f}%"></i></span>'
        f'<span class="sdp-vals">{signed(value)}</span></div>'
        for value, symbol in rows)


def _rate_words(hour):
    """The Treasury's daily rates. The other official rates stand on the edition, with the notice they need."""
    held = [(name, hour.rates[ident]) for ident, name in (
        ("treasury-2y", "2-year"), ("treasury-10y", "10-year"), ("treasury-real-10y", "10-year after inflation"))
        if ident in hour.rates]
    if not held:
        return ""
    days = {rate["day"] for _, rate in held}
    if len(days) > 1:
        words = ", ".join(f"{name} {rate['value']:.2f}% ({dated(rate['day'])})" for name, rate in held)
        return f"<h3>Treasury yields</h3><p>{words}. Official, one figure a day.</p>"
    values = {name: rate["value"] for name, rate in held}
    gap = round((values["10-year"] - values["2-year"]) * 100) if {"10-year", "2-year"} <= set(values) else None
    gap = "" if gap is None else f"; the gap is {MINUS if gap < 0 else '+' if gap else ''}{abs(gap)} bp"
    words = ", ".join(f"{name} {value:.2f}%" for name, value in values.items())
    return f"<h3>Treasury yields</h3><p>{words}{gap}. {dated(days.pop())}: official, one figure a day.</p>"


def figures(lines):
    """Sectors and rates at the last hour, folded."""
    day = _Day(lines)
    hour = day.priced[-1] if day.priced else day.last
    sectors, rates = _sector_rows(hour), _rate_words(hour)
    if not sectors and not rates:
        return ""
    title = f"<h2>{'Sectors and rates' if sectors and rates else 'Sectors' if sectors else 'Treasury yields'}</h2>"
    about = ("at the close" if hour.closing else f"at {hour.clock}") if sectors else "one figure a day"
    body = sectors + rates
    return fold(title, about, body if sectors and rates else body.partition("</h3>")[2])


# --- one official release ---------------------------------------------------------------------------------------------

def _month(period):
    """`January` of `January 2027`; a quarter keeps its year."""
    return period if period.startswith("Q") else period.rpartition(" ")[0]


def _change(value):
    return f"{MINUS if value < 0 else '+' if value > 0 else ''}{abs(value):.1f}%"


def _pair(first, words, second=None, more="", after="", change=_change):
    """`words` with the value of one measure and its month, then a second measure when it was read."""
    def sentence(values, period):
        if first not in values:
            return None
        other = f", {more.format(change(values[second]))}" if second in values else ""
        return f"{words} {change(values[first])} in {_month(period)}{other}{after}"
    return sentence


def _jobs(values, period):
    if (jobs := values.get("nonfarm payroll change")) is None:
        return None
    rate = values.get("unemployment rate")
    return (f"payrolls {MINUS if jobs < 0 else '+' if jobs else ''}{abs(jobs):,.0f}k in {_month(period)}"
            + ("" if rate is None else f", unemployment {rate:.1f}%"))


def _openings(values, period):
    level = values.get("job openings level")
    return None if level is None else f"{level:.1f}m job openings in {_month(period)}"


def _trade(values, period):
    balance = values.get("goods and services balance")
    return None if balance is None else (
        f"the balance of trade {MINUS if balance < 0 else ''}${abs(balance):.1f}bn in {_month(period)}")


def _canada(values, period):
    if (jobs := values.get("Canadian employment change")) is None:
        return None
    rate = values.get("Canadian unemployment rate")
    return (f"Canadian employment {MINUS if jobs < 0 else '+' if jobs else ''}{abs(jobs):,.0f} persons in "
            f"{_month(period)}" + ("" if rate is None else f", unemployment {rate:.1f}%"))


def _decision(values, _):
    low, high, moved = (values.get(name) for name in (
        "federal funds target range, lower limit", "federal funds target range, upper limit", "target range change"))
    if None in (low, high, moved):
        return None
    span = f"{low:.2f}–{high:.2f}%"
    return "the Fed’s statement. It " + (f"left its target range at {span}" if not moved else (
        f"{'raised' if moved > 0 else 'lowered'} its target range by {abs(moved):.0f} bp, to {span}"))


RELEASES = {
    "Consumer Price Index": _pair(
        "CPI-U all items, monthly change", "consumer prices",
        "CPI-U all items less food and energy, monthly change", "{} without food and energy"),
    "Producer Price Index": _pair(
        "PPI final demand, monthly change", "producer prices",
        "PPI final demand less foods, energy and trade services, monthly change",
        "{} without foods, energy and trade services"),
    "Employment Situation": _jobs,
    "Job Openings and Labor Turnover": _openings,
    "Productivity and Costs": _pair(
        "nonfarm business labor productivity", "labor productivity", "nonfarm business unit labor costs",
        "unit labor costs {}"),
    "Gross Domestic Product": _pair("real GDP, annual rate", "real GDP", after=", at an annual rate"),
    "Personal Income and Outlays": _pair(
        "personal income", "personal income", "personal consumption expenditures", "consumer spending {}"),
    "International Trade in Goods and Services": _trade,
    "Statistics Canada Labour Force Survey": _canada,
    "FOMC target range": _decision}


# --- the lines --------------------------------------------------------------------------------------------------------

REFUSED = {"synthesis_rejected": "Our own checks refused it.",
           "synthesis_unavailable": "The analysis could not be completed.",
           "price_sources_unavailable": "The price sources were unavailable, so none was asked for.",
           "synthesis_not_accepted": "The analysis was not accepted.",
           "no_accepted_analysis": "No analysis of this session had been accepted."}
PARTS = {"official": "releases", "subject": "found", "read": "said", "no_read": "said", "result": "ended",
         "seal": "foot", "development": "said", "note": "said"}
# How a line that came later is called, by its `as`: every page that takes lines says it with the same word.
LATER = {"outcome": "Outcome", "correction": "Correction"}
HEADINGS = {"found": "What we found", "said": "What we said", "ended": "How the watches ended"}


def _stamp(line, words):
    """An hour of a line. The first one it prints is the hour at which it became known, to the second."""
    at = timestamp(line["known_at"]).astimezone(timezone.utc)
    return f'<time datetime="{at:%Y-%m-%dT%H:%M:%S}+00:00">{words}</time>'


def _sentences(line):
    """The note of a line on results, sentence by sentence, as `session_facts` puts it together."""
    return [f"{part}." for part in (line.get("note") or "").removesuffix(".").split(". ") if part]


class _Lines:
    """The lines of one session that its page shows, each as `(id, part, after, html)`."""

    def __init__(self, lines, served):
        self.lines, self.served, self.day = lines, served, _Day(lines)
        self.by_id = {line["id"]: line for line in lines}
        self.tests = {test["id"]: test for line in lines if line["kind"] == "read" for test in line["tests"]}
        self.sealed = [line["kind"] for line in lines].index("seal") if self.day.seal else len(lines)
        self.out, self.last = [], {}  # `last`: the newest line about a finding

    def hour(self, line):
        """The line's hour, as a way to its edition."""
        return link(line["edition"], _stamp(line, short(clock(line["known_at"]))), self.served, ' class="sdp-hour"')

    def late(self, line):
        """A line whose edition came out after a later one says so."""
        if "late_after" not in line:
            return ""
        after = next((row for row in self.lines if row["kind"] == "edition" and row["edition"] == line["late_after"]),
                     None)
        after = f", after the {short(clock(after['known_at']))} edition" if after else ""
        return f'<p class="sdp-note">Put on this page late{after}.</p>'

    def put(self, line, part, html, after=None, place="", heading=None, cls=""):
        ident = line["id"] + (f"#{place}" if place else "")
        head = ""
        if part in HEADINGS and part not in {row[1] for row in self.out}:
            small = f"<small>{heading}</small>" if heading else ""
            head = f"<h2>{HEADINGS[part]}{small}</h2>"
        elif heading:
            head = f'<p class="sdp-key">{heading}</p>'
        self.out.append((ident, part, after, f'<article data-line="{ident}" class="sdp-l{cls}">{head}{html}</article>'))

    def drawn(self):
        shown = [line for line in self.lines if line["page"]]
        # An hour without an edition is noted by a later one, and stands in its own place, before that one's words.
        order = {line["id"]: number for number, line in enumerate(shown)}
        for line in shown:
            if self.never_came(line):
                order[line["id"]] = min([order[line["id"]], *(
                    order[other["id"]] - .5 for other in shown
                    if other["kind"] in ("read", "no_read") and other["run"] == line["run"])])
        for line in sorted(shown, key=lambda line: order[line["id"]]):
            if line["kind"] not in PARTS:
                raise ValueError(f"no words for a line of the kind {line['kind']}")
            draw = getattr(self, line["kind"])
            if self.lines.index(line) > self.sealed:
                word = LATER.get(line.get("as"), "Later")
                when = _stamp(line, moment(timestamp(line["known_at"]), self.day.session))
                self.put(line, "added", f'<p class="sdp-w">{word} · {when}</p>{draw(line, True)}{self.late(line)}')
            else:
                draw(line)
        return self.out

    # Each kind: put in its part, or with `below` only its words, for a line under the seal.

    def official(self, line, below=False):
        values = {row["measure"]: row["value"] for row in line.get("rows") or [] if "period" not in row}
        out = moment(timestamp(line["published"]), self.day.session)
        out = (f"Out at {short(out)}" if ", " not in out else f"Out {out}") + ": "
        page = link(line["edition"], short(clock(line["known_at"])) if below else _stamp(
            line, short(clock(line["known_at"]))), self.served)
        name, make = words_of(line["said"]), RELEASES.get(line["said"])
        words = make(values, line["period"]) if make and line.get("period") else None
        if "FOMC statement" in line["said"]:
            words = f"the Fed’s statement. Our {page} page listed it and did not say what was decided."
        else:  # a row with a `period` of its own is a revision of an earlier one
            words = words or (f"{name}, {words_of(line['period'])}" if line.get("period") else name)
            words += f"; on our {page} page."
        html = f'<p class="sdp-out">{out}{words}</p>'
        return html if below else self.put(line, "releases", html + self.late(line))

    def subject(self, line, below=False):
        if line.get("as") != "later":
            words = words_of(line["said"])
            self.last[line["id"]] = line["id"]
        else:
            value = line["rows"][0]["value"]
            side = "lower" if value < 0 else "higher"
            words = f'<span class="sdp-later">Later.</span> The index had turned {side}: <b>{signed(value)}</b>.'
        if below:
            return f"<p>{words}</p>"
        about = line.get("about") if line.get("as") == "later" else None
        self.moment(line, words, about)

    def moment(self, line, words, about, place=""):
        """One step in the life of a finding: the finding, its turn, the close, under one another."""
        after = self.last.get(about)
        self.put(line, "found", f'<div class="sdp-two">{self.hour(line)}<div>{words}</div></div>'
                 + ("" if place else self.late(line)), after, place, cls=" sdp-step" if about else " sdp-first")
        if about:
            self.last[about] = line["id"] + (f"#{place}" if place else "")

    def said_at(self, line, html, hour=None):
        return f'<div class="sdp-said">{hour or self.hour(line)}<div>{html}</div></div>'

    def again(self, line, words):
        if line.get("as") != "replaced":
            return ""
        first = self.by_id[line["about"]]
        if self.never_came(first):
            return ""  # it came after all: `late` says so
        return (f'<p class="sdp-note">The {short(clock(first["known_at"]))} edition was made again at '
                f'{clock(line["known_at"])}, {words}.</p>')

    def read(self, line, below=False):
        html = f'<q class="sdp-h">“{words_of(line["said"])}”</q>'
        html += f'<q class="sdp-t">“{words_of(line["take"])}”</q>' if line["take"] else ""
        html += self.again(line, "with this read")
        return html if below else self.put(line, "said", self.said_at(line, html + self.late(line)), cls=" sdp-r")

    def never_came(self, line):
        return line["kind"] == "no_read" and line["of"] != line["edition"]

    def no_read(self, line, below=False):
        if self.never_came(line):
            due = self.day.due(line["of"][11:])
            due = clock((due + timedelta(minutes=not due.minute % 30)).isoformat())
            words = f'{words_of(line["said"])} Noted at {_stamp(line, clock(line["known_at"]))}.'
            html = f'<p class="sdp-s">{words}</p>'
            return f"<p>{short(due)}: {words_of(line['said'])}</p>" if below else self.put(
                line, "said", self.said_at(line, html, f'<span class="sdp-hour">{short(due)}</span>'))
        html = f'<p class="sdp-s">No read. {REFUSED.get(line.get("basis"), "")}'.rstrip() + "</p>"
        html += self.again(line, "without a read")
        return html if below else self.put(line, "said", self.said_at(line, html + self.late(line)))

    def note(self, line, below=False):
        """What a person says of this day afterwards, or a followed question's reading of its close, in its words."""
        of = line.get("of", self.day.session)  # a day on which no edition came has no page of its own for its reading
        about = "" if of == self.day.session else f"After the close of {dated(of)}. "
        html = f"<p>{about}{words_of(line['said'])}</p>"
        if (page := next(iter(line.get("links") or []), None)) and self.served(page):
            html += f'<p class="sdp-go"><a href="../../{escape(page)}">The question</a></p>'
        if below:
            return html
        when = _stamp(line, moment(timestamp(line["known_at"]), self.day.session))
        word = LATER.get(line.get("as"), "Later")
        return self.put(line, "said", f'<p class="sdp-w">{word} · {when}</p>{html}{self.late(line)}')

    development = note

    def result(self, line, below=False):
        if line["by"] == "analyst":
            html = self.verdicts(line)
        else:
            html = self.answers(line)
        return html if below else self.put(line, "ended", html + self.late(line), heading=_stamp(
            line, clock(line["known_at"])))

    def answers(self, line):
        """Tests with an answer stand; those without one are a single folded line. How they were checked is folded too,
        and of it only what no earlier line of the page has told."""
        stand = [item for item in line["items"] if item["label"] not in UNDECIDED]
        open_ = [item for item in line["items"] if item["label"] in UNDECIDED]
        earlier = [row for row in self.lines[:self.lines.index(line)]
                   if row["kind"] == "result" and row["page"] and row["by"] == "rule"]
        before = any(item["label"] not in UNDECIDED for row in earlier for item in row["items"])
        told = {part for row in earlier for part in _sentences(row)}
        new = " ".join(part for part in _sentences(line) if part not in told)
        note = fold("How this was checked", "which prices, and of what hour", f"<p>{words_of(new)}</p>") if new else ""
        html = '<ul class="sdp-list">' + "".join(
            f'<li><b>{words_of(item["label"])}</b>{words_of(item["said"])}</li>' for item in stand) + "</ul>"
        html = html if stand else ""
        if open_:
            title = "The others could not be decided" if stand or before else "None of the watches could be decided"
            return html + fold(title, "each with its reason", '<ul class="sdp-list">' + "".join(
                f'<li>{words_of(item["said"])}</li>' for item in open_) + "</ul>") + note
        return html + note

    def verdicts(self, line):
        """What a later read said of this day's watches, in its words."""
        first = next(row for row in self.lines if row["kind"] == "result" and row["by"] == "analyst")
        whose = "The next read" if first is line and line["edition"].endswith("PREMARKET") else "A later read"
        return f"<p>{whose} on this day’s watches.</p>" + "".join(
            f'<p>“{words_of(self.tests[item["test"]]["condition"].rstrip("."))}”: <b>{words_of(item["label"])}</b>. '
            f'“{words_of(item["said"])}”</p>' for item in line["items"] if item["label"] not in UNDECIDED)

    def seal(self, line):
        when = clock(line["known_at"]) if self.day.finished else moment(timestamp(line["known_at"]), self.day.session)
        self.put(line, "foot", foot(self.lines).replace(when, _stamp(line, when), 1))
        spy = next((row["value"] for row in line.get("rows") or [] if row["symbol"] == "SPY"), None)
        if self.day.finished and spy is not None:
            for turn in self.day.of("subject"):  # what turned is told to its end
                if turn["page"] and turn.get("as") == "later":
                    self.moment(line, f"At the close <b>{signed(spy)}</b>.", turn["about"], slug(turn["key"]))


# --- the page ---------------------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _template():
    found = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    return found.get_template("_amon_day.html.j2")


def neighbours(near):
    """The links to other days, in the one form that may change on a closed page."""
    return " ".join(f'<a href="../{on}/index.html">{dated(on)}</a>' if kind == "day" else
                    f'<a href="../../weeks/{on}/index.html">The week</a>' for kind, on in near)


def draft(session, lines, near, served):
    """The page of one session as its record stands: `first` is the page before any line, the same at every hour;
    `inserts` the lines, `(id, part, after, html)`; `now` the free parts; `near` the links to other days
    (`("day" | "week", its date)`); `seal`, whether the session is closed. `served(path)` tells whether the site has a
    page there: without it an hour stands as plain words. None for a session that no edition has opened (`begun`)."""
    if not begun(lines):
        return None
    day = _Day(lines)
    first = _template().render(session=session, title=dated(session, year=True), heading=heading(session),
                               site_root="../..", base_style=base_style())
    now = dict(pill=pill(lines), state=_stands(lines), quiet=quiet(lines), open=open_part(lines, served),
               since=since(lines), figures=figures(lines),
               hours=hours(lines, served) + ("" if day.seal else foot(lines)))
    return dict(name=day_page(session), first=first, inserts=_Lines(lines, served).drawn(), now=now,
                near=neighbours(near), seal=bool(day.seal))
