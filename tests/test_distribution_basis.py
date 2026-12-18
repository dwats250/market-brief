"""MI-INTEGRITY-01 (DB-01): a fund trading ex-distribution is never shown as having fallen by what it paid out.

December 15, 2026. The fixture holds the issuer's December 14 closes, the amounts reported for EWY and EWT, and the
five moves the 11:02 AM ET Brief printed; trades are those moves applied to those closes. EWJ and EWH also went ex that
day by amounts no source read states, so the fixture records none for them and their price change stands.

MI-FOUNDATION-02: a distribution is removed only when the provider and an admitted issuer record agree on every
component (`distribution_gate`). `GATE` holds a complete provider answer and synthetic issuer records that agree with
it; `tests/test_distribution_gate.py` covers each way the gate withholds.
"""

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from test_pipeline import fixture_packet, narrative

from market_brief import collect, distribution_gate, glance, run_archive
from market_brief.evidence import metric_identity
from market_brief.render import render, table_notes

FIXTURE = json.loads((Path(__file__).parent / "fixtures/distributions_20261215.json").read_text())
NOW = datetime(2026, 12, 15, 16, 2, 12, tzinfo=timezone.utc)
SESSION = dict(open="2026-12-15T14:30:00+00:00", close="2026-12-15T21:00:00+00:00")
GATE = json.loads((Path(__file__).parent / "fixtures/distributions_20261215_gate.json").read_text())
ACTIONS = GATE["complete_answer"]  # income and capital gains both on file, as the synthetic issuer records state
RECORDS = GATE["issuer_records"]  # synthetic stand-ins, each marked so; the production loader refuses them
NONE = {"corporate_actions": {}, "next_page_token": None}


@pytest.fixture(autouse=True)
def fresh_answer():
    """The run's one answer is kept for the process; every test here is its own run."""
    collect.DISTRIBUTION_ANSWER.clear()
    yield
    collect.DISTRIBUTION_ANSWER.clear()


def snapshots(**prices):
    trades = {code: row["close"] * (1 + row["printed_pct"] / 100) for code, row in FIXTURE["funds"].items()}
    return {code: {"latestTrade": {"t": "2026-12-15T16:01:50Z", "p": prices.get(code, trades[code])},
                   "dailyBar": {"t": "2026-12-15T05:00:00Z", "c": prices.get(code, trades[code])},
                   "prevDailyBar": {"t": "2026-12-14T05:00:00Z", "c": row["close"]}}
            for code, row in FIXTURE["funds"].items()}


@pytest.fixture
def shown(monkeypatch, experiment_flags):
    """The five funds as the page would show them; `actions` None leaves the candidate off. `records` are the issuer
    records the gate admits (default: the synthetic ones that agree with `ACTIONS`)."""
    def run(actions=None, records=RECORDS, **prices):
        asked = []
        experiment_flags(distribution_adjusted_proxies=actions is not None)

        def lookup(day, as_of):
            asked.append(day)
            if isinstance(actions, Exception):
                raise actions
            return distribution_gate.verify(collect.distribution_rows(actions), day, records, as_of)
        monkeypatch.setattr(glance, "distributions_for", lookup)
        record = glance.resolve(NOW, SESSION, "HOURLY_1100", lambda codes: snapshots(**prices), lambda: NOW)
        view = glance.view(record, {})
        run.asked, run.record, run.view = asked, record, view
        return {m["code"]: m["text"] for m in view["markets"]}
    return run


def test_off_the_line_repeats_december_15_and_says_what_it_is(shown):
    assert shown() == {"EWY": "−13.97%", "EWJ": "−1.05%", "EWT": "−11.47%", "EWH": "−1.62%", "EWG": "−0.31%"}
    assert shown.asked == [] and "distributions" not in shown.record  # no second request, the same record
    page = render(fixture_packet(), narrative(), glance=shown.view)[1]
    assert "Global equity proxies · price change, not adjusted for distributions<br>EWY −13.97%" in page


def test_on_the_distribution_is_removed_and_stated(shown):
    assert shown(ACTIONS) == {"EWY": "−2.76%", "EWJ": "−1.05%", "EWT": "−2.45%", "EWH": "−1.62%", "EWG": "−0.31%"}
    assert shown.asked == ["2026-12-15"]
    ewy = shown.view["markets"][0]
    assert ewy["rank"] == ("after a $16.08 distribution ($5.98 income, $10.10 short-term capital gains, checked "
                           "against the issuer); price alone −13.97%")
    page = render(fixture_packet(), narrative(), glance=shown.view)[1]
    assert "Global equity proxies · price change, less distributions the issuer confirms<br>EWY −2.76%" in page
    assert "not adjusted for distributions" not in page
    archived = run_archive.glance_snapshot(shown.record, shown.view, True)
    assert archived["record"]["distributions_on_file"] == ["EWT", "EWY"]
    assert archived["record"]["distributions_removed"] == ["EWT", "EWY"]
    assert "distribution" in archived["measure"] and archived["observations"][0]["change_pct"] == -2.76


