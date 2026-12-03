"""MI-BRIEF-RELIABILITY-01: the Treasury collectors read Treasury's static archive files.

Treasury retired the legacy `pages/xml?data=...&field_tdr_date_value=<year>` endpoint (HTTP 404 from 2026-12-01
17:01Z). Its official replacement is one static XML file per curve and year, with the same Atom/OData fields. These
tests pin the exact URLs, the parse of the official files (trimmed fixtures), the year boundary, and every honest
failure mode: a 404, a malformed body, an empty feed, a missing maturity and a stale file.
"""

from datetime import datetime, timezone

import pytest

from market_brief.collect import (
    SourceError,
    collect_live,
    treasury_real_url,
    treasury_url,
    yield_rows,
)
from market_brief.evidence import ROOT, finalize_coverage, normalize_packet, read_json
from market_brief.metrics import derive

FIXTURES = ROOT / "tests/fixtures"
UNIVERSE = read_json(ROOT / "config/universe.json")
BASE = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rate-archives"
NOMINAL = (FIXTURES / "treasury-archive.2026-12.xml").read_text()
REAL = (FIXTURES / "treasury-real-archive.2026-12.xml").read_text()
DEC3 = datetime(2026, 12, 3, 14, 0, tzinfo=timezone.utc)  # Thursday premarket; the latest entry is Wednesday Dec 2


def utc(value):
    return datetime.fromisoformat(value).astimezone(timezone.utc)


def feed(*entries, real=False):
    """A minimal Treasury-shaped feed: (date, {tenor: yield}) entries, namespaced tags as Treasury sends them."""
    prefix = "TC" if real else "BC"
    body = "".join(
        f'<entry><content><m:properties><d:NEW_DATE>{day}T00:00:00</d:NEW_DATE>'
        + "".join(f"<d:{prefix}_{tenor[:-1]}YEAR>{value}</d:{prefix}_{tenor[:-1]}YEAR>"
                  for tenor, value in yields.items())
        + "</m:properties></content></entry>" for day, yields in entries)
    return '<feed xmlns="http://www.w3.org/2005/Atom" xmlns:m="urn:m" xmlns:d="urn:d">' + body + "</feed>"


def levels(two, five, ten, thirty):
    return {"2Y": two, "5Y": five, "10Y": ten, "30Y": thirty}


def run(now, files):
    """Collect live against canned official files keyed by URL; everything else fails offline. A key mapped to an
    exception instance raises it. Returns (raw, every Treasury URL requested)."""
    calls = []

    def fetcher(url, deadline):
        if url.startswith("https://home.treasury.gov"):
            calls.append(url)
            result = files.get(url)
            if result is None:
                raise SourceError("HTTP 404")
            if isinstance(result, Exception):
                raise result
            return result
        raise SourceError("offline")

    return collect_live(now, fetcher=fetcher), calls


def sources(raw):
    return {record["id"]: record for record in raw["sources"]}


def rows(raw, prefix):
    return {row["id"]: row for row in raw["observations"] if row["id"].startswith(prefix)}


# --- the official URLs --------------------------------------------------------------------------------------------

def test_urls_are_the_official_static_archive_files():
    assert treasury_url(2026) == f"{BASE}/par-yield-curve-rates-2026.xml"
    assert treasury_real_url(2026) == f"{BASE}/par-real-yield-curve-rates-2026.xml"
    assert treasury_url(2027).endswith("par-yield-curve-rates-2027.xml")


def test_collection_never_requests_the_retired_endpoint():
    raw, calls = run(DEC3, {treasury_url(2026): NOMINAL, treasury_real_url(2026): REAL})
    assert calls and all(url.startswith(BASE + "/") for url in calls)
    assert not any("pages/xml" in url or "field_tdr_date_value" in url for url in calls)
    assert set(calls) == {treasury_url(2026), treasury_real_url(2026), treasury_url(2025)}


# --- the official files parse to the rows and dates the page expects ----------------------------------------------

