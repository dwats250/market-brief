"""MI-CHRISTMAS-02: official values the Brief did not hold, each behind a switch that ships off.

`release_page_encoding` (a BLS release page that is not valid UTF-8), `cpi_prior_month`, `fed_target_range` in
config/sources.json, and the `ppi` family in config/economic_actuals.json. The three Fed pages are excerpts of real
statements; the PPI page is BLS's sentences in a reconstructed frame (its header says how they were read).
"""

import json
import re
import time
from datetime import datetime, timedelta

import pytest
from test_bls_calendar import collected, network

from market_brief import collect
from market_brief.actuals import FAMILIES, PRIOR_BASIS, ReleaseError, due_releases, read_release, release_rows
from market_brief.collect import FED, SOURCES_CONFIG, SourceError, collect_live, optional_source_on, release_actuals
from market_brief.context import analyst_context, edition_profile
from market_brief.evidence import (
    FED_STATEMENT,
    ROOT,
    finalize_coverage,
    normalize_observation,
    normalize_packet,
    read_json,
)
from market_brief.fed_decision import FedDecisionError, decision_rows, latest_statement, rate, read_statement
from market_brief.metrics import derive
from market_brief.render import formatted, funding_view, release_cards

FIXTURES = ROOT / "tests/fixtures"
PPI = (FIXTURES / "bls-ppi.reconstructed-2026-11.htm").read_text()
CPI = (FIXTURES / "bls-cpi.2026-11-10.htm").read_bytes()
CPI_URL, PPI_URL = FAMILIES["cpi"]["url"], FAMILIES["ppi"]["url"]
STATEMENT = "https://www.federalreserve.gov/newsevents/pressreleases/monetary20261209a.htm"
DECEMBER = (FIXTURES / "fomc-statement.2026-12-09.htm").read_text()
NEW_SWITCHES = ("release_page_encoding", "cpi_prior_month", "fed_target_range")


