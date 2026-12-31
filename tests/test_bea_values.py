"""BEA's own release pages: GDP, Personal Income and Outlays, International Trade (`bea_values`, switch
`bea_values`, off).

The pages in `fixtures/bea/` are BEA's, read on 2026-12-23 at 06:41 to 06:43 UTC from `bea.gov/news/2026/...` and cut to
the release pane; the values below were read off the pages by eye, not by the reader."""

import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from market_brief import bea_values, collect
from market_brief.actuals import ReleaseError
from market_brief.evidence import normalize_observation
from market_brief.render import release_cards

PAGES = Path(__file__).parent / "fixtures/bea"
LISTING = (PAGES / "current-releases.htm").read_text()
PIO = "Personal Income and Outlays, {} 2026"
TRADE = "U.S. International Trade in Goods and Services, {} 2026"


def page(name):
    return (PAGES / f"{name}.htm").read_text(encoding="utf-8")


def event(title, at, ident="bea-event-0"):
    return dict(id=ident, title=title, source_id="bea", scheduled_at=at, status="SCHEDULED")


REAL = [
    ("gdp-2026q2b", "GDP (Second Estimate) and Corporate Profits, 2nd Quarter 2026", "2026-08-26T12:30:00+00:00",
     "2026-Q2", None),
    ("gdp-2026q3a", "GDP (Advance Estimate), 3rd Quarter 2026", "2026-10-29T12:30:00+00:00", "2026-Q3",
     dict(gdp=3.4, core_pce_quarter=2.5)),
    ("gdp-2026q3b", "GDP (Second Estimate) and Corporate Profits, 3rd Quarter 2026", "2026-11-25T13:30:00+00:00",
     "2026-Q3", dict(gdp=4.3, core_pce_quarter=2.5)),
    ("pio-202607", PIO.format("July"), "2026-08-26T12:30:00+00:00", "2026-07", None),
    ("pio-202608", PIO.format("August"), "2026-09-30T12:30:00+00:00", "2026-08", None),
    ("pio-202609", PIO.format("September"), "2026-10-29T12:30:00+00:00", "2026-09",
     dict(pce_mm=0.5, pce_yy=3.6, core_pce_mm=0.3, core_pce_yy=3.1, income=0.2, spending=0.5)),
    ("pio-202610", PIO.format("October"), "2026-11-25T13:30:00+00:00", "2026-10",
     dict(pce_mm=0.3, pce_yy=3.8, core_pce_mm=0.3, core_pce_yy=3.3, income=0.7, spending=0.3)),
    ("trade-202607", TRADE.format("July"), "2026-09-03T12:30:00+00:00", "2026-07", dict(balance=-88.6, prior=-71.2)),
    ("trade-202608", TRADE.format("August"), "2026-10-06T12:30:00+00:00", "2026-08",
     dict(balance=-105.6, prior=-92.8)),
    ("trade-202609", TRADE.format("September"), "2026-11-04T13:30:00+00:00", "2026-09",
     dict(balance=-105.0, prior=-105.7)),
    ("trade-202610", TRADE.format("October"), "2026-12-08T13:30:00+00:00", "2026-10",
     dict(balance=-120.3, prior=-104.5)),
]


@pytest.mark.parametrize("name,title,at,period,values", REAL)
def test_every_real_page_reads_whole_as_the_scheduled_release(name, title, at, period, values):
    release = bea_values.read_release(event(title, at), page(name))
    assert (release["period"], release["note"]) == (period, "")
    assert release["released_at"] == datetime.fromisoformat(at)
    assert set(release["values"]) == {key for key, *_ in bea_values.MEASURES[release["family"]]}
    if values:
        prior = values.pop("prior", None)
        assert release["values"] == values and release["prior"] == ({"balance": prior} if prior else {})


@pytest.mark.parametrize("name,title,at,period,values", REAL)
def test_a_page_is_refused_as_any_other_release(name, title, at, period, values):
    other = "GDP (Third Estimate), 3rd Quarter 2026" if name.startswith("gdp") else title.replace("2026", "2025")
    with pytest.raises(ReleaseError, match="not the scheduled release"):
        bea_values.read_release(event(other, at), page(name))
    later = (datetime.fromisoformat(at) + timedelta(days=28)).isoformat()
    with pytest.raises(ReleaseError, match="still shows"):
        bea_values.read_release(event(title, later), page(name))


