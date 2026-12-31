"""MI-CHRISTMAS-04 (DB-05, DB-16), flag `measurable_watches` (off): the analyst is asked for tests price can settle."""

import json
import re

import pytest
from test_cadence import TUE, Day
from test_pipeline import fixture_packet

from market_brief import experiments, measurable, verdict_check, wording
from market_brief.evidence import ROOT, timestamp
from market_brief.synthesize import construct_prompt

PROMPT = (ROOT / "prompts/synthesis.md").read_text()
NOW = timestamp("2026-12-22T23:30:00+00:00")


def switch(monkeypatch, *names):
    real = experiments.analysis_enabled
    monkeypatch.setattr(experiments, "analysis_enabled", lambda name, path=None: name in names or real(name, path))


def test_off_the_request_and_the_metadata_are_what_they_were():
    assert json.loads(experiments.CONFIG.read_text())["analysis"][measurable.FLAG] is False
    assert construct_prompt(fixture_packet())[0] == PROMPT
    assert measurable.noted(dict(watches=[{}]), [{}], NOW) == []


def test_on_only_the_sentences_on_watches_change_and_the_ceiling_holds(monkeypatch):
    before = construct_prompt(fixture_packet())
    switch(monkeypatch, measurable.FLAG)
    system, user = construct_prompt(fixture_packet())
    assert user == before[1] and system != before[0]
    assert len(system.encode()) <= wording.CEILING
    for old, new in measurable.PATCHES:
        assert PROMPT.count(old) == 1 and new in system
    assert "EVENT(<id>)" in system and "one to three" in system and "OPENING_HOUR, SESSION" in system


def test_every_form_the_prompt_shows_is_one_the_engine_settles(monkeypatch):
    switch(monkeypatch, measurable.FLAG)
    forms = re.findall(r"`([A-Z]{3} [^`]+)`", measurable.PATCHES[0][1])
    assert len(forms) == 4
    for form in forms:
        assert measurable.side("SESSION", form, "") == []
        early = form.replace("closes", "trades")
        assert measurable.side("NEXT_BRIEF", early, "") == [] == measurable.side("OPENING_HOUR", early, "")
    assert measurable.side("SESSION", f"{forms[0]} while {forms[2]}", "") == []


def test_a_prompt_that_was_edited_never_costs_an_edition(capsys):
    edited = PROMPT.replace("Watches: one to three", "Watches: one to four")
    assert wording.switched(edited, {measurable.FLAG}) == (edited, frozenset())
    assert "measurable_watches prompt patch does not apply" in capsys.readouterr().out


@pytest.mark.parametrize("horizon, text, why", [
    ("SESSION", "XLE closes above its prior close", []),
    ("SESSION", "XLK leads and SPY closes above its 50DMA", ["words"]),
    ("SESSION", "AAPL falls in line with QQQ.", ["words"]),
    ("NEXT_BRIEF", "The 2-year yield rises in the next daily par curve.", ["yield"]),
    ("OPENING_HOUR", "XLE closes above its prior close by the close", ["clock"]),
    ("SESSION", "NVDA holds its gain", ["extent"]),
    ("SESSION", "GLD stays above its prior close through the session", ["way"]),
    ("SESSION", "IWM closes above its prior close", ["price"]),
    ("SESSION", "QQQ closes above its prior close", ["payout"]),
])
def test_what_stands_in_the_way_is_named(horizon, text, why):
    assert measurable.side(horizon, text, "", "2026-12-22", NOW) == why
    assert all(measurable.HINTS[key] for key in why)


def test_the_run_keeps_the_review_and_logs_only_places(monkeypatch, tmp_path, capsys):
    switch(monkeypatch, measurable.FLAG)
    day = Day(monkeypatch, tmp_path)

    def words(live):
        live["watches"][0].update(confirmation="SPY keeps its shine", contradiction="SPY closes lower")
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", mutate=words) == 0
    kept = json.loads((day.folder("PREMARKET") / "metadata.json").read_text())["watch_measurability"]
    assert kept[0]["path"] == "watches[0]" and kept[0]["confirmation"] == ["words"]
    assert kept[0]["hints"]["words"] == measurable.HINTS["words"]
    out = capsys.readouterr().out
    assert "Watch not settled by price: watches[0] confirmation words" in out and "shine" not in out
    monkeypatch.setattr(verdict_check, "read_test", lambda *a: 1 / 0)
    one = dict(horizon="SESSION", confirmation="a", contradiction="b")
    assert measurable.noted(dict(watches=[one]), [{}], NOW) == []