def test_an_empty_answer_changes_no_number_and_never_reads_as_no_distribution(shown):
    assert shown(NONE) == shown()
    shown(NONE)
    assert shown.record["distributions_on_file"] == [] == shown.record["distributions_removed"]
    # The issuer says EWY went ex; the provider does not list it, so its change stands and says why.
    assert shown.view["markets"][0]["rank"] == ("price change alone; the fund began trading without its distribution "
                                                "today, so this change includes that fall: the price provider does not "
                                                "list it as going ex this session")
    page = render(fixture_packet(), narrative(), glance=shown.view)[1]
    assert "price change, less distributions the issuer confirms" in page
    assert "any other is still in the change shown" in page


def test_an_undated_record_is_named_and_never_applied_or_dropped(shown):
    rows = [{k: v for k, v in row.items() if k != "ex_date"} for row in ACTIONS["corporate_actions"]["cash_dividends"]]
    texts = shown({"corporate_actions": {"cash_dividends": rows}, "next_page_token": None}, records=[])
    assert texts["EWY"] == "−13.97%"
    assert shown.view["markets"][0]["rank"] == "a distribution is on file without its ex-date; price change alone"
    shown({"corporate_actions": {"cash_dividends": rows}, "next_page_token": None})
    assert shown.view["markets"][0]["rank"].endswith("the price provider lists it without its ex-date")


def test_a_distribution_day_is_never_ranked_against_price_only_days(shown):
    shown(ACTIONS)
    history = dict(start="2023-12-15", end="2026-12-14", sessions=300, abs_returns=[0.5] * 300)
    items = {m["code"]: m for m in glance.view(shown.record, dict.fromkeys(glance.CODES, history))["markets"]}
    assert not items["EWY"]["unusual"] and items["EWY"]["rank"].endswith("price alone −13.97%")
    assert items["EWH"]["rank"] == "largest in its baseline"


@pytest.mark.parametrize("stale", ["2026-12-14", "2026-12-16"])
def test_only_this_sessions_ex_date_counts(shown, stale):
    rows = [dict(row, ex_date=stale) for row in ACTIONS["corporate_actions"]["cash_dividends"]]
    assert shown({"corporate_actions": {"cash_dividends": rows}, "next_page_token": None}) == shown()


def test_a_genuine_large_fall_is_shown_in_full(shown):
    assert shown(NONE, EWY=139.47 * 0.86)["EWY"] == "−14.00%"           # no distribution: nothing is explained away
    assert shown(ACTIONS, EWY=123.39 * 0.86)["EWY"] == "−14.00%"        # on the ex-date: the fall beyond the payment
    assert shown(ACTIONS, EWG=39.18 * 0.80)["EWG"] == "−20.00%"         # another fund's distribution changes nothing


def test_income_and_capital_gains_are_two_record_types_and_both_count():
    answer = {"corporate_actions": {
        "cash_dividends": [dict(id="a", symbol="EWY", ex_date="2026-12-15", rate=6.0)],
        "capital_gains_distributions": [dict(id="b", symbol="EWY", ex_date="2026-12-15", long_term_rate=10.0,
                                             short_term_rate=0.08),
                                        dict(id="c", symbol="EWT", ex_date="2026-12-15", long_term_rate=2.0)]},
        "next_page_token": None}
    answer["corporate_actions"]["cash_dividends"] *= 2  # the same record twice is one payment
    assert collect.cash_distributions(answer, "2026-12-15") == ({"EWY": pytest.approx(16.08), "EWT": 2.0}, set())


@pytest.mark.parametrize("leg", [{}, dict(long_term_rate="2"), dict(long_term_rate=0), dict(short_term_rate=-1)])
def test_a_capital_gain_without_a_usable_amount_is_known_and_unknown_in_size(leg):
    rows = [dict(id="b", symbol="EWY", ex_date="2026-12-15", **leg)]
    assert collect.cash_distributions({"corporate_actions": {"capital_gains_distributions": rows},
                                       "next_page_token": None}, "2026-12-15") == ({"EWY": None}, set())


@pytest.mark.parametrize("change", [dict(rate=None), dict(rate="16.08"), dict(rate=0), dict(rate=-1),
                                    dict(rate=200.0), dict(currency="KRW")])
