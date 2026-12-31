"""What the FOMC decided, read from the Federal Reserve's own statement. Parsing only; fetching stays in collect.py.

The press feed names the statement; its page gives the release time and one sentence with the target range for the
federal funds rate. That sentence is the only thing read: the range, and the change it states, which gives the range
before the decision. A page that is another release, another time, or states no single range shows no value.
Switch: `fed_target_range` in config/sources.json, on. Without a statement in the last two days nothing is requested
and nothing is added.
"""

import re
from datetime import datetime, timezone
from html.parser import HTMLParser

from .evidence import CONTEXT_WINDOW, ET, FED_STATEMENT

TITLE = "Federal Reserve issues FOMC statement"  # the feed's title and the page's heading
TOPIC = "FOMC target range"
LOWER, UPPER = "federal funds target range, lower limit", "federal funds target range, upper limit"
CHANGE = "federal funds target range, change at this meeting"
UNIT = "% target rate"
PAGE = re.compile(r"https://www\.federalreserve\.gov/newsevents/pressreleases/monetary(\d{8})[a-z]\.htm")
CLOCK = re.compile(r"For release at (\d{1,2}):([0-5]\d) (a\.m\.|p\.m\.) E[SD]T")
DASHES = str.maketrans(dict.fromkeys("\u2010\u2011\u2012\u2013\u2014\u2212", "-")
                       | {"\xa0": " ", "\u200b": None, "\ufeff": None})
RATE = r"(\d{1,2}(?:-(?:1/4|1/2|3/4))?|1/4|1/2|3/4)"
DECISION = re.compile(
    r"\bthe Committee decided to (?:(maintain) the target range for the federal funds rate at"
    r"|(raise|lower) the target range for the federal funds rate by (\d(?:-(?:1/4|1/2|3/4))?|1/4|1/2|3/4) "
    rf"percentage points? to) {RATE} to {RATE} percent\b", re.I)
MENTION = re.compile(r"\bdecided to (?:\w+ ){0,3}the target range for the federal funds rate\b", re.I)
QUARTERS = {"1/4": 0.25, "1/2": 0.5, "3/4": 0.75}


class FedDecisionError(ValueError):
    """Why a statement was not read, in words fit for the Sources drawer."""


class StatementPage(HTMLParser):
    """The paragraphs and headings of the page's one article, as `(class, text)`; a `<p>` the page never closes ends
    where the next one starts."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.depth, self.articles, self.hidden, self.blocks, self.open = 0, 0, 0, [], False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style"):
            self.hidden += 1
        if tag == "div":
            if self.depth or attrs.get("id") == "article":
                self.articles += not self.depth
                self.depth += 1
        if self.depth:
            if tag in ("p", "h3"):
                self.blocks.append([attrs.get("class") or "", ""])
                self.open = True
            elif tag in ("ul", "div"):
                self.open = False

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)
        if tag == "div" and self.depth:
            self.depth -= 1
        if tag in ("p", "h3", "div"):
            self.open = False

    def handle_data(self, data):
        if self.depth and self.open and not self.hidden:
            self.blocks[-1][1] += data


def rate(text):
    """`4-1/4` -> 4.25, `3/4` -> 0.75, `4` -> 4.0."""
    whole, _, part = text.partition("-") if "-" in text or "/" not in text else ("0", "", text)
    return int(whole) + QUARTERS.get(part, 0.0)


def latest_statement(items, now):
    """`(url, published)` of the newest FOMC statement among the feed's `(title, link, published)` items, no older
    than the two-day context window, or None. Only the Fed's own statement-page address is accepted."""
    found = []
    for title, link, published in items:
        match = PAGE.fullmatch((link or "").strip())
        if (" ".join((title or "").split()) == TITLE and match and now - CONTEXT_WINDOW <= published <= now
                and match[1] == f"{published.astimezone(ET):%Y%m%d}"):
            found.append((published, match[0]))
    if not found:
        return None
    published, url = max(found)
    return url, published


def read_statement(text, published):
    """`{lower, upper, change, prior}` from the statement page, whose heading, date and release time must be the feed
    item's; FedDecisionError otherwise. `change` is in basis points and `prior` is the range before the decision."""
    page = StatementPage()
    try:
        page.feed(text)
        page.close()
    except (AssertionError, ValueError):
        raise FedDecisionError("malformed statement page") from None
    blocks = [(kind.split(), " ".join(body.translate(DASHES).split())) for kind, body in page.blocks]
    dates = [body for kind, body in blocks if "article__time" in kind]
    titles = [body for kind, body in blocks if "title" in kind]
    clocks = [CLOCK.fullmatch(body) for kind, body in blocks if "releaseTime" in kind]
    if page.articles != 1 or titles != [TITLE] or len(dates) != 1 or len(clocks) != 1 or not clocks[0]:
        raise FedDecisionError("not one dated FOMC statement")
    hour, minute, half = clocks[0].groups()
    try:
        day = datetime.strptime(dates[0], "%B %d, %Y")
        released = day.replace(hour=int(hour) % 12 + 12 * (half == "p.m."), minute=int(minute), tzinfo=ET)
    except ValueError:
        raise FedDecisionError("the statement's release time does not exist") from None
    if released != published:
        raise FedDecisionError("the statement's release time is not the one the press feed gives")
    body = " ".join(words for kind, words in blocks if not kind)
    found = DECISION.findall(body)
    if len(found) != 1 or len(MENTION.findall(body)) != 1:
        raise FedDecisionError("the statement gives no single target-range decision")
    _, verb, by, low, high = found[0]
    lower, upper = rate(low), rate(high)
    change = (rate(by) if by else 0.0) * (-1 if verb.lower() == "lower" else 1)
    if upper - lower != 0.25 or not 0 <= lower - change or upper > 20 or abs(change) > 1.5 or (verb and not change):
        raise FedDecisionError("implausible target range")
    return dict(lower=lower, upper=upper, change=round(change * 100), prior=(lower - change, upper - change))


def decision_rows(decision, published, retrieved):
    """The decision's evidence rows, dated by the statement's official release time. `prior_value` is the limit before
    this decision."""
    local = published.astimezone(ET)
    common = dict(topic=TOPIC, frequency="release", source_id=FED_STATEMENT, status="AVAILABLE", reason="",
                  observed_at=published.astimezone(timezone.utc).isoformat(), retrieved_at=retrieved.isoformat(),
                  reference_period=f"{local:%Y-%m}")
    basis = "set by the FOMC statement; prior_value is the limit before this decision; a target, not a traded rate"
    return [
        dict(common, id="fed-target-lower", metric=LOWER, value=decision["lower"], unit=UNIT, baseline=basis,
             prior_value=decision["prior"][0]),
        dict(common, id="fed-target-upper", metric=UPPER, value=decision["upper"], unit=UNIT, baseline=basis,
             prior_value=decision["prior"][1]),
        dict(common, id="fed-target-change", metric=CHANGE, value=decision["change"], unit="bp",
             baseline="range before this decision"),
    ]
