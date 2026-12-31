"""GET-only official sources. No account discovery, arbitrary crawling, or trading routes."""

import http.client
import json
import math
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from html.parser import HTMLParser
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
from zoneinfo import ZoneInfo

import exchange_calendars as xcals

from . import bea_values, beneath, distribution_gate, experiments
from .actuals import (
    DEFAULT_ENABLED_FAMILIES,
    FAMILIES,
    MONTHS,
    RELEASE_PAGES,
    WEEKDAYS,
    ReleaseError,
    check_release,
    due_releases,
    legacy_text,
    read_release,
    release_rows,
)
from .curve import curve_freshness
from .evidence import ET as EASTERN
from .evidence import FED_STATEMENT, ROOT, ohlc_ranges, read_json, timestamp
from .fed_decision import FedDecisionError, decision_rows, latest_statement, read_statement
from .issuer import NVIDIA_IR, IssuerError, conference_calls, nvidia_releases
from .issuer import SOURCE_NAME as NVIDIA_NAME
from .schedule import next_session_date, prior_session_date
from .stats_can import SCHEDULE as STATCAN_SCHEDULE
from .stats_can import StatisticsCanadaError, lfs_actual, lfs_schedule

# Treasury's official static archive: one XML file per curve and year, the same Atom/OData fields the retired
# `pages/xml?data=...&field_tdr_date_value=<year>` query returned (HTTP 404 from 2026-12-01 17:01Z).
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rate-archives"
BLS = "https://www.bls.gov/schedule/news_release/bls.ics"
# BEA's release-schedule subscription file: the one URL ever requested on BEA, for the dates of its releases only.
BEA = "https://www.bea.gov/news/schedule/ics/online-calendar-subscription.ics"
# The calendar file's fallback, BLS's official monthly List View. On BLS only these two forms and the two fixed
# current-edition release pages (`actuals.RELEASE_PAGES`) are ever requested.
BLS_LIST = re.compile(r"https://www\.bls\.gov/schedule/[0-9]{4}/(0[1-9]|1[0-2])_sched_list\.htm")
FED = "https://www.federalreserve.gov/feeds/press_all.xml"
CB = "https://dwats250.github.io/cuttingboard/contract.json"
ALPACA_DATA = "https://data.alpaca.markets"
ALPACA_BARS = f"{ALPACA_DATA}/v2/stocks/bars"
ALPACA_SNAPSHOTS = f"{ALPACA_DATA}/v2/stocks/snapshots"
# The New York Fed's documented Markets Data API: only these two exact requests (the last 30 published rates).
NYFED = "https://markets.newyorkfed.org/api/rates"
FUNDING = {"sofr": f"{NYFED}/secured/sofr/last/30.json", "effr": f"{NYFED}/unsecured/effr/last/30.json"}
# Read by `official_background` alone, never by `collect_live` (MI-CHRISTMAS-03). The Board's own page on interest on
# reserve balances reads this file; the Office of Financial Research (OFR) documents the second address and offers the
# third as the download of its stress index.
IORB = "https://www.federalreserve.gov/monetarypolicy/prates/PRATES.json"
OFR_REPO = "https://data.financialresearch.gov/v1/series/multifull"
OFR_REPO_SERIES = ("REPO-DVP_AR_OO-P", "REPO-DVP_TV_OO-P", "REPO-TRIV1_AR_OO-P", "REPO-TRIV1_TV_OO-P")
OFR_REPO_URL = re.compile(re.escape(f"{OFR_REPO}?mnemonics={','.join(OFR_REPO_SERIES)}&start_date=")
                          + r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
OFR_FSI = "https://www.financialresearch.gov/financial-stress-index/data/fsi.csv"
HOSTS = {urlsplit(u).hostname for u in (TREASURY, BLS, BEA, FED, CB, ALPACA_DATA, STATCAN_SCHEDULE, NVIDIA_IR,
                                        NYFED, OFR_REPO, OFR_FSI)}
ALPACA_UNIVERSE = (
    "SPY", "QQQ", "XLK", "XLF", "XLE", "XLI", "XLY", "XLP", "XLV", "XLU",
    "XLB", "XLRE", "XLC", "GLD", "SLV", "GDX", "AAPL", "MSFT", "NVDA", "META", "AMZN", "GOOG",
)
USER_AGENT = "MarketBrief/0.1 personal research"
# BLS blocks robots that carry no way to contact their owner (www.bls.gov/bls/pss.htm), and its firewall also refuses
# an agent containing a URL. BLS_CONTACT, an email address, identifies BLS requests only and is never recorded.
CONTACT = re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?"
                     r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?)+", re.ASCII)


class SourceError(ValueError):
    pass


def allowed(url):
    """An allowlisted host over HTTPS; on BLS, only the calendar file, the monthly List View pages and the two
    current-edition release pages; on BEA, only its schedule file (with `bea_values` on, also its list of
    current releases and a release page); on NVIDIA's newsroom, only the press-release feed
    itself; on OFR, only the one repo request and the stress index file."""
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.hostname not in HOSTS:
        return False
    if parts.hostname == urlsplit(NVIDIA_IR).hostname:
        return url == NVIDIA_IR
    if parts.hostname == urlsplit(BEA).hostname:
        return url == BEA or (optional_source_on("bea_values")
                              and (url == bea_values.LISTING or bool(bea_values.PAGE.fullmatch(url))))
    if parts.hostname == urlsplit(NYFED).hostname:
        return url in FUNDING.values()
    if parts.hostname == urlsplit(OFR_REPO).hostname:
        return bool(OFR_REPO_URL.fullmatch(url))
    if parts.hostname == urlsplit(OFR_FSI).hostname:
        return url == OFR_FSI
    if parts.hostname == urlsplit(BLS).hostname:
        return url == BLS or url in RELEASE_PAGES or bool(BLS_LIST.fullmatch(url))
    return (parts.hostname != urlsplit(STATCAN_SCHEDULE).hostname or url == STATCAN_SCHEDULE
            or bool(re.fullmatch(r"https://www150\.statcan\.gc\.ca/n1/daily-quotidien/\d{6}/dq\d{6}a-eng\.htm", url)))


def user_agent(url):
    contact = os.environ.get("BLS_CONTACT", "").strip()
    if urlsplit(url).hostname != urlsplit(BLS).hostname or not contact:
        return USER_AGENT
    if not CONTACT.fullmatch(contact):
        raise SourceError("BLS_CONTACT is not a plain email address")  # never echo the value
    return f"MarketBrief/0.1 ({contact})"


class SameHostRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        old, new = urlsplit(req.full_url), urlsplit(newurl)
        if new.scheme != "https" or new.hostname != old.hostname:
            raise SourceError("cross-host redirect rejected")
        if not allowed(newurl):
            raise SourceError("redirect outside allowlist")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def fetch(url, deadline):
    if not allowed(url):
        raise SourceError("source outside allowlist")
    agent = user_agent(url)
    opener = build_opener(SameHostRedirect())
    for attempt in range(2):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise SourceError("collection deadline exceeded")
        try:
            request = Request(url, headers={"User-Agent": agent})
            with opener.open(request, timeout=min(15, remaining)) as response:
                data = response.read(1_000_001)
                if len(data) > 1_000_000:
                    raise SourceError("response size limit exceeded")
                return data.decode("utf-8-sig")
        except HTTPError as exc:
            if attempt == 0 and exc.code in {500, 502, 503, 504}:
                continue
            raise SourceError(f"HTTP {exc.code}") from None
        # A malformed response (a cut chunked body, a garbled status line) is the network failing, never a crash.
        except (URLError, TimeoutError, OSError, http.client.HTTPException):
            if attempt:
                raise SourceError("network unavailable or timeout") from None
    raise SourceError("unavailable")


def source(ident, name, kind, url, now, status="AVAILABLE", reason="", **metadata):
    return dict(id=ident, name=name, kind=kind, url=url, retrieved_at=now.isoformat(),
                status=status, reason=reason, llm_allowed=True, retention_allowed=True,
                coverage_date=None, **metadata)


def alpaca_source(ident, name, now, feed, expected_freshness):
    return source(ident, name, "price", ALPACA_DATA, now, expected_freshness=expected_freshness,
                  provider="Alpaca Trading API", feed=feed, plan="Basic", data_delay="IEX real-time"
                  if feed == "iex" else "SIP delayed")


def xml_root(text):
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise SourceError("XML declarations rejected")
    return ET.fromstring(text)


def treasury_url(year):
    return f"{TREASURY}/par-yield-curve-rates-{year}.xml"


def treasury_real_url(year):
    """Treasury's official daily real (TIPS) par curve: the same host and feed family, fields `TC_<n>YEAR`, 5 to
    30 years (there is no 2-year real yield)."""
    return f"{TREASURY}/par-real-yield-curve-rates-{year}.xml"


EMPTY_FEED = '<feed xmlns="http://www.w3.org/2005/Atom"/>'
NOMINAL_REQUIRED = {f"{term}Y": f"BC_{term}YEAR" for term in (2, 5, 10, 30)}
REAL_REQUIRED = {f"{term}Y": f"TC_{term}YEAR" for term in (5, 10, 30)}


JANUARY_GRACE_DAYS = 10


def treasury_year_text(fetcher, build, year, deadline, now):
    """`(text, note)`: the current year's file. Treasury publishes a year's file with its first observation, so during
    the first JANUARY_GRACE_DAYS days of January (ET) a 404 for this year's file is a year with no entries yet: the
    previous year supplies the level and `note` says so. A 404 at any other time is a failure and stays one (it is
    exactly how the retired endpoint failed), so a file that never appears surfaces as HTTP 404 after that."""
    try:
        return fetcher(build(year), deadline), ""
    except SourceError as exc:
        today = now.astimezone(EASTERN)
        if str(exc) == "HTTP 404" and today.year == year and today.month == 1 and today.day <= JANUARY_GRACE_DAYS:
            return EMPTY_FEED, f"this year's file is not published yet (HTTP 404), so the level is from {year - 1}"
        raise


def treasury_health(entries, required, now):
    """Plain-words problems with a collected feed: each required maturity its latest entry lacks, and a curve older
    than `curve.STALE_AFTER_DAYS` (the page's own staleness rule, so a holiday never reads as a fault). A problem
    degrades the source; nothing is filled or inferred."""
    if not entries:
        return []
    day, fields = max(dict(entries).items())
    problems = []
    missing = [tenor for tenor, field in required.items() if not (fields.get(field) or "").strip()]
    if missing:
        problems.append(f"latest entry {day} lacks {', '.join(missing)}")
    try:
        freshness = curve_freshness(date.fromisoformat(day), now.astimezone(EASTERN).date())
    except ValueError:
        problems.append(f"latest entry date {day} is unreadable")
        return problems
    if freshness["status"] == "stale":
        problems.append(f"latest observation {day} is stale ({freshness['age_days']} days old)")
    return problems


