"""JOLTS and productivity pages the first readers would have refused (both families are still off).

The readers were written against one real excerpt each. Three things BLS does every year or in an ordinary month were
not in them: a January JOLTS release revises a month of the year before; a month in which openings move is worded
"increased to", not "were little changed at"; and the fourth-quarter productivity release has a title of its own. The
wording here is BLS's as its own search listings and summaries show it; the pages are the fixtures with it put in, not
retained pages (bls.gov was not read for this)."""

import time
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from market_brief import collect
from market_brief.actuals import ReleaseError, check_release, read_release, release_rows
from market_brief.render import release_cards

FIXTURES = Path(__file__).parent / "fixtures"
JOLTS = (FIXTURES / "bls-jolts.2026-11-03.htm").read_text()
PRODUCTIVITY = (FIXTURES / "bls-productivity.2026-09-03.htm").read_text()
FIRST = "The number of job openings was little changed at 7.5 million in September."
BOTH = ("The number and rate of job openings were little changed at 7.5 million and 4.5 percent, respectively, "
        "in September.")


def put(page, *changes):
    flat = " ".join(page.split())
    for old, new in changes:
        old = " ".join(old.split())
        assert old in flat, old
        flat = flat.replace(old, new)
    return flat


def january():
    return put(JOLTS, ("2026 M09", "2026 M01"), ("SEPTEMBER 2026", "JANUARY 2026"), ("September", "January"),
               ("Tuesday, November 3, 2026", "Friday, March 13, 2026"), ("August 2026", "December 2025"),
               ("for August", "for December"))


def test_januarys_release_revises_december_of_the_year_before():
    release = read_release("jolts", january())
    assert release["period"] == "2026-01" and release["revisions"][0]["period"] == "2025-12"
    # The next one owed: November 2026, released January 5 2027, revises October.
    november = put(JOLTS, ("2026 M09", "2026 M11"), ("SEPTEMBER 2026", "NOVEMBER 2026"), ("September", "November"),
                   ("Tuesday, November 3, 2026", "Tuesday, January 5, 2027"), ("August 2026", "October 2026"),
                   ("for August", "for October"))
    assert read_release("jolts", november)["revisions"][0]["period"] == "2026-10"
    with pytest.raises(ReleaseError, match="previous reference month"):
        read_release("jolts", put(JOLTS, ("for August", "for July")))


@pytest.mark.parametrize("sentences,openings,rate", [
    ("The number of job openings increased to 7.6 million in September. The rate increased to 4.6 percent.", 7.6, 4.6),
    ("The number of job openings decreased to 7.1 million in September. The job openings rate, at 4.3 percent, was "
     "little changed.", 7.1, 4.3),
    ("The number of job openings continued to trend down to 6.5 million in September. The rate was unchanged at 3.9 "
     "percent.", 6.5, 3.9),
    ("The number of job openings edged up to 7.6 million in September. Hires fell to 5.1 million, and the hires rate "
     "was 3.2 percent.", 7.6, None),
])
def test_a_month_in_which_openings_moved_reads(sentences, openings, rate):
    release = read_release("jolts", put(JOLTS, (FIRST, sentences), (BOTH, "")))
    assert release["values"] == dict(openings=openings) | (dict(openings_rate=rate) if rate else {})
    assert release["note"] == ("" if rate else "not read cleanly: job openings rate")


def test_an_unread_rate_is_named_on_the_card():
    release = read_release("jolts", put(JOLTS, (BOTH, "")))
    now = datetime.fromisoformat("2026-11-03T15:02:00+00:00")
    card, = release_cards(release_rows(release, now), [], [dict(id="bls-jolts", status="DEGRADED")])
    lines = {line["label"]: line["values"] for line in card["lines"]}
    assert lines["Job openings"] == ["7.5m"] and lines["Openings rate"] == ["not read"]
    assert lines["Revisions"] == ["Aug openings +111,000"]
    assert lines["Incomplete"] == ["part of the release was not read"]


