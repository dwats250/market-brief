"""Two checks of the analyst's words at acceptance, each a rule the owner lists in `analyst.repairs` (none is listed).

`stray-text.v1`: words that are not the analysis. On Nov 3, 2026 an accepted take ended "only a morning
squeeze.Hmm.Wait." and stood on seven pages. Of 69 retained answers six ended their take in stray characters: that one,
a doubled full stop, three zero-width spaces and a no-break space. Why the model does this is not known; the archive
keeps the parsed answer, not the raw one.

`release-level.v1`: a revision printed as the month's figure, or the figure printed as a revision. On Dec 4, 2026
"September cut close to flat at -57 thousand" was the revision; the release record beside it says 60 became 3.

Neither ever writes a word. A fault is mended only where removing it leaves whole sentences the analyst wrote: invisible
characters, a second full stop, a missing space between sentences, bare interjections at the end, or a misplaced number
after "cut close to flat at". Self-talk that says something ("Wait, XLP is lower") and a sentence that breaks off ("In
fact it rose, and the") may take back the sentence before them, so they are never cut. What cannot be mended empties a
field that may be empty and otherwise refuses the answer. No second request is made: a paid answer is never asked for
twice. Every change is recorded with the words as returned (`metadata.repairs`, `narrative.returned.json`).

The lists of words are screens drawn up from this autumn's answers and general knowledge, not an understanding of
language: a fluent sentence of self-talk that uses none of them passes.
"""

import json
import re

from .evidence import PLACEHOLDER

STRAY_TEXT = "stray-text.v1"
RELEASE_LEVEL = "release-level.v1"
RULES = (STRAY_TEXT, RELEASE_LEVEL)
STRAY_REASON = "stray text in the analysis"
LEVEL_REASON = "a revision and a level are confused"
PROSE = frozenset(("title", "text", "limitation", "uncertainty", "alternative", "condition", "confirmation",
                   "contradiction", "statement", "reason", "why", "favored_by", "note"))

INVISIBLE = re.compile("[\u00ad\u200b-\u200f\u202a-\u202e\u2060-\u2064\ufeff]")
SPACES = re.compile(r"[ \t\r\n\u00a0\u2000-\u200a\u202f]+")
DOUBLED = re.compile(r"(?<!\.)\.\.(?!\.)")
# "squeeze.Hmm", "rose.Silver", "{{GLD-daily}}.Silver"; not "U.S." or "Amazon.com".
JOINED = re.compile(r"(?:(?<=[a-z]{2})|(?<=[)}%]))([.!?])(?=[A-Z])")
PIECE = re.compile(r"(?<=[.!?])\s+(?=[A-Z{\"\u201c])")
# Nothing but an interjection: it can be cut without losing or reversing a claim.
BARE = re.compile(r"(?:(?:hmm+|hm|uh+|um+|oops|wait|hold on|ok(?:ay)?|done|sorry)[\s,]*)+[.!?\u2026]*", re.I)
SELF_TALK = re.compile(
    r"^(?:hmm+|hm|uh+|um+|oops|hold on|scratch that|never ?mind|sorry|note to self|final answer|to-?do)\b"
    r"|^(?:wait|ok(?:ay)?|actually|done)\s*(?:[,.!\u2026\u2014]|$)"
    r"|^(?:let me|let['\u2019]s|we (?:need to|should|must) (?:check|fix|rewrite|write|cite|avoid|keep))\b"
    r"|^(?:revised|correction|rewrite|draft|version \w+):"
    r"|\bI (?:think|need|should|will|must|am|have|was|can|cannot|meant|see|would|could|don['\u2019]t|cite|used?)\b"
    r"|\bI['\u2019](?:ll|m|ve|d)\b", re.I)
MACHINE = re.compile(
    r"`|\*\*|</?[A-Za-z][^>]*>|\\[nu]|&(?:[a-z]+|#\d+);|\b[a-z]+(?:_[a-z0-9]+)+\b|\b(?:cmp|rel|watch)-[a-z0-9]+-"
    r"|\b(?:JSON|(?:word|character) (?:count|limit)|system prompt|output schema|placeholder)\b")
FOREIGN = re.compile("[^\u0000-\u024f\u2010-\u2027\u2030-\u205e\u20ac\u2190-\u21ff\u2200-\u22ff\u25a0-\u25ff]")
# A preposition may end a sentence ("no entry to compare with."); it may not end a text that has no full stop.
DANGLING = re.compile(r"\b(?:and|or|but|nor|the|a|an|while|because|than|its|their|whose)\s*\.?$"
                      r"|(?:\b(?:of|with|from|into|as)|[,:(])$", re.I)


def _tidy(text):
    """`text` without the characters nobody sees and with whole sentences apart."""
    text = SPACES.sub(" ", INVISIBLE.sub("", text)).strip()
    return JOINED.sub(r"\1 ", DOUBLED.sub(".", text))