def treasury_entries(text, now):
    """One feed's entries dated before today (ET), as `(date, fields)`."""
    entries = []
    for entry in xml_root(text).findall("{*}entry"):
        fields = {e.tag.split("}")[-1]: e.text for e in entry.iter()}
        day = (fields.get("NEW_DATE") or "")[:10]
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) and day < now.astimezone(EASTERN).date().isoformat():
            entries.append((day, fields))
    return entries


def yield_rows(entries, retrieved):
    """Level and daily change rows for the latest entry; the change is against the entry immediately before it.

    Entries merge by date (a later list wins a duplicate date). A change is a whole number of basis points,
    rounded here at derivation, so the reader, the ledger and the curve classifier all read the same integer.
    """
    rows = sorted(dict(entries).items())
    if not rows:
        raise SourceError("no prior daily yield observation")
    day, fields = rows[-1]
    result = []
    for term in (2, 5, 10, 30):
        raw = fields.get(f"BC_{term}YEAR")
        value = float(raw) if raw else None
        result.append(dict(id=f"treasury-{term}y", topic=f"US {term}Y", metric="daily par yield",
            value=value, unit="% yield", baseline="daily Treasury par curve, not an intraday quote",
            frequency="daily", observed_at=day, retrieved_at=retrieved.isoformat(),
            source_id="treasury", status="BACKGROUND", reason=""))
        if len(rows) >= 2 and raw and rows[-2][1].get(f"BC_{term}YEAR"):
            prior = float(rows[-2][1][f"BC_{term}YEAR"])
            result.append(dict(id=f"treasury-{term}y-change", topic=f"US {term}Y",
                metric="daily yield change", value=round((value-prior)*100), unit="bp",
                baseline=f"daily observation {rows[-2][0]}", frequency="daily", observed_at=day,
                retrieved_at=retrieved.isoformat(), source_id="treasury", status="BACKGROUND",
                reason=""))
    return result


REAL_TERMS = (5, 10, 30)
SOURCES_CONFIG = ROOT / "config/sources.json"


def real_yields_on(path=SOURCES_CONFIG):
    """The real curve's own off switch (`"real_yields": false` in config/sources.json): turns off this one feed and
    its decomposition without touching anything else. Only an explicit false turns it off."""
    return read_json(path).get("real_yields", True) is not False


def optional_source_on(name, path=None):
    """A switch in config/sources.json that ships off (MI-CHRISTMAS-02): on only for an explicit `true`; a file that
    cannot be read is off."""
    try:
        return read_json(path or SOURCES_CONFIG).get(name) is True
    except (OSError, ValueError, AttributeError):
        return False


def real_yield_rows(entries, retrieved):
    """Level and daily change rows of the official real par curve for the latest entry, built like `yield_rows`.

    Kept apart from the nominal curve (its own source, topic and metrics) so a real-curve failure never touches
    the nominal module, and so only a same-dated pair of the two curves is ever decomposed (`curve.py`)."""
    rows = sorted(dict(entries).items())
    if not rows:
        raise SourceError("no prior daily real yield observation")
    day, fields = rows[-1]
    result = []
    for term in REAL_TERMS:
        raw = fields.get(f"TC_{term}YEAR")
        value = float(raw) if raw else None
        result.append(dict(id=f"treasury-real-{term}y", topic=f"US {term}Y real", metric="daily real par yield",
            value=value, unit="% yield", baseline="daily Treasury real (TIPS) par curve, not an intraday quote",
            frequency="daily", observed_at=day, retrieved_at=retrieved.isoformat(),
            source_id="treasury-real", status="BACKGROUND", reason=""))
        if len(rows) >= 2 and raw and rows[-2][1].get(f"TC_{term}YEAR"):
            prior = float(rows[-2][1][f"TC_{term}YEAR"])
            result.append(dict(id=f"treasury-real-{term}y-change", topic=f"US {term}Y real",
                metric="daily real yield change", value=round((value-prior)*100), unit="bp",
                baseline=f"daily observation {rows[-2][0]}", frequency="daily", observed_at=day,
                retrieved_at=retrieved.isoformat(), source_id="treasury-real", status="BACKGROUND",
                reason=""))
    return result


# The dated history the rates module reads (`rates.py`): every official entry, as published, oldest first. Enough
# nominal entries for a 20-session volatility placed in its trailing 252 values (Market Review H2), a short real
# history for the 20-observation chart. Values are the feed's two-decimal yields; nothing is filled or interpolated.
NOMINAL_FIELDS = {"3M": "BC_3MONTH", "2Y": "BC_2YEAR", "5Y": "BC_5YEAR", "10Y": "BC_10YEAR", "30Y": "BC_30YEAR"}
REAL_FIELDS = {"5Y": "TC_5YEAR", "10Y": "TC_10YEAR", "30Y": "TC_30YEAR"}
NOMINAL_KEEP, REAL_KEEP = 300, 30


def treasury_series(entries, fields, keep):
    """`[{"date", "values": {tenor: yield}}]` oldest first, a later list winning a duplicate date (as `yield_rows`). A
    tenor the entry does not report, or reports unreadably, is left out of that entry: unavailable, never filled."""
    series = []
    for day, raw in sorted(dict(entries).items())[-keep:]:
        values = {}
        for tenor, field in fields.items():
            try:
                value = float(raw.get(field) or "nan")
            except ValueError:
                continue
            if math.isfinite(value):
                values[tenor] = value
        if values:
            series.append(dict(date=day, values=values))
    return series


