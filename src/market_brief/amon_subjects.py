"""One additional subject on the Brief: its record, what refuses it, and the selector (MI-CHRISTMAS-04, page base).

Nothing here is wired to a page yet. A *direction* (`beneath`, funding, a release) measures something, decides by its
own accepted rule whether it earns space, and hands over one record, `subject.v1`. This module never qualifies anything
and holds no market threshold: it refuses a record that is not fit to print, groups records that belong together,
orders them, and limits an ordinary day to one block. A refused record leaves the edition as it would have been.

    records -> select() -> {blocks, lines, followed, why} -> compose() -> the view `_amon_subjects.html.j2` draws

`why` is for the private record of the edition; it never reaches a page.

The record's fields and limits are in docs/amon-subjects.md. In short: every row carries its own clock, horizon and
basis; the chart holds measured figures only; an estimate is a part of its own (`estimate`) and never qualifies a block;
percentages, basis points and counts are allowed, a price or an index level never is; `followed` says what became of an
opening record and is drawn as one line on a later page."""

import copy
import math
import re
from datetime import date, datetime

from markupsafe import Markup

from . import amon_subject_figures as figures
from .amon_figures import signed
from .amon_subject_figures import dated
from .beneath import LINKED, NAMES, correlation
from .beneath import words as beneath_words
from .evidence import ET, USABLE, timestamp

SCHEMA = "subject.v1"
STATUSES = ("qualified", "line", "none", "unavailable")
BARS = ("ordinary", "higher")
KINDS = ("intraday", "daily_official", "release")
HORIZONS = ("today", "since_read", "sessions", "average_50", "dated")
BASES = ("measured", "estimated")
UNITS = {"%": "%", "points": "", "bp": " bp"}
FIGURES = ("signed_rows", "split", "strip", "steps", "order")
STATES = ("turned", "reversed", "faded", "holds")  # `beneath.STATES`: what became of an opening record
LENGTHS = dict(title=45, sentence=150, limit=120)  # longer is refused, never cut

# The order on an ordinary day, and within a block. A direction not listed comes after these: it earns its place by its
# own accepted rule, which its record must name.
ORDER = ("release", "policy_rate", "beneath", "energy", "oil", "bonds", "gold")
# First-rank releases move these together: with one release id they are one story. Grouping only, never a cause.
SAME_REPORT = {"release", "beneath", "bonds", "gold"}
# What the headline already says is not an *extra* subject.
NAMED = {"energy": r"energy|oil|crude", "oil": r"oil|crude", "bonds": r"bonds?|treasur\w*|yields?",
         "gold": r"gold|metals?",
         "release": r"cpi|inflation report|consumer prices|payrolls?|jobs", "policy_rate": r"fed funds|overnight rate"}
# How far the edition's own print may be from the record's and still take its place in the record.
SAME_MINUTES, SAME_POINTS, SAME_SHARE = 5, 0.15, 0.10

KEY = re.compile(r"[a-z][a-z0-9_]{0,31}")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]*")
PRICE_KEYS = {"price", "prices", "px", "last", "close", "closes", "open", "high", "low", "vwap", "bid", "ask",
              "nav", "index_level"}
# A judgement of a market move, or a claim no rule here can support.
WORDS = re.compile(r"\b(alone|safe|safely|normal|normally|contagion|attribution|hit rate)\b", re.I)
AMOUNT = re.compile(r"[$€£]\s?\d")
THOUSANDS = re.compile(r"\b\d{1,3}(?:,\d{3})+\b")
MEASURE = r"%|percent|per cent|percentage points|points?\b|bp\b|basis points|times\b|thousand|million|billion|trillion"
RANGE = r"(?:\s(?:to|and|of|of the)\s[−+-]?\d+(?:\.\d+)?)?\s?"  # "0.17 to 0.22 points": the unit follows the second
DECIMAL = re.compile(rf"(?<![\d.])\d+\.\d+(?!\d|\.\d)(?!{RANGE}(?:{MEASURE}))")
# A whole number is a price only where the words say so: it follows a word of level, or stands beside a ticker, and no
# unit or counted thing follows it. A year (1900 to 2099) is not one.
COUNTED = (r"of\b|stocks|companies|funds|names|shares|members|sessions|days|weeks|months|years|mornings|closes|hours|"
           r"minutes|jobs|others?\b|earlier")
WHOLE = rf"(?!(?:19|20)\d\d\b)\d+(?![\d:]|[.,]\d)(?!{RANGE}(?:{MEASURE}|{COUNTED}))"
TICKERS = "|".join((*NAMES, "QQQ", "DIA", "XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY"))
LEVEL = re.compile(r"\b(?:at|to|below|above|near|under|over|past|through|from|crossed|touched|reached|hit)\s(?=\d{3})"
                   + WHOLE + rf"|\b(?:{TICKERS})\b(?:\s[a-z]+){{0,3}}\s(?=\d\d)" + WHOLE
                   + r"|\d\s?(?:dollars?|euros?|cents?)\b")
