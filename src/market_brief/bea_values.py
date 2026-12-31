"""BEA's own values for the three releases its calendar already names here: GDP, Personal Income and Outlays, and
International Trade in Goods and Services. Off unless `bea_values` is true in config/sources.json. Nothing here fetches.

A release has its own page on bea.gov, and BEA's list of current releases gives its address. A page is admitted only as
the scheduled release: its heading names the same release (for GDP the same estimate too) and the same period,
and its stated release time is the calendar's. Every figure is read from BEA's standard sentence and, where the page's
summary table holds it, must equal the table's; a contradiction gives no value at all. A lesser figure whose sentence
does not read is left out and named.

The sentences were pinned on eleven real pages (2026-08-26 to 2026-12-08, `tests/fixtures/bea/`).
"""

import re
from datetime import timezone
from html.parser import HTMLParser
from urllib.parse import urljoin

from .actuals import (
    CHANGE,
    MONTH,
    MONTHS,
    QUARTERS,
    WEEKDAYS,
    ReleaseError,
    check_release,
    plain,
    release_clock,
    shifted,
)

LISTING = "https://www.bea.gov/news/current-releases"
PAGE = re.compile(r"https://www\.bea\.gov/news/20\d{2}/[a-z0-9]+(?:-[a-z0-9]+)+")
BILLIONS = "USD billions"
SPECS = {
    "gdp": dict(source="bea-gdp", name="BEA Gross Domestic Product", title="Gross Domestic Product"),
    "pio": dict(source="bea-pio", name="BEA Personal Income and Outlays", title="Personal Income and Outlays"),
    "trade": dict(source="bea-trade", name="BEA International Trade",
                  title="International Trade in Goods and Services"),
}
ANNUAL = "change from the previous quarter at a seasonally adjusted annual rate"
MONTHLY = "change from the previous month, seasonally adjusted"
YEARLY = "change from the same month one year ago"
MEASURES = {
    "gdp": (("gdp", "bea-gdp-real", "real GDP, annual rate", CHANGE, ANNUAL),
            ("core_pce_quarter", "bea-gdp-core-pce", "PCE prices less food and energy, annual rate", CHANGE, ANNUAL)),
    "pio": (("pce_mm", "bea-pio-pce-mm", "PCE price index, monthly change", CHANGE, MONTHLY),
            ("pce_yy", "bea-pio-pce-yy", "PCE price index, 12-month change", CHANGE, YEARLY),
            ("core_pce_mm", "bea-pio-core-pce-mm", "PCE price index less food and energy, monthly change", CHANGE,
             MONTHLY),
            ("core_pce_yy", "bea-pio-core-pce-yy", "PCE price index less food and energy, 12-month change", CHANGE,
             YEARLY),
            ("income", "bea-pio-income", "personal income", CHANGE, f"current dollars, {MONTHLY}"),
            ("spending", "bea-pio-spending", "personal consumption expenditures", CHANGE,
             f"current dollars, {MONTHLY}")),
    "trade": (("balance", "bea-trade-balance", "goods and services balance", BILLIONS,
               "exports less imports for the month, seasonally adjusted, not adjusted for prices"),),
}
# The card's lines, in the form of `render.RELEASE_LINES`.
LINES = (("Real GDP, annual rate", ("real GDP, annual rate",)),
         ("Core PCE prices, annual rate", ("PCE prices less food and energy, annual rate",)),
         ("PCE prices", ("PCE price index, monthly change", "PCE price index, 12-month change")),
         ("Core PCE prices", ("PCE price index less food and energy, monthly change",
                              "PCE price index less food and energy, 12-month change")),
         ("Personal income", ("personal income",)), ("Consumer spending", ("personal consumption expenditures",)),
         ("Goods and services balance", ("goods and services balance",)))
METRICS = {SPECS[family]["title"]: frozenset(metric for _, _, metric, _, _ in rows)
           for family, rows in MEASURES.items()}

EMBARGO = re.compile(rf"EMBARGOED UNTIL RELEASE AT (\d{{1,2}}):([0-5]\d) (a\.m\.|p\.m\.) E[SD]T, "
                     rf"({'|'.join(WEEKDAYS)}), {MONTH} (\d{{1,2}}), (\d{{4}})")
