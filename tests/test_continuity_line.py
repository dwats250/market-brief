"""WP2-B C3 (flag `continuity_line`): 'Since the last page: ...' is computed from the stored previous block, never
narrated, and names every domain it cannot measure."""

import pytest
from test_cadence import TUE, Day

from market_brief import editorial


def snap(session, rows, prior="2026-09-04"):
    return dict(session_date=session, rows={s: dict(id=f"{s}-intraday", topic=s, value=v, prior_close=prior,
                                                    observed_at=f"{session}T15:00:00+00:00")
                                            for s, v in rows.items()})


def cmp_row(topic, status, delta=None, anchor="latest", ref=None, unit="% yield", metric="daily par yield"):
    return dict(anchor=anchor, topic=topic, metric=metric, unit=unit, status=status, delta=delta,
                current_ref=ref or f"{topic}-daily", prior_ref=f"{anchor}:{topic}-daily")


ANCHOR = dict(latest=dict(checkpoint="OPEN_30M", session_date=TUE, evidence_cutoff=f"{TUE}T14:01:00+00:00"))
SECTORS = ["XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY"]


def packet(comparisons, market_state=None, anchors=ANCHOR, status="available", observations=(), sectors=None):
    obs = [dict(id=f"{s}-intraday", topic=s, metric="intraday return", value=v, unit="%", frequency="intraday",
                observed_at=f"{TUE}T16:00:00+00:00", status="AVAILABLE",
                reason="prior close 2026-09-04 regular session") for s, v in (sectors or {}).items()]
    return dict(run=dict(target_time=f"{TUE}T16:01:00+00:00",
                         session=dict(date=TUE, open=f"{TUE}T13:30:00+00:00", close=f"{TUE}T20:00:00+00:00")),
                observations=[*obs, *observations], derived=[],
                continuity=dict(status=status, anchors=anchors, comparisons=comparisons,
                                **({"market_state": market_state} if market_state else {})))


def test_unchanged_rates_changed_breadth_and_credit_not_observed():
    before = snap(TUE, dict.fromkeys(SECTORS, 0.3))
    now = {s: (0.2 if i < 5 else -0.2) for i, s in enumerate(SECTORS)}
    line = editorial.continuity_line(packet(
        [cmp_row("US 2Y", "no_new_observation"), cmp_row("US 10Y", "no_new_observation")], before, sectors=now))
    assert line["label"] == "Since the Opening structure page (10:01 AM ET)"
    assert line["parts"] == ["rates unchanged (same Treasury curve)",
                             "sector breadth fewer: 11 of 11 sector ETFs above their prior close, now 5 of 11",
                             "credit not observed"]
    assert "US 2Y-daily" in line["refs"] and "XLB-intraday" in line["refs"]


def test_a_changed_curve_names_each_move_in_whole_bp_with_a_true_minus():
    line = editorial.continuity_line(packet([cmp_row("US 2Y", "changed", -0.04), cmp_row("US 10Y", "changed", 0.03)]))
    assert line["parts"][0] == "rates changed (US 10Y +3 bp, US 2Y −4 bp)"


@pytest.mark.parametrize(("rows", "text"), [
    ([], "rates not observed"),
    ([cmp_row("US 2Y", "unavailable"), cmp_row("US 10Y", "unavailable")], "rates not observed"),
    ([cmp_row("US 2Y", "not_comparable")], "rates not comparable"),
])
def test_rates_it_cannot_measure_are_named_not_inferred(rows, text):
    assert editorial.continuity_line(packet(rows))["parts"][0] == text


def test_other_anchors_comparisons_are_ignored():
    rows = [cmp_row("US 10Y", "changed", 0.05, anchor="premarket"), cmp_row("US 10Y", "no_new_observation")]
    assert editorial.continuity_line(packet(rows))["parts"][0].startswith("rates unchanged")


