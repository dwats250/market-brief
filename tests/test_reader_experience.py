"""MI-BRIEF-HARDENING-02 WP5: what the reader sees under each degraded condition.

Four publication classes, each rendered through the real pipeline and read as a reader would (the page's visible text,
not its markup):

  healthy             an accepted analysis, every source available
  degraded-useful     an accepted analysis, one required source down: the page still publishes and names the gap
  evidence-only       no analysis could be accepted or completed: current observations only, labelled as such
  withheld            the run holds no valid current-session evidence: nothing is published

The text of each page is written to $MB_READER_DUMP (a directory) when set, for the evidence packet.
"""

import html
import os
import re
from pathlib import Path

import pytest
from test_cadence import TUE, Day
from test_data_only_recovery import assert_nothing_accepted
from test_provider_outage_recovery import OUTAGES, failing

from market_brief.render import DATA_ONLY_HEADING


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    return Day(monkeypatch, tmp_path)


def treasury_down(raw, now):
    for ident, name in (("treasury", "US Treasury"), ("treasury-real", "US Treasury real yields")):
        raw["sources"].append(dict(id=ident, name=name, kind="economic_series", url="https://home.treasury.gov/",
                                   retrieved_at=now.isoformat(), status="UNAVAILABLE", reason="HTTP 404",
                                   coverage_date=None))


def visible(page):
    body = re.sub(r"<(script|style)\b.*?</\1>", " ", page, flags=re.S | re.I)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", body)).split())


def dump(name, page):
    target = os.environ.get("MB_READER_DUMP")
    if target:
        Path(target).mkdir(parents=True, exist_ok=True)
        (Path(target) / f"{name}.txt").write_text(visible(page))


def test_healthy_publication(day):
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    text = visible(day.page("PREMARKET"))
    dump("1-healthy", day.page("PREMARKET"))
    assert DATA_ONLY_HEADING not in text and "Unavailable" not in text
    assert day.metadata("PREMARKET")["validation"] == "PASS"


def test_degraded_but_useful_publication_names_the_missing_source_and_keeps_the_analysis(day):
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", collect=treasury_down) == 0
    page = day.page("PREMARKET")
    dump("2-degraded-useful", page)
    text = visible(page)
    assert DATA_ONLY_HEADING not in text, "an accepted analysis is not relabelled data-only"
    assert "Treasury" in text and "404" in text, "the gap and its reason are on the page"
    metadata = day.metadata("PREMARKET")
    assert metadata["validation"] == "PASS" and metadata["continuity"]["advanced"] is True


def test_evidence_only_publication_after_a_provider_outage_says_so_and_carries_no_analysis(day):
    failing(day, OUTAGES["http-402"])
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True, collect=treasury_down) == 0
    page = day.page("PREMARKET")
    dump("3-evidence-only", page)
    text = visible(page)
    assert DATA_ONLY_HEADING in text
    assert "could not be completed, so this page carries no analysis" in text
    assert "Treasury" in text and "404" in text, "a data-only page still names its own source gaps"
    assert "Insufficient credits" not in text and "http_status" not in text and "HTTP 402" not in text, \
        "provider internals are not shown to readers"
    assert_nothing_accepted(day, "PREMARKET")


def test_publication_is_withheld_when_no_current_session_evidence_exists(day):
    failing(day, OUTAGES["http-503"])
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True, intraday=False) == 2
    assert day.published == [] and day.metadata("PREMARKET")["validation"] == "FAILED"


def test_a_stale_analysis_is_never_shown_as_fresh_after_a_failed_opening(day):
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    failing(day, OUTAGES["http-503"])
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    page = day.page("OPEN_30M")
    dump("4-degraded-refresh-old-analysis", page)
    text = visible(page)
    assert DATA_ONLY_HEADING not in text
    assert day.metadata("OPEN_30M")["validation"] == "DEGRADED"
    # The analysis clock is the earlier checkpoint's, distinct from this run's price clock.
    assert re.search(r"Analysis[^.]{0,80}(PREMARKET|Premarket|9:01|premarket)", text), text[:600]
