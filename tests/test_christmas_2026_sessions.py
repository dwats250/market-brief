"""Thursday 2026-12-24 (NYSE closes 13:00 ET), Friday 2026-12-25 (closed) and Monday 2026-12-28, end to end through the
clocks that exist: the Cloudflare crons, the Python scheduler, the evidence rules of the close, the reader's next-update
words and the receipt audit with both of its triggers. MI-CHRISTMAS-01 early-close lane. No network."""

import re
from datetime import datetime, timedelta

import pytest
from test_data_only_recovery import Payloads, payload, zipped
from test_incomplete_session_audit import DECLARED, V, session_line, valid
from test_receipt_audit import FakeGitHub, run_details, utc, woke

from market_brief import audit
from market_brief.continuity import resolve_horizon
from market_brief.evidence import ROOT, normalize_observation, session_info
from market_brief.render import next_update_label
from market_brief.schedule import next_checkpoint, prior_session_date, scheduled_checkpoint

EVE, CHRISTMAS, MONDAY = "2026-12-24", "2026-12-25", "2026-12-28"
SIX = ["PREMARKET", "OPEN_1M", "OPEN_30M", "HOURLY_1100", "HOURLY_1200", "CLOSE_1M"]


def wakes(day):
    """Every Cloudflare wake of `day` from wrangler.toml, except the audit cron, thirty seconds after its minute."""
    text = (ROOT / "cloudflare/wrangler.toml").read_text()
    found = []
    for minute, hours in re.findall(r'"(\d+) (\S+) \* \* MON-FRI"', text):
        if (minute, hours) == ("30", "23"):
            continue
        low, _, high = hours.partition("-")
        found += [datetime.fromisoformat(f"{day}T{h:02d}:{int(minute):02d}:30+00:00")
                  for h in range(int(low), int(high or low) + 1)]
    return sorted(found)


@pytest.mark.parametrize(("day", "expected"), [
    (EVE, {"14:01": "PREMARKET", "14:31": "OPEN_1M", "15:01": "OPEN_30M", "16:01": "HOURLY_1100",
           "17:01": "HOURLY_1200", "18:01": "CLOSE_1M"}),
    (CHRISTMAS, {}),
    (MONDAY, {"14:01": "PREMARKET", "14:31": "OPEN_1M", "15:01": "OPEN_30M", "16:01": "HOURLY_1100",
              "17:01": "HOURLY_1200", "18:01": "HOURLY_1300", "19:01": "HOURLY_1400", "20:01": "HOURLY_1500",
              "21:01": "CLOSE_1M"})])
def test_each_wake_resolves_to_its_checkpoint_or_to_nothing(day, expected):
    resolved = {f"{w:%H:%M}": scheduled_checkpoint(w) for w in wakes(day)}
    assert len(resolved) == 11 and {k: v for k, v in resolved.items() if v} == expected


def test_a_wake_fifteen_minutes_late_still_finds_the_short_close_and_never_a_one_oclock_refresh():
    for late in (0, 5, 15, 44):
        assert scheduled_checkpoint(utc(f"{EVE}T18:01:30+00:00") + timedelta(minutes=late)) == "CLOSE_1M"
    # The next wake cannot recover a close the 18:01 wake missed: it is an hour past, outside the 45-minute window.
    assert scheduled_checkpoint(utc(f"{EVE}T19:01:30+00:00")) is None


def test_the_closing_print_is_delayed_and_an_after_hours_trade_never_stands_for_the_session():
    now, close = utc(f"{EVE}T18:02:16+00:00"), utc(f"{EVE}T18:00:00+00:00")
    row = dict(id="SPY-intraday", topic="SPY", metric="premarket return", value=0.4, unit="%", baseline="b",
               frequency="intraday", retrieved_at=now.isoformat(), source_id="s", status="AVAILABLE", reason="")
    at = {seconds: normalize_observation(dict(row, observed_at=(close - timedelta(seconds=seconds)).isoformat()), now,
                                         close, close) for seconds in (0, 1, 900, 1800, -20)}
    assert [at[s]["status"] for s in (0, 1, 900)] == ["DELAYED"] * 3
    assert at[1800]["status"] == "STALE"  # not in the final fifteen minutes, older than twenty
    assert at[-20]["status"] == "UNAVAILABLE" and "after-hours" in at[-20]["reason"]


@pytest.mark.parametrize(("now", "checkpoint", "words"), [
    (f"{EVE}T17:02:14+00:00", "HOURLY_1200", "close snapshot"),
    (f"{EVE}T18:02:16+00:00", "CLOSE_1M", "Mon, Dec 28"),
    (f"{MONDAY}T14:02:19+00:00", "PREMARKET", "price refresh")])
