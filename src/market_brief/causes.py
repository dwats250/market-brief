"""Causes that nothing collected can show, and what the analyst is told about them.

Most analyses explain a move by who was positioned how: short covering, a squeeze, a crowded trade, forced selling,
hedging. The Brief collects prices, official rates and releases. No row says who held, borrowed or hedged anything, or
where money went, so such a sentence is a guess in the voice of a finding. The same holds for fund flows, for selling
put down to the calendar, for haven demand, and for how much of an index's move one company explains.

Two switches, both off:

- `cause_discipline` (analysis) edits the system prompt in place (`PATCHES`): what may not be stated, and how to leave
  such a cause open honestly, in `alternative`, as unmeasured and with the print that would count against it. The user
  message, the contract and the number of requests do not change. What the edit does to answers is not known: that needs
  a paid evaluation, which is the owner's to approve.
- `cause_notes` keeps with the run (`metadata.causes`) every such claim in an accepted answer. It never changes the
  answer, its acceptance or a page.

A claim is read in one of four ways. `asserted`: said as what happened, or built into a noun ("rotation out of crowded
defensives"). `leaning`: the analyst's conclusion in softer dress ("looks like", "reads as", "fits"). `possible`: named
as open ("could", "if", the rival read, or the `alternative` field, which the page prints after "Could also be").
`denied`: said not to be so. The first two are what the requirement forbids; a possibility or a denial is not a fault.

It is a list of words and their neighbours, not an understanding. A paraphrase ("weak hands gave up") passes, and a
word used in another sense may be taken. A named pull without a size ("Nvidia drags tech lower") is not noted: when both
fell it is true in sign. A claim whose own citations hold a row of the kind in `SUPPORT` is not noted either; no such
row is collected today.
"""

import re

from .language import _texts

STANCES = ("asserted", "leaning", "possible", "denied")
FAULTS = STANCES[:2]
_INDEX = (r"(?:index|indexes|tape|bounce|rebound|rally|drag|drop|decline|weakness|move|tech|nasdaq(?:-100)?|QQQ|SPY|"
          r"XLK|XLC)")
_WHO = (r"(?:[A-Z]{3,5}|Nvidia|Microsoft|Apple|Amazon|Meta|names|mega-caps?|heavyweights|semis|chips)"
        r"(?:['\u2019]s)?")
_PRICE = r"(?:rall(?:y|ies)|gains?|pops?|jumps?|moves?|bounces?|surges?|loss(?:es)?|leads?|drops?|slides?)"
KINDS = {
    "positions": re.compile(
        r"\b(?:short[- ]cover\w*|(?:short |tech |morning |relief )?squeez\w+|crowd(?:ed|ing)|"
        r"position(?:ing)?[- ](?:driven|cleanup|clean-up|unwinds?|liquidation)|positioning|de-?risk\w*|"
        r"risk[- ]reduction|de-?gross\w*|de-?lever\w*|liquidat\w+|"
        r"profit[- ]taking|forced (?:selling|sellers?|buying)|capitulat\w+|margin calls?|stop-?outs?|hedg(?:e|es|ing)\b"
        r"(?: demand| bid)?|gamma|dealers?|(?:over|under)(?:owned|weight)|"
        rf"unw(?:ind|inds|inding|ound)\b(?! (?:of )?(?:\S+ ){{0,3}}{_PRICE}\b))", re.I),
    "flows": re.compile(
        r"\b(?:(?<!cash )(?:in|out)?flows?\b|money (?:is |has |was )?(?:mov|rotat|leav|go|flow|com|shift)\w+|"
        r"(?:mov|rotat|shift|pull)\w+ money|(?:funded|paid for \w+) (?:by|with)|(?:being )?sold to fund|"
        r"(?:equity )?(?:buyers|sellers|investors|traders) (?:are (?!done\b)|is|lean\w*|favou?r\w*|prefer\w*|chas\w+))",
        re.I),
    "calendar": re.compile(
        r"\b(?:rebalanc\w+|window[- ]dressing|tax[- ]loss|(?:option|options|triple|quadruple)[- ](?:expir\w+|witching)|"
        r"seasonal\w*|santa|holiday[- ]thin\w*)", re.I),
    "haven": re.compile(
        r"\b(?:havens?[- ](?:bids?|demand|buying|flows?|trades?|assets?)|"
        r"(?:act|acts|acting|serv\w+|work\w*) as (?:a |an |one )?(?:clear |classic )?havens?|"
        r"havens? (?:is |are |did )?(?:not )?(?:absorb|catch)\w*|flight (?:to|into) \w+|"
        r"demand for havens|(?:fresh )?(?<!growth )fear|panic|safety)\b", re.I),
    "weight": re.compile(
        rf"\bindex[- ]weight\b|\b{_WHO}(?: \S+){{0,4}}? (?:accounts? for|explains?|is behind) "
        r"(?:much|most|all|nearly|almost)\b"
        rf"|\b{_WHO}(?: \S+){{0,4}}? (?:drives?|carr(?:y|ies|ied|ying)|is driving|are driving|powers?) "
        rf"(?:\S+ ){{0,3}}?{_INDEX}\b"
        rf"|\bengine of the (?:\S+ )?{_INDEX}\b|\b(?:deepest|heaviest|biggest|largest) (?:\S+ )?drag\b"
        rf"|\b{_WHO} (?:carr(?:y|ies)|drives?) (?:much|most) of\b"
        r"|\bsingle-(?:name|stock) (?:\S+ )?(?:drag|risk)|\b(?:gains|support) (?:rests?|depends?) on a (?:few|narrow)\b"
        r"|\b(?:heavyweights|mega-caps|few names) (?:is |are )?mask\w*", re.I),
}
# A cited row or event whose name says it measures the thing. Prices never do.
SUPPORT = {
    "positions": re.compile(r"short interest|net position|open interest|margin debt|put[/-]call", re.I),
    "flows": re.compile(r"fund flows?|net creations?|shares outstanding", re.I),
    "calendar": re.compile(r"expiration|rebalanc|reconstitution", re.I),
    "haven": re.compile(r"$^"),
    "weight": re.compile(r"contribution|index weight", re.I),
}
_DENIED = re.compile(r"\b(?:not|no|nor|never|without|instead of|rather than|isn['\u2019]t|aren['\u2019]t|"
                     r"(?:more|less|better)\b[^,;]*"
                     r"\bthan)\b(?:(?! but )[^,;:])*$", re.I)