ESTIMATE = re.compile(r"(?:GDP|Gross Domestic Product)\b.*?\((Advance|Second|Third|Updated|Initial) Estimate\)")
QUARTER = re.compile(r"\b([1-4])(?:st|nd|rd|th) Quarter(?: and Year)? (\d{4})\b")
PIO_TITLE = re.compile(rf"Personal Income and Outlays, {MONTH} (\d{{4}})")
TRADE_TITLE = re.compile(rf"U\.S\. International Trade in Goods and Services, {MONTH} (?:and Annual )?(\d{{4}})"
                         r"(?: and Annual Update)?")

# One direction word and one figure to a tenth. Any other wording is not read.
UP, DOWN = ("increased", "rose"), ("decreased", "declined", "fell")
MOVE = (rf"(?:({'|'.join(UP + DOWN)}) (less than 0\.1|\d{{1,2}}\.\d) percent|(was unchanged|did not change))")
DOLLARS = (rf"({'|'.join(UP + DOWN)}) (?:less than )?\$[\d,.]+ (?:billion|trillion) "
           r"\((less than 0\.1|\d{1,2}\.\d) percent(?: at a monthly rate)?\)")
ORDINAL = [q.lower() for q in QUARTERS]
GDP_NOW = re.compile(rf"Real gross domestic product \(GDP ?\) ({'|'.join(UP + DOWN)}) at an annual rate of "
                     rf"(\d{{1,2}}\.\d) percent in the ({'|'.join(ORDINAL)}) quarter of (\d{{4}})\b")
CORE_QUARTER = re.compile(rf"\bthe PCE price index,? excluding food and energy,? (?:also )?{MOVE}")
PCE_MM = re.compile(rf"From the preceding month, the PCE price index for {MONTH} {MOVE} ?\. "
                    rf"Excluding food and energy, the PCE price index (?:also )?{MOVE}")
PCE_YY = re.compile(rf"From the same month one year ago, the PCE price index for {MONTH} {MOVE} ?\. "
                    rf"Excluding food and energy, the PCE price index (?:also )?{MOVE} from one year ago")
INCOME = re.compile(rf"(?<!Disposable )\bPersonal income {DOLLARS} in {MONTH}\b")
SPENDING = re.compile(rf"\bpersonal consumption expenditures \(PCE\) {DOLLARS}")
DEFICIT = re.compile(rf"\bthe goods and services deficit was \$(\d{{1,3}}\.\d) billion in {MONTH}, (up|down) "
                     rf"(less than \$0\.1|\$\d{{1,3}}\.\d) billion from \$(\d{{1,3}}\.\d) billion in {MONTH}, revised")
# The summary table's row for each figure it repeats.
TABLE = dict(gdp="Real GDP", core_pce_quarter="PCE price index excluding food and energy",
             pce_mm="PCE price index", core_pce_mm="PCE price index excluding food and energy",
             income="Current-dollar personal income", spending="Current-dollar PCE")
TABLE_VALUE = re.compile(r"-?\d{1,2}\.\d")
NAMES = dict(core_pce_quarter="core PCE prices, annual rate", income="monthly change in personal income",
             spending="monthly change in consumer spending")
LIMITS = dict(gdp=45.0, core_pce_quarter=25.0, pce_mm=5.0, core_pce_mm=5.0, pce_yy=25.0, core_pce_yy=25.0, income=30.0,
              spending=30.0, balance=400.0)  # beyond any reading since 2000, spring 2020 included: a page fault