def damaged(name, old, new, count=1):
    text = page(name)
    assert old in text, old
    return text.replace(old, new) if count is None else text.replace(old, new, count)


OCT = event(PIO.format("October"), "2026-11-25T13:30:00+00:00")
GDP = event("GDP (Second Estimate) and Corporate Profits, 3rd Quarter 2026", "2026-11-25T13:30:00+00:00")
DEFICIT = event(TRADE.format("October"), "2026-12-08T13:30:00+00:00")


@pytest.mark.parametrize("ev,name,old,new,match", [
    (OCT, "pio-202610", "EMBARGOED UNTIL", "PUBLISHED AT", "release time"),
    (OCT, "pio-202610", "Wednesday, November 25", "Tuesday, November 25", "weekday"),
    (OCT, "pio-202610", "October increased 0.3 percent", "October moved 0.3 percent", "monthly PCE price"),
    (OCT, "pio-202610", "October increased 0.3 percent", "October increased 13.0 percent", "implausible|disagrees"),
    (GDP, "gdp-2026q3b", "4.3 percent", "4.8 percent", "disagrees"),
    (GDP, "gdp-2026q3b", "in the third quarter of 2026", "in the second quarter of 2026", "real GDP"),
    (DEFICIT, "trade-202610", "up $15.7", "up $25.7", "disagrees"),
    (DEFICIT, "trade-202610", "billion in October", "billion in August", "deficit"),
])
def test_a_page_that_does_not_read_or_contradicts_itself_gives_no_value(ev, name, old, new, match):
    text = re.sub(r"\s+", " ", page(name))
    plain = re.sub(r"<[^>]+>", "", text)
    if old not in text:  # the sentence runs across tags: rebuild the pane as one paragraph that says the same
        assert old in re.sub(r"\s+", " ", plain), old
        head, table = text.split("<h1>")[0], re.search(r"<table.*?</table>", text)
        body = re.sub(r"<table.*?</table>", " ", text.split("</h1>", 1)[1])
        text = (f"{head}<h1>{ev['title']}</h1><p>{re.sub(r'<[^>]+>', '', body)}</p>{table[0] if table else ''}"
                "</div></body></html>")
        bea_values.read_release(ev, text)  # still reads before it is damaged
        text = re.sub(r"\s+", " ", text)
    assert old in text, old
    with pytest.raises(ReleaseError, match=match):
        bea_values.read_release(ev, text.replace(old, new, 1))


def test_a_lesser_sentence_that_does_not_read_costs_only_itself_and_is_named():
    text = damaged("pio-202610", "0.7 percent at a monthly rate", "well over half a percent")
    release = bea_values.read_release(OCT, text)
    assert "income" not in release["values"] and release["values"]["core_pce_yy"] == 3.3
    assert release["note"] == "not read cleanly: monthly change in personal income"


def test_unchanged_and_falling_figures_read_with_their_sign():
    rose = "<strong>Personal income</strong> increased"
    text = damaged("pio-202610", rose, rose.replace("increased", "decreased"))
    with pytest.raises(ReleaseError, match="disagrees with the summary table on Current-dollar personal income"):
        bea_values.read_release(OCT, text)  # the table still says a rise
    cells = re.compile(r"(Current-dollar personal income.*?0\.3.*?)0\.7", re.S)
    text, changed = cells.subn(r"\g<1>-0.7", text, count=1)
    assert changed == 1
    assert bea_values.read_release(OCT, text)["values"]["income"] == -0.7
    assert bea_values.change("was unchanged", None) == 0.0


# --- finding the page ----------------------------------------------------------------------

def test_the_address_comes_from_beas_own_list_by_the_exact_title():
    assert bea_values.address(LISTING, GDP["title"]) == (
        "https://www.bea.gov/news/2026/gdp-second-estimate-and-corporate-profits-3rd-quarter-2026")
    with pytest.raises(ReleaseError, match="does not list"):
        bea_values.address(LISTING, "GDP (Third Estimate), 3rd Quarter 2026")
    twice = LISTING.replace("</table>", '<tr><td><a href="/news/2026/other-page-of-that-name">' + GDP["title"]
                            + "</a></td></tr></table>")
    with pytest.raises(ReleaseError, match="more than one"):
        bea_values.address(twice, GDP["title"])
    for bad in ("https://example.com/news/2026/x-y", "/news/2026/../../etc", "//example.com/news/2026/abcdef"):
        with pytest.raises(ReleaseError):
            bea_values.address(f'<a href="{bad}">{GDP["title"]}</a>', GDP["title"])