QUOTED = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s?(?:%|percent\b|per cent\b)")
# A change beyond these is a level under a wrong name.
WIDEST = {"%": (-100, 500), "points": (-100, 100), "bp": (-1000, 1000)}
# Fields that are never printed.
PRIVATE = {"schema", "rule", "key", "status", "kind", "type", "state", "slug", "id", "rights", "symbol"}


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def moment(value):
    """An aware clock, or None. A clock without a zone is not a clock."""
    try:
        return timestamp(value)
    except (TypeError, ValueError, AttributeError):
        return None


def day(value):
    try:
        return date.fromisoformat(value) if date.fromisoformat(value).isoformat() == value else None
    except (TypeError, ValueError):
        return None


# --- 1. What refuses a record ----------------------------------------------------------------------------------------

def prices(node, *, counts=False):
    """Every sign of a price or an index level: a field that names one, or a figure in a text that has no unit.
    `counts`: an official release may print a count of thousands (jobs)."""
    found = []
    if isinstance(node, dict):
        found += [f"a price or level: `{key}`" for key in node if key in PRICE_KEYS]
        for value in node.values():
            found += prices(value, counts=counts)
    elif isinstance(node, (list, tuple)):
        for value in node:
            found += prices(value, counts=counts)
    elif isinstance(node, str) and not (moment(node) or day(node)):
        if AMOUNT.search(node) or DECIMAL.search(node) or LEVEL.search(node) or (not counts and THOUSANDS.search(node)):
            found.append(f"a price or level in: {node[:60]}")
    return found


def words_in(node):
    """Every word that judges a market move, in any text a page could print."""
    if isinstance(node, dict):
        return [w for k, v in node.items() if k not in PRIVATE for w in words_in(v)]
    if isinstance(node, (list, tuple)):
        return [w for v in node for w in words_in(v)]
    return [m[0].lower() for m in WORDS.finditer(node)] if isinstance(node, str) else []


def unheld(text, values):
    """The percentages a text quotes that none of these figures holds, at the text's own number of decimals."""
    return [q for q in QUOTED.findall(text) if isinstance(text, str) and not any(
        f"{abs(v):.{len(q.partition('.')[2])}f}" == q for v in values)]


def held(figure):
    """The figures a drawing holds, as percentages a sentence may quote; a moment's own words count as its figure."""
    rows = (figure or {}).get("rows") or []
    out = [r[k] for r in rows for k in ("value", "then", "now", "move", "weight") if finite(r.get(k))]
    out += [float(q) for r in rows for q in QUOTED.findall(str(r.get("text") or ""))]
    return out + ([100 - v for v in out] if (figure or {}).get("type") == "split" else [])


def baseline_reason(baseline, on):
    """A baseline is "previous close", or a day before the figures: "2026-12-09 close"."""
    if baseline == "previous close":
        return None
    base = day(baseline.removesuffix(" close")) if isinstance(baseline, str) else None
    return None if base and base < on else "the baseline is not an earlier day"


def row_reasons(row, clock, type_, *, estimates=False, session=None):
    """What is wrong with one row of a figure. `session`: the day that "today" means, by default the clock's own."""
    if not isinstance(row, dict):
        return ["a row is not an object"]
    out, name = [], str(row.get("label") or row.get("text") or "")[:30]
    when = moment(row.get("at"))
    if when is None or when > clock:
        out.append(f"a row without a clock, or with one after the edition's: {name}")
    horizon, own = row.get("horizon"), clock.astimezone(ET).date() if session is None else day(session)
    if horizon in ("today", "since_read") and any(
            at and at.astimezone(ET).date() != own for at in (when, moment(row.get("now_at")))):
        out.append(f"a row clocked on another day than the one it is drawn under: {name}")
    if horizon not in HORIZONS:
        out.append(f"a row without a known horizon: {name}")
    if horizon == "sessions" and not (isinstance(row.get("n"), int) and 1 < row["n"] <= 300):
        out.append(f"a row over sessions does not say how many: {name}")
    if horizon == "dated":
        on = day(row.get("on"))
        if on is None or on > clock.astimezone(ET).date():
            out.append(f"a dated row without its date: {name}")
    if row.get("basis") not in BASES:
        out.append(f"a row without a basis: {name}")
    elif row["basis"] == "estimated" and not estimates:
        out.append(f"an estimate among measured figures: {name}")
    if type_ == "order":
        return out + ([] if isinstance(row.get("text"), str) and row["text"].strip() else ["a moment without words"])
    if not name.strip():
        out.append("a row without a label")
    if row.get("unit") not in UNITS:
        out.append(f"a row with an unknown unit: {name}")
    values = [row.get(k) for k in (("then", "now") if type_ == "then_now" else ("value",))]
    if not all(finite(v) for v in values):
        out.append(f"a row without a number: {name}")
    elif row.get("unit") in UNITS and not all(WIDEST[row["unit"]][0] <= v <= WIDEST[row["unit"]][1] for v in values):
        out.append(f"a figure too large to be a change: {name}")
    if type_ == "then_now" and (moment(row.get("now_at")) is None or moment(row["now_at"]) > clock
                                or (when and moment(row["now_at"]) < when)):
        out.append(f"a row without a clock for its later figure: {name}")
    return out


