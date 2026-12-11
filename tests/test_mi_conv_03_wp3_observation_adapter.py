"""MI-CONVERGENCE-03 WP3: units, baseline dates, session phase and separate price bases for Brief evidence rows."""

import copy
import json

from market_brief import experiments
from market_brief import observation_contract as oc
from market_brief.evidence import ROOT, metric_identity, model_packet

SESSION = "2026-12-09"


def packet(*rows, history=None):
    return dict(run=dict(session=dict(date=SESSION)), observations=[r for r in rows if r.get("frequency") != "daily"],
                derived=[r for r in rows if r.get("frequency") == "daily"], history=history or [])


def horizon(window_start="2026-12-01"):
    return dict(id="treasury-10y-change-5s", topic="US 10Y", metric="five-session yield change", value=-7, unit="bp",
                baseline="official entry 5 entries earlier", frequency="daily", observed_at="2026-12-08",
                retrieved_at="2026-12-09T21:02:29.612800+00:00", source_id="treasury", status="BACKGROUND",
                reason="", window_start=window_start)


def print_row(observed, status="DELAYED", reason="feed=IEX; latest trade timestamp; prior close 2026-12-08 regular "
              "session"):
    return dict(id="SPY-intraday", topic="SPY", metric="premarket return", value=0.25, unit="%",
                baseline="Alpaca IEX latest trade versus previous regular close", frequency="intraday",
                observed_at=observed, retrieved_at="2026-12-09T21:02:32.102292+00:00", source_id="alpaca-iex",
                status=status, reason=reason)


def test_a_horizon_change_carries_its_baselines_actual_date():
    row = horizon()
    observation = oc.to_observation(row, packet(row))
    assert observation["baseline"]["session_date"] == "2026-12-01"
    assert observation["baseline"]["basis"] == "official entry 5 entries earlier"  # identity text unchanged
    assert oc.validate(observation) == []


def test_without_its_date_a_positional_baseline_is_still_refused():
    row = horizon(window_start=None)
    del row["window_start"]
    assert oc.validate(oc.to_observation(row, packet(row))) == ["E_BASELINE"]


def test_a_close_print_is_never_called_premarket():
    close = oc.to_observation(print_row("2026-12-09T20:59:59.73818257Z"), packet())
    early = oc.to_observation(print_row("2026-12-09T13:55:00Z", status="AVAILABLE"), packet())
    late = oc.to_observation(print_row("2026-12-09T21:30:00Z", status="UNAVAILABLE",
                                       reason="after-hours trade, after the regular-session close"), packet())
    assert close["metric"] == early["metric"] == oc.PRINT_METRIC
    assert close["price_basis"] == "alpaca_iex_last_trade_regular"
    assert early["price_basis"] == "alpaca_iex_last_trade_premarket"
    assert late["price_basis"] == "alpaca_iex_last_trade_after_hours" and late["status"] == "missing"
    assert close["baseline"]["session_date"] == "2026-12-08" and close["session_date"] == SESSION
    assert oc.validate(close) == [] and oc.validate(early) == []


def test_the_brief_and_lab_readings_of_one_symbol_are_never_subtractable():
    brief = oc.to_observation(print_row("2026-12-09T15:00:00Z", status="AVAILABLE"), packet())
    lab = dict(brief, source="yahoo", price_basis="yahoo_5m_regular",
               baseline=dict(session_date="2026-12-08", basis="adjusted daily close", value=None))
    assert "E_PRICE_BASIS" in oc.subtractable(brief, lab) and "E_BASELINE" in oc.subtractable(brief, lab)
    assert not brief["price_basis"].startswith("yahoo")


def test_distance_from_the_average_states_its_window():
    dates = [f"2026-10-{d:02d}" for d in range(1, 31)] + [f"2026-11-{d:02d}" for d in range(1, 21)]
    row = dict(id="XLP-dma50", topic="XLP", metric="distance from 50DMA", value=4.1, unit="%",
               baseline="last completed close versus fifty-session average", observed_at=dates[-1],
               retrieved_at="2026-11-21T14:00:00+00:00", source_id="alpaca-daily", frequency="daily",
               status="BACKGROUND", reason="", adjustment="split")
    average = dict(row, id="XLP-sma50", metric="fifty-session average", value=80.5, unit="USD")
    observation = oc.to_observation(row, packet(row, average, history=[dict(symbol="XLP", dates=dates)]))
    assert observation["unit"] == "pct_change" and observation["baseline"]["session_date"] == dates[0]
    assert observation["baseline"]["value"] == 80.5 and dates[0] in observation["baseline"]["basis"]
    assert oc.validate(observation) == []


def test_every_retained_unit_has_a_contract_unit():
    retained = {"% rate", "% yield", "%", "USD", "bp spread", "bp", "bp/day", "percent change", "percent", "percentile",
                "pp", "thousand jobs"}
    assert all(oc.contract_unit(dict(unit=u, metric="x")) for u in retained)


def test_annotation_is_additive_and_reaches_neither_identity_nor_the_analyst():
    sample = json.loads((ROOT / "tests/fixtures/evidence.sample.json").read_text())
    rows = [horizon(), print_row("2026-12-09T15:00:00Z", status="AVAILABLE")]
    original = dict(sample, run=dict(sample.get("run") or {}, session=dict(date=SESSION)),
                    observations=[rows[1]], derived=[rows[0]], history=[],
                    sources=[dict(id="treasury", llm_allowed=True), dict(id="alpaca-iex", llm_allowed=True)],
                    events=[], context_items=[], attention=[], coverage={})
    before = copy.deepcopy(original)
    annotated = oc.annotate(copy.deepcopy(original))
    assert annotated["derived"][0]["baseline_date"] == "2026-12-01"
    assert annotated["derived"][0]["contract_unit"] == "bp_change"
    for old, new in zip([*before["observations"], *before["derived"]],
                        [*annotated["observations"], *annotated["derived"]]):
        assert {k: v for k, v in new.items() if k not in ("baseline_date", "contract_unit")} == old
        assert metric_identity(new) == metric_identity(old)
    assert model_packet(annotated)["derived"] == model_packet(before)["derived"]


def test_the_flags_ship_off():
    flags = json.loads((ROOT / "config/experiments.json").read_text())["flags"]
    assert flags["observation_contract"] is False and flags["participation_digest"] is False
    assert experiments.load()["observation_contract"] is False