def _stray(piece, idents):
    plain = PLACEHOLDER.sub("", piece)
    return bool(BARE.fullmatch(piece) or SELF_TALK.search(plain) or MACHINE.search(plain) or FOREIGN.search(plain)
                or any("-" in word and word in idents for word in re.findall(r"[\w:-]*\w", plain)))


def strays(text, idents=()):
    """Whether `text` holds anything that is not the analysis. `idents` are the ids the analyst was given: one of
    them outside its braces is an identifier, not a word."""
    tidy = _tidy(text)
    return tidy != text or any(_stray(piece, idents) for piece in PIECE.split(tidy)) or bool(DANGLING.search(tidy))


def mend(text, idents=()):
    """`text` without its stray parts, or None when only the analyst could put it right."""
    pieces = PIECE.split(_tidy(text))
    # "...squeeze.Wait" too: an interjection without its own full stop. A sentence that breaks off is never cut: "Gold
    # fell with stocks. In fact it rose, and the" takes back what stands before it.
    while len(pieces) > 1 and BARE.fullmatch(pieces[-1]):
        pieces.pop()
    left = " ".join(pieces)
    return None if not left or strays(left, idents) else left


# --- a revision is not a level --------------------------------------------------------------------------------------

_REVISION = re.compile(r"\brevisions?\b[^,;.]{0,25}$"
                       r"|\brevis\w+(?: (?:up|down|higher|lower|by)){0,2}\s*$", re.I)
# "Payrolls fell by" is the month's own move. "Cut by" says which figure it is only by what was cut: an earlier month's
# figure is revised, payrolls that employers cut are not (`_cut_by`).
_BY = re.compile(r"\bby\s*$", re.I)
_REVISED = re.compile(r"\b(?:revis\w+|cut|trimmed|lowered|raised|lifted|reduced|marked (?:down|up))\b", re.I)
_MOVED = re.compile(r"\b(?:f[ae]lls?|dropp?(?:s|ed)?|declined?s?|shr[aiu]nks?|slumped|slid|rose|rises?|grew|jumped|"
                    r"climbed|contracted|lost|shed)(?: by)?\s*$", re.I)
_CLAUSE = re.compile(r",| and | while | but | as | after | with | though | although ")
_ROUNDLY = re.compile(r"(?:\b(?:about|around|roughly|nearly|only|just|some|an?|net|combined|total)\s+)+$", re.I)
_TO_REVISIONS = re.compile(r"^(?: (?:thousand|jobs))* (?:to|in|through) (?:the )?(?:\w+ )?revisions?\b", re.I)
_MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
           "December")
_EARLIER = re.compile(r"\b(?:prior|previous|earlier|preceding|(?:two|both)(?: \w+)? months)\b", re.I)
_JOBS = re.compile(r"\b(?:payrolls?|jobs|employment|headcount|staff|workers|workforce)\b", re.I)
_EMPLOYERS = re.compile(r"\b(?:employers|companies|firms|businesses)\b", re.I)
_LEVEL = re.compile(r"\b(?:to|from)\s*$", re.I)
_LATER = re.compile(r"^(?: (?:thousand|jobs))*(?: (?:combined|downward|upward|net|payroll|two-month))?"
                    r" revisions?\b", re.I)
_OF_LEVEL = re.compile(r"\brevis\w+(?: (?:up|down|higher|lower))? by\s*$|\brevisions? of\s*$"
                       r"|\brevised (?:up|down|higher|lower)\s*$|\b(?:is|are|was|were|been) revised\s*$"
                       r"|\brevisions? (?:took|cut|trimmed|lowered|raised|lifted|added|removed|erased|shaved|"
                       r"subtracted|deducted|knocked|wiped|sliced|stripped)\s*$", re.I)
_CUT = r"\b(?:cut|trimmed|lowered|revised (?:down|lower))\b"
_RAISED = r"\b(?:raised|lifted|revised (?:up|higher))\b"
_UNIT = re.compile(r"(?: (?:thousand|jobs))*(?=[.,;]|$)")


def _quoted(text, rows):
    """Each release figure quoted in `text`: its match, its row, and the clause before and after it."""
    for match in PLACEHOLDER.finditer(text):
        row = rows.get(match[1])
        if isinstance(row, dict) and row.get("frequency") == "release":
            before = re.split(r"[;.]\s", text[:match.start()])[-1]
            yield match, row, before, text[match.end():]


def _cut_by(row, before, after):
    """What "cut by", "lowered by" and the like say of the figure after them: `earlier`, an earlier month's figure was
    changed, which is a revision; `own`, jobs were cut, which is the month's own move; None when neither is said. A
    month is an earlier one unless it is the release's own."""
    clause = _CLAUSE.split(before)[-1]
    if _EMPLOYERS.search(clause):
        return "own"
    own = str(row.get("reference_period") or "")[5:7]
    months = [name for number, name in enumerate(_MONTHS, 1) if f"{number:02d}" != own and re.search(
        rf"\b{name}\b", clause)]
    jobs = _JOBS.search(clause)
    if months or _EARLIER.search(clause) or (jobs and _EARLIER.search(_CLAUSE.split(after)[0])):
        return "earlier"
    return "own" if jobs else None


