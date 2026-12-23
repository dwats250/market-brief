"""A production close may not start before the exchange session ends (`cli.before_the_close`).

Sent by hand at 12:10, it was stored as the session's close; the real one was then skipped as already completed, and the
next premarket compared with midday prices called the previous close."""

import pytest
from test_cadence import Day
from test_first_analysis import FRI
from test_pipeline import freeze_clock

from market_brief import cli
from market_brief.continuity import bundle_path, load_bundle

# session, last completed bar, sent too early, the real close run, its last print (UTC)
SESSIONS = {
    "a full session": (FRI, "2026-09-03", "16:10:00", "20:01:30", "19:59:00"),
    "a second before the bell": (FRI, "2026-09-03", "19:59:59", "20:00:00", "19:59:00"),
    "Dec 24, closing at 13:00 New York": ("2026-12-24", "2026-12-23", "17:59:59", "18:01:30", "17:59:59"),
    "the day after Thanksgiving, at 13:00": ("2026-11-27", "2026-11-25", "17:30:00", "18:01:30", "17:59:59"),
}


@pytest.fixture
def day(monkeypatch, tmp_path):
    return Day(monkeypatch, tmp_path)


def stored(day):
    close = load_bundle(bundle_path(day.root))[0]["close"]
    return close and close["origin"]["target_time"]


@pytest.mark.parametrize("session, bars, early, real, last", SESSIONS.values(), ids=SESSIONS)
def test_an_early_production_close_is_refused_and_the_real_one_is_stored(day, capsys, session, bars, early, real, last):
    assert day.run(f"{session}T{early}+00:00", "CLOSE_1M", last_history_date=bars) == 2
    assert f"NOT RUN / CLOSE_1M / the session of {session} closes at" in capsys.readouterr().err
    assert stored(day) is None and not (day.root / "runs").exists() and day.published == []
    assert day.run(f"{session}T{real}+00:00", "CLOSE_1M", last_history_date=bars,
                   print_at=f"{session}T{last}+00:00", command="schedule" if real != "20:00:00" else "premarket") == 0
    assert stored(day) == f"{session}T{real}+00:00"


def test_the_hours_a_fixed_four_oclock_would_have_refused_are_open_on_an_early_close(day):
    assert day.run("2026-12-24T19:30:00+00:00", "CLOSE_1M", last_history_date="2026-12-23",
                   print_at="2026-12-24T17:59:59+00:00") == 0
    assert stored(day) == "2026-12-24T19:30:00+00:00"


def test_a_close_sent_on_a_closed_day_or_after_midnight_belongs_to_a_session_that_has_not_ended(day):
    for now, bars in (("2026-12-25T18:01:30+00:00", "2026-12-24"), ("2026-09-08T04:10:00+00:00", "2026-09-04")):
        assert day.run(now, "CLOSE_1M", last_history_date=bars) == 2
    assert stored(day) is None


def test_it_is_refused_before_a_price_is_asked_for(monkeypatch):
    freeze_clock(monkeypatch, f"{FRI}T16:10:00+00:00")
    monkeypatch.setattr(cli, "collect_live", lambda *a, **k: pytest.fail("collected"))
    assert cli.main(["premarket", "--checkpoint", "CLOSE_1M"]) == 2


@pytest.mark.parametrize("flag", ["--experiment", "--commissioning"])
def test_a_run_that_stores_nothing_is_not_refused(day, capsys, flag):
    day.run(f"{FRI}T16:10:00+00:00", "CLOSE_1M", last_history_date="2026-09-03", flags=(flag,))
    assert "NOT RUN" not in capsys.readouterr().err and (day.root / "runs").exists() and stored(day) is None
