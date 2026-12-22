"""MI-CHRISTMAS-02: what the page says of an analysis written with no earlier state of its session.

On 2026-12-22 the premarket analysis was rejected, two pages without an analysis were published, and the 10:02 page then
said "First edition of this session; nothing is carried forward yet" while Monday's three watches went unjudged."""

import json

import pytest
from test_cadence import TUE, Day, utc

from market_brief import continuity, experiments
from market_brief.continuity import (
    CARRY_PAST_PREMARKET,
    FIRST_WORDING,
    advance_bundle,
    bundle_path,
    empty_bundle,
    write_bundle,
)
from market_brief.render import render

FRI = "2026-09-04"
OLD = "First edition of this session; nothing is carried forward yet."
NEW = "First accepted analysis of this session; earlier calls from the previous session were not reviewed."
OPENING, HOURLY = f"{TUE}T14:01:00+00:00", f"{TUE}T17:01:00+00:00"


@pytest.fixture
def day(monkeypatch, tmp_path):
    return Day(monkeypatch, tmp_path)


@pytest.fixture(autouse=True)
def wording(monkeypatch):
    """The flag `first_analysis_wording` is on in these tests; the committed file has it off (tested below)."""
    real = experiments.enabled
    monkeypatch.setattr(experiments, "enabled", lambda name: name == FIRST_WORDING or real(name))
    return real


def friday(day):
    """Friday's accepted premarket and close: the close hands its watches to the next session."""
    assert day.run(f"{FRI}T13:01:00+00:00", "PREMARKET", last_history_date="2026-09-03") == 0
    assert day.run(f"{FRI}T20:03:00+00:00", "CLOSE_1M", last_history_date="2026-09-03",
                   print_at=f"{FRI}T19:59:00+00:00") == 0
    watches = day.bundle()["close"]["assessment"]["watches"]
    assert watches
    return [watch["id"] for watch in watches]


def published(day, session, analysis=True):
    path = day.root / "publish" / "index.html"
    path.parent.mkdir(exist_ok=True)
    path.write_text(f'<!doctype html><html lang="en" data-session-date="{session}"'
                    + ("" if analysis else ' data-analysis="unavailable"') + "><head></head></html>")


def test_after_a_rejected_premarket_the_page_says_the_earlier_calls_were_not_reviewed(day):
    friday(day)
    day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", fail_synthesis=True)
    published(day, TUE, analysis=False)
    assert day.run(OPENING, "OPEN_30M") == 0
    known = dict(first=True, unreviewed=True)
    assert day.bundle()["latest"]["observed"]["first_analysis"] == known
    # Amon Hen works the record out again with its own code, so the record must not gain a field.
    assert "first_analysis" not in json.dumps(day.bundle()["interpretation"])
    assert NEW in day.page("OPEN_30M") and OLD not in day.page("OPEN_30M")
    assert NEW in (day.folder("OPEN_30M") / "brief.md").read_text()
    # A refresh that carries the analysis says it of that analysis, by its clock.
    assert day.run(HOURLY, "HOURLY_1300") == 0
    page = day.page("HOURLY_1300")
    assert ("The 7:01 AM Vancouver time read was the first accepted analysis of this session; earlier calls from the "
            "previous session were not reviewed.") in page
    assert OLD not in page


def test_the_analyst_is_not_told_and_a_normal_day_is_unchanged(day):
    friday(day)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET") == 0
    assert day.run(OPENING, "OPEN_30M") == 0
    assert "first_analysis" not in json.dumps(day.bundle())
    assert "first_analysis" not in (day.folder("OPEN_30M") / "evidence.json").read_text()


def test_the_context_after_a_rejected_premarket_does_not_hold_the_wording(day):
    friday(day)
    assert day.run(OPENING, "OPEN_30M") == 0
    context = (day.folder("OPEN_30M") / "analyst_context.json").read_text()
    assert "first_analysis" not in context and "unreviewed" not in context
    assert json.loads(context)["prior_state"].keys() == {"status", "reason"}


def test_an_analysis_stored_without_the_field_keeps_the_sentence_it_was_published_with(day):
    friday(day)
    assert day.run(OPENING, "OPEN_30M") == 0
    read = {name: json.loads((day.folder("OPEN_30M") / name).read_text())
            for name in ("evidence.json", "narrative.json", "analyst_context.json")}
    del read["evidence.json"]["continuity"]["first_analysis"]
    for target in ("legacy", "amon_hen"):
        page = render(read["evidence.json"], read["narrative.json"], read["analyst_context.json"], target=target)[1]
        assert OLD in page and "First accepted analysis" not in page


def packet():
    return dict(run=dict(mode="LIVE", target_time=OPENING, session=dict(date=TUE, previous_session=FRI)))


def test_nothing_is_claimed_that_the_stored_state_does_not_prove(day):
    friday(day)
    bundle, now = day.bundle(), packet()
    page = '<html data-session-date="{}"{}>'.format
    unavailable = ' data-analysis="unavailable"'
    assert continuity.first_analysis(bundle, now) == dict(first=True, unreviewed=True)
    assert continuity.first_analysis(bundle, now, page=page(TUE, unavailable))["first"]
    assert continuity.first_analysis(bundle, now, page=page(FRI, ""))["first"]
    # A page of this session with an analysis, a dropped or absent record: an earlier analysis may exist.
    assert not continuity.first_analysis(bundle, now, page=page(TUE, ""))["first"]
    assert not continuity.first_analysis(bundle, now, note="corrupt continuity records dropped: premarket")["first"]
    assert not continuity.first_analysis(dict(bundle, premarket=None), now)["first"]
    assert not continuity.first_analysis(dict(bundle, latest=dict(bundle["latest"], content_hash="x")), now)["first"]
    # A close older than the previous session, or one that held nothing: no earlier calls to speak of.
    older = packet()
    older["run"]["session"]["previous_session"] = "2026-09-03"
    assert not continuity.first_analysis(bundle, older)["unreviewed"]
    assert continuity.first_analysis(empty_bundle(), now) == dict(first=False, unreviewed=False)


