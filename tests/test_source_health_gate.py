"""WP2-B C1 (flag `source_health_gate`): the paid synthesis is not requested when both Alpaca price sources are down
(replay finding F1), and a refused refresh records the refusal that decided it (F2).

The outage is the product's own no-credential collector output, recorded in fixtures/alpaca-no-credentials.json (the
shape the wp1 replay harness spliced into real packets): both sources UNAVAILABLE, no observations, no history. Every
paid call is a stub that counts; nothing here sends a request."""

import html
import json
from datetime import datetime, timezone

import pytest
from test_cadence import TUE, Day
from test_data_only_recovery import GREEN, NARRATIVE_FILES, assert_nothing_accepted, bundle_bytes, env

from market_brief import cli
from market_brief.collect import alpaca_collect
from market_brief.evidence import ROOT, read_json, timestamp
from market_brief.receipts import build_receipt, outcome_class

RECORDED = read_json(ROOT / "tests/fixtures/alpaca-no-credentials.json")
ALPACA = ("alpaca-daily", "alpaca-iex")


def no_credentials(raw, now):
    """The real no-credential Alpaca collection in place of the fixture's price feeds (as the wp1 harness did)."""
    raw["sources"] = [s for s in raw["sources"] if s["id"] not in ALPACA] + json.loads(json.dumps(RECORDED["sources"]))
    raw["observations"] = [r for r in raw["observations"] if r.get("source_id") not in ALPACA]


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    return Day(monkeypatch, tmp_path)


def at(iso):
    return datetime.fromisoformat(iso).astimezone(timezone.utc)


def test_the_recorded_outage_is_what_the_collector_returns_without_credentials(monkeypatch):
    monkeypatch.delenv("APCA_API_KEY_ID", raising=False)
    monkeypatch.delenv("APCA_API_SECRET_KEY", raising=False)
    now = timestamp(RECORDED["sources"][0]["retrieved_at"])
    assert alpaca_collect(now) == RECORDED
    assert [s["status"] for s in RECORDED["sources"]] == ["UNAVAILABLE", "UNAVAILABLE"]
    assert RECORDED["observations"] == [] and RECORDED["history"] == []


def test_both_sources_down_is_the_only_condition():
    def packet(*pairs):
        return dict(sources=[dict(id=i, status=s, reason=r) for i, s, r in pairs])
    both = packet(("alpaca-daily", "UNAVAILABLE", "HTTP 401"), ("alpaca-iex", "UNAVAILABLE", "HTTP 401"))
    assert cli.price_sources_down(both) == {"alpaca-daily": "HTTP 401", "alpaca-iex": "HTTP 401"}
    assert cli.price_sources_down(packet(("alpaca-daily", "UNAVAILABLE", "x"), ("alpaca-iex", "DEGRADED", "y"))) is None
    assert cli.price_sources_down(packet(("alpaca-daily", "AVAILABLE", ""), ("alpaca-iex", "AVAILABLE", ""))) is None
    assert cli.price_sources_down(packet(("alpaca-iex", "UNAVAILABLE", "x"))) is None  # one feed absent: unknown
    assert cli.price_sources_down(packet()) is None


def test_with_the_flag_off_the_analyst_is_still_called_with_the_feed_down(day):
    """Production at 7e95fa8: nothing gates the paid call (F1). The flag-off path is unchanged."""
    day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", intraday=False, collect=no_credentials)
    assert day.calls == ["PREMARKET"]
    assert "experiments" not in day.metadata("PREMARKET")


def test_with_the_flag_on_a_premarket_without_prices_makes_no_paid_call_and_publishes_data_only(day, experiment_flags):
    experiment_flags(source_health_gate=True)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", intraday=False,
                   collect=no_credentials) == 0
    assert day.calls == [] and day.published == ["PREMARKET"]
    metadata = day.metadata("PREMARKET")
    assert metadata["experiments"] == ["source_health_gate"]
    skipped = metadata["synthesis"]["skipped"]
    assert metadata["synthesis"]["calls"] == 0 and "required price sources unavailable" in skipped
    assert "alpaca-iex: credentials are not configured" in skipped
    assert metadata["validation"] == "NOT_APPLICABLE" and metadata["publication"] == "DATA_ONLY"
    assert metadata["data_only"]["basis"] == "price_sources_unavailable"
    assert metadata["data_only"]["current_prints"] == 0
    assert metadata["continuity"]["advanced"] is False and "attempt_record" not in metadata
    assert metadata["model_route"] == "none" and "error" not in metadata  # nothing was rejected or sent
    assert not (day.root / "runs" / "attempts").exists()
    assert_nothing_accepted(day, "PREMARKET")
    assert bundle_bytes(day) is None
    page = day.page("PREMARKET")
    assert "price sources were unavailable" in html.unescape(page) and "no analysis was requested" in page
    assert "evidence-SPY-intraday" not in page  # no price is invented
    for name in NARRATIVE_FILES:
        assert not (day.folder("PREMARKET") / name).exists()


