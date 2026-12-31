"""Reads a finished page, HTML or Markdown, as a reader does: what it says of one watch, and whether that agrees.

`faults(page, watches)` names every watch with two endings on one page, every watch still running that the page calls
ended, every ended one that it calls running, and every one of which it says that no read judged it although one did.
The page alone gives the statements; `watches` only gives the words by which each watch is known there, the time it runs
to and when a read gave its verdict. `watches_of` takes them from the files kept beside a page and from the reads before
it. `unread` counts the places with a watch's words that this reader does not look at."""

import html
import re
from html.parser import HTMLParser

from market_brief.analysis_depth import VERDICTS
from market_brief.continuity import timestamp
from market_brief.outcomes import words

BLOCK = re.compile(r"watches ended$|watches that have ended$")
# A line of our block with this label gives no result. "True at every price held" is one, though not "met".
OPEN = re.compile(r"^Not decided")
# Words that deny a watch an ending, or say that it is still to come.
DENIED = re.compile(r"unresolved|without a verdict|no verdict|no (?:later )?read|not (?:yet |been )?(?:judged|"
                    r"comparable|assessed|testable)|unjudged|awaiting|pending|still (?:ahead|open|running)|"
                    r"remains? open|not yet|set aside|\bruns? (?:in)?to the", re.I)
ENDED = re.compile(r"\bended\b|\bexpired\b|no (?:later )?read|stands? above|horizons? passed", re.I)
RUNNING = re.compile(r"unresolved|awaiting|pending|still (?:ahead|open|running)|remains? open|not yet|"
                     r"\bruns? (?:in)?to the", re.I)
# "No read judged it", of any time or of the time after its horizon alone.
UNJUDGED = re.compile(r"no (?:later )?read (?:has )?judged (?:it|them)( after)?|without a verdict|no verdict", re.I)
# What follows is a read's word from its own hour, and no statement of the page's.
THEN = re.compile(r"\bour \d{1,2}:\d\d [AP]M read, before the watch ended: ")
INLINE = {"a", "abbr", "b", "em", "i", "small", "span", "strong"}
VOID = {"br", "hr", "img", "input", "link", "meta", "source", "wbr", "col"}


class _Units(HTMLParser):
    """The cards, list items and paragraphs of a page, each with the headings it stands under."""

    def __init__(self):
        super().__init__()
        self.stack, self.units, self.heading, self.eyebrow = [], [], "", ""

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            return
        names = (dict(attrs).get("class") or "").split()
        role = ("skip" if tag in ("script", "style", "svg") or "cite" in names else "h2" if tag == "h2" else
                "eyebrow" if "eyebrow" in names else "summary" if tag == "summary" else
                "card" if tag == "div" and "watch" in names else tag if tag in ("li", "p") else
                "drawer" if "retired" in names else "")
        if tag not in INLINE:
            for node in self.stack:
                node["text"].append(" ")
        self.stack.append(dict(tag=tag, role=role, text=[]))

    def handle_data(self, data):
        if not any(node["role"] == "skip" for node in self.stack):
            for node in self.stack:
                node["text"].append(data)

    def handle_endtag(self, tag):
        if tag in VOID or not any(node["tag"] == tag for node in self.stack):
            return
        while self.stack:
            node = self.stack.pop()  # with it, any element inside that has no end tag of its own
            if node["role"] not in ("", "skip"):
                self._close(node)
            if node["tag"] == tag:
                return

    def _close(self, node):
        text, role = _plain("".join(node["text"])), node["role"]
        if role == "h2":
            self.heading, self.eyebrow = text, ""
        elif role == "eyebrow":
            self.eyebrow = text
        elif role == "summary":
            if self.stack and self.stack[-1]["role"] == "drawer":
                self.stack[-1]["summary"] = text
        elif role in ("card", "li", "p") and text and not any(o["role"] in ("card", "li") for o in self.stack):
            drawer = next((o.get("summary", "") for o in self.stack if o["role"] == "drawer"), "")
            self.units.append(dict(heading=self.heading, over=drawer or self.eyebrow, text=text))


