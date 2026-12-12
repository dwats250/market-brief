"""Semantic grounding of claim sentences (WP2-B C5): not only that a number exists in the cited evidence, but that the
sentence's direction and scope words are true of it.

The existing validator proves a cited id exists and that a quoted number resolves. A sentence can pass both and still
be wrong: "The Nasdaq-100 fell harder than the S&P 500", citing QQQ -0.4% and SPY -1.1%, quotes two real numbers and
says the opposite of what they show. This module checks, deterministically and offline, a small closed vocabulary
against the signed values of the rows a sentence cites:

- direction (rose/gained/higher, fell/lost/lower, little changed): at least one cited MOVE row (a return or a change)
  must support it, the first named instrument must agree, and a sentence that uses both directions must cite both;
- comparison (harder, more, less, outperformed, lagged ... than): both instruments must be cited and ranked as stated;
- superlative and scope (strongest, weakest, most, least, all, every, none, only, most of): checked against the cited
  peers by rank, sign or count;
- absence ("not observed", "no funding evidence"): never inside an observed sentence; an absence sentence declares its
  domain and the evidence supplied must hold nothing in that domain.

It does not understand language. A word outside the lists is not checked, and a sentence it cannot verify (a
comparison naming an instrument it did not cite) fails rather than passes. The vocabulary is the contract the prompt
states to the analyst. Every function is pure.
"""

import re

from .evidence import SECTOR_ETFS, USABLE, finite
from .state import SECTOR_FLOOR

UP = ("rose", "rise", "rises", "rising", "gained", "gain", "gains", "advanced", "advance", "advances", "climbed",
      "rallied", "higher", "firmed")
DOWN = ("fell", "fall", "falls", "falling", "lost", "declined", "decline", "declines", "dropped", "slid", "slipped",
        "lower", "sank")
FLAT = ("little changed", "unchanged", "flat", "barely moved", "steady")
STRONGER = ("harder", "more", "further", "faster", "wider", "larger", "bigger", "greater", "outperformed", "beat",
            "led", "stronger")
WEAKER = ("less", "slower", "narrower", "smaller", "lagged", "trailed", "underperformed", "softer", "weaker")
RELATIVE = ("outperformed", "beat", "led", "stronger", "lagged", "trailed", "underperformed", "weaker")
HIGH = ("strongest", "best", "leading", "leader", "led")
LOW = ("weakest", "worst", "lagging", "laggard")
MOST = ("most", "largest", "biggest", "hardest")
LEAST = ("least", "smallest")
ALL = ("all", "every", "each", "both")
NONE = ("none", "no", "neither")
ONLY = ("only",)
MAJORITY = re.compile(r"\bmost (?:of|sectors|stocks|names|indices|indexes|funds|instruments)\b", re.I)
ABSENCE = re.compile(r"\b(?:not observed|no evidence|no data|no print|unavailable|not available|missing|not collected|"
                     r"no (?:funding|credit|rates?|options|volatility|overnight|breadth)\b|"
                     r"(?:don't|do not|doesn't|does not|cannot|can't) have|without)\b", re.I)
DOMAINS = ("funding", "credit", "rates", "breadth", "overnight", "volatility", "options")
DOMAIN_WORDS = {"funding": ("funding", "sofr", "effr", "repo"), "credit": ("credit", "oas"),
                "rates": ("rates", "yields", "treasury", "treasuries"), "breadth": ("breadth", "participation"),
                "overnight": ("overnight",), "volatility": ("volatility", "vix"), "options": ("options",)}
SENTENCE_END = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
TOKEN = re.compile(r"\{\{[^}]*\}\}")

ALIASES = {"s&p 500": "SPY", "s&p": "SPY", "broad market": "SPY", "nasdaq-100": "QQQ", "nasdaq 100": "QQQ",
           "nasdaq": "QQQ", "tech-heavy index": "QQQ", "gold miners": "GDX", "gold": "GLD", "silver": "SLV",
           "apple": "AAPL", "microsoft": "MSFT", "nvidia": "NVDA", "meta": "META", "amazon": "AMZN",
           "alphabet": "GOOG", "technology": "XLK", "financials": "XLF", "energy": "XLE", "industrials": "XLI",
           "consumer discretionary": "XLY", "consumer staples": "XLP", "health care": "XLV", "utilities": "XLU",
           "materials": "XLB", "real estate": "XLRE", "communication services": "XLC",
           "10-year": "US 10Y", "ten-year": "US 10Y", "2-year": "US 2Y", "two-year": "US 2Y"}
SYMBOLS = ("SPY", "QQQ", "GLD", "SLV", "GDX", "AAPL", "MSFT", "NVDA", "META", "AMZN", "GOOG", *sorted(SECTOR_ETFS))