def test_only_the_list_and_a_release_page_join_the_allowlist_and_only_when_switched_on(switch):
    assert not collect.allowed(bea_values.LISTING)
    assert not collect.allowed("https://www.bea.gov/news/2026/personal-income-and-outlays-october-2026")
    switch(True)
    assert collect.allowed(bea_values.LISTING)
    assert collect.allowed("https://www.bea.gov/news/2026/personal-income-and-outlays-october-2026")
    for url in ("https://www.bea.gov/", "https://www.bea.gov/news/2026/", "https://www.bea.gov/news/2026/a/b",
                "https://www.bea.gov/data/gdp/gross-domestic-product", "http://www.bea.gov/news/2026/abcdef",
                "https://www.bea.gov/news/2026/abcdef?x=1", "https://apps.bea.gov/news/2026/abcdef"):
        assert not collect.allowed(url), url


# --- in a run ----------------------------------------------------------------------

@pytest.fixture
def switch(monkeypatch, tmp_path):
    def use(on):
        listed = json.loads(collect.SOURCES_CONFIG.read_text()) | dict(bea_values=on)
        path = tmp_path / "sources.json"
        path.write_text(json.dumps(listed))
        monkeypatch.setattr(collect, "SOURCES_CONFIG", path)
    return use


def host(asked, pages=None, listing=LISTING):
    answers = {bea_values.LISTING: listing} | (pages if pages is not None else {
        "https://www.bea.gov/news/2026/gdp-second-estimate-and-corporate-profits-3rd-quarter-2026": page("gdp-2026q3b"),
        "https://www.bea.gov/news/2026/personal-income-and-outlays-october-2026": page("pio-202610")})

    def fetch(url, deadline):
        asked.append(url)
        if url not in answers:
            raise collect.SourceError("HTTP 404")
        return answers[url]
    return fetch


NOV25 = datetime(2026, 11, 25, 14, 2, tzinfo=timezone.utc)


def both():
    return [event(GDP["title"], GDP["scheduled_at"], "bea-event-0"),
            event(OCT["title"], OCT["scheduled_at"], "bea-event-1")]


def test_as_shipped_nothing_is_asked():
    asked = []
    assert json.loads(collect.SOURCES_CONFIG.read_text())["bea_values"] is False
    assert collect.bea_actuals(both(), NOV25, time.monotonic() + 60, host(asked)) == ([], []) and asked == []


def test_a_release_day_gives_rows_and_cards_and_moves_the_events_off_the_schedule(switch):
    switch(True)
    asked, events = [], both()
    records, rows = collect.bea_actuals(events, NOV25, time.monotonic() + 60, host(asked))
    assert asked[0] == bea_values.LISTING and len(asked) == 3  # the list once, each page once
    assert [(r["id"], r["status"]) for r in records] == [("bea-gdp", "AVAILABLE"), ("bea-pio", "AVAILABLE")]
    assert [e["status"] for e in events] == ["RELEASED", "RELEASED"]
    kept = [normalize_observation(row | dict(retrieved_at=NOV25.isoformat()), NOV25) for row in rows]
    assert {row["status"] for row in kept} == {"AVAILABLE"} and len(kept) == 8
    assert {row["reference_period"] for row in kept} == {"2026-Q3", "2026-10"}
    cards = {card["title"]: card for card in release_cards(rows, events, records)}
    lines = {name: {line["label"]: line["values"] for line in card["lines"]} for name, card in cards.items()}
    assert lines["Gross Domestic Product"] == {
        "Real GDP, annual rate": ["+4.3%"], "Core PCE prices, annual rate": ["+2.5%"]}
    assert lines["Personal Income and Outlays"] == {
        "PCE prices": ["+0.3% m/m · +3.8% y/y"], "Core PCE prices": ["+0.3% m/m · +3.3% y/y"],
        "Personal income": ["+0.7%"], "Consumer spending": ["+0.3%"]}
    assert cards["Gross Domestic Product"]["events"] == ["bea-event-0"]
    assert cards["Personal Income and Outlays"]["events"] == ["bea-event-1"]