def figure_reasons(figure, clock, *, types=FIGURES, estimates=False, session=None):
    if not isinstance(figure, dict) or figure.get("type") not in types:
        return ["a figure of an unknown type"]
    rows, type_ = figure.get("rows"), figure["type"]
    if not isinstance(rows, list) or not rows:
        return ["a figure without rows"]
    out = [reason for row in rows for reason in row_reasons(row, clock, type_, estimates=estimates, session=session)]
    alt = figure.get("alt")
    if not isinstance(alt, str) or not alt.strip():
        out.append("the figure has no text alternative")
    elif type_ in ("signed_rows", "split") and not out:
        missing = [r["label"] for r in rows if not says(alt, abs(r["value"]))]
        if missing:
            out.append(f"the text alternative leaves out what is drawn: {', '.join(missing)}")
    if not out and type_ != "order":
        if len({(r["horizon"], r.get("n")) for r in rows}) > 1 or len({r["unit"] for r in rows}) > 1:
            out.append("one figure mixes horizons or units")
        if type_ == "split" and not (len(rows) == 1 and 0 <= rows[0]["value"] <= 100 and finite(rows[0].get("n"))
                                     and rows[0]["n"] >= 1):
            out.append("a split needs one share and the number counted")
        if type_ == "strip" and (len(rows) < 4 or sum(1 for r in rows if r.get("lead")) != 1):
            out.append("a strip needs one row to point at and three others")
        if type_ == "steps" and (len(rows) < 3 or any(r["horizon"] != "dated" for r in rows)
                                 or [r["on"] for r in rows] != sorted({r["on"] for r in rows})):
            out.append("a step line needs three or more dated figures in order")
    if type_ == "order" and not out and [moment(r["at"]) for r in rows] != sorted(moment(r["at"]) for r in rows):
        out.append("the moments are not in order of time")
    return out


def says(text, value):
    """Whether a text prints this figure, as a page would write it."""
    if abs(value) < 0.005 and re.search(r"unchanged|\b0\b", text):
        return True
    return any(re.search(rf"(?<![\d.]){re.escape(w)}(?!\.?\d)", text) for w in {f"{value:.2f}", f"{value:.1f}" if round(
        value, 1) == round(value, 2) else f"{value:.2f}", f"{value:g}"})


def followed_reasons(now, clock):
    if not isinstance(now, dict) or now.get("state") not in STATES:
        return ["what became of it has no known state"]
    out = []
    if not isinstance(now.get("sentence"), str) or not now["sentence"].strip() or len(now["sentence"]) > 150:
        out.append("what became of it has no sentence of 150 characters or fewer")
    if not isinstance(now.get("rows"), list) or not now["rows"]:
        return out + ["what became of it has no figures"]
    for row in now["rows"]:
        given = dict(row, at=row.get("then_at"), unit=row.get("unit", "%")) if isinstance(row, dict) else row
        out += row_reasons(given, clock, "then_now")
    if not out and (missing := unheld(now["sentence"], held(now))):
        out.append(f"what became of it quotes a percentage no row holds: {', '.join(missing)}")
    return out


def link_reasons(links):
    """`links` only group records; one that cannot be read would cost every other subject of the page."""
    if not isinstance(links, dict):
        return ["no links"]
    text = lambda v: v is None or isinstance(v, str)  # noqa: E731
    contains = links.get("contains")
    listed = contains is None or isinstance(contains, (list, tuple)) and all(isinstance(c, str) for c in contains)
    if not text(links.get("instrument")) or not text(links.get("release_id")) \
            or isinstance(links.get("sign"), bool) or links.get("sign") not in (None, -1, 0, 1) or not listed:
        return ["the links cannot be read"]
    return []