class _Page(HTMLParser):
    """A BEA release page's text and tables from its release pane (`id="home"`) on, its headings, and its links."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.headings, self.text, self.rows, self.links = [], [], [], []
        self.depth, self.hidden, self.cell, self.link, self.head = 0, 0, None, None, None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ("script", "style"):
            self.hidden += 1
        elif tag == "div" and (self.depth or attrs.get("id") == "home"):
            self.depth += 1
        elif tag == "h1" and self.depth:
            self.headings.append([])
            self.head = self.headings[-1]
        elif tag == "tr" and self.depth:
            self.rows.append([])
        elif tag in ("td", "th") and self.rows and self.depth:
            self.cell = []
            self.rows[-1].append(self.cell)
        elif tag == "a":
            self.link = (attrs.get("href") or "", [])
            self.links.append(self.link)
        if tag in ("p", "br", "li", "h2", "h3") and self.cell is None:
            self.text.append(" ")

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = max(0, self.hidden - 1)
        elif tag == "div" and self.depth:
            self.depth -= 1
        elif tag == "h1":
            self.head = None
        elif tag in ("td", "th"):
            self.cell = None
        elif tag == "a":
            self.link = None

    def handle_data(self, data):
        if self.hidden:
            return
        if self.link:
            self.link[1].append(data)
        if not self.depth:
            return
        for part in (self.head, self.cell):
            if part is not None:
                part.append(data)
                return
        self.text.append(data)


def _parsed(page):
    parser = _Page()
    try:
        parser.feed(page)
        parser.close()
    except (AssertionError, ValueError):
        raise ReleaseError("malformed BEA page") from None
    return parser


def identity(title):
    """`(family, estimate, period)` of a BEA title as its calendar, its list and its page all write it, or None. The
    estimate is GDP's (`advance`, `second`, `third`), else None."""
    title = plain(title or "")
    for family, pattern in (("pio", PIO_TITLE), ("trade", TRADE_TITLE)):
        if match := pattern.fullmatch(title):
            return family, None, f"{match[2]}-{MONTHS.index(match[1]) + 1:02d}"
    estimate, quarter = ESTIMATE.match(title), QUARTER.search(title)
    if estimate and quarter:
        return "gdp", estimate[1].lower(), f"{quarter[2]}-Q{quarter[1]}"
    return None


def card_title(title):
    """The title of the card a calendar title's release is shown under, or None."""
    known = identity(title)
    return SPECS[known[0]]["title"] if known else None


def address(listing, title):
    """The page of the release `title` in BEA's own list of current releases."""
    wanted = identity(title)
    if wanted is None:
        raise ReleaseError("not a BEA release this reader knows")
    found = {urljoin(LISTING, href) for href, text in _parsed(listing).links if identity("".join(text)) == wanted}
    if not found:
        raise ReleaseError("BEA's list of current releases does not list this release")
    if len(found) > 1:
        raise ReleaseError("BEA's list gives more than one page for this release")
    url, = found
    if not PAGE.fullmatch(url):
        raise ReleaseError("BEA's list gives an address that is not a release page")
    return url


def change(verb, figure):
    """`increased`, `0.3` -> 0.3; `was unchanged`, None -> 0.0; a move of less than 0.1 percent is 0.0 as the table
    prints it."""
    if figure is None or figure.startswith("less than"):
        return 0.0
    return float(figure) * (1 if verb in UP else -1)


def _moves(match, start):
    """The two `MOVE`s of a price sentence whose first group is `start`."""
    return [change(match[i] or match[i + 2], match[i + 1]) for i in (start, start + 3)]


def _one(pattern, text, name):
    found = list(pattern.finditer(text))
    if len(found) != 1:
        raise ReleaseError(f"the page does not state {name} once in the wording this reader knows")
    return found[0]


def _same_month(name, period, what):
    if name != MONTHS[int(period[5:]) - 1]:
        raise ReleaseError(f"{what} is not for {MONTHS[int(period[5:]) - 1]}")


def _gdp(text, period):
    match = _one(GDP_NOW, text, "real GDP growth")
    if f"{match[4]}-Q{ORDINAL.index(match[3]) + 1}" != period:
        raise ReleaseError("the real GDP sentence is for another quarter")
    values = dict(gdp=change(match[1], match[2]))
    if len(found := list(CORE_QUARTER.finditer(text))) == 1:
        values["core_pce_quarter"] = change(found[0][1] or found[0][3], found[0][2])
    return values