def test_the_trade_card_names_both_months(switch):
    switch(True)
    at = datetime(2026, 12, 8, 14, 2, tzinfo=timezone.utc)
    events = [dict(DEFICIT)]
    url = "https://www.bea.gov/news/2026/us-international-trade-goods-and-services-october-2026"
    records, rows = collect.bea_actuals(events, at, time.monotonic() + 60, host([], {url: page("trade-202610")}))
    card, = release_cards(rows, events, records)
    assert {line["label"]: line["values"] for line in card["lines"]} == {
        "Goods and services balance": ["−$120.3bn"], "Sep, as now restated": ["Goods and services balance −$104.5bn"]}


def test_before_its_time_and_on_another_day_nothing_is_asked(switch):
    switch(True)
    asked = []
    for now in (NOV25 - timedelta(hours=1), NOV25 + timedelta(days=1)):
        assert collect.bea_actuals(both(), now, time.monotonic() + 60, host(asked)) == ([], [])
    assert asked == []


def test_a_list_not_yet_updated_and_a_page_that_fails_cost_only_the_values(switch):
    switch(True)
    records, rows = collect.bea_actuals(both(), NOV25, time.monotonic() + 60,
                                        host([], listing=LISTING.replace(GDP["title"], "something else")))
    assert [(r["id"], r["status"]) for r in records] == [("bea-gdp", "UNAVAILABLE"), ("bea-pio", "AVAILABLE")]
    assert "does not list" in records[0]["reason"] and {row["source_id"] for row in rows} == {"bea-pio"}
    events = both()
    records, rows = collect.bea_actuals(events, NOV25, time.monotonic() + 60, host([], {}))
    assert rows == [] and {r["status"] for r in records} == {"UNAVAILABLE"}
    assert {e["status"] for e in events} == {"SCHEDULED"}


def test_a_host_that_never_answers_is_given_up(switch, monkeypatch):
    switch(True)
    monkeypatch.setattr(collect, "RELEASE_SECONDS", 0.2)
    begun = time.monotonic()
    records, rows = collect.bea_actuals(both(), NOV25, begun + 60, lambda url, deadline: time.sleep(3) or "")
    assert rows == [] and len(records) == 2 and time.monotonic() - begun < 2


def test_an_incomplete_card_says_so(switch):
    switch(True)
    url = "https://www.bea.gov/news/2026/personal-income-and-outlays-october-2026"
    text = damaged("pio-202610", "0.7 percent at a monthly rate", "well over half a percent")
    events = [dict(OCT)]
    records, rows = collect.bea_actuals(events, NOV25, time.monotonic() + 60, host([], {url: text}))
    assert records[0]["status"] == "DEGRADED"
    card, = release_cards(rows, events, records)
    lines = {line["label"]: line["values"] for line in card["lines"]}
    assert lines["Personal income"] == ["not read"] and lines["Incomplete"] == ["part of the release was not read"]


def test_a_whole_run_reads_the_release_only_when_switched_on(switch):
    schedule = (PAGES.parent / "bea-calendar.ics").read_bytes().decode()
    url = "https://www.bea.gov/news/2026/us-international-trade-goods-and-services-october-2026"
    at = datetime(2026, 12, 8, 14, 2, tzinfo=timezone.utc)

    def run(on):
        switch(on)
        asked = []
        raw = collect.collect_live(at, fetcher=host(asked, {collect.BEA: schedule, url: page("trade-202610")}))
        return raw, [asked_url for asked_url in asked if "bea.gov" in asked_url]

    raw, asked = run(False)
    assert asked == [collect.BEA] and not [r for r in raw["observations"] if r["source_id"].startswith("bea")]
    assert {e["status"] for e in raw["events"] if e["source_id"] == "bea"} == {"SCHEDULED"}
    raw, asked = run(True)
    assert asked == [collect.BEA, bea_values.LISTING, url]
    assert [(r["id"], r["value"]) for r in raw["observations"] if r["source_id"].startswith("bea")] == [
        ("bea-trade-balance", -120.3)]
    assert [e["status"] for e in raw["events"] if e["title"] == DEFICIT["title"]] == ["RELEASED"]
    assert [s["id"] for s in raw["sources"] if s["id"].startswith("bea")] == ["bea", "bea-trade"]