def validate(record, clock):
    """Every reason not to print this record on an edition of this clock; an empty list means it may be printed."""
    if not isinstance(record, dict):
        return ["the record is not an object"]
    clock = clock if isinstance(clock, datetime) else timestamp(clock)
    if record.get("schema") != SCHEMA:
        return [f"schema is not {SCHEMA}"]
    if not isinstance(record.get("key"), str) or not KEY.fullmatch(record["key"]):
        return ["the key is not a plain name"]
    status = record.get("status")
    if not isinstance(status, str) or status not in STATUSES:
        return ["an unknown status"]
    if status in ("none", "unavailable"):
        return []
    out = []
    if not isinstance(record.get("rule"), str) or not record["rule"].strip():
        out.append("no rule is named: a direction decides by its own accepted rule")
    if record.get("bar") not in BARS:
        out.append("an unknown bar")
    if record.get("kind") not in KINDS:
        out.append("an unknown kind")
    as_of = moment(record.get("as_of"))
    if as_of is None:
        out.append("no clock, or one without a zone")
    elif as_of > clock:
        out.append("its clock is after the edition's")
    elif record.get("kind") == "intraday" and as_of.astimezone(ET).date() != clock.astimezone(ET).date():
        out.append("its clock is another day's")
    source = record.get("source")
    if not isinstance(source, dict) or source.get("rights") != "cleared":
        out.append("rights are not cleared")
    for field, most in LENGTHS.items():
        text = record.get(field)
        if not isinstance(text, str) or not text.strip() or len(text) > most:
            out.append(f"{field} is missing or longer than {most} characters")
    if reason := baseline_reason(record.get("baseline"), (as_of or clock).astimezone(ET).date()):
        out.append(reason)
    basis = record.get("basis")
    if not isinstance(basis, dict) or basis.get("figures") != "measured" \
            or basis.get("sentence") not in (*BASES, "both"):
        out.append("its basis is not stated, or its chart is an estimate")
    out += link_reasons(record.get("links"))
    for name in ("detail", "library"):
        link = record.get(name)
        if link is not None and (not isinstance(link, dict) or (link.get("exists") is True and not (
                isinstance(link.get("slug"), str) and SLUG.fullmatch(link["slug"])))):
            out.append(f"the {name} link has no plain slug")
    if status == "qualified" or record.get("figure") is not None:
        out += figure_reasons(record.get("figure"), clock)
    if record.get("second_figure") is not None:
        out += figure_reasons(record["second_figure"], clock)
    if record.get("estimate") is not None:
        guess = record["estimate"]
        if not isinstance(guess, dict) or not isinstance(guess.get("rows"), list) or not guess.get("note"):
            out.append("the estimate does not say how it was made")
        else:
            out += [r for row in guess["rows"] for r in row_reasons(row, clock, "signed_rows", estimates=True)]
            out += ["a measured figure among estimates" for row in guess["rows"] if isinstance(row, dict)
                    and row.get("basis") != "estimated"][:1]
    if record.get("followed") is not None:
        out += followed_reasons(record["followed"], clock)
    out += [f"it says “{word}”" for word in words_in(record)]
    if not out:
        drawn = [record.get(k) for k in ("figure", "second_figure")]
        known = [v for figure in drawn for v in held(figure)]
        if missing := [q for k in ("title", "sentence") for q in unheld(record[k], known)]:
            out.append(f"it quotes a percentage no row holds: {', '.join(missing)}")
        if record["kind"] == "intraday" and any(moment(r["at"]) > as_of for f in drawn if f for r in f["rows"]):
            out.append("its clock is before its figures’ own")
    return list(dict.fromkeys(out + prices(record, counts=record.get("kind") == "release")))


# --- 2. One figure for one instrument on one page --------------------------------------------------------------------

SYMBOLS = {name: symbol for symbol, name in NAMES.items()}


def spoken(rows, start):
    """A text alternative written from the rows themselves."""
    return f"{start}: " + "; ".join(
        f"{r['label']} " + (f"{'up' if r['value'] > 0 else 'down'} {abs(r['value']):.2f} percent" if r["value"]
                            else "unchanged") for r in rows) + "."


def page_prints(packet):
    """`{symbol: {value, at}}`: the figures an edition's own packet puts on its page."""
    return {row["topic"]: dict(value=row["value"], at=row["observed_at"])
            for row in (packet or {}).get("observations") or ()
            if row.get("id") == f"{row.get('topic')}-intraday" and row.get("status") in USABLE
            and finite(row.get("value"))}


def beside(rows, prints, *, value="value", at="at"):
    """Each figure of these rows for which the page prints another one: the page's figure and both clocks."""
    out = []
    for row in rows:
        symbol = row.get("symbol") or SYMBOLS.get(row.get("label"))
        own = (prints or {}).get(symbol) if symbol else None
        if row.get("unit", "%") != "%" or row.get("horizon") not in ("today", "since_read"):
            continue
        if not isinstance(own, dict) or not finite(own.get("value")) or moment(own.get("at")) is None:
            continue
        theirs, ours = round(own["value"], 2), round(row[value], 2)
        if theirs != ours:
            out.append(dict(symbol=symbol, label=row["label"], value=theirs, at=own["at"], ours=ours, read=row[at],
                            opposed=theirs * ours < 0))
    return out


def close_by(other):
    room = SAME_POINTS if other["symbol"] == "SPY" else max(SAME_POINTS, SAME_SHARE * abs(other["ours"]))
    minutes = abs((moment(other["at"]) - moment(other["read"])).total_seconds()) / 60
    return minutes <= SAME_MINUTES and round(abs(other["value"] - other["ours"]), 4) <= room


def quotes(record, others):
    said = " ".join(str(record.get(k)) for k in ("title", "sentence", "limit"))
    return any(says(said, abs(o["ours"])) for o in others)


def beneath_again(record, others):
    """`beneath`'s own sentence, written by its own words from the page's print, or None when it cannot be: another
    kind of sentence, or an estimate that would no longer be true beside the new figure."""
    guess, fresh = record.get("estimate") or {}, {o["symbol"]: o["value"] for o in others}
    if guess.get("sentence") and "SPY" in fresh:
        pull = abs(sum(r["value"] for r in guess["rows"]))
        if ("the whole" in guess["sentence"]) != (pull > abs(fresh["SPY"])):
            return None
    if not quotes(record, others):
        return record
    part = (record.get("parts") or [{}])[0]
    then = {r["symbol"]: dict(change_pct=r["value"]) for r in part.get("rows") or ()}
    if part.get("key") != "beneath" or beneath_words(dict(rows=then), part)[0] != record["sentence"]:
        return None
    sentence, limit = beneath_words(dict(rows={s: dict(change_pct=fresh.get(s, r["change_pct"]))
                                               for s, r in then.items()}), part)
    return dict(record, sentence=sentence, limit=limit)