def test_the_other_two_sentences(day):
    assert day.run(OPENING, "OPEN_30M") == 0  # no stored state at all: not even "first" is proved
    assert ("This analysis had no earlier analysis to compare with; no earlier calls were available to review."
            in day.page("OPEN_30M"))


def test_a_first_analysis_after_a_session_without_a_close(day):
    friday(day)
    write_bundle(bundle_path(day.root), dict(advance_bundle(day.bundle(), day.bundle()["latest"], None, utc(OPENING)),
                                             close=None))
    assert day.run(OPENING, "OPEN_30M") == 0
    assert ("First accepted analysis of this session; no earlier calls were available to review."
            in day.page("OPEN_30M"))


def test_with_the_flag_off_nothing_changes_at_the_merge(day, monkeypatch, wording):
    monkeypatch.setattr(experiments, "enabled", wording)
    assert experiments.enabled(FIRST_WORDING) is False
    friday(day)
    day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", fail_synthesis=True)
    published(day, TUE, analysis=False)
    assert day.run(OPENING, "OPEN_30M") == 0
    assert "first_analysis" not in (day.folder("OPEN_30M") / "evidence.json").read_text()
    assert "first_analysis" not in json.dumps(day.bundle())
    assert OLD in day.page("OPEN_30M") and "accepted analysis" not in day.page("OPEN_30M")


def test_turning_the_flag_off_does_not_reword_an_analysis_already_out(day, monkeypatch, wording):
    friday(day)
    assert day.run(OPENING, "OPEN_30M") == 0
    monkeypatch.setattr(experiments, "enabled", wording)
    assert day.run(HOURLY, "HOURLY_1300") == 0
    assert "The 7:01 AM Vancouver time read was the first accepted analysis" in day.page("HOURLY_1300")


MARK = ' data-earlier-analysis="published"'


def cancelled_premarket(day):
    """The premarket analysis was accepted and published, but its run ended cancelled, so the 9:31 run restores the
    older bundle, finds no analysis of the session and replaces the page by one without an analysis."""
    friday(day)
    old, live = day.bundle(), day.root / "publish" / "index.html"
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    live.parent.mkdir(exist_ok=True)
    live.write_text(day.page("PREMARKET"))
    write_bundle(bundle_path(day.root), old)
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    assert 'data-analysis="unavailable"' in day.page("OPEN_1M")
    live.write_text(day.page("OPEN_1M"))


def test_an_analysis_replaced_after_a_cancelled_run_is_remembered_by_the_page(day):
    cancelled_premarket(day)
    assert MARK in day.page("OPEN_1M").split("<head>")[0]
    assert day.run(OPENING, "OPEN_30M") == 0
    assert "First accepted analysis" not in day.page("OPEN_30M")
    assert "This analysis had no earlier analysis to compare with" in day.page("OPEN_30M")


def test_a_cancelled_run_does_not_give_the_same_watches_out_twice(day, monkeypatch, wording):
    monkeypatch.setattr(experiments, "enabled", wording)  # the carry-over alone is enough to keep the mark
    real = experiments.analysis_enabled
    monkeypatch.setattr(experiments, "analysis_enabled",
                        lambda name, path=None: name == CARRY_PAST_PREMARKET or real(name, path))
    cancelled_premarket(day)
    assert day.run(OPENING, "OPEN_30M") == 0
    context = json.loads((day.folder("OPEN_30M") / "analyst_context.json").read_text())
    assert context["prior_state"]["status"] == "cold_start"


def test_the_mark_passes_from_one_page_without_an_analysis_to_the_next_and_not_to_amon_hen(day):
    cancelled_premarket(day)
    assert day.run(f"{TUE}T15:01:00+00:00", "HOURLY_1100", command="schedule") == 0
    assert MARK in day.page("HOURLY_1100")
    details = day.metadata("HOURLY_1100")["data_only"]
    packet = json.loads((day.folder("HOURLY_1100") / "evidence.json").read_text())
    assert MARK not in render(packet, data_only=details, target="amon_hen")[1]


def test_no_mark_with_both_flags_off_or_where_no_analysis_was_out(day, monkeypatch, wording):
    friday(day)
    day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", fail_synthesis=True)
    published(day, TUE, analysis=False)
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    assert "data-earlier-analysis" not in day.page("OPEN_1M")
    monkeypatch.setattr(experiments, "enabled", wording)
    published(day, TUE)
    assert day.run(f"{TUE}T15:01:00+00:00", "HOURLY_1100", command="schedule") == 0
    assert 'data-analysis="unavailable"' in day.page("HOURLY_1100")
    assert "data-earlier-analysis" not in day.page("HOURLY_1100")
    assert "earlier_analysis" not in day.metadata("HOURLY_1100")["data_only"]