def test_the_skip_is_recorded_in_the_receipt_as_a_data_only_page_with_no_synthesis_call(day, experiment_flags):
    experiment_flags(source_health_gate=True)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", intraday=False,
                   collect=no_credentials) == 0
    receipt = build_receipt(env("PREMARKET"), day.root, at(f"{TUE}T13:04:00+00:00"))
    assert receipt["outcome"] == "published_data_only" and receipt["data_only"] == "price_sources_unavailable"
    assert receipt["synthesis"]["status"] == "not_run" and receipt["synthesis"]["calls"] == 0
    assert receipt["analysis_accepted"] is False
    assert {i: receipt["sources"][i]["status"] for i in ALPACA} == {i: "UNAVAILABLE" for i in ALPACA}


def test_a_skipped_opening_keeps_the_standing_premarket_page_and_pays_nothing(day, experiment_flags):
    """The 12-04 shape after a healthy premarket: no second paid call, nothing replaces the standing page."""
    experiment_flags(source_health_gate=True)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", intraday=False) == 0
    assert day.calls == ["PREMARKET"]
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", intraday=False,
                   collect=no_credentials) == 2
    assert day.calls == ["PREMARKET"] and day.published == ["PREMARKET"]
    metadata = day.metadata("OPEN_30M")
    skipped = metadata["synthesis"]["skipped"]
    assert metadata["synthesis"]["calls"] == 0 and "required price sources unavailable" in skipped
    assert metadata["validation"] == "FAILED" and "published" not in metadata and "publication" not in metadata
    assert "no timestamped current prints" in metadata["error"]
    assert not (day.root / "runs" / "attempts" / f"{TUE}-OPEN_30M.json").exists()
    receipt = build_receipt(env("OPEN_30M", pipeline="failure", continuity="skipped", publish="skipped",
                                current="skipped", deploy="skipped", deploy_attempt_1="skipped"),
                            day.root, at(f"{TUE}T14:04:00+00:00"))
    assert receipt["outcome"] == "refused_stale_data" and receipt["synthesis"]["calls"] == 0


def test_a_degraded_feed_or_a_manual_run_does_not_trip_the_gate(day, experiment_flags):
    experiment_flags(source_health_gate=True)

    def one_down(raw, now):
        no_credentials(raw, now)
        raw["sources"] = [dict(s, status="DEGRADED") if s["id"] == "alpaca-daily" else s for s in raw["sources"]]
    day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", intraday=False, collect=one_down)
    assert day.calls == ["PREMARKET"]


def test_a_manual_unscheduled_run_with_the_feed_down_fails_closed_without_a_request(day, experiment_flags):
    experiment_flags(source_health_gate=True)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", intraday=False, collect=no_credentials,
                   flags=("--experiment",)) == 2
    assert day.calls == []
    metadata = day.metadata("PREMARKET")
    assert metadata["synthesis"]["calls"] == 0 and "required price sources unavailable" in metadata["error"]


# --- F2: the recorded error of a refused refresh is the refusal, not the absent interpretation ---------------------


def refused_refresh(day):
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule", intraday=False,
                   collect=no_credentials) == 2
    return day.metadata("OPEN_1M")


def test_f2_flag_off_keeps_the_misattributed_error(day):
    metadata = refused_refresh(day)
    assert metadata["error"].startswith("no accepted interpretation for this session")
    assert outcome_class(dict(GREEN, pipeline="failure"), metadata) == "refused"


def test_f2_flag_on_records_the_real_refusal(day, experiment_flags):
    experiment_flags(source_health_gate=True)
    metadata = refused_refresh(day)
    assert metadata["error"] == ("refresh has no timestamped current prints: the price source returned none; "
                                 "the last accepted page stands")
    assert outcome_class(dict(GREEN, pipeline="failure"), metadata) == "refused_stale_data"