# A direction that quotes a figure writes its sentence again itself, here; one without an entry never has it rewritten.
WRITERS = {"beneath": beneath_again}


def written_again(record, others, clock):
    """The record with the page's own prints in place of its own, or None when it must keep its own clock."""
    figure = record.get("figure") or {}
    if figure.get("type") != "signed_rows" or not all(close_by(o) for o in others):
        return None
    write = WRITERS.get(record["key"], lambda r, o: None if quotes(r, o) else r)
    new = write(record, others)
    if new is None:
        return None
    new, fresh = copy.deepcopy(new), {o["symbol"]: o for o in others}
    for row in new["figure"]["rows"]:
        if own := fresh.get(row.get("symbol") or SYMBOLS.get(row["label"])):
            row.update(value=own["value"], at=own["at"])
    new["figure"]["alt"] = spoken(new["figure"]["rows"], "Today, from the previous close")
    new["as_of"] = max((r["at"] for r in new["figure"]["rows"]), key=moment)
    new["reread"] = sorted(fresh)
    new.pop("parts", None)  # the direction's own workings, still at the old reading
    return new if not validate(new, clock) else None


def fit(record, prints, clock, opened=None):
    """`(record, reason to refuse it)`, so that no page holds two figures for one instrument without saying why.
    Never a second test of the direction's rule.

    - the page's print agrees in sign and is close: the direction's sentence and figure are written from that print;
    - otherwise the record is shown whole at its own clock, and `beside` keeps what the page prints, to be named there;
    - the page's print is on the other side of zero: the record is refused, as a block and as a line."""
    if record.get("followed"):  # the opening figures are meant to differ; the later ones are not
        others = main = beside(record["followed"]["rows"], prints, value="now", at="now_at")
        record = dict(record, opened=beside(record["followed"]["rows"], opened, value="then", at="then_at"))
    else:
        found = [(figure["type"], row, second) for second, figure in enumerate(
            (record.get("figure"), record.get("second_figure"))) if figure and figure["type"] != "order"
            for row in figure["rows"]]
        others = beside([row for _, row, _ in found], prints)
        # in a strip only the row it points at is the subject; the others stand beside it
        main = beside([row for type_, row, _ in found if type_ != "strip" or row.get("lead")], prints)
        second = beside([row for _, row, after in found if after], prints)
        if others and not second and not any(o["opposed"] for o in main) \
                and (new := written_again(record, others, clock)):
            return new, None
    if wrong := [o["symbol"] for o in main if o["opposed"]]:
        return record, f"the page's own {wrong[0]} print is on the other side of zero"
    return (dict(record, beside=others) if others else record), None


# --- 3. The selector -------------------------------------------------------------------------------------------------

def place(record):
    return (ORDER.index(record["key"]) if record["key"] in ORDER else len(ORDER), record["key"])


def connected(one, two, histories, on):
    """Why two records are one story, in words a reader may see, or None. It says how they are grouped, not a cause."""
    a, b = one["links"], two["links"]
    if one["key"] in (b.get("contains") or ()) or two["key"] in (a.get("contains") or ()):
        return "one is part of the other"
    if a.get("release_id") and a["release_id"] == b.get("release_id") and {one["key"], two["key"]} <= SAME_REPORT:
        return "the moves came after the same report"
    x, y = (histories or {}).get(a.get("instrument")), (histories or {}).get(b.get("instrument"))
    if x and y and a.get("instrument") != b.get("instrument") and a.get("sign") and b.get("sign"):
        try:
            tie = correlation(x, y, on)  # the 60 sessions before today, None when too few are held
        except (AttributeError, KeyError, TypeError, ValueError):  # histories that cannot be read make no tie
            tie = None
        if tie is not None and abs(tie) >= LINKED and (tie > 0) == (a["sign"] * b["sign"] > 0):
            return "the two usually move together"
    return None


def grouped(records, histories, on):
    groups = [dict(records=[r], why=[]) for r in sorted(records, key=place)]
    for i, one in enumerate(sorted(records, key=place)):
        for two in sorted(records, key=place)[i + 1:]:
            reason = connected(one, two, histories, on)
            home, other = (next(g for g in groups if any(r is x for r in g["records"])) for x in (one, two))
            if reason and home is not other:
                home["records"] = sorted(home["records"] + other["records"], key=place)
                groups = [g for g in groups if g is not other]
                home["why"] = list(dict.fromkeys(home["why"] + other["why"] + [reason]))
    return groups


def named(record, headline):
    words = NAMED.get(record["key"])
    return bool(words and re.search(rf"\b(?:{words})\b", headline or "", re.I))


