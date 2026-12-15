"""MI-INTEGRITY-01 (DB-01): a fund trading ex-distribution is never shown as having fallen by what it paid out.

December 15, 2026. The fixture holds the issuer's December 14 closes, the amounts reported for EWY and EWT, and the
five moves the 11:02 AM ET Brief printed; trades are those moves applied to those closes. EWJ and EWH also went ex that
day by amounts no source read states, so the fixture records none for them and their price change stands.
"""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from test_pipeline import fixture_packet, narrative

from market_brief import collect, glance, run_archive
from market_brief.render import render

FIXTURE = json.loads((Path(__file__).parent / "fixtures/distributions_20261215.json").read_text())
NOW = datetime(2026, 12, 15, 16, 2, 12, tzinfo=timezone.utc)
SESSION = dict(open="2026-12-15T14:30:00+00:00", close="2026-12-15T21:00:00+00:00")
ACTIONS = FIXTURE["corporate_actions"]
NONE = {"corporate_actions": {}, "next_page_token": None}


def snapshots(**prices):
    trades = {code: row["close"] * (1 + row["printed_pct"] / 100) for code, row in FIXTURE["funds"].items()}
    return {code: {"latestTrade": {"t": "2026-12-15T16:01:50Z", "p": prices.get(code, trades[code])},
                   "dailyBar": {"t": "2026-12-15T05:00:00Z", "c": prices.get(code, trades[code])},
                   "prevDailyBar": {"t": "2026-12-14T05:00:00Z", "c": row["close"]}}
            for code, row in FIXTURE["funds"].items()}


@pytest.fixture
def shown(monkeypatch, experiment_flags):
    """The five funds as the page would show them; `actions` None leaves the candidate off."""
    def run(actions=None, **prices):
        asked = []
        experiment_flags(distribution_adjusted_proxies=actions is not None)

        def lookup(symbols, day, *args):
            asked.append((tuple(symbols), day))
            if isinstance(actions, Exception):
                raise actions
            return collect.cash_distributions(actions, day)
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
    assert shown.asked == [(glance.CODES, "2026-12-15")]
    ewy = shown.view["markets"][0]
    assert ewy["rank"] == "after a $16.08 distribution; price alone −13.97%"
    page = render(fixture_packet(), narrative(), glance=shown.view)[1]
    assert "Global equity proxies<br>EWY −2.76%" in page and "not adjusted for distributions" not in page
    archived = run_archive.glance_snapshot(shown.record, shown.view, True)
    assert "distribution" in archived["measure"] and archived["observations"][0]["change_pct"] == -2.76


def test_an_ordinary_session_is_the_same_number_on_or_off(shown):
    assert shown(NONE) == shown()


@pytest.mark.parametrize("stale", ["2026-12-14", "2026-12-16"])
def test_only_this_sessions_ex_date_counts(shown, stale):
    rows = [dict(row, ex_date=stale) for row in ACTIONS["corporate_actions"]["cash_dividends"]]
    assert shown({"corporate_actions": {"cash_dividends": rows}, "next_page_token": None}) == shown()


def test_a_genuine_large_fall_is_shown_in_full(shown):
    assert shown(NONE, EWY=139.47 * 0.86)["EWY"] == "−14.00%"           # no distribution: nothing is explained away
    assert shown(ACTIONS, EWY=123.39 * 0.86)["EWY"] == "−14.00%"        # on the ex-date: the fall beyond the payment
    assert shown(ACTIONS, EWG=39.18 * 0.80)["EWG"] == "−20.00%"         # another fund's distribution changes nothing


def test_regular_and_capital_gain_records_add_up():
    rows = [dict(symbol="EWY", ex_date="2026-12-15", rate=6.0), dict(symbol="EWY", ex_date="2026-12-15", rate=10.08)]
    assert collect.cash_distributions({"corporate_actions": {"cash_dividends": rows}}, "2026-12-15") == {
        "EWY": pytest.approx(16.08)}


@pytest.mark.parametrize("change", [dict(rate=None), dict(rate="16.08"), dict(rate=0), dict(rate=-1),
                                    dict(rate=200.0), dict(currency="KRW")])
def test_a_distribution_without_a_usable_amount_withholds_that_fund_only(shown, change):
    rows = [dict(row, **change) if row["symbol"] == "EWY" else row
            for row in ACTIONS["corporate_actions"]["cash_dividends"]]
    texts = shown({"corporate_actions": {"cash_dividends": rows}, "next_page_token": None})
    assert texts["EWY"] == "—" and texts["EWT"] == "−2.45%" and texts["EWG"] == "−0.31%"
    assert shown.view["markets"][0]["rank"] == "went ex-distribution this session; no usable amount"


@pytest.mark.parametrize("failure", [collect.SourceError("Alpaca HTTP 403"), OSError("down"), KeyError("x")])
def test_a_failed_lookup_keeps_the_prices_and_the_qualifier(shown, failure):
    assert shown(failure)["EWY"] == "−13.97%"
    assert "price change, not adjusted for distributions" in render(
        fixture_packet(), narrative(), glance=shown.view)[1]


@pytest.mark.parametrize("answer", [[], {}, {"corporate_actions": []}, {"corporate_actions": {"cash_dividends": {}}},
                                    {"corporate_actions": {"cash_dividends": ["x"]}},
                                    {"corporate_actions": {}, "next_page_token": "more"}])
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
            assert params["types"] == "cash_dividend" and params["start"] == params["end"] == "2026-12-15"
            if isinstance(actions, Exception):
                raise actions
            return actions
        return {"bars": bars} if path.endswith("bars") else snaps
    monkeypatch.setattr(collect, "_alpaca_request", request)
    result = collect.alpaca_collect(NOW, ("SPY", "XLU"), "k", "s")
    return {o["topic"]: round(o["value"], 2) for o in result["observations"]}, result, paths


XLU = {"corporate_actions": {"cash_dividends": [dict(symbol="XLU", ex_date="2026-12-15", rate=0.30)]},
       "next_page_token": None}


def test_the_analysts_prints_are_unchanged_while_the_switch_is_off(monkeypatch):
    values, _, paths = universe(monkeypatch, AssertionError("never asked"))
    assert values == {"SPY": 0.0, "XLU": -0.71} and "/v1/corporate-actions" not in paths


def test_the_analysts_prints_remove_the_distribution_when_on(monkeypatch):
    monkeypatch.setattr(collect.experiments, "analysis_enabled", lambda name: name == "distribution_adjusted_prints")
    values, result, _ = universe(monkeypatch, XLU)
    assert values == {"SPY": 0.0, "XLU": 0.0}
    assert "less a $0.3000 distribution; price alone -0.71%" in result["observations"][1]["reason"]
    values, result, _ = universe(monkeypatch, collect.SourceError("Alpaca HTTP 403"))
    assert values == {"SPY": 0.0, "XLU": -0.71}  # observations stay; the source says the check did not happen
    source = result["sources"][1]
    assert source["status"] == "DEGRADED" and "distributions not checked" in source["reason"]


def test_the_lookup_is_one_bounded_request(monkeypatch):
    seen = []
    monkeypatch.setattr(collect, "_alpaca_request", lambda path, params, *a: seen.append((path, params)) or ACTIONS)
    found = collect.alpaca_distributions(glance.CODES, "2026-12-15", collect.time.monotonic() + 20, "k", "s")
    assert found == {"EWY": 16.081677, "EWT": 7.451998} and len(seen) == 1
    assert (NOW + timedelta(0)).date().isoformat() == seen[0][1]["start"]