def utc(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


PUBLISHED = utc("2026-12-09T19:00:00Z")


@pytest.fixture
def switched(monkeypatch):
    def on(*names):
        monkeypatch.setattr(collect, "optional_source_on", lambda name, path=None: name in names)
    return on


def frozen(monkeypatch, now):
    fixed = utc(now)

    class Frozen(datetime):
        @classmethod
        def now(cls, tz=None):
            return fixed if tz else fixed.replace(tzinfo=None)
    monkeypatch.setattr(collect, "datetime", Frozen)
    return fixed


def event(title, at):
    return dict(id="bls-event-0", title=title, source_id="bls", scheduled_at=at, published_at=None, status="SCHEDULED")


def feed(title="Federal Reserve issues FOMC statement", link=STATEMENT, at="Wed, 9 Dec 2026 19:00:00 GMT"):
    return (f"<rss><channel><item><title>{title}</title><link><![CDATA[{link}]]></link>"
            f"<pubDate><![CDATA[{at}]]></pubDate></item></channel></rss>")


# --- Switches -------------------------------------------------------------------------------------------------------

def test_only_the_fed_decision_ships_on_and_only_an_explicit_true_turns_a_switch_on(tmp_path):
    config = read_json(SOURCES_CONFIG)
    assert [config[name] for name in NEW_SWITCHES] == [False, False, True]
    assert "ppi" not in read_json(ROOT / "config/economic_actuals.json")["enabled_families"]
    file = tmp_path / "sources.json"
    for text, on in (('{"x": true}', True), ('{"x": 1}', False), ('{"x": "true"}', False), ("{}", False), ("[]", False),
                     ("not json", False)):
        file.write_text(text)
        assert optional_source_on("x", file) is on
    assert optional_source_on("x", tmp_path / "absent.json") is False


def test_off_the_fed_page_is_never_requested_and_no_record_is_added(monkeypatch, switched):
    switched()
    now = frozen(monkeypatch, "2026-12-09T19:02:00Z")
    calls = []

    def fetcher(url, deadline):
        calls.append(url)
        if url == FED:
            return feed()
        raise SourceError("offline")
    monkeypatch.setattr(collect, "alpaca_collect", lambda now: dict(sources=[], observations=[], history=[]))
    raw = collect_live(now, fetcher=fetcher)
    assert STATEMENT not in calls and FED_STATEMENT not in {s["id"] for s in raw["sources"]}
    assert [item["title"] for item in raw["context_items"]] == ["Federal Reserve issues FOMC statement"]


# --- A release page that is not UTF-8 -------------------------------------------------------------------------------

# The byte that broke November 10 was not kept, so each likely one is tried, in the places BLS uses them.
BYTES = {
    "an en dash in the heading": (b"INDEX - OCTOBER", b"INDEX \x96 OCTOBER"),
    "a non-breaking space in the explanation": (b"for October 2025 because", b"for October\xa02025 because"),
    "an apostrophe elsewhere": (b"</PRE>", b"BLS\x92s next release\n</PRE>"),
    "a byte that means nothing in Windows-1252": (b"</PRE>", b"\x81\n</PRE>"),
    "an en dash as the unpublished marker": (b">-<", b">\x96<"),
}


def cpi_run(monkeypatch, page):
    monkeypatch.setattr(collect, "build_opener", None)
    network(monkeypatch, {})
    real = collect.build_opener

    class Opener:
        def open(self, request, timeout):
            if request.full_url != CPI_URL:
                return real().open(request, timeout)

            class Body:
                def __enter__(self):
                    return self

                def __exit__(self, *exc):
                    return False

                def read(self, limit):
                    return page[:limit]
            return Body()
    monkeypatch.setattr(collect, "build_opener", lambda *handlers: Opener())
    now = frozen(monkeypatch, "2026-11-10T14:02:00Z")
    scheduled = event("Consumer Price Index", "2026-11-10T13:30:00+00:00")
    rows, (record,) = release_actuals([scheduled], now, time.monotonic() + 30, collect.fetch, ["cpi"])
    return {row["id"]: row for row in rows}, record, scheduled


@pytest.mark.parametrize("name", BYTES)
def test_a_release_page_with_a_legacy_byte_is_read_and_says_so(monkeypatch, switched, name):
    old, new = BYTES[name]
    assert old in CPI
    page = CPI.replace(old, new)
    switched()
    rows, record, scheduled = cpi_run(monkeypatch, page)  # off: as it was on November 10
    assert (rows, record["status"], record["reason"]) == ({}, "UNAVAILABLE", "malformed UnicodeDecodeError")
    assert scheduled["status"] == "SCHEDULED"
    switched("release_page_encoding")
    rows, record, scheduled = cpi_run(monkeypatch, page)
    assert rows["bls-cpi-all-items-mm"]["value"] == 0.4 and rows["bls-cpi-core-mm"]["value"] == 0.3
    assert rows["bls-cpi-all-items-yy"]["status"] == "UNAVAILABLE" and rows["bls-cpi-all-items-yy"]["value"] is None
    assert record["status"] == "AVAILABLE" and scheduled["status"] == "RELEASED"
    byte = next(b for b in new if b > 0x7f)
    assert f"byte 0x{byte:02x} at position {page.index(bytes([byte]))}" in record["reason"]


def test_a_legacy_byte_inside_a_value_never_becomes_a_number(monkeypatch, switched):
    switched("release_page_encoding")
    good = b'cpi_pressa.h.2.8"><span class="datavalue">0.4</span>'
    assert CPI.count(good) == 1
    rows, record, _ = cpi_run(monkeypatch, CPI.replace(good, good.replace(b"0.4", b"0\xb74")))
    assert rows == {} and record["status"] == "UNAVAILABLE" and "is not a number" in record["reason"]


def test_a_valid_page_is_read_the_same_with_the_switch_on(monkeypatch, switched):
    switched()
    off = cpi_run(monkeypatch, CPI)
    switched("release_page_encoding")
    assert cpi_run(monkeypatch, CPI) == off and off[1]["reason"] == ""


def test_the_cpi_carries_its_prior_month_only_when_asked():
    page = CPI.decode()
    plain = release_rows(read_release("cpi", page), utc("2026-11-10T14:02:00Z"))
    assert not any("prior_value" in row for row in plain)
    rows = {row["id"]: row for row in release_rows(read_release("cpi", page, True), utc("2026-11-10T14:02:00Z"))}
    headline = rows["bls-cpi-all-items-mm"]
    assert (headline["prior_value"], headline["prior_period"]) == (0.6, "2026-09")
    assert rows["bls-cpi-core-mm"]["prior_value"] == 0.3 and "prior_value" not in rows["bls-cpi-core-yy"]
    # The analyst is told whose month that is, on the rows that carry it and on no other.
    for ident, row in rows.items():
        before = next(r["baseline"] for r in plain if r["id"] == ident)
        assert row["baseline"] == before + ("; " + PRIOR_BASIS if "prior_value" in row else "")
    card, = release_cards([r for r in rows.values() if r["status"] == "AVAILABLE"], [])
    assert dict(label="Sep, as now restated", values=["CPI +0.6% m/m", "Core CPI +0.3% m/m"]) in card["lines"]
    kept = normalize_observation(headline, utc("2026-11-10T14:03:00Z"))
    assert (kept["status"], kept["prior_value"], kept["prior_period"]) == ("AVAILABLE", 0.6, "2026-09")


# --- Producer Price Index -------------------------------------------------------------------------------------------

def test_the_ppi_reads_its_headline_its_narrower_measure_and_the_prior_month():
    release = read_release("ppi", PPI)
    assert release["period"] == "2026-11" and release["released_at"] == utc("2026-12-15T13:30:00Z")
    assert release["values"] == dict(final_demand_mm=-0.1, final_demand_yy=5.7, final_core_mm=0.4, final_core_yy=4.9)
    assert release["prior"] == dict(final_demand_mm=0.1) and release["note"] == ""


@pytest.mark.parametrize("old,new,values,prior", [
    ("fell 0.1 percent in November, seas", "was unchanged in November, seas", dict(final_demand_mm=0.0), 0.1),
    ("fell 0.1 percent in November, seas", "edged up 0.1 percent in November, seas", dict(final_demand_mm=0.1), 0.1),
    ("prices advanced 0.1 percent in October and", "prices declined 0.2 percent in October after advancing",
     dict(final_demand_mm=-0.1), -0.2),
    ("services advanced 4.9 percent", "services moved up 4.9 percent", dict(final_core_yy=4.9), 0.1),
])
def test_the_ppi_reads_bls_other_wordings(old, new, values, prior):
    assert PPI.count(old) == 1
    release = read_release("ppi", PPI.replace(old, new))
    assert values.items() <= release["values"].items() and release["prior"] == dict(final_demand_mm=prior)


@pytest.mark.parametrize("old,new,reason", [
    ("fell 0.1 percent in November, seas", "slumped 0.1 percent in November, seas", "no monthly PPI change"),
    ("fell 0.1 percent in November, seas", "fell 0.1 percent in October, seas", "no monthly PPI change"),
    ("fell 0.1 percent in November, seas", "fell 10.1 percent in November, seas", "implausible"),
    ("2026 M11 Results", "2026 M10 Results", "different months"),
    ("<h1>Producer Price Index News Release summary", "<h1>Something else", "not the Producer Price Index"),
    ("Tuesday, December 15", "Monday, December 15", "weekday does not match"),
    ("USDL 26-1858", "", "lacks one verifiable"),
])
def test_a_changed_ppi_page_shows_no_value(old, new, reason):
    assert PPI.count(old) == 1
    with pytest.raises(ReleaseError, match=reason):
        read_release("ppi", PPI.replace(old, new))


def test_an_unread_narrower_measure_is_named_and_never_filled(monkeypatch):
    frozen(monkeypatch, "2026-12-15T14:02:00Z")
    page = PPI.replace("services rose 0.4 percent", "services firmed 0.4 percent")
    page = page.replace("prices advanced", "prices firmed")
    scheduled = event("Producer Price Index", "2026-12-15T13:30:00+00:00")
    rows, (record,) = release_actuals([scheduled], utc("2026-12-15T14:02:00Z"), time.monotonic() + 30,
                                      lambda url, deadline: page, ["ppi"])
    assert [row["id"] for row in rows] == ["bls-ppi-final-demand-mm", "bls-ppi-final-demand-yy", "bls-ppi-core-yy"]
    assert not any("prior_value" in row for row in rows)
    assert record["status"] == "DEGRADED" and "monthly core PPI change, prior month's PPI change" in record["reason"]
    card, = release_cards(rows, [scheduled], [record])
    assert dict(label="Incomplete", values=["part of the release was not read"]) in card["lines"]


def ppi_run(monkeypatch, page, at="2026-12-15T14:02:00Z"):
    now = frozen(monkeypatch, at)
    scheduled = event("Producer Price Index", at.replace("14:02:00Z", "13:30:00+00:00"))
    rows, (record,) = release_actuals([scheduled], now, time.monotonic() + 30, lambda url, deadline: page, ["ppi"])
    return rows, record, scheduled


@pytest.mark.parametrize("old,new", [
    ("increased 5.7 percent for the 12", "increased by a lot for the 12"),
    ("increased 5.7 percent for the 12", "increased 57.0 percent for the 12"),  # implausible
    ("ended in\nNovember", "ended in\nOctober"),
])
def test_an_unread_12_month_change_keeps_the_monthly_headline_and_says_so(monkeypatch, old, new):
    assert PPI.count(old) == 1
    rows, record, scheduled = ppi_run(monkeypatch, PPI.replace(old, new))
    assert {row["id"]: row["value"] for row in rows} == {
        "bls-ppi-final-demand-mm": -0.1, "bls-ppi-core-mm": 0.4, "bls-ppi-core-yy": 4.9}
    assert (record["status"], record["reason"]) == ("DEGRADED", "not read cleanly: 12-month PPI change")
    assert scheduled["status"] == "RELEASED"
    card, = release_cards(rows, [scheduled], [record])
    assert card["lines"][0] == dict(label="PPI", values=["−0.1% m/m · y/y not read"])
    assert dict(label="Incomplete", values=["part of the release was not read"]) in card["lines"]


def test_the_analyst_is_told_what_the_prior_month_is_and_what_was_not_read(monkeypatch):
    now = utc("2026-12-15T14:02:00Z")
    page = PPI.replace("increased 5.7 percent for the 12", "increased by a lot for the 12")
    rows, record, _ = ppi_run(monkeypatch, page)
    raw = dict(mode="LIVE", sources=[record], observations=rows, history=[], events=[], context_items=[])
    packet = finalize_coverage(derive(normalize_packet(raw, now, "LIVE", "PREMARKET"),
                                      read_json(ROOT / "config/universe.json")))
    told = json.dumps(analyst_context(packet, edition_profile("PREMARKET")))
    assert told.count(PRIOR_BASIS) == 1 and "first published" in PRIOR_BASIS and "restates" in PRIOR_BASIS
    assert "not read cleanly: 12-month PPI change" in told


# --- December: BLS states the calendar year, not "the 12 months ended in December" ------------------------------------

# BLS's own sentences, from its archived releases (news.release/archives/ppi_MMDDYYYY.htm), read on 2026-12-22.
DECEMBERS = {
    2025: ("The Producer Price Index for final demand increased 0.5 percent in December",
           "Final demand prices advanced 0.2 percent in November and 0.1 percent in October.",
           "the index for final demand rose 3.0 percent in 2025 after moving up 3.5 percent in 2024.",
           "The index for final demand less foods, energy, and trade services moved up 0.4 percent in December, the "
           "eighth consecutive increase. Prices for final demand less foods, energy, and trade services rose 3.5 "
           "percent in 2025 following a 3.6-percent advance in 2024.", (0.5, 3.0, 0.4, 3.5), 0.2),
    2024: ("The Producer Price Index for final demand advanced 0.2 percent in December",
           "Final demand prices rose 0.4 percent in November and 0.2 percent in October.",
           "the index for final demand increased 3.3 percent in 2024 after moving up 1.1 percent in 2023.",
           "The index for final demand less foods, energy, and trade services edged up 0.1 percent in December, the "
           "same as in November. Prices for final demand less foods, energy, and trade services rose 3.3 percent in "
           "2024 after advancing 2.7 percent in 2023.", (0.2, 3.3, 0.1, 3.3), 0.4),
    2023: ("The Producer Price Index for final demand fell 0.1 percent in December",
           "Final demand prices moved down 0.1 percent in November and 0.4 percent in October.",
           "the index for final demand rose 1.0 percent in 2023 after increasing 6.4 percent in 2022.",
           "The index for final demand less foods, energy, and trade services rose 0.2 percent in December after "
           "edging up 0.1 percent in both November and October. Prices for final demand less foods, energy, and trade "
           "services climbed 2.5 percent in 2023 following a 4.7-percent increase in 2022.",
           (-0.1, 1.0, 0.2, 2.5), -0.1),
    2022: ("The Producer Price Index for final demand declined 0.5 percent in December",
           "Final demand prices advanced 0.2 percent in November and 0.4 percent in October.",
           "the index for final demand increased 6.2 percent in 2022 after rising 10.0 percent in 2021.",
           "Prices for final demand less foods, energy, and trade services edged up 0.1 percent in December after "
           "increasing 0.3 percent in November. The index for final demand less foods, energy, and trade services "
           "advanced 4.6 percent in 2022 following a 7.0-percent rise in 2021.", (-0.5, 6.2, 0.1, 4.6), 0.2),
    2021: ("The Producer Price Index for final demand increased 0.2 percent in December",
           "This rise followed advances of 1.0 percent in November and 0.6 percent in October.",
           "final demand prices moved up 9.7 percent in 2021, the largest calendar-year increase since data were first "
           "calculated in 2010.",
           "Prices for final demand less foods, energy, and trade services rose 0.4 percent in December following a "
           "0.8-percent increase in November. In 2021, the index for final demand less foods, energy, and trade "
           "services moved up 6.9 percent, following a 1.3-percent advance in 2020.", (0.2, 9.7, 0.4, 6.9), None),
    2020: ("The Producer Price Index for final demand increased 0.3 percent in December",
           "This rise followed advances of 0.1 percent in November and 0.3 percent in October.",
           "the final demand index moved up 0.8 percent in 2020, after increasing 1.4 percent in 2019.",
           "Prices for final demand less foods, energy, and trade services rose 0.4 percent in December, the eighth "
           "consecutive advance. In 2020, the index for final demand less foods, energy, and trade services moved up "
           "1.1 percent, following a 1.5-percent increase in 2019.", (0.3, 0.8, 0.4, 1.1), None),
}
RELEASED = {2025: "Friday, January 30, 2026", 2024: "Tuesday, January 14, 2025", 2023: "Friday, January 12, 2024",
            2022: "Wednesday, January 18, 2023", 2021: "Thursday, January 13, 2022", 2020: "Friday, January 15, 2021"}


def december(year):
    """That December's sentences in the November fixture's frame."""
    month, before, annual, core, _, _ = DECEMBERS[year]
    summary = (f"{month}, seasonally adjusted, the U.S. Bureau of Labor Statistics reported today. {before} "
               f"(See table A.) On an unadjusted basis, {annual}\n\n{core}\n\n")
    page = PPI.replace("2026 M11", f"{year} M12").replace("NOVEMBER 2026", f"DECEMBER {year}")
    page = page.replace("Tuesday, December 15, 2026", RELEASED[year])
    return page[:page.index("The Producer Price Index for final demand fell")] + summary + page[page.index("</PRE>"):]


@pytest.mark.parametrize("year", DECEMBERS)
def test_decembers_calendar_year_change_is_its_12_month_change(year):
    release = read_release("ppi", december(year))
    names = ("final_demand_mm", "final_demand_yy", "final_core_mm", "final_core_yy")
    assert release["period"] == f"{year}-12" and release["values"] == dict(zip(names, DECEMBERS[year][4], strict=True))
    prior = DECEMBERS[year][5]
    # In 2020 and 2021 BLS gave the earlier months as "advances of ...", which is not read and is named.
    assert release["prior"] == ({} if prior is None else dict(final_demand_mm=prior))
    assert release["note"] == ("" if prior is not None else "not read cleanly: prior month's PPI change")


def test_a_december_release_reaches_the_page(monkeypatch):
    rows, record, scheduled = ppi_run(monkeypatch, december(2025), "2026-01-30T14:02:00Z")
    assert record["status"] == "AVAILABLE"
    card, = release_cards(rows, [scheduled], [record])
    assert {line["label"]: line["values"] for line in card["lines"]} == {
        "PPI": ["+0.5% m/m · +3.0% y/y"], "PPI less foods, energy, trade": ["+0.4% m/m · +3.5% y/y"],
        "Nov, as now restated": ["PPI +0.2% m/m"]}


def test_a_calendar_year_change_is_read_for_no_other_month_or_year():
    lost = "not read cleanly: 12-month PPI change, 12-month core PPI change"
    wrong_year = december(2025).replace("3.0 percent in 2025", "3.0 percent in 2024")
    release = read_release("ppi", wrong_year.replace("3.5 percent in 2025", "3.5 percent in 2024"))
    assert set(release["values"]) == {"final_demand_mm", "final_core_mm"} and release["note"] == lost
    november = december(2025).replace("2025 M12", "2025 M11").replace("DECEMBER 2025", "NOVEMBER 2025")
    november = november.replace("November", "October").replace(" in December", " in November")
    release = read_release("ppi", november)
    assert release["period"] == "2025-11" and release["note"].startswith(lost)
    assert set(release["values"]) == {"final_demand_mm", "final_core_mm"}


def test_a_december_page_that_states_two_annual_changes_shows_neither():
    page = december(2025).replace("(See table A.)", "On an unadjusted basis, the index for final demand rose 3.1 "
                                  "percent for the 12 months ended in December.")
    release = read_release("ppi", page)
    assert "final_demand_yy" not in release["values"] and release["note"] == "not read cleanly: 12-month PPI change"


def test_the_ppi_is_read_only_when_listed_and_only_after_its_time():
    scheduled = event("Producer Price Index for November 2026", "2026-12-15T13:30:00+00:00")
    after, before = utc("2026-12-15T13:31:00Z"), utc("2026-12-15T13:29:00Z")
    assert due_releases([scheduled], after) == due_releases([scheduled], before, ["ppi"]) == []
    assert due_releases([scheduled], after, ["ppi"]) == [("ppi", scheduled, "2026-11")]


def test_last_months_ppi_is_never_shown_as_todays(monkeypatch):
    now = frozen(monkeypatch, "2027-01-14T14:02:00Z")
    scheduled = event("Producer Price Index", "2027-01-14T13:30:00+00:00")
    rows, (record,) = release_actuals([scheduled], now, time.monotonic() + 30, lambda url, deadline: PPI, ["ppi"])
    assert rows == [] and scheduled["status"] == "SCHEDULED"
    assert record["reason"] == "the page still shows the December 15, 2026 release"


def test_the_ppi_card_reads_as_the_release_states_it():
    rows = release_rows(read_release("ppi", PPI), utc("2026-12-15T14:02:00Z"))
    card, = release_cards(rows, [event("Producer Price Index", "2026-12-15T13:30:00+00:00")])
    assert card["events"] == ["bls-event-0"] and card["period"] == "November 2026"
    assert {line["label"]: line["values"] for line in card["lines"]} == {
        "PPI": ["−0.1% m/m · +5.7% y/y"], "PPI less foods, energy, trade": ["+0.4% m/m · +4.9% y/y"],
        "Oct, as now restated": ["PPI +0.1% m/m"]}


# --- The FOMC's decision ---------------------------------------------------------------------------------------------

@pytest.mark.parametrize("day,at,expected", [
    ("2026-12-09", "2026-12-09T19:00:00Z", dict(lower=4.0, upper=4.25, change=25, prior=(3.75, 4.0))),
    ("2026-10-28", "2026-10-28T18:00:00Z", dict(lower=3.75, upper=4.0, change=0, prior=(3.75, 4.0))),
    # A cut, with dissents that name other ranges and a non-breaking hyphen inside a fraction.
    ("2025-12-10", "2025-12-10T19:00:00Z", dict(lower=3.5, upper=3.75, change=-25, prior=(3.75, 4.0))),
])
def test_three_real_statements_read_as_decided(day, at, expected):
    assert read_statement((FIXTURES / f"fomc-statement.{day}.htm").read_text(), utc(at)) == expected


def test_the_quarter_points():
    assert [rate(text) for text in ("4", "4-1/4", "4-1/2", "3-3/4", "0", "1/4")] == [4.0, 4.25, 4.5, 3.75, 0.0, 0.25]


@pytest.mark.parametrize("old,new,reason", [
    ("4 to 4-1/4 percent", "4 to 4-1/2 percent", "implausible"),
    ("4 to 4-1/4 percent", "a higher level", "no single target-range decision"),
    ("decided to raise the target", "agreed to raise the target", "no single target-range decision"),
    ("by 1/4 percentage point to", "to", "no single target-range decision"),
    ("December 09, 2026", "October 28, 2026", "release time is not the one"),
    ("2:00 p.m. EST", "2:30 p.m. EST", "release time is not the one"),
    ("issues FOMC statement</h3>", "issues something</h3>", "not one dated FOMC statement"),
    ('<div id="article">', '<div id="other">', "not one dated FOMC statement"),
    ("<p>Economic activity", "<p>The Committee decided to maintain the target range for the federal funds rate at 3 to "
     "3-1/4 percent. Economic activity", "no single target-range decision"),
])
def test_a_changed_statement_shows_no_value(old, new, reason):
    page = DECEMBER.replace("\u202f", " ")  # the Fed prints a narrow non-breaking space after "1/4"
    assert page.count(old) == 1
    with pytest.raises(FedDecisionError, match=reason):
        read_statement(page.replace(old, new), PUBLISHED)


def test_only_the_feds_own_statement_of_the_last_two_days_is_followed():
    title, now = "Federal Reserve issues FOMC statement", PUBLISHED + timedelta(hours=20)
    assert latest_statement([(title, STATEMENT, PUBLISHED)], now) == (STATEMENT, PUBLISHED)
    for item in ((title, "https://example.com/monetary20261209a.htm", PUBLISHED), (title, STATEMENT + "?x", PUBLISHED),
                 (title, STATEMENT, PUBLISHED - timedelta(days=1)), ("Minutes of the FOMC", STATEMENT, PUBLISHED),
                 (title, None, PUBLISHED)):
        assert latest_statement([item], now) is None
    assert latest_statement([(title, STATEMENT, PUBLISHED)], PUBLISHED + timedelta(days=2, minutes=1)) is None
    assert latest_statement([(title, STATEMENT, PUBLISHED)], PUBLISHED - timedelta(minutes=1)) is None


def decided(now=PUBLISHED + timedelta(minutes=2)):
    return decision_rows(read_statement(DECEMBER, PUBLISHED), PUBLISHED, now)


def test_a_decision_is_dated_carried_two_days_and_then_gone():
    row = decided()[1]
    assert (row["value"], row["prior_value"], formatted(row)) == (4.25, 4.0, "4.25%")
    morning = dict(row, retrieved_at="2026-12-10T14:01:00+00:00")
    kept = normalize_observation(morning, utc("2026-12-10T14:01:40Z"))
    assert (kept["status"], kept["freshness"]) == ("AVAILABLE", "DATED")
    assert kept["observed_at"] == "2026-12-09T19:00:00+00:00"
    late = normalize_observation(dict(row, retrieved_at="2026-12-11T19:01:00+00:00"), utc("2026-12-11T19:01:40Z"))
    assert (late["status"], late["value"]) == ("STALE", None)
    # The longer life is the statement's alone: any other release from yesterday is still refused.
    other = normalize_observation(dict(morning, source_id="bls-ppi"), utc("2026-12-10T14:01:40Z"))
    assert other["status"] == "STALE"


def test_the_card_dates_yesterdays_decision_and_not_todays():
    same, = release_cards(decided(), [], session=dict(date="2026-12-09"))
    next_day, = release_cards(decided(), [], session=dict(date="2026-12-10"))
    assert "Dec 9" not in same["time"] and next_day["time"].startswith("Wednesday, Dec 9")
    assert next_day["lines"] == [dict(label="Target range", values=["4.00–4.25%"]),
                                 dict(label="Decision", values=["+25 bp from 3.75–4.00%"])]


def test_the_funding_line_dates_a_range_a_newer_decision_replaced():
    effr = dict(date="2026-12-09", rate=3.89, change_bp=0, prior_date="2026-12-08", target=[3.75, 4.0], id="nyfed-effr")
    funding, day = dict(effr=effr, explainer=""), datetime(2026, 12, 10).date()
    assert funding_view(funding, day)["target"] == "FOMC target range 3.75–4.00%"
    assert funding_view(funding, day, [3.75, 4.0])["target"] == "FOMC target range 3.75–4.00%"
    assert funding_view(funding, day, [4.0, 4.25])["target"] == (
        "FOMC target range 3.75–4.00% on Wed, Dec 9, before the decision to 4.00–4.25%")


@pytest.mark.parametrize("page,reason", [
    (SourceError("HTTP 503"), "HTTP 503"), (SourceError("network unavailable or timeout"), "network unavailable"),
    ("<html></html>", "not one dated"), ("", "not one dated"), ("<![", "not one dated|malformed"),
    (RuntimeError("anything"), "malformed RuntimeError"),
    (UnicodeDecodeError("utf-8", b"\x96", 0, 1, "x"), "malformed UnicodeDecodeError"),
])
def test_a_failed_statement_costs_its_value_and_never_the_run(monkeypatch, switched, page, reason):
    switched("fed_target_range")
    now = frozen(monkeypatch, "2026-12-09T19:02:00Z")
    raw, _, _ = collected(now, {FED: feed(), STATEMENT: page})
    record, = [s for s in raw["sources"] if s["id"] == FED_STATEMENT]
    assert record["status"] == "UNAVAILABLE"
    assert re.search(reason, record["reason"])
    packet = normalize_packet(raw, now, "LIVE", "HOURLY_1400")
    assert not [row for row in packet["observations"] if row["source_id"] == FED_STATEMENT]
    assert [item["title"] for item in packet["context_items"]] == ["Federal Reserve issues FOMC statement"]


@pytest.mark.parametrize("body", [SourceError("offline"), "<rss/>", feed(title="Another release"),
                                  feed(at="Mon, 30 Nov 2026 19:00:00 GMT"), feed(link="https://example.com/a.htm")])
def test_no_recent_statement_adds_nothing(monkeypatch, switched, body):
    switched("fed_target_range")
    raw, _, _ = collected(frozen(monkeypatch, "2026-12-09T19:02:00Z"), {FED: body, STATEMENT: DECEMBER})
    assert FED_STATEMENT not in {s["id"] for s in raw["sources"]}


def test_the_decision_joins_the_packet_from_the_live_collector(monkeypatch, switched):
    switched("fed_target_range")
    now = frozen(monkeypatch, "2026-12-09T19:02:00Z")
    raw, _, _ = collected(now, {FED: feed(), STATEMENT: DECEMBER})
    packet = normalize_packet(raw, now, "LIVE", "HOURLY_1400")
    rows = {row["id"]: row for row in packet["observations"] if row["source_id"] == FED_STATEMENT}
    assert {ident: row["value"] for ident, row in rows.items()} == {
        "fed-target-lower": 4.0, "fed-target-upper": 4.25, "fed-target-change": 25}
    json.dumps(packet, allow_nan=False)


# --- Nothing here may hold a run ------------------------------------------------------------------------------------

def test_a_host_that_never_finishes_is_abandoned_at_the_limit(monkeypatch, switched):
    switched("fed_target_range")
    monkeypatch.setattr(collect, "FED_SECONDS", 0.2)
    monkeypatch.setattr(collect, "RELEASE_SECONDS", 0.2)
    now = frozen(monkeypatch, "2026-12-15T14:02:00Z")

    def drip(url, deadline):
        time.sleep(5)
    started = time.monotonic()
    records, rows = collect.fed_decision(feed(at="Mon, 14 Dec 2026 19:00:00 GMT",
                                              link=STATEMENT.replace("20261209", "20261214")), now, started + 60, drip)
    more, (record,) = release_actuals([event("Producer Price Index", "2026-12-15T13:30:00+00:00")], now, started + 60,
                                      drip, ["ppi"])
    assert time.monotonic() - started < 2 and rows == more == []
    assert "no complete answer" in records[0]["reason"] and "no complete answer" in record["reason"]


def test_only_the_one_ppi_page_joins_the_allowlist():
    assert collect.allowed(PPI_URL) and not collect.allowed(PPI_URL.replace("nr0", "t01"))