def clock_reasons(record):
    """For the private record: what the page's own prints made of this one."""
    if record.get("reread"):
        return [f"written from the page's own print: {', '.join(record['reread'])}"]
    if record.get("beside"):
        return [f"on its own clock beside the page's print: {', '.join(o['symbol'] for o in record['beside'])}"]
    return []


def select(records, *, clock, headline="", histories=None, prints=None, opened=None):
    """`{blocks, lines, followed, why}` for one edition. Never raises for a bad record, and never qualifies one.

    `clock`     the edition's own clock; anything later than it is refused
    `headline`  the edition's headline: a subject it names cannot take a block by itself
    `histories` `{symbol: {date: percent}}` of completed daily moves, for "usually move together"; absent, that link is
                never made
    `prints`    `page_prints` of the edition's packet: one instrument prints one figure on one page, or the block says
                when each was read (`fit`)
    `opened`    on a later page, `page_prints` of its session's opening edition, whose figures it may repeat"""
    clock = clock if isinstance(clock, datetime) else timestamp(clock)
    why, offered, lines, followed, seen = [], [], [], [], set()
    for given in records or ():
        key, note = None, dict(key=None, rule=None)
        try:
            if isinstance(given, dict):
                key = given.get("key")
                note.update({k: v if isinstance(v := given.get(k), str) else None for k in note})
            reasons = validate(given, clock)
            if not reasons and key in seen:
                reasons = ["a second record of the same subject"]
            idle = not reasons and given["status"] in ("none", "unavailable")
            record, reason = (given, None) if reasons or idle else fit(given, prints, clock, opened)
            reasons = reasons + ([reason] if reason else [])
            if not reasons and not idle:  # drawn once by itself, so that nothing it holds can fail the page later
                views = ([followed_view] if record.get("followed") else [line_view] if record["status"] == "line" else
                         [line_view, lambda r: block_view(dict(records=[r], why=[]), {})])
                for view in views:
                    view(record)
        except Exception as exc:  # noqa: BLE001 - one unreadable record is one absent subject, never a lost page
            reasons, record, idle = [f"unreadable ({type(exc).__name__})"], given, False
        if reasons or idle:
            why.append(dict(note, outcome="refused" if reasons else "nothing", reasons=reasons or [given["status"]]))
            continue
        seen.add(key)
        if record.get("followed"):
            followed.append(record)
            why.append(dict(note, outcome="followed", reasons=[record["followed"]["state"], *clock_reasons(record)]))
        elif record["status"] == "line":
            lines.append(record)
            why.append(dict(note, outcome="line", reasons=clock_reasons(record)))
        else:
            offered.append(record)
    groups = grouped(offered, histories, clock.astimezone(ET).date().isoformat())
    may = [g for g in groups if any(not named(r, headline) for r in g["records"])]
    high = [g for g in may if any(r["bar"] == "higher" and not named(r, headline) for r in g["records"])]
    blocks = high or may[:1]
    if len(blocks) > 1:  # an exceptional session: today's moves first, then the dated figures
        blocks.sort(key=lambda g: not any(r["kind"] == "intraday" for r in g["records"]))
    for group in groups:
        drawn = any(group is g for g in blocks)
        spared = "the headline already names it" if group not in may else "an ordinary day draws one subject"
        for record in group["records"]:
            why.append(dict(key=record["key"], rule=record["rule"], outcome="block" if drawn else "line",
                            reasons=[*(group["why"] if drawn else [spared]), *clock_reasons(record)]))
        if not drawn:
            lines += group["records"]
    return dict(blocks=blocks, lines=sorted(lines, key=place), followed=followed, why=why)


# --- 4. From a direction's own answer --------------------------------------------------------------------------------

def from_beneath(answer):
    """`beneath.desk`'s answer as records: the opening ones, or on a later page each with what became of it. The desk's
    count of about 500 stocks, where the record holds one, becomes its second figure."""
    if not answer:
        return []
    out = [dict(item["record"], followed=item["now"]) for item in answer.get("followed") or ()]
    for record in answer.get("records") or ():
        count = record.get("count")
        if count:
            up, n = round(count["up_pct"]), count["n"]
            record = dict(record, second_figure=dict(
                type="split", alt=f"{up} percent of {n} stocks were up and {100 - up} percent were not.",
                rows=[dict(label="Stocks up", value=up, n=n, unit="%", at=count["at"], horizon="today",
                           basis="measured")]))
        out.append(record)
    return out


# --- 5. The view a template draws ------------------------------------------------------------------------------------

def vancouver(at):
    from .render import PACIFIC  # render draws the page and may import this module
    return moment(at).astimezone(PACIFIC)


def hour(at):
    return vancouver(at).strftime("%-I:%M %p")


def since(baseline, at):
    """"from Thursday’s close", from a baseline such as "2026-12-10 close"."""
    base = day((baseline or "")[:10])
    if base is None:
        return "from the previous close"
    near = 0 < (moment(at).astimezone(ET).date() - base).days < 7
    return f"from {base.strftime('%A' if near else '%b %-d')}’s close"