def test_a_distribution_without_a_usable_amount_keeps_that_funds_price_change_and_says_so(shown, change):
    """MI-FOUNDATION-02: the price change is still carried, labelled as price alone; it was dropped in 17e32f1."""
    rows = [dict(row, **change) if row["symbol"] == "EWY" else row
            for row in ACTIONS["corporate_actions"]["cash_dividends"]]
    texts = shown({"corporate_actions": dict(ACTIONS["corporate_actions"], cash_dividends=rows),
                   "next_page_token": None})
    assert texts["EWY"] == "−13.97%" and texts["EWT"] == "−2.45%" and texts["EWG"] == "−0.31%"
    why = shown.view["markets"][0]["rank"]
    assert why.startswith("price change alone; the fund began trading without its distribution today, so this change "
                          "includes that fall: the price provider ")
    assert not shown.view["markets"][0]["unusual"]


@pytest.mark.parametrize("failure", [collect.SourceError("Alpaca HTTP 403"), OSError("down"), KeyError("x")])
def test_a_failed_lookup_keeps_the_prices_and_the_qualifier(shown, failure):
    assert shown(failure)["EWY"] == "−13.97%"
    assert "price change, not adjusted for distributions" in render(
        fixture_packet(), narrative(), glance=shown.view)[1]


@pytest.mark.parametrize("answer", [[], {}, {"corporate_actions": []}, {"corporate_actions": {"cash_dividends": {}}},
                                    {"corporate_actions": {"cash_dividends": ["x"]}},
                                    {"corporate_actions": {}}, {"corporate_actions": {}, "next_page_token": "more"},
                                    {"corporate_actions": {"capital_gains_distributions": None},
                                     "next_page_token": None},
                                    {"corporate_actions": {"cash_dividends": [dict(rate=1.0)]},
                                     "next_page_token": None}])
def test_an_answer_that_is_not_a_complete_list_is_a_failure_never_no_distribution(answer):
    with pytest.raises(collect.SourceError):
        collect.cash_distributions(answer, "2026-12-15")


# --- the analyst's own prints: the same rule, a separate switch ------------------------------------------------

def universe(monkeypatch, actions):
    """XLU goes ex by $0.30 on an unchanged day: alone, its price reads as a fall of 0.71%."""
    bars = {s: [{"t": f"2026-12-{d:02d}T05:00:00Z", "c": c, "o": c, "h": c, "l": c} for d in (10, 11, 14)]
            for s, c in (("SPY", 697.4), ("XLU", 42.15))}
    snaps = {s: {"latestTrade": {"t": "2026-12-15T16:01:50Z", "p": p}, "prevDailyBar": bars[s][-1]}
             for s, p in (("SPY", 697.4), ("XLU", 41.85))}
    paths = []

    def request(path, params, *args):
        paths.append(path)
        if path == "/v1/corporate-actions":
            if isinstance(actions, Exception):
                raise actions
            return actions
        return {"bars": bars} if path.endswith("bars") else snaps
    monkeypatch.setattr(collect, "_alpaca_request", request)
    result = collect.alpaca_collect(NOW, ("SPY", "XLU"), "k", "s")
    return {o["topic"]: round(o["value"], 2) for o in result["observations"]}, result, paths


PRICE_ONLY = "Alpaca IEX latest trade versus previous regular close"
XLU = {"corporate_actions": {"cash_dividends": [dict(symbol="XLU", ex_date="2026-12-15", payable_date="2026-12-17",
                                                     rate=0.30)]},
       "next_page_token": None}
XLU_RECORD = dict(GATE["issuer_records"][0], symbol="XLU", payable_date="2026-12-17", total=0.30,
                  components=dict(income=0.30, return_of_capital=0, capital_gain_short=0, capital_gain_long=0))


@pytest.fixture
def issuer(monkeypatch):
    """The gate's issuer records for the analyst's prints: the synthetic XLU record unless a test replaces it."""
    held = [XLU_RECORD]
    monkeypatch.setattr(distribution_gate, "load_records", lambda *a, **k: list(held))
    return held


def test_the_analysts_prints_are_unchanged_while_the_switch_is_off(monkeypatch):
    values, _, paths = universe(monkeypatch, AssertionError("never asked"))
    assert values == {"SPY": 0.0, "XLU": -0.71} and "/v1/corporate-actions" not in paths