def _pio(text, period):
    monthly, yearly = _one(PCE_MM, text, "the monthly PCE price changes"), _one(PCE_YY, text,
                                                                               "the 12-month PCE price changes")
    _same_month(monthly[1], period, "the monthly PCE price sentence")
    _same_month(yearly[1], period, "the 12-month PCE price sentence")
    values = dict(zip(("pce_mm", "core_pce_mm", "pce_yy", "core_pce_yy"), _moves(monthly, 2) + _moves(yearly, 2)))
    income, spending = list(INCOME.finditer(text)), list(SPENDING.finditer(text))
    if len(income) == 1 and income[0][3] == MONTHS[int(period[5:]) - 1]:
        values["income"] = change(income[0][1], income[0][2])
    if len(spending) == 1:
        values["spending"] = change(spending[0][1], spending[0][2])
    return values


def _trade(text, period):
    match = _one(DEFICIT, text, "the goods and services deficit")
    _same_month(match[2], period, "the deficit sentence")
    _same_month(match[6], shifted(period, -1), "the earlier deficit")
    now, before = float(match[1]), float(match[5])
    moved = 0.0 if match[4].startswith("less") else float(match[4].lstrip("$")) * (1 if match[3] == "up" else -1)
    if abs((now - before) - moved) > 0.151:  # three figures, each rounded to a tenth
        raise ReleaseError("the stated change in the deficit disagrees with its two levels")
    return dict(balance=-now), dict(balance=-before)


def _table(rows, period, estimate):
    """The summary table's newest column by row name. Its heading must be the release's own month or estimate, or the
    table is no check on this release."""
    rows = [[plain("".join(cell)) for cell in row] for row in rows if row]
    newest = f"{estimate.title()} Estimate" if estimate else MONTHS[int(period[5:]) - 1]
    if not any(len(row) > 1 and row[-1] == newest for row in rows):
        raise ReleaseError("the summary table's newest column is not this release's")
    return {re.sub(r",", "", row[0]): float(row[-1]) for row in rows
            if len(row) > 1 and TABLE_VALUE.fullmatch(row[-1])}


def read_release(event, page):
    """The values of `event`'s release from its own page, or ReleaseError."""
    wanted, parsed = identity(event["title"]), _parsed(page)
    headings = [plain("".join(heading)) for heading in parsed.headings]
    if wanted is None or len(headings) != 1 or identity(headings[0]) != wanted:
        raise ReleaseError("the page is not the scheduled release")
    family, estimate, period = wanted
    text = plain("".join(parsed.text))
    times = EMBARGO.findall(text)
    if len(times) != 1:
        raise ReleaseError("the page does not state one release time")
    release = dict(family=family, title=SPECS[family]["title"], period=period, prior={},
                   released_at=release_clock(times[0], SPECS[family]["name"]))
    check_release(release, event, period)
    if family == "trade":
        values, release["prior"] = _trade(text, period)
    else:
        values = (_gdp if family == "gdp" else _pio)(text, period)
        table = _table(parsed.rows, period, estimate)
        for key in [key for key in values if key in TABLE]:
            if TABLE[key] not in table:
                raise ReleaseError(f"the summary table has no row for {TABLE[key]}")
            if table[TABLE[key]] != values[key]:
                raise ReleaseError(f"the text disagrees with the summary table on {TABLE[key]}")
    for key, value in values.items():
        if abs(value) > LIMITS[key]:
            raise ReleaseError(f"implausible {key.replace('_', ' ')}")
    missing = [NAMES[key] for key, *_ in MEASURES[family] if key not in values]
    release.update(values=values, note=f"not read cleanly: {', '.join(missing)}" if missing else "")
    return release


def release_rows(release, retrieved):
    """The release's evidence rows, dated by its official time and tied to its month or quarter."""
    spec, prior = SPECS[release["family"]], release["prior"]
    return [dict(topic=release["title"], frequency="release", retrieved_at=retrieved.isoformat(),
                 observed_at=release["released_at"].astimezone(timezone.utc).isoformat(), source_id=spec["source"],
                 status="AVAILABLE", reason="",
                 reference_period=release["period"], id=ident, metric=metric, value=release["values"][key], unit=unit,
                 baseline=baseline + ("; prior_value is the month before as this release now restates it"
                                      if key in prior else ""),
                 **(dict(prior_value=prior[key], prior_period=shifted(release["period"], -1)) if key in prior else {}))
            for key, ident, metric, unit, baseline in MEASURES[release["family"]] if key in release["values"]]