def _plain(text):
    return " ".join(html.unescape(text).split())


def _markdown_units(page):
    units, heading = [], ""
    for line in page.splitlines():
        text = _plain(re.sub(r"\[evidence\]\([^)]*\)", "", re.sub(r"\\(.)", r"\1", line)).replace("**", ""))
        if line.startswith("## "):
            heading = text.removeprefix("## ")
        elif line.startswith("  - ") and units:
            units[-1]["text"] += " " + text
        elif line.startswith("- Earlier watches"):
            over, _, cards = text.partition(": ")
            units.append(dict(heading=heading, over=over, text=cards, several=True))
        elif line.startswith("- "):
            units.append(dict(heading=heading, over="", text=text.removeprefix("- ")))
    return units


def units(page):
    """What a page says, piece by piece: `dict(heading, over, text)`, `over` a drawer's or a group's own line."""
    if "<html" not in page:
        return _markdown_units(page)
    parser = _Units()
    parser.feed(page)
    return parser.units


def _pattern(text):
    """A watch's words as a page shows them: every placeholder stands for the value printed in its place."""
    parts = [re.escape(_plain(part)) for part in re.split(r"\{\{.*?\}\}", text)]
    return re.compile(r"\s?.{0,40}?\s?".join(parts))


def verdicts_of(reads):
    """`{id: [when]}`: the verdicts on earlier watches in the interpretation records `reads`."""
    found = {}
    for read in reads:
        for row in read["narrative"].get("watch_updates") or []:
            if row["assessment"] in VERDICTS:
                found.setdefault(row["carried_id"], []).append(read["origin"]["target_time"])
    return found


def watches_of(evidence, record, reads=()):
    """The watches a page may speak of: `{id: dict(name, tests, ends, over, left, early, verdict, judged)}`, from the
    evidence and the interpretation; `left` are the read's words for one it left unresolved, `early` whether it wrote
    before the horizon and gave no verdict, `verdict` whether it gave one before the horizon, `judged` when a read gave
    one: this page's own or one of the `reads` before it."""
    now = evidence["run"]["target_time"]
    found, kept = {}, (evidence.get("continuity") or {}).get("watch_outcomes") or {}
    prior = (record or {}).get("prior_state") or {}
    known = [*((kept.get("previous") or {}).get("items") or []), *(kept.get("today") or []),
             *(kept.get("pending") or []), *(prior.get("watches") or [] if prior.get("status") == "available" else [])]
    for item in known:
        sides = [item[key]["words"] if isinstance(item.get(key), dict) else words(item, key)
                 for key in ("confirmation", "contradiction")]
        found.setdefault(item["id"], dict(name=_pattern(item["hypothesis"]), tests=[side for side in sides if side],
                                          ends=(item.get("horizon") or {}).get("expires_at")))
    narrative = (record or {}).get("narrative") or {}
    for at, (watch, horizon) in enumerate(zip(narrative.get("watches", []), (record or {}).get("horizons", []),
                                              strict=False)):
        if not any(known["name"].pattern == _pattern(watch["condition"]).pattern for known in found.values()):
            found[f"new-{at}"] = dict(name=_pattern(watch["condition"]), tests=[], ends=horizon.get("expires_at"))
    left = {row["carried_id"]: _pattern(row["reason"]) for row in narrative.get("watch_updates", [])
            if row["assessment"] == "unresolved" and row["reason"].strip()}
    judged, own = verdicts_of(reads), verdicts_of([record] if record else [])
    written = record and record["origin"]["target_time"]
    return {ident: dict(
        watch, over=bool(watch["ends"]) and timestamp(watch["ends"]) <= timestamp(now), left=left.get(ident),
        early=bool(written and watch["ends"]) and ident not in own and timestamp(written) < timestamp(watch["ends"]),
        verdict=bool(written and watch["ends"]) and ident in own and timestamp(written) < timestamp(watch["ends"]),
        judged=sorted([*judged.get(ident, []), *own.get(ident, [])], key=timestamp)) for ident, watch in found.items()}


