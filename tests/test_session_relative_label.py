"""WP2-B C4 (flag `session_relative_label`): an intraday print's basis is named session-relative (finding F11) without
renaming `premarket return`, which is the measurement's identity and what several consumers filter on."""

import json

import pytest
from test_cadence import TUE, Day
from test_session_memory import full_day
from test_session_memory import record as memory_record

from market_brief import editorial
from market_brief.collect import RECOVERED_TRADE
from market_brief.evidence import metric_identity
from market_brief.memory import MEMORY_FILE


def row(observed, status="AVAILABLE", reason="prior close 2026-09-04 regular session", metric="premarket return"):
    return dict(id="SPY-intraday", topic="SPY", metric=metric, value=-0.4, unit="%", frequency="intraday",
                observed_at=f"{TUE}T{observed}+00:00", status=status, reason=reason, baseline="b")


@pytest.mark.parametrize(("observed", "status", "expected"), [
    ("09:00:00", "AVAILABLE", "premarket return vs prior regular close 2026-09-04"),
    ("15:00:00", "AVAILABLE", "session return vs prior regular close 2026-09-04"),
    ("19:59:58", "PROVISIONAL", "session return vs prior regular close 2026-09-04; provisional near the close, "
                                "not an official close"),
    ("06:00:00", "AVAILABLE", "overnight return vs prior regular close 2026-09-04"),
])
def test_basis_names_the_stage_and_the_anchor(observed, status, expected):
    assert editorial.return_basis(row(observed, status)) == expected


def test_a_recovered_print_and_an_after_hours_trade_are_never_a_regular_close():
    reason = f"{RECOVERED_TRADE}; prior close 2026-09-04 regular session"
    recovered = editorial.return_basis(row("19:59:59", "PROVISIONAL", reason))
    assert "retrospective" in recovered and "official close" in recovered
    after = editorial.return_basis(row("20:30:00", "UNAVAILABLE"))
    assert after == ("after-hours return vs prior regular close 2026-09-04; an after-hours trade, "
                     "not a regular-session close")


@pytest.mark.parametrize("bad", [dict(frequency="daily"), dict(metric="daily return"), dict(observed_at="x"),
                                 dict(observed_at=None)])
def test_a_row_it_cannot_place_gets_no_label(bad):
    assert editorial.return_basis(dict(row("15:00:00"), **bad)) is None


def test_labelling_is_additive_and_leaves_identity_and_the_metric_alone():
    original = row("15:00:00")
    packet = dict(observations=[dict(original), dict(original, id="X", frequency="daily")])
    before = metric_identity(original)
    editorial.label_return_bases(packet)
    labelled = packet["observations"][0]
    assert labelled["metric"] == "premarket return" and metric_identity(labelled) == before
    assert {k: v for k, v in labelled.items() if k != "basis_label"} == original
    assert "basis_label" not in packet["observations"][1]


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    return Day(monkeypatch, tmp_path)


def test_flag_off_the_session_record_carries_no_label_and_the_close_is_unchanged(day):
    assert full_day(day) == 0
    returns = memory_record(day)["observed"]["returns"]
    assert returns["SPY"]["metric"] == "premarket return" and "basis_label" not in returns["SPY"]
    assert "experiments" not in day.metadata("CLOSE_1M")


def test_flag_on_the_close_record_names_the_basis_and_every_consumer_still_reads_the_metric(day, experiment_flags):
    experiment_flags(session_relative_label=True)
    assert full_day(day) == 0
    assert day.calls == ["PREMARKET", "OPEN_30M"]  # no extra call
    saved = memory_record(day)
    spy = saved["observed"]["returns"]["SPY"]
    assert spy["metric"] == "premarket return"  # identity and filters (state, context, render) are unchanged
    assert spy["basis_label"] == "session return vs prior regular close 2026-09-04"
    evidence = json.loads((day.folder("CLOSE_1M") / "evidence.json").read_text())
    labelled = [r for r in evidence["observations"] if r.get("basis_label")]
    assert labelled and all(r["metric"] == "premarket return" for r in labelled)
    # The analyst never sees the field: the saved context carries no basis_label.
    context = (day.folder("PREMARKET") / "analyst_context.json").read_text()
    assert "basis_label" not in context
    assert (day.folder("CLOSE_1M") / MEMORY_FILE).is_file()