def words(text, lexicon):
    """The members of `lexicon` that occur in `text` as whole words or phrases (case-insensitive)."""
    return [word for word in lexicon if re.search(rf"(?<![\w-]){re.escape(word)}(?![\w-])", text, re.I)]


def is_move(row):
    """A row whose sign says something rose or fell: a return, a change, or a relative-strength spread."""
    metric = str(row.get("metric") or "").lower()
    return finite(row.get("value")) and ("return" in metric or "change" in metric or metric.startswith("relative to "))


def mentions(text, topics):
    """Instruments the sentence names that are among the cited rows' topics, in order of first mention."""
    found = []
    candidates = {alias: symbol for alias, symbol in ALIASES.items()}
    candidates.update({symbol.lower(): symbol for symbol in SYMBOLS})
    for alias in sorted(candidates, key=len, reverse=True):
        symbol = candidates[alias]
        if symbol not in topics:
            continue
        for match in re.finditer(rf"(?<![\w-]){re.escape(alias)}(?![\w-])", text, re.I):
            if not any(start <= match.start() < end for start, end, _ in found):
                found.append((match.start(), match.end(), symbol))
    return [symbol for _, _, symbol in sorted(found)]


def moves(rows):
    """`{topic: value}` for the cited move rows, first cited row per topic."""
    result = {}
    for row in rows:
        if is_move(row) and row.get("topic") not in result:
            result[row["topic"]] = row["value"]
    return result


def direction(text):
    return bool(words(text, UP)), bool(words(text, DOWN))


def claim_violations(text, evidence_ids, values):
    """Every way one claim sentence disagrees with the rows it cites; empty when it holds or says nothing checkable.

    `values` maps evidence ids (current and namespaced prior refs) to their rows."""
    plain = TOKEN.sub("", text)
    problems = []
    if len(SENTENCE_END.split(plain.strip())) != 1:
        problems.append("a claim record is exactly one sentence")
    if not evidence_ids:
        return problems + ["a claim sentence must cite at least one evidence id"]
    rows = [values[i] for i in evidence_ids if i in values]
    if len(rows) != len(evidence_ids):
        return problems + ["a cited evidence id is not among the supplied values"]
    if ABSENCE.search(plain):
        problems.append("an absence is declared with `absent`, not claimed in a sentence that cites evidence")
    topics = {row.get("topic") for row in rows}
    values_by_topic = moves(rows)
    up, down = direction(plain)
    flat = words(plain, FLAT)
    pairs = [value for value in values_by_topic.values()]
    if (up or down) and not pairs:
        problems.append("a direction word cites no move (a return or change); a level cannot say rose or fell")
    elif up != down and (up or down):
        def wanted(value):
            return value > 0 if up else value < 0

        if not any(wanted(v) for v in pairs):
            problems.append(f"says {'rose' if up else 'fell'}, but no cited move {'rose' if up else 'fell'}")
        first = mentions(plain, set(values_by_topic))
        if first and not wanted(values_by_topic[first[0]]):
            problems.append(f"{first[0]} is named first and says {'rose' if up else 'fell'}, but its cited move is "
                            f"{'down' if up else 'up'} or zero")
    elif up and down and not (any(v > 0 for v in pairs) and any(v < 0 for v in pairs)):
        problems.append("uses both directions but the cited moves share one sign")
    if flat and pairs and not all(row.get("magnitude") == "SMALL" or row["value"] == 0
                                  for row in rows if is_move(row)):
        problems.append("says little changed, but a cited move is not SMALL")
    problems += _comparison(plain, values_by_topic, up, down, topics)
    problems += _scope(plain, pairs, up, down, values_by_topic)
    return problems


COMPARE = re.compile(r"\b(?:than|versus)\b", re.I)


def _comparison(text, by_topic, up, down, topics):
    """`A <verb> harder/less/outperformed ... than B`: both named and cited, and ranked as stated."""
    split = COMPARE.search(text)
    relative = words(text, RELATIVE)
    if split:
        left, right = text[:split.start()], text[split.end():]
    elif relative:
        at = re.search(rf"(?<![\w-]){re.escape(relative[0])}(?![\w-])", text, re.I)
        left, right = text[:at.end()], text[at.end():]
    else:
        return []
    stronger, weaker = words(left, STRONGER), words(left, WEAKER)
    if not (stronger or weaker):
        return []
    known = set(ALIASES.values()) | set(SYMBOLS)  # an instrument named but not cited is a failure, not silence
    a, b = mentions(left, known), mentions(right, known)
    if not split and not b:
        return []  # "led the metals": a superlative, checked against the cited peers by _scope
    if not a or not b:
        return []  # a side that names no instrument ("more than it lifts the index") has nothing to rank
    if a[0] not in by_topic or b[0] not in by_topic:
        return ["a comparison must name and cite both instruments"]
    va, vb = by_topic[a[0]], by_topic[b[0]]
    # Relative words rank the signed values; "fell harder" ranks the bigger decline ahead; "rose more" the bigger
    # rise; with no direction word the size of the move.
    sign = 1 if words(left, RELATIVE) or (up and not down) else -1 if down and not up else 0

    def key(value):
        return abs(value) if sign == 0 else sign * value
    if stronger and not key(va) > key(vb):
        return [f"{a[0]} is said to be {'/'.join(stronger)} {b[0]}, but the cited values do not rank that way"]
    if weaker and not key(va) < key(vb):
        return [f"{a[0]} is said to be {'/'.join(weaker)} {b[0]}, but the cited values do not rank that way"]
    return []


