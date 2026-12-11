"""WP2-B C2 (flag `session_handoff_line`): the session handoff line is computed from fields the run holds, and says
nothing it cannot place."""

from datetime import date, datetime, timezone

import pytest
from test_cadence import TUE, Day

from market_brief import editorial
from market_brief.collect import RECOVERED_TRADE


def utc(value):
    return datetime.fromisoformat(value).astimezone(timezone.utc)


def row(ident, observed, value=0.5, status="AVAILABLE", reason="feed=IEX; latest trade timestamp; "
        "prior close 2026-09-04 regular session", metric="premarket return"):
    return dict(id=ident, topic=ident.split("-")[0], metric=metric, value=value, unit="%", frequency="intraday",
                observed_at=observed, status=status, reason=reason)


def packet(rows, cutoff=f"{TUE}T20:05:00+00:00"):
    return dict(run=dict(target_time=cutoff), observations=rows)


@pytest.mark.parametrize(("when", "expected"), [
    ("2026-09-04T23:59:00+00:00", date(2026, 9, 4)),   # Friday 19:59 ET stays Friday
    ("2026-09-05T00:00:00+00:00", None),                # Friday 20:00 ET: exchange pause, nothing claimed
    ("2026-09-05T01:00:00+00:00", date(2026, 9, 8)),    # Friday 21:00 ET: next session (Mon is Labor Day)
    ("2026-09-06T01:00:00+00:00", date(2026, 9, 8)),    # Saturday evening: the next session
    ("2026-12-07T02:00:00+00:00", date(2026, 12, 7)),   # Sunday 21:00 ET (the Nasdaq 23/5 open) is Monday's session
    ("2026-12-06T23:59:00+00:00", date(2026, 12, 7)),   # Sunday afternoon: Monday, never a standalone Sunday
    ("2026-11-26T01:30:00+00:00", None),                # Wednesday 20:30 ET: exchange pause
    ("2026-11-26T02:00:00+00:00", date(2026, 11, 27)),  # Wednesday 21:00 ET before Thanksgiving: Friday
])
def test_trade_date_is_one_function_and_sunday_night_is_mondays_session(when, expected):
    assert editorial.trade_date(utc(when)) == expected


@pytest.mark.parametrize(("when", "stage"), [
    (f"{TUE}T07:30:00+00:00", "overnight"), (f"{TUE}T09:00:00+00:00", "premarket"),
    (f"{TUE}T13:29:00+00:00", "premarket"), (f"{TUE}T14:00:00+00:00", "regular"),
    (f"{TUE}T20:00:00+00:00", "regular"), (f"{TUE}T20:00:01+00:00", "after_hours"),
])
def test_phase_follows_the_prints_own_clock(when, stage):
    assert editorial.phase(utc(when))[1] == stage


def test_a_regular_session_print_names_its_stages_anchor_and_basis():
    line = editorial.handoff_line(packet([row("SPY-intraday", f"{TUE}T14:03:00+00:00")]))
    assert line["date_label"] == "Tue Sep 8" and line["current"] == "regular"
    states = {s["key"]: s["state"] for s in line["stages"]}
    assert states == {"prior_close": "anchor", "overnight": "not observed", "premarket": "not observed",
                      "regular": "current", "after_hours": "not observed"}
    assert line["stages"][0]["label"] == "prior regular close Fri Sep 4"
    assert line["observed"] == "10:03 AM ET (7:03 AM Vancouver time)" and line["basis"] == "latest IEX trade"
    assert "against the prior regular close Fri Sep 4, not within-session moves" in line["return_basis"]
    assert line["refs"] == ["SPY-intraday"]