def horizon_view(rows, baseline=None):
    """The name of what was measured, in words, and the small drawing beside it (hidden from a screen reader)."""
    first, last = rows[0], max(rows, key=lambda r: moment(r["at"]))
    kind = first["horizon"]
    if kind == "today":
        return dict(kind="day", words="Today", rest=f"{since(baseline, last['at'])} to {hour(last['at'])}")
    if kind == "since_read":
        return dict(kind="read", words=span(first["at"], first.get("now_at") or last["at"]), rest="")
    if kind == "sessions":
        return dict(kind="long", words=f"{first['n']} sessions", rest=f"to {hour(last['at'])}")
    if kind == "average_50":
        return dict(kind="avg", words="50-day average", rest="distance from the average of the last 50 closes")
    return dict(kind="dated", words=dated(max(r["on"] for r in rows)),
                rest="official daily figure · not today’s trading")


def span(start, end):
    a, b = hour(start), hour(end)
    return f"{a[:-3] if a[-2:] == b[-2:] else a} to {b}"


def display(value, unit, digits=2):
    digits = 0 if unit == "bp" else digits
    return signed(round(value, digits), digits) + UNITS[unit]


def bars(rows):
    """Rows on one scale with a common zero, as percentages of the track."""
    low, high = min(0, *(r["value"] for r in rows)), max(0, *(r["value"] for r in rows))
    room = (high - low) or 1.0
    low, high = low - 0.02 * room if low else low, high + 0.02 * room if high else high
    at = lambda v: (v - low) / ((high - low) or 1.0) * 100  # noqa: E731
    return at(0), [dict(start=min(at(0), at(r["value"])), length=abs(at(r["value"]) - at(0)), below=r["value"] < 0,
                        tone="positive" if r["value"] > 0 else "negative" if r["value"] < 0 else "neutral",
                        display=display(r["value"], r["unit"]), label=r["label"], note=r.get("note") or "",
                        estimated=r["basis"] == "estimated") for r in rows]


def figure_view(figure, ident, baseline=None):
    rows, type_ = figure["rows"], figure["type"]
    view = dict(type=type_, alt=figure["alt"], horizon=horizon_view(rows, baseline) if type_ != "order" else None)
    if type_ == "signed_rows":
        clocks = {hour(r["at"]) for r in rows}
        if len(clocks) > 1:  # each row then carries its own clock under its name
            view["horizon"]["rest"] = since(baseline, rows[0]["at"])
            rows = [dict(r, note=" · ".join(filter(None, (hour(r["at"]), r.get("note"))))) for r in rows]
        view["zero"], view["rows"] = bars(rows)
    elif type_ == "split":
        up = round(rows[0]["value"])
        view.update(up=up, down=100 - up, n=rows[0]["n"], noun=rows[0].get("noun") or "stocks",
                    words=rows[0].get("words") or ["up", "not up"])
    elif type_ in ("strip", "steps"):
        view["svg"] = Markup(figures.both(type_, dict(figure, title=view["horizon"]["words"]), ident))  # noqa: S704
    elif type_ == "order":
        view["moments"] = moments(rows, rows[-1]["at"])
    return view


def moments(rows, on):
    """Clocks in order; a moment of another day carries its weekday."""
    today = vancouver(on).date()
    return [dict(when=("" if vancouver(r["at"]).date() == today else vancouver(r["at"]).strftime("%a "))
                 + ("noon" if (vancouver(r["at"]).hour, vancouver(r["at"]).minute) == (12, 0) else hour(r["at"])),
                 datetime=vancouver(r["at"]).strftime("%Y-%m-%d"), text=r["text"], drawn=r.get("drawn", False))
            for r in rows]


def called(row):
    return f"the {row['label']}" if row["label"].endswith("fund") else row["label"]


def clocks_words(record):
    """Why this subject and the rest of the page show two figures for one instrument, in words, or None."""
    others, first = record.get("beside") or [], record.get("opened") or []
    then = [f"The opening edition’s own figure for {called(o)} was {display(o['value'], '%')}, read at "
            f"{hour(o['at'])}; here it is {display(o['ours'], '%')}, read at {hour(o['read'])}." for o in first]
    if not others:
        return " ".join(then) or None
    out, same = [f"Read at {hour(others[0]['read'])}."], hour(others[0]["read"])
    if len(others) > 2:
        last, away = hour(max((o["at"] for o in others), key=moment)), max(abs(o["value"] - o["ours"]) for o in others)
        return (f"{out[0]} This page’s other figures for {len(others)} of these funds were read at {last} and stand up "
                f"to {away:.2f} points away.")
    for o in others:
        when = f"was read at {hour(o['at'])}" if hour(o["at"]) != same else f"is another reading at {same}"
        out.append(f"This page’s other figure for {called(o)}, {display(o['value'], '%')}, {when}.")
    return " ".join(out + then)


def tag(basis):
    return {"estimated": "Our estimate", "both": "Includes our estimate"}.get(basis)


def links_view(record, hrefs):
    """Only what exists when the page is built, and only where the page says it lives."""
    out = []
    for kind, words in (("detail", "Look closer"), ("library", "How it works")):
        link = record.get(kind) or {}
        href = (hrefs.get(kind) or {}).get(link.get("slug"))
        if link.get("exists") is True and href:
            out.append(dict(lead=words, text=link.get("title") or record["title"], href=href))
    return out