def statements(page, watches):
    """`{id: [dict(kind, text)]}`: `result` for a line of our block that gives one, `open` for one that does not, and
    `said` for every other place that names the watch, with its group's own line before it."""
    told = {ident: [] for ident in watches}
    for unit in units(page):
        if BLOCK.search(unit["heading"]) and "—" in unit["text"]:
            # After the label, which may hold a quoted word itself: "“Changes it” met".
            quoted = re.findall(r"“(.+?)”(?=[:;.,])", unit["text"].partition("—")[2])
            for ident, watch in watches.items():
                if any(_plain(test) in quoted for test in watch["tests"]):
                    told[ident].append(dict(kind="open" if OPEN.match(unit["text"]) else "result", text=unit["text"]))
            continue
        places = sorted((match.start(), match.end(), ident) for ident, watch in watches.items()
                        for match in [watch["name"].search(unit["text"])] if match)
        for at, (start, end, ident) in enumerate(places):
            text = unit["text"][:start] + " " + unit["text"][end:]  # without the watch's own question
            if unit.get("several"):
                text = unit["text"][end:places[at + 1][0] if at + 1 < len(places) else None]
            for test in watches[ident]["tests"]:
                text = text.replace(_plain(test), " ")
            told[ident].append(dict(kind="said", text=_plain(f"{unit['over']} | {text}")))
    return told


def _read_judged(text, watch):
    """Whether `text` says that no read judged the watch, at all or after its horizon, although one did."""
    return any(timestamp(at) >= timestamp(watch["ends"]) if claim[1] and watch["ends"] else True
               for claim in UNJUDGED.finditer(text) for at in watch["judged"])


def faults(page, watches):
    """`[(kind, id, words)]`: `two endings` where our block gives a result and another place denies it, or none at all
    stands above; `running` where the horizon is still ahead and a place says that the watch has ended; `not running`
    where it has passed and a place still says, in a read's words from before it or in ours, that the test is to come,
    a verdict's words too unless their hour stands before them;
    `judged` where a place says that no read judged a watch that one did."""
    found = []
    for ident, told in statements(page, watches).items():
        settled = [row for row in told if row["kind"] == "result"]
        for row in told:
            if row["kind"] == "said" and watches[ident]["verdict"]:
                row = dict(row, text=THEN.split(row["text"])[0])
            if row["kind"] == "said" and _read_judged(row["text"], watches[ident]):
                found.append(("judged", ident, row["text"]))
            if row["kind"] != "said":
                if not watches[ident]["over"]:
                    found.append(("running", ident, row["text"]))
            elif settled and (DENIED.search(row["text"]) or (
                    watches[ident]["left"] and watches[ident]["left"].search(row["text"]))):
                found.append(("two endings", ident, f"{settled[0]['text']} || {row['text']}"))
            elif not settled and re.search("stands? above", row["text"]):
                found.append(("two endings", ident, row["text"]))
            elif not settled and watches[ident]["over"] and (watches[ident]["early"] or watches[ident]["verdict"]) and (
                    RUNNING.search(row["text"]) or (
                        watches[ident]["left"] and watches[ident]["left"].search(row["text"]))):
                found.append(("not running", ident, row["text"]))
            elif not watches[ident]["over"] and ENDED.search(row["text"]):
                found.append(("running", ident, row["text"]))
    return found


def unread(page, watches):
    """`{id: n}`: how many places of the visible page hold a watch's own words and are in none of `units`."""
    text = page
    if "<html" in page:
        text = re.sub(r"<(script|style|svg)\b.*?</\1>", " ", page, flags=re.S)
        text = re.sub(r"</?(?:" + "|".join(INLINE) + r")\b[^>]*>", "", text)
        text = re.sub(r"<[^>]+>", " ", text)
    else:
        text = re.sub(r"\\(.)", r"\1", text).replace("**", "")
    whole, seen = _plain(text), " ".join(unit["text"] for unit in units(page))
    counts = {ident: len(watch["name"].findall(whole)) - len(watch["name"].findall(seen))
              for ident, watch in watches.items()}
    return {ident: n for ident, n in counts.items() if n > 0}