@pytest.mark.parametrize("changes", [
    [(FIRST, "The number of job openings increased to 7.9 million in September.")],  # the two sentences disagree
    [(FIRST, ""), (BOTH, "The number of job openings increased by 400,000 in September.")],  # no level at all
    [(FIRST, "The number of job openings increased to 7.6 million in July."), (BOTH, "")],  # another month's
])
def test_a_level_that_is_missing_contradicted_or_another_months_is_refused(changes):
    with pytest.raises(ReleaseError):
        read_release("jolts", put(JOLTS, *changes))


Q4 = "Fourth Quarter and Annual Averages 2026, Preliminary"
FOURTH = [("Second Quarter 2026, Revised - 2026 Q02 Results", f"{Q4} - 2026 Q05 Results"),
          ("Second Quarter 2026, Revised", Q4),
          ("second quarter of 2026 rather than increasing 1.3 percent as previously reported",
           "fourth quarter of 2026"),
          ("second quarter of 2026", "fourth quarter of 2026"),
          ("Thursday, September 3, 2026", "Thursday, February 4, 2027")]


def test_the_fourth_quarter_release_has_its_own_title_and_reads():
    page = put(PRODUCTIVITY, *FOURTH)
    release = read_release("productivity", page)
    assert (release["period"], release["edition"]) == ("2026-Q4", "preliminary")
    assert release["values"] == {"productivity": 1.4, "unit_labor_costs": 1.2} and release["note"] == ""
    at = "2027-02-04T13:30:00+00:00"
    check_release(release, dict(scheduled_at=at), "2026-Q4")
    with pytest.raises(ReleaseError):  # the annual title belongs to a fourth quarter alone
        read_release("productivity", page.replace("Fourth Quarter", "Third Quarter"))


@pytest.mark.parametrize("old,new,values", [
    ("productivity increased 1.4 percent in", "productivity was unchanged in", dict(productivity=0.0,
                                                                                     unit_labor_costs=1.2)),
    ("sector increased 1.2 percent in the second quarter of 2026 rather than increasing 1.3 percent as previously "
     "reported", "sector were unchanged in the second quarter of 2026", dict(productivity=1.4, unit_labor_costs=0.0)),
])
def test_an_unchanged_quarter_reads_as_zero(old, new, values):
    assert read_release("productivity", put(PRODUCTIVITY, (old, new)))["values"] == values


def test_a_revision_reads_in_either_direction_and_an_unread_one_is_named():
    stated = "increased 1.2 percent in the second quarter of 2026 rather than increasing 1.3 percent"
    release = read_release("productivity", put(PRODUCTIVITY, (
        stated, "decreased 0.4 percent in the second quarter of 2026 rather than increasing 0.2 percent")))
    revision, = release["revisions"]
    assert (revision["previous"], revision["revised"], revision["value"]) == (0.2, -0.4, -0.6)
    release = read_release("productivity", put(PRODUCTIVITY, (
        stated, "increased 1.2 percent in the second quarter of 2026 rather than the 1.3 percent")))
    assert release["revisions"] == [] and release["note"] == "unit labor cost revision not read cleanly"


@pytest.mark.parametrize("family,title,at", [
    ("jolts", "Job Openings and Labor Turnover Survey", "2026-11-03T15:00:00+00:00"),
    ("productivity", "Productivity and Costs", "2026-09-03T12:30:00+00:00")])
def test_a_host_that_drips_is_given_up_for_these_families_too(monkeypatch, family, title, at):
    monkeypatch.setattr(collect, "RELEASE_SECONDS", 0.2)
    event = dict(id="bls-event-0", title=title, source_id="bls", scheduled_at=at, status="SCHEDULED")
    begun = time.monotonic()
    rows, records = collect.release_actuals([event], datetime.fromisoformat(at) + timedelta(minutes=1), begun + 60,
                                            lambda url, deadline: time.sleep(3) or JOLTS, [family])
    assert rows == [] and records[0]["status"] == "UNAVAILABLE" and time.monotonic() - begun < 2