def test_official_nominal_file_parses_to_the_expected_observation():
    raw, _ = run(DEC3, {treasury_url(2026): NOMINAL, treasury_real_url(2026): REAL})
    nominal = rows(raw, "treasury-")
    nominal = {key: row for key, row in nominal.items() if not key.startswith("treasury-real")}
    assert set(nominal) == {f"treasury-{t}y{suffix}" for t in (2, 5, 10, 30) for suffix in ("", "-change")}
    assert {key: row["value"] for key, row in nominal.items() if not key.endswith("change")} == {
        "treasury-2y": 4.86, "treasury-5y": 4.91, "treasury-10y": 5.07, "treasury-30y": 5.42}
    assert {key: row["value"] for key, row in nominal.items() if key.endswith("change")} == {
        "treasury-2y-change": 2, "treasury-5y-change": 2, "treasury-10y-change": 1, "treasury-30y-change": 1}
    assert {row["observed_at"] for row in nominal.values()} == {"2026-12-02"}
    assert nominal["treasury-10y-change"]["baseline"] == "daily observation 2026-12-01"
    record = sources(raw)["treasury"]
    assert record["status"] == "AVAILABLE" and record["reason"] == ""
    history = raw["rates_history"]["treasury"]["series"]
    assert history[-1]["date"] == "2026-12-02"
    assert {tenor: history[-1]["values"][tenor] for tenor in ("2Y", "5Y", "10Y", "30Y")} == {
        "2Y": 4.86, "5Y": 4.91, "10Y": 5.07, "30Y": 5.42}


def test_official_real_file_parses_to_the_expected_observation():
    raw, _ = run(DEC3, {treasury_url(2026): NOMINAL, treasury_real_url(2026): REAL})
    real = rows(raw, "treasury-real-")
    assert set(real) == {f"treasury-real-{t}y{suffix}" for t in (5, 10, 30) for suffix in ("", "-change")}
    assert {key: row["value"] for key, row in real.items() if not key.endswith("change")} == {
        "treasury-real-5y": 2.72, "treasury-real-10y": 2.91, "treasury-real-30y": 3.28}
    assert {key: row["value"] for key, row in real.items() if key.endswith("change")} == {
        "treasury-real-5y-change": 3, "treasury-real-10y-change": 3, "treasury-real-30y-change": 3}
    assert {row["observed_at"] for row in real.values()} == {"2026-12-02"}
    assert sources(raw)["treasury-real"]["status"] == "AVAILABLE"


def test_official_files_reach_the_curve_module_with_a_current_label():
    raw, _ = run(DEC3, {treasury_url(2026): NOMINAL, treasury_real_url(2026): REAL})
    for row in raw["observations"]:
        row["retrieved_at"] = DEC3.isoformat()  # the collector stamps the wall clock; pin it to the run's clock
    packet = normalize_packet(raw, DEC3, "LIVE", "PREMARKET")
    derive(packet, UNIVERSE)
    finalize_coverage(packet)
    curve = packet["curve"]
    assert curve["freshness"] == "current" and curve["observed_at"] == "2026-12-02"
    assert curve["prior_observed_at"] == "2026-12-01" and curve["rule"] != "unavailable"
    # 2Y +2 bp, 10Y +1 bp, 30Y +1 bp, 5Y +2 bp: the spread changes follow from the official values.
    assert curve["changes_bp"] == {"2Y": 2, "10Y": 1, "2s10s": -1, "5s30s": -1}
    spread = {row["id"]: row for row in packet["derived"]}
    assert spread["treasury-2s10s"]["value"] == 21 and spread["treasury-5s30s"]["value"] == 51
    assert not any("Treasury" in item and "HTTP" in item for item in packet["coverage"]["limitations"])


# --- year boundary ----------------------------------------------------------------------------------------------

DEC_2026 = feed(("2026-12-30", levels("4.00", "4.10", "4.30", "4.80")),
                ("2026-12-31", levels("4.02", "4.12", "4.33", "4.84")))
REAL_DEC_2026 = feed(("2026-12-30", {"5Y": "1.90", "10Y": "2.10", "30Y": "2.60"}),
                     ("2026-12-31", {"5Y": "1.92", "10Y": "2.12", "30Y": "2.63"}), real=True)


def test_january_before_the_new_years_file_exists_uses_december():
    now = utc("2027-01-04T14:00:00+00:00")  # Monday; the 2027 files do not exist yet
    raw, calls = run(now, {treasury_url(2026): DEC_2026, treasury_real_url(2026): REAL_DEC_2026})
    nominal = rows(raw, "treasury-")
    assert nominal["treasury-10y"]["observed_at"] == "2026-12-31" and nominal["treasury-10y"]["value"] == 4.33
    assert nominal["treasury-10y-change"]["value"] == 3
    assert nominal["treasury-10y-change"]["baseline"] == "daily observation 2026-12-30"
    assert rows(raw, "treasury-real-")["treasury-real-10y"]["value"] == 2.12
    assert sources(raw)["treasury"]["status"] == "AVAILABLE" and sources(raw)["treasury-real"]["status"] == "AVAILABLE"
    assert treasury_url(2027) in calls and treasury_url(2026) in calls


