"""The reading of the forward trial of `with-stocks.v1`. Invented prints; no price here was ever quoted anywhere."""
import importlib.util
import json

import pytest
from shared_base import CAL, official, tables
from test_with_stocks import run

from market_brief import with_stocks
from market_brief.evidence import ROOT

SPEC = importlib.util.spec_from_file_location("with_stocks_trial", ROOT / "tools/with_stocks_trial.py")
trial = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(trial)
DAYS = [d.date().isoformat() for d in CAL.sessions_in_range(trial.FIRST, "2027-05-28")]


@pytest.fixture(autouse=True)
def invented(tmp_path, monkeypatch):
    tables(tmp_path, monkeypatch, covered=("2026-08-20", "2027-06-30"))


def rows(*states):
    return [dict(session=day, state=state) for day, state in zip(DAYS, states)]


def test_todays_collection_is_enough_to_read_a_large_day():
    """SPY alone decides. The other funds are not collected yet, so the words are not tried, and the row says so."""
    large = trial.read([run(dict(SPY=-3.0, GLD=1.0), day="2026-12-23")])[0]
    assert (large["session"], large["state"], large["sentence"]) == ("2026-12-23", "large", None)
    assert "dollar: not collected" in large["why"] and abs(large["size"]) >= with_stocks.LARGE
    assert trial.read([run(dict(SPY=-0.5), day="2026-12-23")])[0]["state"] == "ordinary"


def test_with_the_other_funds_the_sentence_is_written_down():
    assert "unknown: dollar (payout date)." in trial.read([run(day="2026-12-23")])[0]["sentence"]


def test_only_closing_live_runs_from_the_first_day_on_count():
    assert trial.read([run(day="2026-12-22")]) == []
    assert trial.read([run(day="2026-12-23", mode="REPLAY")]) == []
    assert trial.read([run(day="2026-12-23", checkpoint="HOURLY_1500")]) == []


def test_a_session_without_a_closing_run_or_a_figure_is_unknown_and_named():
    found = trial.read([run(day="2026-12-23", aged=20), run(dict(SPY=0.1), day="2026-12-28")])
    assert [(r["session"], r["state"]) for r in found] == [
        ("2026-12-23", "unknown"), ("2026-12-24", "unknown"), ("2026-12-28", "ordinary")]
    assert found[1]["why"] == "no closing run is held"


def test_the_first_closing_run_with_a_figure_is_the_one_read():
    first, second = run(dict(SPY=-3.0), day="2026-12-23"), run(dict(SPY=0.2), day="2026-12-23", late=2)
    assert trial.read([second, first])[0]["state"] == "large"
    broken = run(dict(SPY=-3.0), day="2026-12-23", aged=20)
    assert trial.read([second, broken])[0]["state"] == "ordinary"


def test_the_day_the_closes_come_from_another_feed_is_written_beside_the_result():
    """What the frozen statement promises under `noted_beside`."""
    packs = [run(dict(SPY=0.1), day=day) for day in DAYS[:4]]
    found = trial.read([*packs[:2], official(packs[2]), packs[3]])
    assert [row["close_feed"] for row in found] == ["iex", "iex", "sip", "iex"]
    assert trial.result(found)["other_close_from"] == [DAYS[2], DAYS[3]]
    assert trial.result(trial.read(packs))["other_close_from"] == []


def test_more_than_one_in_five_drops_it_and_one_in_five_does_not():
    assert trial.result(rows(*["large"] * 12, *["ordinary"] * 48))["result"] == "stands"
    assert trial.result(rows(*["large"] * 13, *["ordinary"] * 47))["result"] == "dropped"


def test_the_thirteenth_large_day_drops_it_at_once_and_nothing_is_said_early():
    assert trial.result(rows(*["large"] * 13))["result"] == "dropped"
    assert trial.result(rows(*["large"] * 12))["result"] == "running"
    assert trial.result(rows(*["ordinary"] * 59))["result"] == "running"


def test_unknown_sessions_do_not_count_and_too_many_leave_it_undecided():
    found = trial.result(rows(*["unknown"] * 5, *["ordinary"] * 60, *["large"] * 13))
    assert (found["result"], found["measured"], found["unknown"]) == ("stands", 60, 5)
    short = [dict(session=day, state="unknown" if n < 40 else "ordinary") for n, day in enumerate(DAYS)
             if day <= trial.LAST]
    assert trial.result(short)["result"] == "undecided"


def test_the_marks_are_the_agreed_stop():
    assert trial.MOST / trial.SESSIONS == 1 / 5 and DAYS[trial.SESSIONS - 1] == "2027-03-22"


def test_it_reads_files_and_writes_nothing(tmp_path, capsys):
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(run(dict(SPY=-3.0), day="2026-12-23")))
    trial.main([str(path)])
    assert "2026-12-23 large" in capsys.readouterr().out
    assert [p.name for p in tmp_path.rglob("evidence*")] == ["evidence.json"]