_ABSENT = re.compile(r" (?:is |are )?(?:still )?(?:absent|missing)\b", re.I)
_POSSIBLE = re.compile(r"\b(?:could|may|might|can|possib\w+|perhaps|if|whether|unless|would|"
                       r"rival|question|alternativ\w+|"
                       r"one read(?:ing)? is)\b", re.I)
_LEANING = re.compile(r"\b(?:looks? (?:more )?like|reads? (?:\w+ )?(?:as|like)|fits?|consistent with|"
                      r"points? to|suggest\w*|"
                      r"seems?|appears?|a sign|likely|hints? at|smells? (?:like|of)|says)\b", re.I)
_SENTENCE = re.compile(r"(?<=[.!?;])\s+")
OPEN_FIELDS = ("alternative", "uncertainty")


def read(text, field="text"):
    """Every such cause in one field: `(kind, stance, words)`, in order."""
    found = []
    for sentence in _SENTENCE.split(text):
        for kind, pattern in KINDS.items():
            for match in pattern.finditer(sentence):
                before = sentence[:match.start()]
                if _DENIED.search(before) or re.search(r"\bnot\b", match[0]) or _ABSENT.match(sentence[match.end():]):
                    stance = "denied"
                elif field in OPEN_FIELDS or _POSSIBLE.search(sentence):
                    stance = "possible"
                else:
                    stance = "leaning" if _LEANING.search(before) else "asserted"
                found.append((match.start(), kind, stance, match[0]))
    return [(kind, stance, words) for _, kind, stance, words in found]


def worst(found):
    """`(kind, stance)` of the plainest claim among `read`'s, or None."""
    return min(((kind, stance) for kind, stance, _ in found), key=lambda item: STANCES.index(item[1]), default=None)


def notes(narrative, rows):
    """Every unsupported cause of an answer: `path`, `kind`, `stance` and the words. Never raises on a broken answer."""
    noted = []
    for path, record, key in _texts(narrative):
        refs = record.get("evidence_ids")
        cited = [rows[ref] for ref in refs if isinstance(ref, str) and isinstance(rows.get(ref), dict)] \
            if isinstance(refs, list) else []
        names = " | ".join(str(row.get("metric") or row.get("title") or "") for row in cited)
        noted += [dict(path=path, kind=kind, stance=stance, words=words)
                  for kind, stance, words in read(record[key], key) if not SUPPORT[kind].search(names)]
    return noted


# --- the requirement ------------------------------------------------------------------------------------------------

REQUIREMENT = """\
CAUSES. No supplied row measures positions, hedges, fund flows or haven demand.
Never give one as why prices moved (short covering, squeeze, crowded, unwind,
profit-taking, rebalancing), nor behind "looks like": write what the prints
show. It may stand only in `alternative`, called unmeasured, with the print
to refute it. Never say how much of an index one stock explains.

"""
# (old, new) edits to prompts/synthesis.md. The first two are the two places that ask for a rival explanation whatever
# the evidence holds; the rest are said elsewhere in the prompt and make room under the owner's ceiling. The last
# three are also taken out by `synopsis` and `measurable_watches` (`wording`).
PATCHES = (
    ("A\ncausal hypothesis carries tentative language and an alternative explanation.\nNever claim complete news",
     "\nNever claim complete news"),
    ("horizons, and a materially different alternative explanation. Separate", "horizons. Separate"),
    ("\nBUDGET. Concise output", "\n" + REQUIREMENT + "BUDGET. Concise output"),
    ("- `watches`: new watches for questions not already carried; keep the total small.\n", ""),
    ("Empty uncertainty and alternative strings are correct without a specific new\npoint. ", ""),
    ("On a cold start these arrays stay empty except new relationships and watches.\n", ""),
)