def test_overnight_is_claimed_only_with_a_print_in_that_window():
    both = editorial.handoff_line(packet([row("SPY-intraday", f"{TUE}T06:00:00+00:00"),
                                          row("QQQ-intraday", f"{TUE}T14:03:00+00:00")]))
    assert {s["key"]: s["state"] for s in both["stages"]}["overnight"] == "observed"
    only_regular = editorial.handoff_line(packet([row("QQQ-intraday", f"{TUE}T14:03:00+00:00")]))
    assert {s["key"]: s["state"] for s in only_regular["stages"]}["overnight"] == "not observed"


def test_a_near_close_print_is_provisional_and_never_an_official_close():
    line = editorial.handoff_line(packet([row("SPY-intraday", f"{TUE}T19:59:58+00:00", status="PROVISIONAL")]))
    assert line["current"] == "regular" and "provisional" in line["basis"] and "not an official close" in line["basis"]


def test_a_recovered_print_is_labelled_retrospective():
    recovered = row("SPY-intraday", f"{TUE}T19:59:59+00:00", status="PROVISIONAL",
                    reason=f"feed=IEX; {RECOVERED_TRADE}; prior close 2026-09-04 regular session")
    line = editorial.handoff_line(packet([recovered]))
    assert "retrospective" in line["basis"] and "not a timely observation" in line["basis"]


def test_an_after_hours_trade_is_counted_never_stood_on_or_called_a_close():
    refused = row("AAPL-intraday", f"{TUE}T20:30:00+00:00", status="UNAVAILABLE", reason=editorial.AFTER_HOURS_REASON)
    line = editorial.handoff_line(packet([row("SPY-intraday", f"{TUE}T19:59:00+00:00"), refused]))
    assert line["current"] == "regular" and line["observed"].startswith("3:59 PM ET")
    assert any("1 after-hours trade refused as session evidence" in note and "never a close" in note
               for note in line["notes"])


def test_a_print_with_no_stated_prior_close_uses_the_session_before_its_trading_date_and_says_so():
    line = editorial.handoff_line(packet([row("SPY-intraday", f"{TUE}T14:03:00+00:00", reason="")]))
    assert line["anchor"] == "prior regular close Fri Sep 4"
    assert any("anchor is the session before" in note for note in line["notes"])


@pytest.mark.parametrize("rows", [
    [], [row("SPY-intraday", f"{TUE}T14:03:00+00:00", status="STALE")],
    [row("SPY-intraday", "not a time")], [row("SPY-intraday", f"{TUE}T14:03:00+00:00", value=None)],
    [row("SPY-intraday", f"{TUE}T21:00:00+00:00")],  # after the evidence cutoff
])
def test_it_renders_nothing_when_inputs_are_absent(rows):
    assert editorial.handoff_line(packet(rows)) is None


def test_the_line_uses_only_the_newest_prints_trading_date():
    friday_close = row("SPY-intraday", "2026-09-04T19:59:00+00:00")
    line = editorial.handoff_line(packet([friday_close, row("QQQ-intraday", f"{TUE}T09:00:00+00:00")]))
    assert line["current"] == "premarket"
    assert {s["key"]: s["state"] for s in line["stages"]}["regular"] == "not observed"


# --- on the page --------------------------------------------------------------------------------------------------


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    return Day(monkeypatch, tmp_path)


def test_the_page_prints_the_line_only_with_the_flag_on(day, experiment_flags):
    assert day.run(f"{TUE}T14:03:00+00:00", "PREMARKET", print_at=f"{TUE}T14:02:00+00:00") == 0
    assert "session-handoff" not in day.page("PREMARKET")
    experiment_flags(session_handoff_line=True)
    other = Day(day.monkeypatch, day.root / "on")
    (day.root / "on").mkdir()
    assert other.run(f"{TUE}T14:03:00+00:00", "PREMARKET", print_at=f"{TUE}T14:02:00+00:00") == 0
    page = other.page("PREMARKET")
    assert 'class="fine session-handoff"' in page and "Tue Sep 8 session" in page
    assert "prior regular close Fri Sep 4" in page and "not within-session moves" in page