def test_the_newest_anchor_is_used_and_a_close_anchor_says_the_last_close():
    anchors = dict(previous_close=dict(checkpoint="CLOSE_1M", session_date="2026-09-04",
                                       evidence_cutoff="2026-09-04T20:01:00+00:00"),
                   premarket=dict(checkpoint="PREMARKET", session_date=TUE, evidence_cutoff=f"{TUE}T13:00:00+00:00"))
    assert editorial.continuity_line(packet([], anchors=anchors))["label"] == "Since the Premarket page (9:00 AM ET)"
    only = dict(previous_close=anchors["previous_close"])
    assert editorial.continuity_line(packet([], anchors=only))["label"] == "Since the last close (Fri Sep 4)"


def test_breadth_is_not_compared_without_a_same_session_snapshot_or_a_full_cohort():
    now = dict.fromkeys(SECTORS, 0.2)
    assert editorial.continuity_line(packet([], sectors=now))["parts"][1].startswith("breadth not compared")
    other = snap("2026-09-04", dict.fromkeys(SECTORS, 0.2))
    assert editorial.continuity_line(packet([], other, sectors=now))["parts"][1].startswith("breadth not compared")
    thin = snap(TUE, dict.fromkeys(SECTORS[:4], 0.2))
    assert editorial.continuity_line(packet([], thin, sectors=now))["parts"][1] == "breadth not comparable"
    moved = snap(TUE, dict.fromkeys(SECTORS, 0.2), prior="2026-09-03")
    assert editorial.continuity_line(packet([], moved, sectors=now))["parts"][1] == "breadth not comparable"


def test_a_credit_measure_in_the_packet_is_never_reported_as_not_observed():
    credit = dict(id="HY-oas", topic="HY OAS", status="AVAILABLE", source_id="fred")
    line = editorial.continuity_line(packet([], observations=[credit]))
    assert not any("credit" in part for part in line["parts"])


@pytest.mark.parametrize("kwargs", [dict(status="cold_start"), dict(anchors={})])
def test_it_renders_nothing_without_a_stored_previous_block(kwargs):
    assert editorial.continuity_line(packet([], **kwargs)) is None
    assert editorial.continuity_line(dict(run={}, observations=[])) is None


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    return Day(monkeypatch, tmp_path)


def test_on_the_page_a_refresh_says_what_it_computed_since_the_premarket(day, experiment_flags):
    experiment_flags(continuity_line=True)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    assert "continuity-line" not in day.page("PREMARKET")  # a cold start has no stored block
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    page = day.page("OPEN_1M")
    assert 'class="fine continuity-line"' in page and "Since the Premarket page (9:01 AM ET):" in page
    assert "credit not observed" in page and "rates unchanged (same Treasury curve)" in page


def test_derived_rate_rows_in_other_units_are_never_read_as_yield_changes():
    """AH-BRIEF-05: the recorded Dec 8 premarket printed 'US 10Y +600 bp, US 10Y +100 bp, US 10Y −18 bp, US 10Y
    −320 bp' from the 20- and 5-session changes, volatility and its percentile. Only the yield levels are compared."""
    rows = [cmp_row("US 10Y", "no_new_observation"), cmp_row("US 2Y", "no_new_observation"),
            cmp_row("US 10Y", "changed", 6, unit="bp", metric="twenty-session yield change", ref="t10-20s"),
            cmp_row("US 10Y", "changed", 1, unit="bp", metric="five-session yield change", ref="t10-5s"),
            cmp_row("US 10Y", "changed", -0.18, unit="bp/day", metric="twenty-session yield volatility", ref="vol"),
            cmp_row("US 10Y", "changed", -3.2, unit="percentile", metric="volatility percentile", ref="pct")]
    line = editorial.continuity_line(packet(rows))
    assert line["parts"][0] == "rates unchanged (same Treasury curve)"
    assert not {"t10-20s", "t10-5s", "vol", "pct"} & set(line["refs"])