def test_january_with_one_entry_this_year_measures_the_change_against_december():
    now = utc("2027-01-05T14:00:00+00:00")  # Tuesday; January 4 is the year's first entry
    new_year = feed(("2027-01-04", levels("4.05", "4.15", "4.35", "4.86")))
    raw, _ = run(now, {treasury_url(2027): new_year, treasury_url(2026): DEC_2026})
    nominal = rows(raw, "treasury-")
    assert nominal["treasury-2y"]["observed_at"] == "2027-01-04" and nominal["treasury-2y"]["value"] == 4.05
    assert nominal["treasury-2y-change"]["baseline"] == "daily observation 2026-12-31"
    assert nominal["treasury-2y-change"]["value"] == 3


def test_a_404_outside_january_is_a_failure_never_a_silent_fallback():
    # Mid-year the current file must exist: a 404 is exactly the failure of 2026-12-01 and must stay visible.
    raw, _ = run(DEC3, {treasury_url(2025): DEC_2026})
    record = sources(raw)["treasury"]
    assert record["status"] == "UNAVAILABLE" and record["reason"] == "HTTP 404"
    assert not rows(raw, "treasury-")
    assert sources(raw)["treasury-real"]["status"] == "UNAVAILABLE"


def test_january_with_no_file_for_either_year_is_unavailable():
    raw, _ = run(utc("2027-01-04T14:00:00+00:00"), {})
    assert sources(raw)["treasury"]["status"] == "UNAVAILABLE"
    assert not rows(raw, "treasury-")


# --- malformed, empty, incomplete and stale responses -------------------------------------------------------------

@pytest.mark.parametrize("body", [
    "<!doctype html><html><title>404 Page not found</title></html>",  # an error page served with HTTP 200
    "",
    "<feed",
])
def test_a_body_that_is_not_the_feed_is_unavailable(body):
    raw, _ = run(DEC3, {treasury_url(2026): body, treasury_real_url(2026): body})
    assert sources(raw)["treasury"]["status"] == "UNAVAILABLE" and not rows(raw, "treasury-")


def test_a_feed_without_entries_before_today_is_unavailable():
    raw, _ = run(DEC3, {treasury_url(2026): feed(("2026-12-03", levels("4", "4", "4", "4")))})
    assert sources(raw)["treasury"]["status"] == "UNAVAILABLE"
    assert "no prior daily yield observation" in sources(raw)["treasury"]["reason"]


def test_an_unreadable_yield_value_fails_closed():
    broken = feed(("2026-12-01", levels("4.84", "4.89", "5.06", "5.41")),
                  ("2026-12-02", levels("4.86", "4.91", "N/A", "5.42")))
    raw, _ = run(DEC3, {treasury_url(2026): broken})
    assert sources(raw)["treasury"]["status"] == "UNAVAILABLE" and not rows(raw, "treasury-")


def test_a_missing_required_maturity_degrades_the_source_and_names_it():
    partial = feed(("2026-12-01", levels("4.84", "4.89", "5.06", "5.41")),
                   ("2026-12-02", {"2Y": "4.86", "5Y": "4.91", "30Y": "5.42"}))
    raw, _ = run(DEC3, {treasury_url(2026): partial})
    record = sources(raw)["treasury"]
    assert record["status"] == "DEGRADED" and "10Y" in record["reason"] and "2026-12-02" in record["reason"]
    assert rows(raw, "treasury-")["treasury-10y"]["value"] is None
    assert rows(raw, "treasury-")["treasury-2y"]["value"] == 4.86


def test_a_stale_file_degrades_the_source_with_its_dates():
    old = feed(("2026-11-19", levels("4.80", "4.85", "5.00", "5.35")),
               ("2026-11-20", levels("4.82", "4.87", "5.02", "5.37")))
    raw, _ = run(DEC3, {treasury_url(2026): old, treasury_real_url(2026): REAL})
    record = sources(raw)["treasury"]
    assert record["status"] == "DEGRADED" and "2026-11-20" in record["reason"] and "stale" in record["reason"]
    assert rows(raw, "treasury-")["treasury-10y"]["observed_at"] == "2026-11-20"  # dated levels stay


def test_a_previous_year_failure_costs_only_history_depth():
    raw, _ = run(DEC3, {treasury_url(2026): NOMINAL, treasury_url(2025): SourceError("network unavailable or timeout")})
    assert sources(raw)["treasury"]["status"] == "AVAILABLE"
    assert "history is shorter" in raw["rates_history"]["treasury"]["note"]


def test_recovery_after_a_failed_run_returns_to_available():
    failed, _ = run(DEC3, {})
    assert sources(failed)["treasury"]["status"] == "UNAVAILABLE"
    recovered, _ = run(DEC3, {treasury_url(2026): NOMINAL, treasury_real_url(2026): REAL})
    assert sources(recovered)["treasury"]["status"] == "AVAILABLE" and rows(recovered, "treasury-")