def _rate(value):
    """A finite JSON number as a float, else None (a bool, string or NaN is not a rate)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


FUNDING_NAMES = {"sofr": "SOFR", "effr": "EFFR"}
# One shared wording, so the analyst's legend states it once; the row's topic names the series.
FUNDING_BASELINE = ("New York Fed published rate for the business day, released the next business day; not an "
                    "intraday market rate")
FUNDING_PAGE_ONLY = True  # the level rows reach the analyst; their one-day changes are page and ledger evidence


def funding_series(text, kind, now):
    """The New York Fed's published rates for one series, oldest first: `[{date, rate, revised, ...}]`.

    Only entries of the requested type, dated before today (ET), with a finite percent rate; a revised rate is kept as
    published and flagged. EFFR carries the FOMC target range in force on its date."""
    payload = json.loads(text)
    items = payload.get("refRates") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        raise SourceError(f"malformed {FUNDING_NAMES[kind]} response")
    found = {}
    for item in items:
        day = item.get("effectiveDate") if isinstance(item, dict) else None
        rate = _rate(item.get("percentRate")) if isinstance(item, dict) else None
        if (not isinstance(day, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or rate is None
                or str(item.get("type", "")).upper() != FUNDING_NAMES[kind]
                or day >= now.astimezone(EASTERN).date().isoformat()):
            continue
        entry = dict(date=day, rate=rate, revised=bool(str(item.get("revisionIndicator") or "").strip()))
        volume = _rate(item.get("volumeInBillions"))
        if volume is not None:
            entry["volume_bn"] = volume
        low, high = _rate(item.get("targetRateFrom")), _rate(item.get("targetRateTo"))
        if low is not None and high is not None:
            entry["target"] = [low, high]
        found[day] = entry
    series = [found[day] for day in sorted(found)]
    if not series:
        raise SourceError(f"no published {FUNDING_NAMES[kind]} observation")
    return series


def funding_rows(series, kind, retrieved):
    """The latest published rate and its change from the previous published observation, in whole bp."""
    name, latest = FUNDING_NAMES[kind], series[-1]
    common = dict(topic=name, frequency="daily", observed_at=latest["date"], retrieved_at=retrieved.isoformat(),
                  source_id=f"nyfed-{kind}", status="BACKGROUND", reason="")
    rows = [dict(common, id=f"nyfed-{kind}", metric="overnight reference rate", value=latest["rate"],
                 unit="% rate", baseline=FUNDING_BASELINE)]
    if len(series) >= 2:
        prior = series[-2]
        rows.append(dict(common, id=f"nyfed-{kind}-change", metric="daily rate change",
                         value=round((latest["rate"] - prior["rate"]) * 100), unit="bp",
                         baseline=f"daily observation {prior['date']}", page_only=FUNDING_PAGE_ONLY))
    return rows


def treasury_rows(text, now, retrieved):
    return yield_rows(treasury_entries(text, now), retrieved)


def calendar_events(text, now, retrieved, source_id="bls", id_prefix="bls-event", admit=None, unescape=None):
    """The events of an ICS calendar file scheduled today or at the next session, in Eastern time. With only the first
    three arguments this is BLS's reader. BEA's names its own source and ids and passes `admit`, the test a title must
    pass, and `unescape`, how its titles are decoded; the file must bracket the target date whatever `admit` leaves."""
    if "BEGIN:VCALENDAR" not in text or "END:VCALENDAR" not in text:
        raise SourceError("malformed calendar")
    text = re.sub(r"\r?\n[ \t]", "", text)
    releases, dates = [], []
    admitted_dates = {now.astimezone(EASTERN).date().isoformat(), next_session_date(now)}
    for block in text.split("BEGIN:VEVENT")[1:]:
        if "END:VEVENT" not in block or "RRULE:" in block:
            raise SourceError("incomplete or recurring calendar unsupported")
        fields = dict(line.split(":", 1) for line in block.split("END:VEVENT")[0].splitlines()
                      if ":" in line)
        start_key = next((k for k in fields if k.startswith("DTSTART")), None)
        if not start_key or "SUMMARY" not in fields:
            raise SourceError("calendar event lacks time/title")
        value = fields[start_key]
        zone = timezone.utc if value.endswith("Z") else ics_zone(
            start_key.split("TZID=")[-1] if "TZID=" in start_key else "America/New_York")
        when = datetime.strptime(value.rstrip("Z"), "%Y%m%dT%H%M%S").replace(tzinfo=zone)
        dates.append(when.astimezone(EASTERN).date())
        if dates[-1].isoformat() not in admitted_dates:
            continue
        title = fields["SUMMARY"].replace("\\,", ",") if unescape is None else unescape(fields["SUMMARY"])
        if admit is not None and not admit(title):
            continue
        releases.append((when, title, title))
    today = now.astimezone(EASTERN).date()
    if not dates or not min(dates) <= today <= max(dates):
        raise SourceError("calendar does not establish coverage for target date")
    return release_events(releases, retrieved, source_id, id_prefix)


# BLS's calendar file names its own VTIMEZONE `US-Eastern` (New York's rules), which is not an IANA key; ZoneInfo's
# KeyError for it escaped collection, so any successful fetch of the file would have stopped the whole run.
ICS_ZONES = {"US-Eastern": "America/New_York"}


def ics_zone(key):
    try:
        return ZoneInfo(ICS_ZONES.get(key, key))
    except (LookupError, ValueError, OSError):
        raise SourceError("unsupported calendar time zone") from None


def release_events(releases, retrieved, source_id="bls", id_prefix="bls-event"):
    """`(time, title, release name)` as scheduled BLS events (BEA's, named by `source_id` and `id_prefix`), one per
    title and time, numbered by time and then release name: the calendar file and the List View order a shared time
    differently (Real Earnings before CPI, or after), and a frozen `bls-event-<n>` must name the same release whichever
    path the next run read."""
    events = []
    for when, title, _ in sorted(releases, key=lambda release: (release[0], RELEASE_MARK.sub("", release[2]),
                                                                release[1])):
        scheduled_at = when.astimezone(timezone.utc).isoformat()
        if not any(event["title"] == title and event["scheduled_at"] == scheduled_at for event in events):
            events.append(dict(id=f"{id_prefix}-{len(events)}", title=title, source_id=source_id, published_at=None,
                               checked_at=retrieved.isoformat(), scheduled_at=scheduled_at, status="SCHEDULED"))
    return events


# BEA's file lists regional, territorial and satellite-account releases beside the national ones, some beginning with
# the same words, and bundles corporate profits, industries and state statistics into the national GDP releases. Two
# axioms decide, not a list of releases:
#   1. A headline national GDP estimate is admitted whatever else it bundles: any title beginning `GDP (` or
#      `Gross Domestic Product,` is.
#   2. A release whose subject is a region, territory or account is not, even when its name begins `Gross Domestic
#      Product` or `GDP`. Those read `... by State` or `... for Puerto Rico`, so none has the comma or parenthesis the
#      prefixes need; and a guard (` by ` or ` for ` before the first comma) refuses one the feed might drift toward.
# Only the words before the first comma are guarded: the third estimate names State GDP after it.
BEA_FAMILIES = re.compile(
    r"Gross Domestic Product,|GDP \(|Personal Income and Outlays,|U\.S\. International Trade in Goods and Services,")
ICS_ESCAPE = re.compile(r"\\([\\;,])")


def bea_release(title):
    """Whether a BEA calendar title is a national GDP estimate, Personal Income and Outlays or International Trade."""
    subject = title.split(",", 1)[0]
    return bool(BEA_FAMILIES.match(title)) and " by " not in subject and " for " not in subject


def ics_text(value):
    """An ICS text value as its writer meant it: a backslash, semicolon or comma is escaped with a backslash (RFC 5545,
    3.3.11). BLS's calendar reader decodes only the comma and is left as it was."""
    return ICS_ESCAPE.sub(r"\1", value)


LIST_DATE = re.compile(rf"({'|'.join(WEEKDAYS)}), ({'|'.join(MONTHS)}) (\d{{1,2}}), (\d{{4}})")
LIST_TIME = re.compile(r"(0?[1-9]|1[0-2]):([0-5]\d) (AM|PM)")
LIST_HEADER = [("th", "Date"), ("th", "Time"), ("th", "Release")]
EASTERN_NOTE = re.compile(r"\bAll times\b[^<.]{0,40}\bEastern Time\b", re.I)
# BLS withdraws a listed release in the browser with a site-wide script, `Object.entries({'<date>': '<release>'})`
# (it did so for three February 2026 releases). Every entry must be one this reader understands, or the page fails.
WITHDRAWALS = re.compile(r"Object\.entries\(\{(.*?)\}\)", re.S)
WITHDRAWAL = re.compile(r"\s*'((?:[^'\\]|\\.)*)'\s*:\s*'((?:[^'\\]|\\.)*)'\s*(?:,|$)")
MONTH_VIEW_CELL = re.compile(r"d\d{4}")  # the Month View's cell IDs; the List View carries its own dated entries
RELEASE_MARK = re.compile(r"\s*\((?:P|R)\)$")  # the List View marks preliminary and revised releases; the file does not
BLS_SECONDS = 30  # the calendar file and its fallback share one source's time: two fifteen-second attempts
BEA_SECONDS = 30  # BEA's file has no fallback: its own two fifteen-second attempts, and no more of the shared deadline
FED_SECONDS = 10  # the FOMC statement page, last of all sources
RELEASE_SECONDS = 20  # one release page: a fifteen-second attempt and a short retry
BEA_VALUE_SECONDS = 30  # BEA's list and every release page of the day together


def schedule_url(year, month):
    return f"https://www.bls.gov/schedule/{year}/{month:02d}_sched_list.htm"


def list_date(text):
    """`Friday, October 2, 2026` (BLS also zero-pads the day) as a date whose weekday agrees."""
    match = LIST_DATE.fullmatch(text)
    if not match:
        raise SourceError("schedule row lacks a date")
    weekday, month, day, year = match.groups()
    try:
        value = date(int(year), MONTHS.index(month) + 1, int(day))
    except ValueError:
        raise SourceError("schedule date does not exist") from None
    if WEEKDAYS[value.weekday()] != weekday:
        raise SourceError("schedule date and weekday disagree")
    return value


def withdrawals(text):
    """The dates on which BLS's own script removes List View rows in the browser. Which rows it removes depends on
    script semantics this reader does not run, so a date named here is never read; an entry in any other form fails."""
    blocks = WITHDRAWALS.findall(text)
    if len(blocks) != text.count("Object.entries"):
        raise SourceError("unrecognized schedule withdrawal")
    withdrawn = set()
    for entries in blocks:
        if WITHDRAWAL.sub("", entries).strip():
            raise SourceError("unrecognized schedule withdrawal")
        for key, _ in WITHDRAWAL.findall(entries):
            if MONTH_VIEW_CELL.fullmatch(key):
                continue
            try:
                withdrawn.add(list_date(key))
            except SourceError:
                raise SourceError("unrecognized schedule withdrawal") from None
    return withdrawn


class ReleaseTable(HTMLParser):
    """The `release-list` table of a BLS List View page: each row's cells as `(tag, text, release name)`, the name
    being the cell's `<strong>` text, and the page's `<h1>` headings, which name its month. The page's visible text
    is kept (scripts and comments are not visible); a schedule date in it outside the release table, or a table end
    tag with no table open, means the table the reader sees is not the one parsed, and fails the page."""

    def __init__(self):
        super().__init__()
        self.tables, self.lists, self.closed, self.headings, self.visible = [], 0, 0, [], []
        self.rows, self.row, self.cell, self.heading, self.script = [], None, None, None, None

    def handle_starttag(self, tag, attrs):
        listing = bool(self.tables) and self.tables[-1]
        if tag in ("script", "style"):
            self.script = tag
        elif tag == "table":
            if listing:
                raise SourceError("schedule table nests a table")
            self.tables.append("release-list" in (dict(attrs).get("class") or "").split())
            self.lists += self.tables[-1]
        elif tag == "h1" and not listing:
            self.heading = []
        elif listing and tag == "tr":
            self.end_row()
            self.row = []
        elif listing and tag in ("td", "th") and self.row is not None:
            self.end_cell()
            self.cell = dict(tag=tag, text=[], name=[], strong=0)
        elif listing and tag == "strong" and self.cell is not None:
            self.cell["strong"] += 1

    def handle_endtag(self, tag):
        listing = bool(self.tables) and self.tables[-1]
        if tag == self.script:
            self.script = None
        elif tag == "table":
            if not self.tables:
                raise SourceError("schedule page closes a table it never opened")
            self.end_row()
            self.closed += self.tables.pop()
        elif tag == "h1" and self.heading is not None:
            self.headings.append(" ".join("".join(self.heading).split()))
            self.heading = None
        elif listing and tag in ("td", "th"):
            self.end_cell()
        elif listing and tag == "tr":
            self.end_row()
        elif listing and tag == "strong" and self.cell is not None and self.cell["strong"]:
            self.cell["strong"] -= 1

    def handle_data(self, data):
        if self.script:
            return
        self.visible.append(data)
        if self.heading is not None:
            self.heading.append(data)
        if self.cell is not None:
            self.cell["text"].append(data)
            if self.cell["strong"]:
                self.cell["name"].append(data)
        elif self.tables and self.tables[-1] and data.strip():
            raise SourceError("schedule table holds text outside its cells")
        elif LIST_DATE.search(" ".join(data.split())):
            raise SourceError("schedule dates appear outside the release table")

    def end_cell(self):
        if self.cell is not None:
            text, name = (" ".join("".join(self.cell[key]).split()) for key in ("text", "name"))
            self.row.append((self.cell["tag"], text, name))
            self.cell = None

    def end_row(self):
        self.end_cell()
        if self.row:
            self.rows.append(self.row)
        self.row = None


def list_releases(text, year, month):
    """The timed releases on one official List View page as `(New York time, title, release name)`, once the page
    proves it is that month's schedule: a heading names the month, its one release table has the Date, Time and
    Release columns and closes, every row is dated inside the month on a weekday that agrees, and the page states that
    its times are Eastern. A row without a time (a holiday) is no release."""
    table = ReleaseTable()
    table.feed(text)
    table.close()
    if table.lists != 1 or table.closed != 1 or table.tables or not table.rows:
        raise SourceError("schedule page lacks one complete release table")
    if f"{MONTHS[month - 1]} {year}" not in table.headings:
        raise SourceError("schedule page is not the requested month")
    if not EASTERN_NOTE.search(" ".join("".join(table.visible).split())):
        raise SourceError("schedule page does not state Eastern Time")
    header, *rows = table.rows
    if [cell[:2] for cell in header] != LIST_HEADER:
        raise SourceError("schedule table lacks the Date, Time and Release columns")
    releases = []
    for row in rows:
        if [cell[0] for cell in row] != ["td", "td", "td"]:
            raise SourceError("schedule row is not a date, a time and a release")
        (_, day_text, _), (_, clock_text, _), (_, title, name) = row
        day = list_date(day_text)
        if (day.year, day.month) != (year, month) or not title:
            raise SourceError("schedule row lies outside its month or names no release")
        if not clock_text:
            continue
        clock = LIST_TIME.fullmatch(clock_text)
        if not clock:
            raise SourceError("schedule row has no readable time")
        hour = int(clock[1]) % 12 + (12 if clock[3] == "PM" else 0)
        releases.append((datetime(day.year, day.month, day.day, hour, int(clock[2]), tzinfo=EASTERN), title, name))
    if not releases:
        raise SourceError("schedule page lists no releases")
    return releases


def failure(exc):
    return (str(exc) if isinstance(exc, (SourceError, ReleaseError, IssuerError, FedDecisionError))
            else f"malformed {type(exc).__name__}")


def bls_calendar(now, deadline, fetcher):
    """BLS releases scheduled today and at the next session: from the calendar file, else from the official monthly
    List View pages covering both dates. Returns `(events, url, reason, retrieved)`, the URL being the one actually
    read and the reason, on the fallback, why the file was not. When both fail, one SourceError names both."""
    deadline = min(deadline, time.monotonic() + BLS_SECONDS)
    try:
        body = fetcher(BLS, deadline)
        retrieved = datetime.now(timezone.utc)
        return calendar_events(body, now, retrieved), BLS, "", retrieved
    except (SourceError, ValueError, LookupError, UnicodeError, OverflowError) as exc:
        file_failure = failure(exc)
    days = (now.astimezone(EASTERN).date(), date.fromisoformat(next_session_date(now)))
    months = list(dict.fromkeys((day.year, day.month) for day in days))
    try:
        listed = []
        for year, month in months:
            text = fetcher(schedule_url(year, month), deadline)
            withdrawn = sorted(withdrawals(text).intersection(days))
            if withdrawn:
                raise SourceError(f"the page withdraws a release on {withdrawn[0].isoformat()}")
            listed += list_releases(text, year, month)
    # HTMLParser can still assert on input it was never meant to see; that is a malformed page, not a crash.
    except (SourceError, ValueError, LookupError, UnicodeError, OverflowError, AssertionError) as exc:
        raise SourceError(f"{file_failure}; monthly schedule: {failure(exc)}") from None
    retrieved = datetime.now(timezone.utc)
    events = release_events([release for release in listed if release[0].date() in days], retrieved)
    label = ", ".join(f"{year}-{month:02d}" for year, month in months)
    return events, schedule_url(*months[0]), f"monthly schedule {label}; calendar file: {file_failure}", retrieved


def bea_calendar(now, deadline, fetcher):
    """BEA's national GDP estimates, Personal Income and Outlays and International Trade scheduled today and at the next
    session, from its one schedule file: dates and titles only, never a figure. Returns `(events, url, reason,
    retrieved)` as `bls_calendar` does. There is no fallback page, retry or other host: a file that cannot be read whole
    is a SourceError, and no event of it is admitted."""
    deadline = min(deadline, time.monotonic() + BEA_SECONDS)
    body = fetcher(BEA, deadline)
    retrieved = datetime.now(timezone.utc)
    events = calendar_events(body, now, retrieved, "bea", "bea-event", bea_release, ics_text)
    return events, BEA, "", retrieved


def bea_collection(now, deadline, fetcher):
    """BEA for one run: one source record and the scheduled releases it admits. Returns `(record, events)`; when the
    file cannot be read the record is UNAVAILABLE with the reason and the events are none."""
    record = source("bea", "BEA release schedule", "calendar", BEA, now)
    try:
        events, record["url"], record["reason"], retrieved = bea_calendar(now, deadline, fetcher)
    except (SourceError, ValueError, LookupError, UnicodeError, OverflowError) as exc:
        record.update(status="UNAVAILABLE", reason=failure(exc))
        return record, []
    record.update(retrieved_at=retrieved.isoformat(), coverage_date=now.astimezone(EASTERN).date().isoformat())
    return record, events


def bea_actuals(events, now, deadline, fetcher):
    """The official values of each BEA release on today's schedule whose time has passed, from the release's own page,
    found through BEA's list of current releases. Off unless `bea_values` is on. Returns `(records, rows)` with one
    source record per release; whatever a page holds costs the run that release, never the run."""
    today = now.astimezone(EASTERN).date()
    due = [event for event in events if bea_values.identity(event.get("title")) and event.get("scheduled_at")
           and timestamp(event["scheduled_at"]) <= now
           and timestamp(event["scheduled_at"]).astimezone(EASTERN).date() == today]
    if not due or not optional_source_on("bea_values"):
        return [], []
    deadline = min(deadline, time.monotonic() + BEA_VALUE_SECONDS)
    listing, unlisted = None, ""
    try:
        listing = bounded_fetch(fetcher, bea_values.LISTING, deadline, RELEASE_SECONDS)
    except Exception as exc:
        unlisted = f"BEA's list of current releases was not read: {failure(exc)}"
    records, rows = [], []
    for event in due:
        family = bea_values.identity(event["title"])[0]
        spec = bea_values.SPECS[family]
        record = source(spec["source"], spec["name"], "release", bea_values.LISTING, now)
        record["coverage_date"] = today.isoformat()
        try:
            if [bea_values.identity(other["title"])[0] for other in due].count(family) > 1:
                raise ReleaseError("the calendar lists this release more than once today")
            if unlisted:
                raise SourceError(unlisted)
            url = bea_values.address(listing, event["title"])
            record["url"] = url
            release = bea_values.read_release(event, bounded_fetch(fetcher, url, deadline, RELEASE_SECONDS))
            retrieved = datetime.now(timezone.utc)
            rows += bea_values.release_rows(release, retrieved)
            event.update(status="RELEASED", published_at=release["released_at"].astimezone(timezone.utc).isoformat())
            record.update(retrieved_at=retrieved.isoformat(),
                          **(dict(status="DEGRADED", reason=release["note"]) if release["note"] else {}))
        except Exception as exc:
            record.update(status="UNAVAILABLE", reason=failure(exc))
        if record["id"] not in {other["id"] for other in records}:
            records.append(record)
    return records, rows


def bounded_fetch(fetcher, url, deadline, seconds):
    """`fetcher(url, deadline)`, abandoned after `seconds` whatever the host does. A socket timeout restarts with every
    byte, so a host that drips could hold a run far longer than its deadline; the added readers may not."""
    limit = min(deadline, time.monotonic() + seconds)
    answer = {}

    def read():
        try:
            answer["body"] = fetcher(url, limit)
        except Exception as exc:  # handed to the caller, who records it
            answer["error"] = exc
    thread = threading.Thread(target=read, daemon=True)
    thread.start()
    thread.join(max(0, limit - time.monotonic()))
    if "error" in answer:
        raise answer["error"]
    if "body" not in answer:
        raise SourceError(f"no complete answer within {seconds} seconds")
    return answer["body"]


def release_page(family, deadline, fetcher):
    """`(text, note)` of a family's release page. Bytes that are not UTF-8 are read as Windows-1252 only under the
    switch `release_page_encoding`, and the note says so; off, they fail as they always have."""
    url = FAMILIES[family]["url"]
    try:
        if family not in DEFAULT_ENABLED_FAMILIES:  # the two live families keep the request they were accepted with
            return bounded_fetch(fetcher, url, deadline, RELEASE_SECONDS), ""
        return fetcher(url, min(deadline, time.monotonic() + RELEASE_SECONDS)), ""
    except UnicodeDecodeError as exc:
        if not optional_source_on("release_page_encoding"):
            raise
        return legacy_text(exc)


def fed_decision(body, now, deadline, fetcher):
    """The FOMC decision of the last two days, if the press feed `body` lists one: `(records, rows)`. Off unless
    `fed_target_range` is on. Whatever the page does costs the run this value, never the run."""
    if body is None or not optional_source_on("fed_target_range"):
        return [], []
    record = None
    try:
        items = [(item.findtext("title"), item.findtext("link"), parsedate_to_datetime(item.findtext("pubDate")))
                 for item in xml_root(body).findall("./channel/item")]
        found = latest_statement(items, now)
        if found is None:
            return [], []
        url, published = found
        record = source(FED_STATEMENT, "Federal Reserve FOMC statement", "release", url, now)
        decision = read_statement(bounded_fetch(fetcher, url, deadline, FED_SECONDS), published)
        retrieved = datetime.now(timezone.utc)
        record.update(retrieved_at=retrieved.isoformat(),
                      coverage_date=published.astimezone(EASTERN).date().isoformat())
        return [record], decision_rows(decision, published, retrieved)
    except Exception as exc:
        if record is None:  # the feed itself; its own record already says what it held
            return [], []
        record.update(status="UNAVAILABLE", reason=failure(exc))
        return [record], []


def release_actuals(events, now, deadline, fetcher, enabled=None):
    """The official values of each BLS release on today's admitted calendar whose scheduled time has passed: one read
    of its family's fixed current-edition page, admitted only as that scheduled release. Returns `(rows, records)`,
    one source record per release read (or refused); a page that cannot be admitted leaves the event to stand alone."""
    rows, records = [], []
    for family, event, period in due_releases(events, now, enabled):
        spec = FAMILIES[family]
        record = source(spec["source"], spec["name"], "release", spec["url"], now)
        record["coverage_date"] = now.astimezone(EASTERN).date().isoformat()
        try:
            if event is None:
                raise ReleaseError("the calendar lists this release more than once today")
            page, encoding = release_page(family, deadline, fetcher)
            retrieved = datetime.now(timezone.utc)
            release = read_release(family, page, optional_source_on("cpi_prior_month"))
            check_release(release, event, period)
        # Whatever a page holds, it costs the run this release, never the run.
        except (SourceError, ValueError, LookupError, UnicodeError, ArithmeticError) as exc:
            record.update(status="UNAVAILABLE", reason=failure(exc))
        else:
            rows += release_rows(release, retrieved)
            # Only the page admitted as this scheduled release (its time, date and month all checked) moves the event
            # off SCHEDULED; a time that has merely passed never does.
            event["status"] = "RELEASED"
            event["published_at"] = release["released_at"].astimezone(timezone.utc).isoformat()
            # Revisions the release states but that did not read cleanly are left out; the record says so.
            record.update(retrieved_at=retrieved.isoformat(), **(dict(status="DEGRADED", reason=release["note"])
                                                                   if release["note"] else {}))
            if encoding:  # informational, as for a Treasury year file: the values stand, the diagnosis is on record
                record["reason"] = "; ".join(filter(None, [record["reason"], encoding]))
        records.append(record)
    return rows, records


def bls_collection(now, deadline, fetcher, enabled=None):
    """BLS for one run: the calendar (the file, else its official fallback pages; one source record either way), then
    the official values of today's releases whose time has passed. The admitted calendar is the only trigger for a
    release page: no calendar, no release read. Returns `(sources, events, observations)`."""
    record = source("bls", "BLS calendar", "calendar", BLS, now)
    try:
        events, record["url"], record["reason"], retrieved = bls_calendar(now, deadline, fetcher)
    except (SourceError, ValueError, LookupError, UnicodeError, OverflowError) as exc:
        record.update(status="UNAVAILABLE", reason=failure(exc))
        return [record], [], []
    record.update(retrieved_at=retrieved.isoformat(), coverage_date=now.astimezone(EASTERN).date().isoformat())
    if enabled is None:
        config = read_json(ROOT / "config/economic_actuals.json")
        enabled = config.get("enabled_families")
        if (not isinstance(enabled, list) or not enabled or any(family not in FAMILIES for family in enabled)
                or len(enabled) != len(set(enabled))):
            raise SourceError("economic actual reader allowlist is malformed")
    rows, records = release_actuals(events, now, deadline, fetcher, enabled)
    return [record, *records], events, rows


def stats_can_collection(now, deadline, fetcher):
    """Read the dated LFS event and archived Daily headline after explicit source enablement."""
    try:
        enabled = read_json(SOURCES_CONFIG).get("statcan_lfs", False)
    except (OSError, ValueError):
        return [], [], []
    if type(enabled) is not bool or not enabled:
        return [], [], []
    retrieved = datetime.now(timezone.utc)
    calendar = source("statcan-calendar", "Statistics Canada release calendar (planning schedule)", "calendar",
                      STATCAN_SCHEDULE, now)
    try:
        text = fetcher(STATCAN_SCHEDULE, deadline)
        retrieved = datetime.now(timezone.utc)
        event = lfs_schedule(text, now, retrieved)
    except (SourceError, StatisticsCanadaError, ValueError, UnicodeError, OverflowError) as exc:
        calendar.update(status="UNAVAILABLE", reason=failure(exc), retrieved_at=retrieved.isoformat())
        return [calendar], [], []
    calendar.update(retrieved_at=retrieved.isoformat(), coverage_date=now.astimezone(EASTERN).date().isoformat())
    if event is None:
        return [calendar], [], []
    period, url = event.pop("period"), event.pop("url")
    scheduled = datetime.fromisoformat(event["scheduled_at"].replace("Z", "+00:00"))
    target_dates = {now.astimezone(EASTERN).date().isoformat(), next_session_date(now)}
    if scheduled.astimezone(EASTERN).date().isoformat() not in target_dates:
        return [calendar], [], []
    events = [event]
    if scheduled > now:
        return [calendar], events, []
    actual = source("statcan-lfs", "Statistics Canada Labour Force Survey", "calendar", url, now)
    try:
        body = fetcher(url, deadline)
        actual_retrieved = datetime.now(timezone.utc)
        release = lfs_actual(body, scheduled, period)
        month_name = MONTHS[int(period[5:]) - 1]
        attribution = (f"Adapted from Statistics Canada, Labour Force Survey (The Daily), {month_name} {period[:4]}. "
                       "This does not constitute an endorsement of this product.")
        actual.update(name=attribution,
                      retrieved_at=actual_retrieved.isoformat(), coverage_date=scheduled.date().isoformat())
        common = dict(topic=release["title"], frequency="release", retrieved_at=actual_retrieved.isoformat(),
                      observed_at=release["published_at"], source_id="statcan-lfs", status="AVAILABLE", reason="",
                      reference_period=period)
        rows = [dict(common, id="statcan-lfs-employment-change", metric="Canadian employment change",
                     value=release["values"]["employment_change"], unit="persons",
                     baseline=("Canada, monthly seasonally adjusted employment change from Statistics Canada's LFS; "
                               "8:30 a.m. Eastern per the official release schedule")),
                dict(common, id="statcan-lfs-unemployment-rate", metric="Canadian unemployment rate",
                     value=release["values"]["unemployment_rate"], unit="percent",
                     baseline="Canada, Labour Force Survey unemployment rate, seasonally adjusted")]
        return [calendar, actual], events, rows
    except (SourceError, StatisticsCanadaError, ValueError, UnicodeError, OverflowError) as exc:
        actual.update(status="UNAVAILABLE", reason=failure(exc))
        return [calendar, actual], events, []


def fed_context(text, now):
    root = xml_root(text)
    if root.tag != "rss" or root.find("channel") is None:
        raise SourceError("malformed RSS")
    result = []
    for item in root.findall("./channel/item"):
        title, published = item.findtext("title"), item.findtext("pubDate")
        if not title or not published:
            raise SourceError("RSS item lacks title/publication time")
        when = parsedate_to_datetime(published)
        if when.tzinfo is None:
            raise SourceError("RSS publication lacks timezone")
        if now - timedelta(days=2) <= when <= now:
            result.append(dict(id=f"fed-item-{len(result)}", title=title[:400], source_id="fed",
                               published_at=when.isoformat(), status="AVAILABLE"))
    return result[:6]


def cuttingboard_record(raw, now, captured):
    result = dict(status="INVALID", reason="malformed or unsupported public contract",
                  source=CB, captured_at=captured.isoformat(), adapter_version="v0")
    try:
        if raw.get("schema_version") != "v2":
            return result
        generated = timestamp(raw["generated_at"])
        if generated > now:
            return result
        if (now-generated).total_seconds() > 5400:
            return dict(result, status="STALE", reason="source generation older than ninety minutes")
        if raw.get("session_date") != now.astimezone(EASTERN).date().isoformat():
            return dict(result, status="STALE", reason="source belongs to another session")
        state = raw.get("system_state")
        if not isinstance(state, dict):
            return result
        values = {"outcome": raw.get("outcome"), "permission": state.get("permission")}
        if any(v is not None and (not isinstance(v, str) or len(v) > 80) for v in values.values()):
            return result
        if state.get("outcome") is not None and state["outcome"] != values["outcome"]:
            return result
        generation = raw.get("generation_id")
        if generation is not None and not isinstance(generation, str):
            return result
        return dict(result, status="AVAILABLE", reason="", schema_version="v2",
                    generated_at=generated.isoformat(), generation_id=generation, **values)
    except (ValueError, KeyError, TypeError, AttributeError):
        return result


def _alpaca_request(path, params, deadline, key_id, secret_key):
    query = urlencode(params, doseq=True)
    request = Request(f"{ALPACA_DATA}{path}?{query}", headers={
        "APCA-API-KEY-ID": key_id,
        "APCA-API-SECRET-KEY": secret_key,
        "User-Agent": "MarketBrief/0.1 personal research",
    })
    opener = build_opener(SameHostRedirect())
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise SourceError("Alpaca collection deadline exceeded")
    try:
        with opener.open(request, timeout=min(20, remaining)) as response:
            payload = response.read(2_000_001)
            if len(payload) > 2_000_000:
                raise SourceError("Alpaca response size limit exceeded")
            return json.loads(payload.decode("utf-8"))
    except HTTPError as exc:
        raise SourceError(f"Alpaca HTTP {exc.code}") from None
    except (URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError):
        raise SourceError("Alpaca network or response failure") from None


DISTRIBUTION_TYPES = "cash_dividend,capital_gains_distribution"
# The provider selects by its own processing date (in practice the payment date), not the ex-date: SPY goes ex on
# 2026-12-18 and is paid on 2027-01-29. An ex-date can also follow its payment (due bills), hence the days before.
DISTRIBUTION_WINDOW = (timedelta(days=-7), timedelta(days=60))
DISTRIBUTION_ANSWER = {}  # {day: records}: one run is one process, and both lines read the one answer
DISTRIBUTION_GROUPS = ("cash_dividends", "capital_gains_distributions")


def distribution_rows(payload):
    """The provider's distribution records from a corporate-actions answer, each tagged with its `record_type`, the
    same record listed twice kept once. An answer that is not one complete, readable list raises: it never reads as
    "no distribution" (MI-INTEGRITY-01-R1, DB-01). So does one that lists a record id twice with different contents:
    which of the two is right cannot be known, and keeping whichever came first would make the result depend on the
    answer's order (MI-FOUNDATION-02-R1)."""
    actions = payload.get("corporate_actions") if isinstance(payload, dict) else None
    groups = [actions.get(name, []) for name in DISTRIBUTION_GROUPS] if isinstance(actions, dict) else [None]
    if payload.get("next_page_token", "absent") if isinstance(payload, dict) else True:
        raise SourceError("corporate-actions answer is not a complete list")
    if not all(isinstance(rows, list) and all(isinstance(row, dict) and isinstance(row.get("symbol"), str)
                                              for row in rows) for rows in groups):
        raise SourceError("corporate-actions answer is not a readable list")
    found, seen = [], {}
    for name, rows in zip(DISTRIBUTION_GROUPS, groups):
        for row in rows:
            tagged = dict(row, record_type=name)
            if row.get("id") and row["id"] in seen:
                if seen[row["id"]] != tagged:
                    raise SourceError(f"corporate-actions answer lists record {row['id']} twice with different "
                                      "contents")
                continue
            if row.get("id"):
                seen[row["id"]] = tagged
            found.append(tagged)
    return found


def cash_distributions(payload, day):
    """`(paid, undated)` as the provider alone states them: `{symbol: dollars a share}` going ex on `day` (ISO), and
    the symbols with a distribution on file that has no ex-date yet. A record without a usable dollar amount gives
    None. Never applied as it stands: the provider's total can be a part of the payment (`distribution_gate`)."""
    paid, undated = {}, set()
    for row in distribution_rows(payload):
        symbol = row["symbol"]
        if not row.get("ex_date"):
            undated.add(symbol)
        if row.get("ex_date") != day:
            continue
        legs = [row[key] for key in ("rate", "long_term_rate", "short_term_rate") if row.get(key) is not None]
        usable = (legs and all(finite_number(leg) and leg >= 0 for leg in legs) and sum(legs) > 0
                  and (row.get("currency") or "USD") == "USD")
        paid[symbol] = paid.get(symbol, 0) + sum(legs) if usable and paid.get(symbol, 0) is not None else None
    return paid, undated


def alpaca_distributions(day, deadline, key_id, secret_key, as_of=None):
    """The session's distributions for every fund and share the run prices, from one request shared by the analyst's
    prints and the country-fund line, passed through the issuer-record gate (`distribution_gate.verify`): only a
    distribution the provider and an admitted issuer record agree on is in `paid`. The provider does not promise when
    an announced action appears, and leaves incomplete records out unless asked (`data_quality`), so an empty answer
    means none is on file, never that none exists. A failed request is not kept. `as_of` is the run's own time: an
    issuer record admitted later is not used. `retrieved_at` in the result is when the provider's answer arrived (the
    answer is asked for once per run and shared, and so is its time)."""
    if day not in DISTRIBUTION_ANSWER:
        from .glance import CODES  # glance imports this module
        on = date.fromisoformat(day)
        rows = distribution_rows(_alpaca_request("/v1/corporate-actions", {
            "symbols": ",".join((*ALPACA_UNIVERSE, *CODES)), "types": DISTRIBUTION_TYPES, "data_quality": "all",
            "start": (on + DISTRIBUTION_WINDOW[0]).isoformat(), "end": (on + DISTRIBUTION_WINDOW[1]).isoformat(),
            "limit": 1000,
        }, deadline, key_id, secret_key))
        DISTRIBUTION_ANSWER.clear()
        DISTRIBUTION_ANSWER[day] = (rows, datetime.now(timezone.utc))
    rows, received = DISTRIBUTION_ANSWER[day]
    return dict(distribution_gate.verify(rows, day, distribution_gate.load_records(), as_of),
                retrieved_at=received)


def _bar_date(value):
    return timestamp(value).date().isoformat()


def _alpaca_history(payload, now, retrieved_at, source_id, feed=None):
    """`feed` is `sip` for bars of all US exchanges, and each history then says so; IEX bars carry no such mark."""
    histories = []
    for symbol, bars in payload.get("bars", {}).items():
        rows = [(bar.get("t"), bar.get("c"), bar) for bar in bars
                if isinstance(bar, dict) and isinstance(bar.get("t"), str)
                and finite_number(bar.get("c"))]
        rows = [(date, close, bar) for date, close, bar in rows
                if date[:10] < now.date().isoformat()]
        rows.sort(key=lambda row: row[0])
        rows = rows[-65:]
        if not rows:
            continue
        dates = [_bar_date(date) for date, _, _ in rows]
        closes = [close for _, close, _ in rows]
        # The same bars' open, high and low, for the chart's prior-session range only. They ride with the history
        # or not at all: one bar that is not a coherent range costs the symbol its range, never a close.
        ranges = ohlc_ranges(dict(dates=dates, closes=closes, opens=[bar.get("o") for _, _, bar in rows],
                                  highs=[bar.get("h") for _, _, bar in rows],
                                  lows=[bar.get("l") for _, _, bar in rows]))
        histories.append(dict(id=f"history-{symbol}", symbol=symbol, dates=dates, closes=closes,
                              adjustment="split", session="regular_close", source_id=source_id,
                              retrieved_at=retrieved_at.isoformat(), **(ranges or {}),
                              **(dict(feed=feed) if feed else {})))
    return histories


def finite_number(value):
    return isinstance(value, (int, float)) and value == value and value not in (float("inf"), float("-inf"))


PRIOR_CLOSE_TOLERANCE = 0.001  # relative; a split-adjusted bar against a raw one differs by far more
# The same check when the history holds the close of all US exchanges and the snapshot IEX's own last trade: the two are
# different prices of one share. Chosen looking back: they were at most 0.41% apart from August to December 2026.
OFFICIAL_CLOSE_TOLERANCE = 0.01


def _snapshot_prior_close(snapshot, trade_date):
    """The snapshot's own last completed daily bar before the trade's date, as `(date, close)`.

    Before the open Alpaca's `prevDailyBar` is two sessions back and `dailyBar` is the last completed session;
    once the session trades, `dailyBar` is today's bar in progress and `prevDailyBar` is the last completed one.
    The bar that may stand as prior close is therefore the latest one dated before the trade, never a fixed field.
    """
    candidates = []
    for field in ("dailyBar", "prevDailyBar"):
        bar = snapshot.get(field) or {}
        if isinstance(bar.get("t"), str) and finite_number(bar.get("c")):
            try:
                day = _bar_date(bar["t"])
            except ValueError:
                continue
            if day < trade_date:
                candidates.append((day, bar["c"]))
    return max(candidates) if candidates else (None, None)


def _alpaca_intraday(payload, histories, now, retrieved_at, source_id, missing=None, prior_session=None,
                     recovered=(), adjustments=None, withheld=None, received=None, adjusted_at=None):
    """Current prints from one snapshot response. `missing`, when given, receives {symbol: reason} for every
    symbol the response reported but this function did not admit, so no drop is silent.

    The prior close is the last completed regular session's daily bar, with an explicit session date. Where the
    history carries that bar (the main collection), it is the authority: the snapshot's own bar for the same date
    must agree with it, and the date must be the exchange's prior session (`prior_session`) when one is supplied.
    Where no history is carried (the Glance proxies), the snapshot's latest bar dated before the trade stands, if it is
    the prior session's: measured from an older close, a change of several sessions would be shown as the day's.
    `adjustments` (the gate's verified structures, `distribution_gate.verify`) hold what each symbol pays to holders
    before this session: the prior close is compared less that amount. The row carries the structure as
    `distribution` and the label `adjustment` (`split_dividend`, from `distribution_gate.adjustment_label`), and its
    baseline prose is generated from the structure, for readers. `withheld` names a distribution the gate did not
    verify: that print stays the price change, says why, and carries the gate's withheld structure (nothing removed).
    `received` {symbol: when the response carrying its trade arrived} stamps a trade looked up after the snapshot by
    its own lookup, never by the earlier snapshot time (`retrieved_at`); `adjusted_at` is when the distributions answer
    arrived, a required input of an adjusted print.
    An unavailable or inconsistent prior close drops the print; an older close is never substituted.
    """
    observations = []
    missing = {} if missing is None else missing
    by_symbol = {row["symbol"]: row for row in histories}
    for symbol, snapshot in payload.items():
        trade = snapshot.get("latestTrade") or {}
        observed_at = trade.get("t")
        price = trade.get("p")
        if symbol not in by_symbol:
            missing[symbol] = "no prior-close history"
            continue
        if not finite_number(price) or not observed_at:
            missing[symbol] = "no trade or prior close in the snapshot"
            continue
        when = timestamp(observed_at)
        stamped = (received or {}).get(symbol, retrieved_at)
        # Bounded by the response that reported the trade, not the run's start: the snapshot is requested seconds
        # after the run begins, and the busiest tickers trade in that gap most often (W41: SPY absent on 20 of 35
        # in-session pages; at 4:01 PM after-hours trading is thin). A trade later than its own response is a
        # clock fault.
        if when.date() != now.date():
            missing[symbol] = "no IEX trade yet this session"
            continue
        if when > stamped:
            missing[symbol] = "trade stamped after the snapshot response"
            continue
        # The trade belongs to the New York session of its Eastern date: an 8:30 PM ET after-hours trade is stamped
        # after midnight UTC but is still that session's trade, and its prior close is the session before it.
        trade_date = when.astimezone(EASTERN).date().isoformat()
        bar_date, bar_close = _snapshot_prior_close(snapshot, trade_date)
        history = by_symbol[symbol]
        if history.get("closes") and history.get("dates"):
            if prior_session:
                if prior_session not in history["dates"]:
                    missing[symbol] = (f"daily bars stale: history through {history['dates'][-1]}, "
                                       f"prior session {prior_session}")
                    continue
                close_date = prior_session
                close = history["closes"][history["dates"].index(prior_session)]
            else:
                close_date, close = history["dates"][-1], history["closes"][-1]
            # The snapshot's own last completed bar is a cross-check, never the authority. Dated the same session,
            # it must agree (a split-adjusted bar against a raw one does not). Dated later, the snapshot claims a
            # completed session the exchange calendar does not have, so nothing stands. Dated earlier or undated,
            # the snapshot is simply behind the history and the history stands.
            if bar_date and bar_date > close_date:
                missing[symbol] = (f"snapshot bar dated {bar_date} after the prior session {close_date}; "
                                   "no prior close admitted")
                continue
            tolerance = OFFICIAL_CLOSE_TOLERANCE if history.get("feed") == "sip" else PRIOR_CLOSE_TOLERANCE
            if bar_date == close_date and abs(bar_close - close) > tolerance * abs(close):
                missing[symbol] = (f"prior close basis mismatch for {close_date}: snapshot {bar_close} vs "
                                   f"daily bar {close} (adjustment or corporate action)")
                continue
        else:
            close_date, close = bar_date, bar_close
        if not finite_number(close) or not close or not close_date:
            missing[symbol] = "no trade or prior close in the snapshot"
            continue
        if prior_session and close_date != prior_session:
            missing[symbol] = f"the last close held is of {close_date}, not of the prior session, {prior_session}"
            continue
        value = 100 * (price / close - 1)
        if not finite_number(value):
            missing[symbol] = "no trade or prior close in the snapshot"
            continue
        paid_note, basis, structure = "", PRICE_ONLY, {}
        if history.get("feed") == "sip":
            # The mark, not the words, keeps a print less a payout apart from one measured from IEX's close.
            paid_note, basis, structure = ", all US exchanges", PRICE_OFFICIAL, dict(close_feed="sip")
        adjusted = (adjustments or {}).get(symbol)
        if distribution_gate.adjustment_label(adjusted):
            paid = adjusted["removed"]
            if not paid < close:
                missing[symbol] = "went ex-distribution this session; no usable amount"
                continue
            paid_note += f"; price alone {value:+.2f}%"
            # The baseline is part of a measurement's identity: an adjusted change is never compared with a price-only
            # one, the analyst is told which rows differ, and the evidence ledger prints it. The structure is the
            # authority; the prose is generated from it.
            basis = distribution_gate.baseline_text(basis, adjusted)
            structure.update(adjustment=distribution_gate.adjustment_label(adjusted), distribution=adjusted)
            value = 100 * (price / (close - paid) - 1)
            stamped = max(stamped, adjusted_at) if adjusted_at else stamped
        elif symbol in (withheld or {}):
            # Gated out (`distribution_gate`): the price change stands, a price-only measurement, and says why.
            paid_note += f"; {distribution_gate.WITHHELD_NOTE}: {withheld[symbol]}"
            if adjusted:
                structure.update(distribution=adjusted)
        observations.append(dict(id=f"{symbol}-intraday", topic=symbol, metric="premarket return",
            value=value, unit="%", baseline=basis,
            frequency="intraday", observed_at=observed_at, retrieved_at=stamped.isoformat(),
            source_id=source_id, status="AVAILABLE",
            reason=(f"feed=IEX; {RECOVERED_TRADE if symbol in recovered else 'latest trade timestamp'}; "
                    f"prior close {close_date} regular session{paid_note}"), **structure))
    return observations


PRICE_ONLY = "Alpaca IEX latest trade versus previous regular close"
# With `official_prior_close` on. Another basis, so never compared with a row of the old one; the ending is the same.
PRICE_OFFICIAL = "Alpaca IEX latest trade, prior close from all US exchanges, versus previous regular close"
RECOVERED_TRADE = "last regular-session trade at or before the close, from IEX historical trades"


def _regular_session_trades(snapshots, now, deadline, key_id, secret_key):
    """After the close, each snapshot whose latest trade came after it (after-hours, which admission refuses) gets
    that symbol's last IEX trade at or before the regular-session close instead (WP-MB-TRUTH-01).

    Returns `(snapshots, recovered, failures)`: a copy with those trades in place of the after-hours ones, `recovered`
    {symbol replaced: when its lookup's response arrived}, and `{symbol: reason}` for every lookup that found nothing
    usable. A trade outside the session, or an
    answer that is not one, is never used: the after-hours trade then stays, and admission refuses it as before.
    """
    session = xcals.get_calendar("XNYS")
    day = now.astimezone(EASTERN).date().isoformat()
    if not session.is_session(day):
        return snapshots, {}, {}
    opening = session.session_open(day).to_pydatetime()
    closing = session.session_close(day).to_pydatetime()
    if now < closing:
        return snapshots, {}, {}
    replaced, recovered, failures = dict(snapshots), {}, {}
    for symbol, snapshot in snapshots.items():
        trade = (snapshot or {}).get("latestTrade") or {}
        try:
            after_hours = isinstance(trade.get("t"), str) and timestamp(trade["t"]) > closing
        except ValueError:
            continue
        if not after_hours:
            continue
        try:
            answer = _alpaca_request(f"/v2/stocks/{symbol}/trades", {
                "start": opening.isoformat().replace("+00:00", "Z"),
                "end": closing.isoformat().replace("+00:00", "Z"),
                "limit": 1, "feed": "iex", "sort": "desc",
            }, deadline, key_id, secret_key)
            answered = datetime.now(timezone.utc)  # this lookup's own response time, never the snapshot's
        except SourceError as exc:
            failures[symbol] = str(exc)
            continue
        # The answer must name the symbol asked for: another instrument's price never meets this one's prior close.
        found = answer.get("trades") if isinstance(answer, dict) and answer.get("symbol") == symbol else None
        last = found[0] if isinstance(found, list) and found and isinstance(found[0], dict) else {}
        try:
            when = timestamp(last["t"]) if isinstance(last.get("t"), str) else None
        except ValueError:
            when = None
        if when is None or not opening <= when <= closing or not finite_number(last.get("p")):
            failures[symbol] = "no regular-session trade returned"
            continue
        replaced[symbol] = dict(snapshot, latestTrade=dict(last))
        recovered[symbol] = answered
    return replaced, recovered, failures


def alpaca_probe(now, symbols=("SPY", "QQQ"), key_id=None, secret_key=None, fetcher=_alpaca_request):
    key_id = key_id or os.environ.get("APCA_API_KEY_ID")
    secret_key = secret_key or os.environ.get("APCA_API_SECRET_KEY")
    if not key_id or not secret_key:
        raise SourceError("Alpaca credentials are not configured")
    deadline = time.monotonic() + 45
    symbols = tuple(dict.fromkeys(symbols))
    snapshots = fetcher("/v2/stocks/snapshots", {"symbols": ",".join(symbols), "feed": "iex"},
                        deadline, key_id, secret_key)
    retrieved = datetime.now(timezone.utc)  # stamped when the response arrives (MI-FOUNDATION-02-R1)
    bars = fetcher("/v2/stocks/bars", {
        "symbols": ",".join(symbols), "timeframe": "1Day", "start": (now - timedelta(days=120)).date().isoformat(),
        "end": now.date().isoformat(), "limit": 10000 if len(symbols) > 2 else 200,
        "adjustment": "split", "feed": "iex", "sort": "asc",
    }, deadline, key_id, secret_key)
    snapped = datetime.now(timezone.utc)
    histories = _alpaca_history(bars, now, snapped, "alpaca-daily")
    return dict(authenticated=True, provider="Alpaca Trading API", plan="Basic", feed="IEX",
                snapshot_symbols=sorted(snapshots), historical_symbols=sorted(h["symbol"] for h in histories),
                historical_sessions={h["symbol"]: len(h["dates"]) for h in histories},
                historical_ranges={h["symbol"]: [h["dates"][0], h["dates"][-1]] for h in histories},
                intraday_symbols=sorted(r["topic"] for r in _alpaca_intraday(
                    snapshots, histories, now, snapped, "alpaca-iex")),
                retrieved_at=retrieved.isoformat())


def missing_prints(missing, symbols):
    """`no current print for 3 of 21 symbols — SPY, AAPL (no IEX trade yet this session); GDX (no prior-close
    history)`: symbols in universe order, grouped by reason."""
    groups = {}
    for symbol in [s for s in symbols if s in missing] + [s for s in missing if s not in symbols]:
        groups.setdefault(missing[symbol], []).append(symbol)
    detail = "; ".join(f"{', '.join(names)} ({reason})" for reason, names in groups.items())
    return f"no current print for {len(missing)} of {len(symbols)} symbols — {detail}"


def _priced(path, params, symbols, extra, field, deadline, key_id, secret_key):
    """One price request for the page's `symbols` and, on the same request, the display-only `extra` ones (`beneath`):
    `(the answer as if only `symbols` had been asked for, every row of the wider answer or None)`. The wider request has
    ten seconds of its own; if it fails in any way, or lacks one of `symbols`, they are asked for alone, exactly as
    without the extras."""
    if extra:
        try:
            answer = _alpaca_request(path, beneath.widened(params, symbols, extra),
                                     min(deadline, time.monotonic() + 10), key_id, secret_key)
            return beneath.split(answer, symbols, field, params.get("start"))
        except Exception:  # noqa: BLE001 - optional symbols never cost the page its prices
            pass
    return _alpaca_request(path, dict(params, symbols=",".join(symbols)), deadline, key_id, secret_key), None


SIP_DELAY = timedelta(minutes=16)  # without a subscription the provider answers only for times 15 minutes old or more


def _daily_bars(now, symbols, extra, deadline, key_id, secret_key):
    """The daily bars every close comes from: `(answer, the wider answer's rows, feed, why not all exchanges)`.

    A daily bar of the `iex` feed ends with the last trade on that one exchange before 4:00 PM. The closing auction,
    whose price is the close everyone else means, is held on the listing exchange and is never in it. With
    `official_prior_close` on, the bars of all US exchanges (`feed=sip`) are asked for instead, as history: the request
    ends sixteen minutes ago. An answer that is refused, incomplete or not yet through the prior session is not used
    for any symbol, so one page never mixes the two closes: IEX's bars are then asked for as before, and the source
    says so."""
    params = {"symbols": "", "timeframe": "1Day",
              "start": (now - timedelta(days=120)).date().isoformat(), "end": now.date().isoformat(),
              "limit": 10000, "adjustment": "split", "feed": "iex", "sort": "asc"}
    refused = ""
    if experiments.analysis_enabled("official_prior_close"):
        end = (now - SIP_DELAY).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        try:
            answer, more = _priced("/v2/stocks/bars", dict(params, feed="sip", end=end), symbols, extra, "bars",
                                   min(deadline, time.monotonic() + 30), key_id, secret_key)
            held, last = answer.get("bars") if isinstance(answer, dict) else None, prior_session_date(now)
            if not isinstance(held, dict) or answer.get("next_page_token"):
                raise SourceError("not one whole answer")
            short = [s for s in symbols if not any(isinstance(bar, dict) and str(bar.get("t"))[:10] == last
                                                   and finite_number(bar.get("c")) for bar in held.get(s) or ())]
            if short:
                raise SourceError(f"no close of {last} for {', '.join(short)}")
            return answer, more, "sip", ""
        except (SourceError, TypeError) as exc:  # TypeError: a bar list that is no list
            refused = str(exc)
    answer, more = _priced("/v2/stocks/bars", params, symbols, extra, "bars", deadline, key_id, secret_key)
    return answer, more, None, refused


def alpaca_collect(now, symbols=ALPACA_UNIVERSE, key_id=None, secret_key=None):
    key_id = key_id or os.environ.get("APCA_API_KEY_ID")
    secret_key = secret_key or os.environ.get("APCA_API_SECRET_KEY")
    if not key_id or not secret_key:
        return dict(sources=[source("alpaca-daily", "Alpaca daily bars", "price", ALPACA_DATA, now,
            "UNAVAILABLE", "credentials are not configured", expected_freshness="PRIOR_CLOSE"),
            source("alpaca-iex", "Alpaca IEX current data", "quote", ALPACA_DATA, now,
            "UNAVAILABLE", "credentials are not configured", expected_freshness="LIVE")],
            observations=[], history=[])
    deadline = time.monotonic() + 90
    symbols = tuple(dict.fromkeys(symbols))
    beneath.HELD.clear()
    extra, more_bars = beneath.extras(symbols), None  # display only, switch off: nothing is added to a request
    # Every response is stamped when it arrives, and a source by the last input it needed (MI-FOUNDATION-02-R1,
    # Astra "Clocks"): the history was stamped before the bars were asked for, and a trade recovered after the close
    # carried the earlier snapshot time. The run's start (`now`) stays on a source that was never asked.
    daily = source("alpaca-daily", "Alpaca historical daily bars · IEX feed", "price", ALPACA_DATA,
                   now, expected_freshness="PRIOR_CLOSE", provider="Alpaca Trading API", feed="IEX",
                   plan="Basic", data_delay="historical daily; feed entitlement returned by account")
    intraday = source("alpaca-iex", "Alpaca current equity data · IEX feed", "quote", ALPACA_DATA,
                      now, expected_freshness="LIVE", provider="Alpaca Trading API", feed="IEX",
                      plan="Basic", data_delay="IEX real-time when timestamped current")
    try:
        bars, more_bars, feed, refused = _daily_bars(now, symbols, extra, deadline, key_id, secret_key)
        retrieved = datetime.now(timezone.utc)
        daily["retrieved_at"] = retrieved.isoformat()
        histories = _alpaca_history(bars, now, retrieved, "alpaca-daily", feed)
        if feed:
            daily.update(name="Alpaca historical daily bars · all US exchanges", feed="SIP")
        elif refused:
            daily.update(status="DEGRADED", reason=f"closes of all US exchanges not returned ({refused}); IEX's own "
                                                   "last trades before the close stand for them")
        daily["coverage_date"] = max((h["dates"][-1] for h in histories), default=None)
        daily["coverage_symbols"] = len(histories)
    except SourceError as exc:
        daily.update(status="UNAVAILABLE", reason=str(exc), retrieved_at=datetime.now(timezone.utc).isoformat())
        histories = []
    try:
        # Without their history the extra symbols have no use, so they are not asked for again.
        snapshots, more = _priced("/v2/stocks/snapshots", {"symbols": "", "feed": "iex"}, symbols,
                                  extra if more_bars else (), None, deadline, key_id, secret_key)
        # The snapshot's own observation window closes when its response arrives: that moment bounds every trade
        # it reports and is when this source was checked.
        snapped = datetime.now(timezone.utc)
        if more:
            beneath.HELD.update(now=now, extra=extra, bars=more_bars, retrieved=retrieved, snapshots=more,
                                snapped=snapped, feed=feed)
        snapshots, recovered, lookups = _regular_session_trades(snapshots, snapped, deadline, key_id, secret_key)
        last_input = max([snapped, *recovered.values()])
        missing, distributions, unchecked, withheld, adjustments, adjusted_at = {}, {}, [], None, None, None
        if experiments.analysis_enabled("distribution_adjusted_prints"):
            try:
                day = now.astimezone(EASTERN).date().isoformat()
                verdict = alpaca_distributions(day, deadline, key_id, secret_key, now)
                adjusted_at = verdict["retrieved_at"]
                last_input = max(last_input, adjusted_at)
                distributions = {s: v for s, v in verdict["paid"].items() if s in symbols}
                adjustments = {s: v for s, v in verdict["adjustments"].items() if s in symbols}
                withheld = {s: why for s, why in verdict["withheld"].items() if s in symbols}
                undated = sorted(verdict["undated"].intersection(symbols))
                removed = ", ".join(f"{name} ${paid:.4f}" for name, paid in sorted(distributions.items()))
                intraday["reason"] = (f"distributions removed for {day}: {removed or 'none'} (only one the price "
                                      "provider and an issuer record agree on); no record is not proof of none")
                unchecked += [f"distribution not removed for {name}: {why}; its change is price alone"
                              for name, why in sorted(withheld.items())]
                if undated:
                    unchecked.append(f"a distribution is on file without its ex-date for {', '.join(undated)}; "
                                     "changes are price alone")
            except SourceError as exc:
                unchecked = [f"distributions not checked ({exc}); changes are price alone"]
        intraday["retrieved_at"] = last_input.isoformat()
        observations = _alpaca_intraday(snapshots, histories, now, snapped, "alpaca-iex", missing,
                                         prior_session=prior_session_date(now), recovered=set(recovered),
                                         adjustments=adjustments, withheld=withheld, received=recovered,
                                         adjusted_at=adjusted_at)
        missing.update({symbol: "not returned by the snapshot" for symbol in symbols if symbol not in snapshots})
        intraday["coverage_symbols"] = len(observations)
        if not observations:
            intraday.update(status="UNAVAILABLE", reason="no current IEX trade timestamps returned")
        elif missing or lookups or unchecked:
            # A partial snapshot is not "Available": the Sources drawer, Coverage limitations and the analyst's
            # source list name every symbol without a current print and why, and every close lookup that failed.
            notes = [missing_prints(missing, symbols)] if missing else []
            notes += ["last regular-session trade not found for "
                      + "; ".join(f"{name} ({why})" for name, why in lookups.items())] if lookups else []
            notes += unchecked
            notes += [intraday["reason"]] if intraday["reason"] else []
            intraday.update(status="DEGRADED", reason="; ".join(notes))
    except SourceError as exc:
        intraday.update(status="UNAVAILABLE", reason=str(exc))
        observations = []
    return dict(sources=[daily, intraday], observations=observations, history=histories)


def collect_live(now, include_cuttingboard=False, fetcher=fetch):
    raw = dict(mode="LIVE", sources=[], observations=[], history=[], events=[], context_items=[], rates_history={})
    deadline = time.monotonic() + 120
    history_note, fed_body = "", None
    year = now.astimezone(EASTERN).year
    jobs = [
        ("treasury", "US Treasury", "economic_series", TREASURY, treasury_url(year)),
        ("bls", "BLS calendar", "calendar", BLS, BLS),
        ("fed", "Federal Reserve releases", "news", FED, FED),
        # After the calendar and the Fed, so a slow Treasury host can never spend their share of the deadline.
        ("treasury-real", "US Treasury real yields", "economic_series", TREASURY, treasury_real_url(year)),
    ]
    if not real_yields_on():
        jobs.pop(3)
        raw["sources"].append(source("treasury-real", "US Treasury real yields", "economic_series", TREASURY, now,
                                     "UNAVAILABLE", "switched off in config/sources.json"))
    for ident, name, kind, url, request_url in jobs:
        record = source(ident, name, kind, url, now)
        fallback, merged, year_note = "", False, ""
        try:
            if ident == "bls":
                sources, events, rows = bls_collection(now, deadline, fetcher)
                raw["sources"].extend(sources)
                raw["events"].extend(events)
                raw["observations"].extend(rows)
                sources, events, rows = stats_can_collection(now, deadline, fetcher)
                raw["sources"].extend(sources)
                raw["events"].extend(events)
                raw["observations"].extend(rows)
                continue
            if ident in ("treasury", "treasury-real"):
                build = treasury_url if ident == "treasury" else treasury_real_url
                body, year_note = treasury_year_text(fetcher, build, year, deadline, now)
            else:
                body = fetcher(request_url, deadline)
            if ident in ("treasury", "treasury-real"):
                entries = treasury_entries(body, now)
                if len(entries) < 2:
                    # Early January: this year's feed holds fewer than two entries before today, so the previous
                    # year's feed supplies the level or its prior entry. This year's entries win a duplicate date.
                    previous = treasury_url if ident == "treasury" else treasury_real_url
                    merged = True
                    try:
                        entries = [*treasury_entries(fetcher(previous(year - 1), deadline), now), *entries]
                    except (SourceError, ValueError, ET.ParseError, UnicodeError, OverflowError) as exc:
                        fallback = f"previous year's feed failed ({failure(exc)})"
            if ident == "treasury" and not merged:
                # The rates history needs the previous year's entries too (a 20-session volatility placed in its
                # trailing 252 values). Its failure costs only the history's depth, which the record states.
                try:
                    entries = [*treasury_entries(fetcher(treasury_url(year - 1), deadline), now), *entries]
                except (SourceError, ValueError, ET.ParseError, UnicodeError, OverflowError) as exc:
                    history_note = f"previous year's feed failed ({failure(exc)}), so the history is shorter"
            retrieved = datetime.now(timezone.utc)
            record["retrieved_at"] = retrieved.isoformat()
            if ident == "treasury":
                if fallback and not entries:
                    raise SourceError("; ".join(["no prior daily yield observation", year_note, fallback]
                                                if year_note else ["no prior daily yield observation", fallback]))
                raw["observations"].extend(yield_rows(entries, retrieved))
                raw["rates_history"]["treasury"] = dict(source_id="treasury", retrieved_at=retrieved.isoformat(),
                    series=treasury_series(entries, NOMINAL_FIELDS, NOMINAL_KEEP), note=history_note)
                if fallback:
                    # The level stands; the missing change is reported, never silently dropped.
                    record.update(status="DEGRADED", reason=f"{fallback}, so no daily yield change")
            elif ident == "treasury-real":
                if fallback and not entries:
                    raise SourceError("; ".join(["no prior daily real yield observation", year_note, fallback]
                                                if year_note else ["no prior daily real yield observation", fallback]))
                raw["observations"].extend(real_yield_rows(entries, retrieved))
                raw["rates_history"]["treasury-real"] = dict(
                    source_id="treasury-real", retrieved_at=retrieved.isoformat(),
                    series=treasury_series(entries, REAL_FIELDS, REAL_KEEP), note="")
                if fallback:
                    # The level stands; the missing change is reported, never silently dropped.
                    record.update(status="DEGRADED", reason=f"{fallback}, so no daily real yield change")
            if year_note and not record["reason"]:
                record["reason"] = year_note  # informational: the source stays available, the diagnosis is on record
            if ident in ("treasury", "treasury-real"):
                # Any required maturity the latest entry lacks, or staleness it carries: the source's own health, so a
                # fetched-but-useless file is never recorded as plainly available.
                problems = treasury_health(entries, NOMINAL_REQUIRED if ident == "treasury" else REAL_REQUIRED, now)
                if problems:
                    record.update(status="DEGRADED", reason="; ".join(filter(None, [record["reason"], *problems])))
            else:
                raw["context_items"].extend(fed_context(body, now))
                fed_body = body
        except (SourceError, ValueError, ET.ParseError, UnicodeError, OverflowError) as exc:
            record.update(status="UNAVAILABLE", reason=failure(exc))
        raw["sources"].append(record)
    for kind, url in FUNDING.items():
        # Overnight funding: the New York Fed's own published reference rates, after the Treasury feeds.
        record = source(f"nyfed-{kind}", f"New York Fed {FUNDING_NAMES[kind]}", "economic_series", url, now)
        try:
            series = funding_series(fetcher(url, deadline), kind, now)
            retrieved = datetime.now(timezone.utc)
            record["retrieved_at"] = retrieved.isoformat()
            raw["observations"].extend(funding_rows(series, kind, retrieved))
            raw["rates_history"][f"nyfed-{kind}"] = dict(source_id=f"nyfed-{kind}",
                                                          retrieved_at=retrieved.isoformat(), series=series, note="")
        except (SourceError, ValueError, UnicodeError, OverflowError) as exc:
            record.update(status="UNAVAILABLE", reason=failure(exc))
        raw["sources"].append(record)
    bea_record, bea_events = bea_collection(now, deadline, fetcher)
    raw["sources"].append(bea_record)
    raw["events"].extend(bea_events)
    bea_records, bea_rows = bea_actuals(bea_events, now, deadline, fetcher)
    raw["sources"].extend(bea_records)
    raw["observations"].extend(bea_rows)
    for ident, name, url in (
        ("fed-calendar", "Fed calendar", "https://www.federalreserve.gov/newsevents/calendar.htm"),
    ):
        raw["sources"].append(source(ident, name, "calendar", url, now, "UNAVAILABLE",
                                    "not automated in this slice; sourced input supported"))
    equity = alpaca_collect(now)
    raw["sources"].extend(equity["sources"])
    raw["observations"].extend(equity["observations"])
    raw["history"].extend(equity["history"])
    # This optional feed can consume two request timeouts; collect it after the time-sensitive Alpaca snapshots.
    issuer = source("nvidia-ir", NVIDIA_NAME, "news", NVIDIA_IR, now)
    try:
        body = fetcher(NVIDIA_IR, deadline)
        retrieved = datetime.now(timezone.utc)
        issuer["retrieved_at"] = retrieved.isoformat()
        root = xml_root(body)
        items, rows, notes = nvidia_releases(root, now, retrieved)
        # The feed's own results-schedule notice, read for the upcoming call's day and NVIDIA's stated clock only.
        events, call_notes = conference_calls(root, now, retrieved)
        notes += call_notes
        raw["context_items"].extend(items)
        raw["observations"].extend(rows)
        raw["events"].extend(events)
        if notes:
            # Left-out entries and unread figures are named; the admitted releases still stand.
            issuer.update(status="DEGRADED", reason="; ".join(notes)[:600])
    except (SourceError, ValueError, ET.ParseError, UnicodeError, OverflowError) as exc:
        issuer.update(status="UNAVAILABLE", reason=failure(exc))
    raw["sources"].append(issuer)
    records, rows = fed_decision(fed_body, now, deadline, fetcher)
    raw["sources"].extend(records)
    raw["observations"].extend(rows)
    raw["cuttingboard"] = dict(status="UNAVAILABLE", reason="optional source not requested")
    if include_cuttingboard:
        captured = datetime.now(timezone.utc)
        try:
            payload = json.loads(fetcher(CB, deadline))
            raw["cuttingboard"] = cuttingboard_record(payload, now, captured)
        except (ValueError, SourceError):
            raw["cuttingboard"] = dict(status="UNAVAILABLE", reason="public GET failed",
                                       source=CB, captured_at=captured.isoformat(), adapter_version="v0")
    return raw