def _wrong(row, before, after):
    plain = _ROUNDLY.sub("", before)  # "by a combined", "by about"
    clause = _CLAUSE.split(plain)[-1]
    if "revision" not in str(row.get("metric", "")):
        return bool(_OF_LEVEL.search(plain) or _LATER.search(after) or _TO_REVISIONS.search(after) or (
            _BY.search(plain) and _REVISED.search(clause) and _cut_by(row, plain, "") == "earlier"
            and (_EARLIER.search(clause) or not re.search(r"\bpayrolls?\b", clause, re.I))))
    if _TO_REVISIONS.search(after):
        return False
    # "revised down to" states where it ended; the row's value is how far it moved.
    if _LEVEL.search(plain) or _MOVED.search(plain):
        return True
    if _BY.search(plain):
        said = clause + before[len(plain):]
        return not _REVISED.search(clause) or (
            _cut_by(row, plain, after) == "own" and not re.search(r"\brevis|\bcombined\s+$", said, re.I))
    return not (_REVISION.search(plain) or _LATER.search(after) or re.search(r"\brevisions?,\s*$", plain, re.I))


def misplaced(text, rows):
    """The release figures `text` quotes as something they are not. `rows` are the rows by id (`metric`, `value`)."""
    return [match[1] for match, row, before, after in _quoted(text, rows) if _wrong(row, before, after)]


def _without_number(text, rows):
    """`text` with the first misplaced revision dropped where the sentence says the direction and stands without it."""
    for match, row, before, after in _quoted(text, rows):
        if not _wrong(row, before, after):
            continue
        lead, unit = re.search(r"\s(?:at|to|near|around)\s$", before), _UNIT.match(after)
        turned = _CUT if (row.get("value") or 0) < 0 else _RAISED
        clause = before[:lead.start()] if lead else ""
        if "revision" in str(row.get("metric")) and lead and unit and re.search(turned, clause.split(",")[-1], re.I):
            return text[:match.start() - len(lead[0])] + after[unit.end():]
        return None
    return None


# --- the answer as a whole ------------------------------------------------------------------------------------------

def _texts(node, path=""):
    """`(path, record, key)` of every sentence field, in the answer's own order; anything malformed is passed over."""
    if isinstance(node, dict):
        for key, value in node.items():
            here = f"{path}.{key}" if path else str(key)
            if key in PROSE and isinstance(value, str):
                yield here, node, key
            else:
                yield from _texts(value, here)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _texts(value, f"{path}[{index}]")


def _may_be_empty(path):
    key = path.rsplit(".", 1)[-1]
    return key in ("uncertainty", "alternative") or (key == "reason" and path.startswith("relationships["))


def problem(narrative, rows, rules):
    """The first fault left in an answer, as the validator's message (our words and the place, nothing quoted)."""
    for path, record, key in _texts(narrative):
        if STRAY_TEXT in rules and strays(record[key], rows):
            return f"{STRAY_REASON} at {path}"
        if RELEASE_LEVEL in rules and misplaced(record[key], rows):
            return f"{LEVEL_REASON} at {path}"
    return None


def check(narrative, rows, rules):
    """Refuse an answer that still holds a fault of a listed rule. Both reasons are in `REJECTION_REASONS`."""
    fault = problem(narrative, rows, rules)
    if fault:
        raise ValueError(fault)


def repair(narrative, rows, rules):
    """A mended copy and one record per change, or the answer itself and none. What is left is for `problem`."""
    if not any(rule in rules for rule in RULES):
        return narrative, []
    mended, repairs = json.loads(json.dumps(narrative)), []

    def change(rule, path, record, key, to):
        repairs.append({"rule": rule, "path": path, "from": record[key], "to": to})
        record[key] = to
    for path, record, key in list(_texts(mended)):
        if STRAY_TEXT in rules and strays(record[key], rows):
            to = mend(record[key], rows)
            if to is None and _may_be_empty(path):
                to = ""
            if to is not None:
                change(STRAY_TEXT, path, record, key, to)
        if RELEASE_LEVEL in rules and misplaced(record[key], rows):
            to = _without_number(record[key], rows)
            if to is not None and not misplaced(to, rows):
                change(RELEASE_LEVEL, path, record, key, to)
    return (mended, repairs) if repairs else (narrative, [])


def restore(narrative, change):
    """Put one recorded change back, in place (`synthesize.as_returned`)."""
    *steps, key = re.findall(r"\w+", change["path"])
    for step in steps:
        narrative = narrative[int(step) if isinstance(narrative, list) else step]
    narrative[key] = change["from"]