def test_yield_rows_unchanged_for_the_official_shape():
    from market_brief.collect import treasury_entries
    entries = treasury_entries(NOMINAL, DEC3)
    assert [day for day, _ in entries] == ["2026-11-30", "2026-12-01", "2026-12-02"]
    assert {row["id"]: row["value"] for row in yield_rows(entries, DEC3)}["treasury-10y"] == 5.07


# --- review conditions: January edges, the nominal fallback, an unreadable date, the ET month boundary ---------------

def test_the_january_fallback_is_recorded_in_the_reason_and_the_source_stays_available():
    now = utc("2027-01-05T14:00:00+00:00")
    raw, _ = run(now, {treasury_url(2026): DEC_2026, treasury_real_url(2026): REAL_DEC_2026})
    for ident in ("treasury", "treasury-real"):
        record = sources(raw)[ident]
        assert record["status"] == "AVAILABLE"
        assert record["reason"] == "this year's file is not published yet (HTTP 404), so the level is from 2026"


def test_a_file_still_missing_after_the_first_ten_days_of_january_is_a_visible_404():
    raw, _ = run(utc("2027-01-11T14:00:00+00:00"),
                 {treasury_url(2026): DEC_2026, treasury_real_url(2026): REAL_DEC_2026})
    assert sources(raw)["treasury"]["status"] == "UNAVAILABLE" and sources(raw)["treasury"]["reason"] == "HTTP 404"
    assert sources(raw)["treasury-real"]["status"] == "UNAVAILABLE"
    on_the_tenth, _ = run(utc("2027-01-10T14:00:00+00:00"), {treasury_url(2026): DEC_2026})
    # Still inside the grace: the fallback is taken and recorded; the 10-day-old level is honestly degraded as stale.
    assert "not published yet (HTTP 404)" in sources(on_the_tenth)["treasury"]["reason"]
    assert sources(on_the_tenth)["treasury"]["status"] == "DEGRADED"


def test_the_january_grace_follows_new_york_time_not_utc():
    files = {treasury_url(2026): DEC_2026}
    inside, _ = run(utc("2027-01-11T04:30:00+00:00"), files)  # January 10, 23:30 ET
    outside, _ = run(utc("2027-01-11T05:30:00+00:00"), files)  # January 11, 00:30 ET
    assert "not published yet (HTTP 404)" in sources(inside)["treasury"]["reason"]
    assert sources(outside)["treasury"]["status"] == "UNAVAILABLE"
    new_year, _ = run(utc("2027-01-01T04:30:00+00:00"), files)  # December 31, 23:30 ET: the 2026 file must exist
    # Still 2026 in New York: this year's (2026) file was served, so no January fallback is recorded.
    assert "not published yet" not in sources(new_year)["treasury"]["reason"]


def test_both_years_failing_in_january_names_both_failures():
    raw, _ = run(utc("2027-01-05T14:00:00+00:00"), {})
    reason = sources(raw)["treasury"]["reason"]
    assert "this year's file is not published yet (HTTP 404)" in reason and "previous year's feed failed" in reason


def test_a_failed_previous_year_with_one_entry_this_year_degrades_the_nominal_curve_too():
    now = utc("2027-01-05T14:00:00+00:00")
    new_year = feed(("2027-01-04", levels("4.05", "4.15", "4.35", "4.86")))
    real_year = feed(("2027-01-04", {"5Y": "1.9", "10Y": "2.1", "30Y": "2.6"}), real=True)
    raw, _ = run(now, {treasury_url(2027): new_year, treasury_real_url(2027): real_year,
                       treasury_url(2026): SourceError("HTTP 503"), treasury_real_url(2026): SourceError("HTTP 503")})
    for ident, topic in (("treasury", "daily yield change"), ("treasury-real", "daily real yield change")):
        record = sources(raw)[ident]
        assert record["status"] == "DEGRADED" and f"so no {topic}" in record["reason"]
    assert not [row for row in raw["observations"] if row["id"].endswith("-change")]


def test_an_impossible_calendar_date_is_reported_unreadable_not_raised():
    from market_brief.collect import treasury_health
    entries = [("2026-11-31", {"BC_2YEAR": "4.0", "BC_5YEAR": "4.0", "BC_10YEAR": "4.0", "BC_30YEAR": "4.0"})]
    assert treasury_health(entries, {"2Y": "BC_2YEAR"}, DEC3) == ["latest entry date 2026-11-31 is unreadable"]
