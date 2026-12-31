"""A whole premarket run over a stand-in transport: the two rules, the record of causes and the requirement."""

import copy
import json

import pytest
import test_cadence
from test_cadence import TUE, Day
from test_comparison_alias import paid_response
from test_optional_record_containment import plain

from market_brief import experiments, synthesize
from market_brief.language import RELEASE_LEVEL, STRAY_TEXT

SAID = "This is a short squeeze in the weakest names."


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    return Day(monkeypatch, tmp_path)


def morning(day, monkeypatch, ending, rules=(), flags=(), analysis=()):
    returned = {}

    def wire(packet, full=False, context=None, on_request=None, **kwargs):
        value = test_cadence.edition_response(test_cadence.edition_profile("PREMARKET"), context)
        plain(value)["mode"] = "LIVE"
        value["take"].update(text=SAID + ending, evidence_ids=value["banner"]["evidence_ids"][:1])
        returned.update(copy.deepcopy(value))
        return synthesize.synthesize_openrouter(packet, api_key="k", requester=paid_response(value, day.calls),
                                                context=context, on_request=on_request)
    monkeypatch.setattr(test_cadence, "wire_synthesize", wire)
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: set(rules))
    was, asked = experiments.enabled, experiments.analysis_enabled
    monkeypatch.setattr(experiments, "enabled", lambda name: name in flags or was(name))
    monkeypatch.setattr(experiments, "analysis_enabled", lambda name, path=None: name in analysis or asked(name, path))
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    return returned, day.folder("PREMARKET"), day.metadata("PREMARKET")


def test_as_committed_the_stray_words_reach_the_page_and_nothing_is_recorded(day, monkeypatch):
    _, folder, metadata = morning(day, monkeypatch, "Hmm.Wait.")
    assert "Hmm.Wait." in day.page("PREMARKET")
    assert "causes" not in metadata and "repairs" not in metadata and "cause_discipline" not in metadata["model"]


def test_switched_on_the_page_is_clean_and_the_run_keeps_what_was_returned(day, monkeypatch, capsys):
    returned, folder, metadata = morning(day, monkeypatch, "Hmm.Wait.", (STRAY_TEXT, RELEASE_LEVEL), ("cause_notes",))
    assert metadata["validation"] == "PASS" and len(day.calls) == 1
    assert SAID in day.page("PREMARKET") and "Hmm" not in day.page("PREMARKET") + json.dumps(day.bundle())
    assert json.loads((folder / "narrative.returned.json").read_text()) == returned
    assert dict(path="take.text", kind="positions", stance="asserted", words="short squeeze") in metadata["causes"]
    printed = capsys.readouterr().out
    assert "Text repaired (stray-text.v1): take.text" in printed and "Hmm" not in printed and "squeeze" not in printed


def test_a_refused_answer_under_the_requirement_still_gives_the_page_of_data(day, monkeypatch):
    """The page of data is published only when the request sent can be rebuilt, the edited prompt included."""
    _, _, metadata = morning(day, monkeypatch, " Actually, no.", (STRAY_TEXT,), analysis=("cause_discipline",))
    assert metadata["validation"] == "FAILED" and metadata["publication"] == "DATA_ONLY"
    assert metadata["model"]["cause_discipline"] is True