def test_the_next_update_names_the_short_close_and_then_monday(now, checkpoint, words):
    info = next_checkpoint(utc(now), checkpoint)
    label = next_update_label(info, utc(now).date().isoformat())
    assert words in label
    if checkpoint == "HOURLY_1200":
        assert info["scheduled_at"] == f"{EVE}T18:01:00+00:00"
    if checkpoint == "CLOSE_1M":
        assert info["scheduled_at"] == f"{MONDAY}T14:00:00+00:00" and "premarket analysis" in label


def test_the_holiday_weekend_is_stepped_over_by_every_calendar_statement():
    after = session_info(utc(f"{EVE}T18:02:16+00:00"), "CLOSE_1M")
    assert (after["close"], after["previous_session"], after["next_session"]) == (f"{EVE}T18:00:00+00:00", EVE, MONDAY)
    first = session_info(utc(f"{MONDAY}T14:02:19+00:00"))
    assert first["previous_session"] == EVE and prior_session_date(utc(f"{MONDAY}T14:32:00+00:00")) == EVE
    written = utc(f"{EVE}T15:02:12+00:00")
    assert resolve_horizon("SESSION", written)["expires_at"] == f"{EVE}T18:00:00+00:00"
    assert resolve_horizon("NEXT_BRIEF", written, (), "OPEN_30M")["expires_session"] == MONDAY
    evening = resolve_horizon("SESSION", utc(f"{EVE}T18:02:16+00:00"))
    assert (evening["expires_session"], evening["expires_at"]) == (MONDAY, f"{MONDAY}T21:00:00+00:00")


def short_day(**changes):
    """The six receipts of Dec 24 as the pipeline writes them: benchmarks collected at each checkpoint, the closing
    print from the last second before 13:00 ET and delayed."""
    artifacts, archives, runs = [], {}, {}
    for index, checkpoint in enumerate(SIX):
        run_id = 8000 + index
        info = next(i for i in audit.expected_checkpoints(EVE)[0] if i["checkpoint"] == checkpoint)
        at = datetime.fromisoformat(info["scheduled_at"]) + timedelta(seconds=70)
        print_ = (valid(f"{EVE}T17:59:59.977647Z", "DELAYED", received=f"{EVE}T18:02:16Z") if checkpoint == "CLOSE_1M"
                  else valid(at.isoformat()))
        artifact = dict(woke(EVE, checkpoint, run_id), id=run_id)
        artifacts.append(artifact)
        archives[run_id] = zipped(dict(payload(checkpoint, run_id, **{**DECLARED, "benchmarks": dict(
            version=V, SPY=print_, QQQ=print_), **changes.get(checkpoint, {})}), session_date=EVE))
        runs[run_id] = run_details(run_id)
    return artifacts, archives, runs


@pytest.mark.parametrize("now", [f"{EVE}T23:30:20+00:00", "2026-12-25T02:30:00+00:00", "2026-12-26T02:30:00+00:00"])
def test_a_complete_short_day_passes_the_audit_six_of_six(now):
    """The punctual trigger on Thursday, the backstop hours later, and the Saturday backstop that (Friday being
    closed) looks back at Thursday again."""
    artifacts, archives, runs = short_day()
    assert audit.audit_target(utc(now)) == (EVE, None)
    code, lines = audit.audit(utc(now), FakeGitHub(artifacts, runs), "owner/repo", gh_bytes=Payloads(archives))
    assert code == 0, lines
    assert "6 of 6 checkpoints complete" in session_line(lines) and "HOURLY_1300" not in "\n".join(lines)
    assert audit.reached_verdict(code, lines)


def test_christmas_day_is_a_verdict_and_not_a_failure():
    code, lines = audit.audit(utc(f"{CHRISTMAS}T23:30:20+00:00"), FakeGitHub([], fail=True), "owner/repo",
                              session_date=CHRISTMAS, gh_bytes=Payloads({}))
    assert code == 0 and "not a trading session" in lines[0] and audit.reached_verdict(code, lines)


def test_a_missed_short_close_is_reported_that_evening():
    artifacts, archives, runs = short_day()
    code, lines = audit.audit(utc(f"{EVE}T23:30:20+00:00"), FakeGitHub(artifacts[:-1], runs), "owner/repo",
                              gh_bytes=Payloads(archives))
    assert code == 1 and "CLOSE_1M" in lines[0] and "1 of 6" in lines[0]