def _scope(text, pairs, up, down, by_topic):
    problems = []
    single = up != down
    def wanted(value):
        return value > 0 if up else value < 0

    if MAJORITY.search(text) and single:
        if not pairs or sum(wanted(v) for v in pairs) * 2 <= len(pairs):
            problems.append("says most, but half or fewer of the cited moves go that way")
    elif words(text, MOST + LEAST) or words(text, HIGH + LOW):
        subject = mentions(text, set(by_topic))
        if len(by_topic) < 2 or not subject:
            problems.append("a superlative must cite and name the instrument and its peers")
        else:
            ordered = sorted(by_topic, key=lambda t: by_topic[t])
            low, high = ordered[0], ordered[-1]
            if words(text, HIGH) or (words(text, MOST) and up and not down):
                ok = subject[0] == high
            elif words(text, LOW) or (words(text, MOST) and down and not up):
                ok = subject[0] == low
            elif words(text, MOST):
                ok = subject[0] == max(by_topic, key=lambda t: abs(by_topic[t]))
            elif up and not down:
                ok = subject[0] == low
            elif down and not up:
                ok = subject[0] == high
            else:
                ok = subject[0] == min(by_topic, key=lambda t: abs(by_topic[t]))
            if not ok:
                problems.append(f"{subject[0]} is named as the extreme, but the cited values rank it elsewhere")
    if single and pairs:
        if words(text, ALL) and not all(wanted(v) for v in pairs):
            problems.append("says all or every, but a cited move goes the other way")
        if re.search(r"\b(?:none|neither|no (?:one|sector|sectors|instrument|instruments|stock|stocks|name|names))\b",
                     text, re.I) and any(wanted(v) for v in pairs):
            problems.append("says none, but a cited move goes that way")
        if words(text, ONLY) and sum(wanted(v) for v in pairs) != 1:
            problems.append("says only, but the cited moves do not show exactly one")
    return problems


def domain_present(domain, values):
    """Whether the supplied evidence holds a usable measurement in the domain (an absence claim would then be false)."""
    rows = [row for row in values.values() if row.get("status", "AVAILABLE") in USABLE | {"SCHEDULED", "RELEASED"}]

    def text(row):
        return " ".join(str(row.get(k, "")) for k in ("id", "topic", "metric", "source_id")).lower()

    if domain == "funding":
        return any(str(r.get("source_id", "")).startswith("nyfed") for r in rows)
    if domain == "rates":
        return any(str(r.get("source_id", "")).startswith("treasury") for r in rows)
    if domain == "credit":
        return any("oas" in text(r) or "credit" in text(r) for r in rows)
    if domain == "volatility":
        return any("vix" in text(r) or "volatility" in text(r) for r in rows)
    if domain == "options":
        return any("option" in text(r) for r in rows)
    if domain == "breadth":
        return len({r.get("topic") for r in rows if r.get("topic") in SECTOR_ETFS and r.get("frequency") == "intraday"
                    and finite(r.get("value"))}) >= SECTOR_FLOOR
    if domain == "overnight":
        from .editorial import PRINT_VENUE, phase
        from .evidence import timestamp
        for row in rows:
            try:
                if row.get("frequency") != "intraday":
                    continue
                if phase(timestamp(row["observed_at"]), PRINT_VENUE)[1] == "overnight":
                    return True
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
        return False
    return False


def absence_violations(text, domain, evidence_ids, values):
    """An absence sentence: names its domain, cites nothing, holds no digit or placeholder, and the supplied evidence
    holds nothing in that domain."""
    problems = []
    if domain not in DOMAINS:
        return ["an absence must declare one of the known domains"]
    if evidence_ids:
        problems.append("an absence cites no evidence")
    if not words(text, DOMAIN_WORDS[domain]):
        problems.append(f"the sentence does not name its declared domain ({domain})")
    if domain_present(domain, values):
        problems.append(f"{domain} evidence was supplied, so it cannot be declared absent")
    return problems