def test_the_analysts_prints_remove_the_distribution_when_on(monkeypatch, issuer):
    monkeypatch.setattr(collect.experiments, "analysis_enabled", lambda name: name == "distribution_adjusted_prints")
    values, result, _ = universe(monkeypatch, XLU)
    assert values == {"SPY": 0.0, "XLU": 0.0}
    assert "price alone -0.71%" in result["observations"][1]["reason"]
    assert [o["baseline"] for o in result["observations"]] == [
        PRICE_ONLY, PRICE_ONLY + " less a $0.3000 cash distribution ($0.3000 income, as the issuer states)"]
    iex = result["sources"][1]
    assert iex["status"] == "AVAILABLE" and iex["reason"] == (
        "distributions removed for 2026-12-15: XLU $0.3000 (only one the price provider and an issuer record agree "
        "on); no record is not proof of none")
    collect.DISTRIBUTION_ANSWER.clear()
    values, result, _ = universe(monkeypatch, collect.SourceError("Alpaca HTTP 403"))
    assert values == {"SPY": 0.0, "XLU": -0.71}  # observations stay; the source says the check did not happen
    source = result["sources"][1]
    assert source["status"] == "DEGRADED" and "distributions not checked" in source["reason"]


def test_an_empty_or_undated_answer_leaves_the_prints_price_only_and_says_so(monkeypatch, issuer):
    monkeypatch.setattr(collect.experiments, "analysis_enabled", lambda name: name == "distribution_adjusted_prints")
    issuer.clear()
    values, result, _ = universe(monkeypatch, NONE)
    assert values == {"SPY": 0.0, "XLU": -0.71} and {o["baseline"] for o in result["observations"]} == {PRICE_ONLY}
    assert result["sources"][1]["reason"] == (
        "distributions removed for 2026-12-15: none (only one the price provider and an issuer record agree on); "
        "no record is not proof of none")
    collect.DISTRIBUTION_ANSWER.clear()
    rows = [dict(id="a", symbol="XLU", rate=0.30)]
    values, result, _ = universe(monkeypatch, {"corporate_actions": {"cash_dividends": rows}, "next_page_token": None})
    source = result["sources"][1]
    assert values["XLU"] == -0.71 and source["status"] == "DEGRADED"
    assert "a distribution is on file without its ex-date for XLU" in source["reason"]


def test_an_adjusted_print_is_never_compared_with_a_price_only_one(monkeypatch, issuer):
    """The baseline is part of a measurement's identity, so the two bases are two measurements."""
    monkeypatch.setattr(collect.experiments, "analysis_enabled", lambda name: name == "distribution_adjusted_prints")
    _, before, _ = universe(monkeypatch, NONE)
    collect.DISTRIBUTION_ANSWER.clear()
    _, after, _ = universe(monkeypatch, XLU)
    keys = [[metric_identity(o)["key"] for o in r["observations"]] for r in (before, after)]
    assert keys[0][0] == keys[1][0] and keys[0][1] != keys[1][1]


def test_the_lookup_spans_processing_dates_and_both_lines_share_one_answer(monkeypatch, experiment_flags, issuer):
    """The provider's interval is its processing date: SPY goes ex Dec 18 and is paid Jan 29."""
    seen = []
    monkeypatch.setenv("APCA_API_KEY_ID", "k")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "s")
    monkeypatch.setattr(collect, "_alpaca_request", lambda path, params, *a: seen.append((path, params)) or ACTIONS)
    issuer[:] = GATE["issuer_records"]
    found = collect.alpaca_distributions("2026-12-15", collect.time.monotonic() + 20, "k", "s", NOW)
    assert found == glance.distributions_for("2026-12-15", NOW)
    assert found["paid"] == {"EWY": 16.081677, "EWT": 7.451998} and found["withheld"] == {}
    (path, params), = seen
    assert path == "/v1/corporate-actions" and params["data_quality"] == "all"
    assert params["types"] == "cash_dividend,capital_gains_distribution"
    assert params["start"] <= "2026-12-15" and params["end"] >= "2027-01-29"
    assert set(params["symbols"].split(",")) == {*glance.CODES, *collect.ALPACA_UNIVERSE}


def test_the_equity_table_names_an_adjusted_change_and_its_price_only_columns():
    def notes(baseline, **structure):
        row = dict(topic="XLU", frequency="intraday", baseline=baseline, **structure)
        cell = dict(id="XLU-intraday", observed_at="2026-12-15T16:01:50Z", status="AVAILABLE")
        return table_notes([dict(symbol="XLU", intraday=cell)], "Intraday vs prior close", dict(observations=[row]),
                           SESSION)
    assert notes(PRICE_ONLY) == []
    # The note reads the row's structure (MI-FOUNDATION-02-R1); prose alone is the provider-only code's row (B8).
    assert notes(PRICE_ONLY + " less a $0.3000 cash distribution", adjustment="split_dividend",
                 distribution=dict(removed=0.3, components={}, verified=True, record={})) == [
        "Change leaves out a cash distribution that went ex this session: XLU $0.30. "
        "The 20-session and 50DMA columns are price alone."]