def merged(figures_):
    """Connected records measured from the same close to the same minute are one chart, not two."""
    out = []
    for fig in figures_:
        held = next((o for o in out if o["type"] == fig["type"] == "signed_rows" and o["horizon"] == fig["horizon"]
                     and {r["unit"] for r in o["rows"]} == {r["unit"] for r in fig["rows"]}
                     and not any(a["label"] == b["label"] and a["value"] != b["value"]
                                 for a in o["rows"] for b in fig["rows"])), None)
        if held:
            known = {r["label"] for r in held["rows"]}
            held["rows"] = held["rows"] + [r for r in fig["rows"] if r["label"] not in known]
        else:
            out.append(dict(fig, horizon=fig["horizon"]) if "horizon" in fig else fig)
    return out


def block_view(group, hrefs):
    records = group["records"]
    lead = records[0]
    # In a connected story the chart comes first and the sentence is the chart's own; the moments follow in order.
    told = next((r for r in records if r["kind"] == "intraday" and r["figure"]["type"] != "order"),
                next((r for r in records if r["figure"]["type"] != "order"), lead))
    charts, timeline = [], []
    for record in sorted(records, key=lambda r: r is not told):
        for figure in filter(None, (record["figure"], record.get("second_figure"))):
            if figure["type"] == "order":
                timeline += figure["rows"]
            else:
                charts.append(dict(figure, baseline=record["baseline"],
                                   horizon=(horizon_view(figure["rows"], record["baseline"]))))
        if len(records) > 1 and record is not told and record["figure"]["type"] != "order":
            timeline.append(dict(at=record["as_of"], text=record["sentence"]))
    joined = merged(charts)
    views = []
    for i, fig in enumerate(joined):
        alt = fig["alt"] if any(fig["rows"] is c["rows"] for c in charts) else spoken(fig["rows"], "Today")
        views.append(figure_view(dict(fig, alt=alt), f"s-{lead['key']}-{i}", fig["baseline"]))
        if i and views[-1]["horizon"] == views[0]["horizon"]:
            views[-1]["horizon"] = None  # the head of the first figure already says it
    if timeline and told["figure"]["type"] != "order":
        timeline.append(dict(at=told["as_of"], text="The moves drawn above.", drawn=True))
    timeline = moments(sorted(timeline, key=lambda r: moment(r["at"])), told["as_of"]) if timeline else []
    guess = told.get("estimate") if told["basis"]["sentence"] == "measured" else None
    return dict(id=f"subject-{lead['key']}", title=lead["title"], sentence=told["sentence"],
                tag=tag(told["basis"]["sentence"]), figures=views, order=timeline,
                estimate=(guess or {}).get("sentence"),
                clocks=" ".join(dict.fromkeys(filter(None, map(clocks_words, records)))) or None,
                connected=group["why"][0] if len(records) > 1 and group["why"] else None, limit=told["limit"],
                links=[link for r in records for link in links_view(r, hrefs)][:2])


COUNT = {2: "Two", 3: "Three", 4: "Four", 5: "Five", 6: "Six"}


def followed_view(record):
    now = record["followed"]
    first = now["rows"][0]
    latest = max((r["now_at"] for r in now["rows"]), key=moment)
    return dict(title=record["title"], sentence=now["sentence"], turned=now["state"] in ("turned", "reversed"),
                state=now["state"], words=span(first["then_at"], latest), clocks=clocks_words(record),
                rows=[dict(label=r["label"], then=display(r["then"], r.get("unit", "%")),
                           now=display(r["now"], r.get("unit", "%")),
                           tone="positive" if r["now"] > 0 else "negative" if r["now"] < 0 else "neutral")
                      for r in now["rows"]])


def line_view(record):
    """The shape of a row of `amon_composition.standouts`, which keeps its own limit of three."""
    return dict(group=record["title"], key=f"subject-{record['key']}", text=record["sentence"],
                detail=" ".join(filter(None, (record["limit"], clocks_words(record)))), when=hour(record["as_of"]))


def compose(selection, *, clock, hrefs=None):
    """What `_amon_subjects.html.j2` draws, or None: no rule met means no block, no heading and no sentence saying so.
    `hrefs`: `{"detail": {slug: href}, "library": {slug: href}}`, the pages that exist when this one is built."""
    if not (selection["blocks"] or selection["lines"] or selection["followed"]):
        return None
    blocks = [block_view(g, hrefs or {}) for g in selection["blocks"]]
    many = len(blocks) > 1
    drawn = [r["key"] for g in selection["blocks"] for r in g["records"]] + [r["key"] for r in selection["followed"]]
    return dict(blocks=blocks, exceptional=many, drawn=sorted(set(drawn)),
                heading=f"{COUNT.get(len(blocks), len(blocks))} separate developments" if many else None,
                lines=[line_view(r) for r in selection["lines"]],
                followed=sorted((followed_view(r) for r in selection["followed"]),
                                key=lambda f: STATES.index(f["state"])))
