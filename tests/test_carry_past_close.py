"""MI-CHRISTMAS-03, flag `carry_past_close` (off): a session whose close was never recorded does not lose its watches.

On 2026-12-04 the close run failed (the price credential was refused) and its later repeat was an experiment, which
rightly advances nothing. The stored state still held that session's accepted 10:01 edition with both its watches, but
the next premarket asked for a close handoff only, so it started cold and no edition ever reviewed them."""

import copy
import json

import pytest
from test_cadence import TUE, Day
from test_carry_past_premarket import verdict
from test_first_analysis import FRI, OPENING, published

from market_brief import editorial, experiments
from market_brief.continuity import CARRY_PAST_PREMARKET, admit_prior_state, first_analysis
from market_brief.evidence import digest
from market_brief.render import since_caption
from market_brief.synthesize import validate_narrative

FLAG = "carry_past_close"
PREMARKET = f"{TUE}T13:01:00+00:00"
LATE = f"{FRI}T21:24:30+00:00"  # 17:24 New York
COLD = "last accepted close handoff is for"


@pytest.fixture
def day(monkeypatch, tmp_path):
    return Day(monkeypatch, tmp_path)


def switch(monkeypatch, *names):
    real = experiments.analysis_enabled
    monkeypatch.setattr(experiments, "analysis_enabled", lambda name, path=None: name in names or real(name, path))


def session_watch(live):
    live["watches"][0].update(horizon="SESSION", evidence_ids=["SPY-intraday"])


def session_without_a_close(day):
    """Thursday closes, Friday has an accepted premarket and 15:01 refresh, and Friday's close run finds no price."""
    assert day.run("2026-09-03T20:03:00+00:00", "CLOSE_1M", last_history_date="2026-09-02",
                   print_at="2026-09-03T19:59:00+00:00") == 0
    assert day.run(f"{FRI}T13:01:00+00:00", "PREMARKET", last_history_date="2026-09-03", mutate=session_watch) == 0
    assert day.run(f"{FRI}T19:01:00+00:00", "HOURLY_1500", last_history_date="2026-09-03") == 0
    assert day.run(f"{FRI}T20:01:00+00:00", "CLOSE_1M", last_history_date="2026-09-03", intraday=False) == 2
    assert day.bundle()["close"]["session"]["date"] == "2026-09-03"
    return [watch["id"] for watch in day.bundle()["latest"]["assessment"]["watches"]]


def context(day, checkpoint="PREMARKET"):
    return json.loads((day.folder(checkpoint) / "analyst_context.json").read_text())


def test_the_flag_is_off_in_the_committed_configuration():
    assert experiments.analysis_enabled(FLAG) is False


def test_off_the_next_premarket_starts_cold_as_before(day):
    session_without_a_close(day)
    assert day.run(PREMARKET, "PREMARKET") == 0
    assert context(day)["prior_state"]["status"] == "cold_start"
    assert COLD in context(day)["prior_state"]["reason"]


def test_the_next_premarket_reviews_the_last_accepted_edition(day, monkeypatch):
    held = session_without_a_close(day)
    switch(monkeypatch, FLAG)
    assert day.run(PREMARKET, "PREMARKET") == 0
    prior = context(day)["prior_state"]
    assert [watch["id"] for watch in prior["watches"]] == held and held
    # Named for what it is, never as the previous close, and with no closing character it does not have.
    assert list(prior["anchors"]) == ["latest"] and prior["anchors"]["latest"]["checkpoint"] == "HOURLY_1500"
    assert prior["closing_character"] is None
    assert prior["limitation"].startswith("the close of 2026-09-04 was not recorded")
    page = day.page("PREMARKET")
    assert "vs the 12:01 PM Vancouver time refresh · Fri, Sep 4" in page and "vs the previous close" not in page


def test_an_afternoon_print_never_decides_a_test_of_the_close(day, monkeypatch):
    held = session_without_a_close(day)
    switch(monkeypatch, FLAG)
    assert day.run(PREMARKET, "PREMARKET") == 0
    watch = context(day)["prior_state"]["watches"][0]
    assert watch["lifecycle"] == "expired" and "horizon_refs" not in watch and watch["evaluability"] != "assessable"
    value, evidence = day.narratives["PREMARKET"], json.loads((day.folder("PREMARKET") / "evidence.json").read_text())
    verdict(held[0], ["latest:SPY-intraday"])(value)
    with pytest.raises(ValueError, match="can only be unresolved"):
        validate_narrative(value, evidence, context(day))
    value["watch_updates"][0]["assessment"] = "unresolved"
    validate_narrative(value, evidence, context(day))


def test_a_recorded_close_is_always_the_one_used(day, monkeypatch):
    assert day.run(f"{FRI}T13:01:00+00:00", "PREMARKET", last_history_date="2026-09-03") == 0
    assert day.run(f"{FRI}T20:03:00+00:00", "CLOSE_1M", last_history_date="2026-09-03",
                   print_at=f"{FRI}T19:59:00+00:00") == 0
    day.run(PREMARKET, "PREMARKET", fail_synthesis=True)
    packet, bundle = json.loads((day.folder("PREMARKET") / "evidence.json").read_text()), day.bundle()
    off = admit_prior_state(bundle, packet)
    switch(monkeypatch, FLAG)
    assert admit_prior_state(bundle, packet) == off and list(off["anchors"]) == ["previous_close"]


