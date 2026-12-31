"""The offline replay of narrative admission (`tools/eval/admission_replay.py`): it judges stored answers exactly as
production does, tells a repaired answer from an unchanged one, and fails when an accepted run would change."""

import copy
import importlib.util
import json
import zipfile

import pytest
from test_cadence import TUE, Day
from test_optional_record_containment import answering, bad_watch

from market_brief import synthesize
from market_brief.evidence import ROOT
from market_brief.synthesize import CARRIED_VERDICT, COMPARISON_ALIAS, OPTIONAL_RECORD

SPEC = importlib.util.spec_from_file_location("admission_replay", ROOT / "tools/eval/admission_replay.py")
tool = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tool)


@pytest.fixture
def recorded(monkeypatch, tmp_path):
    """A day as production ran it: the premarket answer refused for one watch, the opening one accepted."""
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.setattr(synthesize, "enabled_repairs", lambda config=None: {COMPARISON_ALIAS})
    monkeypatch.setattr("socket.socket.connect", lambda *args: pytest.fail("the replay is offline"))
    day = Day(monkeypatch, tmp_path)
    answering(day, {})
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    assert [day.metadata(c)["validation"] for c in ("PREMARKET", "OPEN_30M")] == ["FAILED", "PASS"]
    return day


def rows(source, tmp_path, *arguments):
    out = tmp_path / "rows.json"
    code = tool.main([str(source), "--json", str(out), *arguments])
    return code, {row["checkpoint"]: row for row in json.loads(out.read_text())}


def test_each_answer_is_judged_as_production_judged_it_and_under_the_candidate(recorded, tmp_path, capsys):
    code, found = rows(recorded.root / "runs", tmp_path, "--rules", f"{COMPARISON_ALIAS},{OPTIONAL_RECORD}",
                       "--rebuilt", "--received")
    assert code == 0 and set(found) == {"PREMARKET", "OPEN_30M"}  # a refresh made no call and has no answer
    refused, accepted = found["PREMARKET"], found["OPEN_30M"]
    assert (refused["baseline"], refused["candidate"]) == ("REJECTED", "ACCEPTED")
    assert refused["baseline_error"] == refused["recorded_error"].removeprefix("analysis rejected: ")
    assert [r["path"] for r in refused["records"]] == ["watches[0]"]
    assert refused["records"][0]["record"] == bad_watch()
    assert accepted["baseline"] == accepted["candidate"] == "ACCEPTED"
    assert accepted["same"] and accepted["records"] == [] and accepted["rebuilt"]["status"] == "ACCEPTED"
    text = capsys.readouterr().out
    assert "1 of 1 are admitted by the candidate to the same narrative, byte for byte" in text
    assert "| OPEN_30M | cold start: " in text and "refresh under the last analysis" in text


def test_a_rule_that_does_not_apply_changes_no_outcome(recorded, tmp_path):
    code, found = rows(recorded.root / "runs", tmp_path, "--rules", f"{COMPARISON_ALIAS},{CARRIED_VERDICT}")
    assert code == 0 and found["PREMARKET"]["candidate"] == "REJECTED"
    assert found["PREMARKET"]["candidate_error"] == found["PREMARKET"]["baseline_error"]


def test_the_replay_fails_when_an_accepted_answer_would_change_or_a_file_was_altered(recorded, tmp_path, monkeypatch):
    real = synthesize.admit_narrative

    def reworded(narrative, *args):
        accepted, repairs = real(narrative, *args)
        return dict(accepted, watches=accepted["watches"][1:]), [
            dict(rule=OPTIONAL_RECORD, path="watches[0]", record=accepted["watches"][0], reason="r")]
    monkeypatch.setattr(synthesize, "admit_narrative", reworded)
    assert rows(recorded.root / "runs", tmp_path)[0] == 1
    monkeypatch.setattr(synthesize, "admit_narrative", real)
    assert rows(recorded.root / "runs", tmp_path)[0] == 0
    path = recorded.folder("OPEN_30M") / "evidence.json"
    path.write_text(json.dumps(dict(json.loads(path.read_text()), altered=True)))
    code, found = rows(recorded.root / "runs", tmp_path)
    assert code == 1 and found["OPEN_30M"]["damaged"] == ["evidence.json"]


def test_an_accepted_narrative_that_cannot_be_traced_to_the_answer_stops_the_replay(recorded, monkeypatch):
    run = next(r for r in tool.load([recorded.root / "runs"]) if r["metadata.json"]["checkpoint"] == "OPEN_30M")
    real = synthesize.admit_narrative
    monkeypatch.setattr(synthesize, "admit_narrative",
                        lambda n, *args: (dict(copy.deepcopy(real(n, *args)[0]), watches=[]), []))
    with pytest.raises(AssertionError, match="cannot be rebuilt"):
        tool.admit(tool.answer(run), run["evidence.json"], run["analyst_context.json"], {COMPARISON_ALIAS})


def test_a_zipped_archive_reads_as_its_folder_and_a_run_kept_twice_is_read_once(recorded, tmp_path):
    store = tmp_path / "store"
    store.mkdir()
    folder = recorded.folder("PREMARKET")
    with zipfile.ZipFile(store / "one.zip", "w") as archive:
        for path in folder.iterdir():
            if path.is_file():
                archive.write(path, f"runs/{TUE}/{folder.name}/{path.name}")
    (zipped,) = tool.load([store])
    both = tool.load([store, recorded.root / "runs"])
    assert zipped == next(r for r in both if r["run_id"] == folder.name) and len(both) == 3


def test_the_walk_never_lets_a_trial_run_hand_anything_on(recorded):
    """2026-12-04: the close was run again that evening as an experiment, and production's stored state stayed."""
    runs = tool.load([recorded.root / "runs"])
    rules, off = {COMPARISON_ALIAS, OPTIONAL_RECORD}, dict.fromkeys(tool.CARRY, False)
    assert [row["given"] for row in tool.walk(runs, rules, off)] == ["cold_start", "available", "available"]
    runs[0]["evidence.json"]["run"]["experiment"] = True
    walked = tool.walk(runs, rules, off)
    assert walked[0]["outcome"].startswith("a trial run") and walked[1]["given"] == "cold_start"