def test_only_the_previous_sessions_own_production_edition_stands_in(day, monkeypatch):
    session_without_a_close(day)
    day.run(PREMARKET, "PREMARKET", fail_synthesis=True)
    packet, bundle = json.loads((day.folder("PREMARKET") / "evidence.json").read_text()), day.bundle()
    switch(monkeypatch, FLAG)
    assert admit_prior_state(bundle, packet)["status"] == "available"
    older = copy.deepcopy(packet)
    older["run"]["session"]["previous_session"] = "2026-09-07"
    assert admit_prior_state(bundle, older)["status"] == "cold_start"

    def changed(**origin):
        record = copy.deepcopy(bundle["latest"])
        record["origin"].update(origin)
        record["content_hash"] = digest({k: v for k, v in record.items() if k != "content_hash"})
        return dict(bundle, latest=record)
    for origin in (dict(experiment=True), dict(commissioning=True), dict(mode="SAMPLE"),
                   dict(target_time=packet["run"]["target_time"])):
        assert admit_prior_state(changed(**origin), packet)["status"] == "cold_start"
    assert admit_prior_state(dict(bundle, latest=dict(bundle["latest"], content_hash="x")), packet)["status"] \
        == "cold_start"
    assert COLD in admit_prior_state(dict(bundle, latest=None), packet)["reason"]
    refresh = copy.deepcopy(packet)
    refresh["run"]["checkpoint"] = "OPEN_1M"
    assert admit_prior_state(bundle, refresh)["status"] == "cold_start"


def test_a_missing_close_and_a_rejected_premarket_together(day, monkeypatch):
    held = session_without_a_close(day)
    day.run(PREMARKET, "PREMARKET", fail_synthesis=True)
    published(day, TUE, analysis=False)
    packet, bundle = json.loads((day.folder("PREMARKET") / "evidence.json").read_text()), day.bundle()
    assert first_analysis(bundle, packet)["unreviewed"] is False
    switch(monkeypatch, FLAG)
    assert first_analysis(bundle, packet)["unreviewed"] is True  # the page may no longer say there were none
    switch(monkeypatch, FLAG, CARRY_PAST_PREMARKET)
    assert day.run(OPENING, "OPEN_30M") == 0
    prior = context(day, "OPEN_30M")["prior_state"]
    assert [watch["id"] for watch in prior["watches"]] == held
    # One account of the prior state, on the request and on the page: never also "the previous session's close".
    assert prior["limitation"] == (
        "the close of 2026-09-04 was not recorded; the prior state is that session's last accepted edition, of 3:01 PM "
        "New York time; there is no premarket read: no analysis of this session was accepted before this one")
    assert "previous session's close" not in day.page("OPEN_30M").replace("&#39;", "'").replace("’", "'")


def test_an_experiment_never_advances_the_state_and_says_so(day):
    """The 17:24 run of Dec 4: accepted, a handoff in its own folder, the stored state untouched on purpose."""
    session_without_a_close(day)
    before = day.bundle()
    prints = dict(last_history_date="2026-09-03", print_at=f"{FRI}T19:59:00+00:00")
    assert day.run(LATE, "CLOSE_1M", flags=("--experiment",), **prints) == 0
    assert day.bundle() == before and day.published[-1] != "CLOSE_1M"
    late = max(day.attempts("CLOSE_1M", FRI), key=lambda folder: folder.name)
    said = json.loads((late / "metadata.json").read_text())["continuity"]
    assert said["handoff"] == "written" and said["advanced"] is False
    assert said["not_advanced"] == "experiment run: the stored state is not touched"


def test_a_late_production_close_advances_the_state(day):
    """Lateness was never the reason: the same late run without the experiment flag hands the session off."""
    session_without_a_close(day)
    assert day.run(LATE, "CLOSE_1M", last_history_date="2026-09-03", print_at=f"{FRI}T19:59:00+00:00") == 0
    assert day.bundle()["close"]["session"]["date"] == FRI
    late = max(day.attempts("CLOSE_1M", FRI), key=lambda folder: folder.name)
    said = json.loads((late / "metadata.json").read_text())["continuity"]
    assert said["advanced"] is True and "not_advanced" not in said
    assert day.run(PREMARKET, "PREMARKET") == 0
    assert list(context(day)["prior_state"]["anchors"]) == ["previous_close"]


def test_the_line_since_the_last_page_is_dated_only_across_sessions():
    """Flag `continuity_line`, the other reader line that names the edition compared with."""
    anchor = dict(checkpoint="OPEN_30M", session_date="2026-12-04", evidence_cutoff="2026-12-04T15:01:32+00:00")

    def label(session):
        clock = dict(date=session, open=f"{session}T14:30:00+00:00", close=f"{session}T21:00:00+00:00")
        return editorial.continuity_line(dict(
            run=dict(target_time=f"{session}T14:01:00+00:00", session=clock), observations=[], derived=[],
            continuity=dict(status="available", comparisons=[], anchors=dict(latest=anchor))))["label"]
    assert label("2026-12-04") == "Since the Opening structure page (10:01 AM ET)"
    assert label("2026-12-07") == "Since the Opening structure page (Fri Dec 4, 10:01 AM ET)"


def test_the_caption_is_dated_only_across_sessions():
    anchor = dict(latest=dict(checkpoint="OPEN_30M", session_date="2026-12-04",
                              evidence_cutoff="2026-12-04T15:01:32+00:00"))
    plain = "vs the 8:01 AM Vancouver time update"
    assert since_caption(anchor) == plain and since_caption(anchor, session="2026-12-04") == plain
    assert since_caption(anchor, session="2026-12-07") == f"{plain} · Fri, Dec 4"
