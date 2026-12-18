"""MI-FOUNDATION-02 (DB-01): a distribution is removed from a fund's move only when the price provider and an admitted
issuer record agree on every component. Otherwise the price change stands, labelled as price alone, with the reason.

The failing example is December 15, 2026: the provider held only the capital-gains part of the EWY ($10.10 of $16.08)
and EWT ($5.78 of $7.45) distributions in an answer with no further page, and `17e32f1` removed that part as if it were
the whole payment (EWY shown at -7.25% instead of the price change -13.97% or the full adjustment -2.76%). Every
issuer record here is a synthetic stand-in, marked so in the fixture; none is issuer evidence.
"""

import copy
import json
from datetime import datetime, timezone

import pytest
from test_distribution_basis import FIXTURE, GATE, NOW, PRICE_ONLY, RECORDS, shown  # noqa: F401 - shared fixture
from test_pipeline import fixture_packet, narrative

from market_brief import collect, distribution_gate
from market_brief.distribution_gate import (
    AMBIGUOUS,
    NO_ISSUER,
    PROVIDER_ABSENT,
    SPLIT,
    UNUSABLE,
    WITHHELD_NOTE,
    load_records,
    record_problem,
    verify,
)
from market_brief.render import render, table_notes

PARTIAL, COMPLETE = GATE["partial_answer"], GATE["complete_answer"]
EWY_MISMATCH = ("the price provider lists $10.10 ($10.10 short-term capital gains) and the issuer's record $16.08 "
                "($5.98 income, $10.10 short-term capital gains)")
EWT_MISMATCH = ("the price provider lists $5.78 ($2.32 short-term capital gains, $3.46 long-term capital gains) and "
                "the issuer's record $7.45 ($1.67 income, $2.32 short-term capital gains, "
                "$3.46 long-term capital gains)")
KEPT = ("price change alone; the fund began trading without its distribution today, so this change includes "
        "that fall: ")


@pytest.fixture(autouse=True)
def fresh_answer():
    collect.DISTRIBUTION_ANSWER.clear()
    yield
    collect.DISTRIBUTION_ANSWER.clear()


def gate(answer, records=RECORDS, day="2026-12-15", as_of=NOW):
    return verify(collect.distribution_rows(answer), day, records, as_of)


def record(symbol="EWY", **change):
    base = next(r for r in RECORDS if r["symbol"] == "EWY")
    return dict(copy.deepcopy(base), symbol=symbol, **change)


# --- the failing example ------------------------------------------------------------------------------------------

def test_the_synthetic_records_are_well_formed_and_marked_synthetic():
    for row in RECORDS:
        assert row["synthetic"] is True and "SYNTHETIC" in row["source"]["document"]
        assert record_problem(row, allow_synthetic=True) is None
        assert record_problem(row) == "it is a synthetic stand-in, not an issuer record"


def test_december_15_partial_answer_is_withheld_on_the_proxy_line(shown):  # noqa: F811
    texts = shown(PARTIAL)
    assert texts == {"EWY": "−13.97%", "EWJ": "−1.05%", "EWT": "−11.47%", "EWH": "−1.62%", "EWG": "−0.31%"}
    ewy, ewj, ewt = (shown.view["markets"][i] for i in (0, 1, 2))
    assert ewy["rank"] == KEPT + EWY_MISMATCH and ewt["rank"] == KEPT + EWT_MISMATCH
    assert ewj["rank"] == KEPT + NO_ISSUER  # on file with the provider, no issuer record: price alone, said so
    assert shown.record["distributions_on_file"] == ["EWH", "EWJ", "EWT", "EWY"]
    assert shown.record["distributions_removed"] == []
    assert "distribution" not in shown.record["markets"]["EWY"]  # no adjusted figure exists to be mistaken
    page = render(fixture_packet(), narrative(), glance=shown.view)[1]
    assert ("Global equity proxies · price change, less distributions the issuer confirms; EWY, EWJ, EWT, EWH still "
            "include theirs<br>EWY −13.97%") in page


def test_on_the_ex_date_no_reader_text_says_the_distribution_was_paid(shown):  # noqa: F811
    """Review B3: Dec 15 was the ex-date; payment was Dec 18. Nothing the reader sees may say it was paid today."""
    shown(PARTIAL)
    page = render(fixture_packet(), narrative(), glance=shown.view)[1]
    ranks = " ".join(m["rank"] for m in shown.view["markets"])
    assert "began trading without its distribution today" in ranks
    for text in (ranks, page):
        assert "paid out" not in text and "paid today" not in text


def test_december_15_partial_answer_is_withheld_from_the_analysts_prints(monkeypatch):
    values, result = analyst(monkeypatch, PARTIAL)
    assert values == {"SPY": 0.0, "EWY": -13.97, "EWT": -11.47}
    ewy = next(o for o in result["observations"] if o["topic"] == "EWY")
    assert ewy["baseline"] == PRICE_ONLY and ewy["reason"].endswith(f"; {WITHHELD_NOTE}: {EWY_MISMATCH}")
    source = result["sources"][1]
    assert source["status"] == "DEGRADED"
    assert f"distribution not removed for EWY: {EWY_MISMATCH}; its change is price alone" in source["reason"]
    assert table(result) == ["Change is the price change alone and still holds a distribution that went ex this "
                             f"session: EWT, because {EWT_MISMATCH}; EWY, because {EWY_MISMATCH}."]


def test_complete_and_verified_the_basis_states_the_amount_and_its_components(monkeypatch, shown):  # noqa: F811
    values, result = analyst(monkeypatch, COMPLETE)
    assert values == {"SPY": 0.0, "EWY": -2.76, "EWT": -2.45}
    ewy = next(o for o in result["observations"] if o["topic"] == "EWY")
    assert ewy["baseline"] == (PRICE_ONLY + " less a $16.0817 cash distribution ($5.9818 income, $10.0999 short-term "
                               "capital gains, as the issuer states)")
    assert ewy["reason"].endswith("price alone -13.97%")
    assert result["sources"][1]["status"] == "AVAILABLE"
    assert table(result) == ["Change leaves out a cash distribution that went ex this session: EWT $7.45, EWY $16.08. "
                             "The 20-session and 50DMA columns are price alone."]
    assert shown(COMPLETE)["EWY"] == "−2.76%" and "kept" not in shown.view


# --- each way the gate withholds ----------------------------------------------------------------------------------

def test_no_issuer_record_withholds_even_a_complete_answer():
    verdict = gate(COMPLETE, records=[])
    assert verdict["paid"] == {} and verdict["withheld"] == {"EWT": NO_ISSUER, "EWY": NO_ISSUER}


def test_the_shipped_issuer_file_is_empty_and_refuses_synthetic_records(tmp_path):
    shipped = json.loads(distribution_gate.RECORDS.read_text())
    assert shipped["schema"] == distribution_gate.SCHEMA and shipped["records"] == [] and load_records() == []
    path = tmp_path / "records.json"
    path.write_text(json.dumps(dict(schema=distribution_gate.SCHEMA, records=RECORDS)))
    refused = load_records(path)
    assert [r["refused"] for r in refused] == ["the issuer record is not usable: it is a synthetic stand-in, not an "
                                               "issuer record"] * 2
    assert gate(COMPLETE, refused)["withheld"]["EWY"] == refused[0]["refused"]
    assert gate(COMPLETE, load_records(path, allow_synthetic=True))["paid"] == {"EWY": 16.081677, "EWT": 7.451998}
    path.write_text("{not json")
    assert load_records(path) == []


@pytest.mark.parametrize("change, problem", [
    (dict(components=dict(income=5.981802, capital_gain_short=10.099875)), "it does not state every component"),
    (dict(total=17.0), "its components do not add up to its total"),
    (dict(payable_date=None), "its dates are not stated"),
    (dict(currency="KRW"), "its currency is not US dollars"),
    (dict(revision=2), "its revision is not stated"),
    (dict(source=dict(issuer="x", document="y", retrieved_at="2026-12-15T12:00:00Z")), "its source is not stated"),
    (dict(split=dict(new=2)), "its split is not stated as new and old shares"),
])
def test_a_partial_issuer_record_is_refused_and_withholds(change, problem):
    row = record(**change)
    assert record_problem(row, allow_synthetic=True) == problem


@pytest.mark.parametrize("delta, removed", [(0.0004, True), (-0.0004, True), (0.0006, False), (0.01, False)])
def test_amounts_must_agree_within_the_stated_tolerance(delta, removed):
    answer = copy.deepcopy(COMPLETE)
    answer["corporate_actions"]["cash_dividends"][1]["rate"] += delta  # EWY income
    verdict = gate(answer)
    assert ("EWY" in verdict["paid"]) is removed
    if not removed:
        assert verdict["withheld"]["EWY"].startswith("the price provider lists $16.")


def test_every_leg_within_tolerance_but_the_total_outside_it_is_withheld():
    """Review B4: +$0.0004 on each EWT capital-gains leg is $0.0008 on the total, over the $0.0005 tolerance."""
    answer = copy.deepcopy(COMPLETE)
    ewt = answer["corporate_actions"]["capital_gains_distributions"][0]
    ewt["short_term_rate"] += 0.0004
    ewt["long_term_rate"] += 0.0004
    verdict = gate(answer)
    assert "EWT" not in verdict["paid"] and "EWY" in verdict["paid"]
    assert verdict["withheld"]["EWT"] == ("the price provider lists $7.4528 ($1.6702 income, $2.3195 short-term "
                                          "capital gains, $3.4631 long-term capital gains) and the issuer's record "
                                          "$7.4520 ($1.6702 income, $2.3191 short-term capital gains, $3.4627 "
                                          "long-term capital gains)")


def test_each_component_the_provider_splits_is_compared_on_its_own():
    """Short- and long-term gains that trade places with the same sum are two disagreements, not one agreement."""
    answer = copy.deepcopy(COMPLETE)
    ewt = answer["corporate_actions"]["capital_gains_distributions"][0]
    ewt["short_term_rate"] += 0.3
    ewt["long_term_rate"] -= 0.3
    assert gate(answer)["withheld"]["EWT"].startswith("the price provider lists $7.45 (")


def unsplit(answer):
    """The provider's EWT capital gains as one unsplit rate."""
    ewt = answer["corporate_actions"]["capital_gains_distributions"][0]
    ewt["rate"] = ewt.pop("short_term_rate") + ewt.pop("long_term_rate")
    return answer


def test_an_unsplit_provider_amount_is_compared_where_both_state_it_and_the_basis_says_so(monkeypatch):
    verdict = gate(unsplit(copy.deepcopy(COMPLETE)))
    assert verdict["paid"]["EWT"] == 7.451998
    assert verdict["compared"] == {"EWT": [distribution_gate.TOGETHER["capital_gain"]]}
    assert distribution_gate.TOGETHER["capital_gain"] == ("short-term and long-term capital gains checked together, "
                                                          "as the price provider does not split them")
    _, result = analyst(monkeypatch, unsplit(copy.deepcopy(COMPLETE)))
    ewt = next(o for o in result["observations"] if o["topic"] == "EWT")
    assert ewt["baseline"] == (PRICE_ONLY + " less a $7.4520 cash distribution ($1.6702 income, $2.3191 short-term "
                               "capital gains, $3.4627 long-term capital gains, as the issuer states; short-term and "
                               "long-term capital gains checked together, as the price provider does not split them)")


def test_income_and_return_of_capital_are_compared_together_and_said_so(shown):  # noqa: F811
    """The provider files one cash amount; an issuer that splits it into income and return of capital is compared
    on the sum, which is the finest level both state, and the reader is told."""
    ewy = record(components=dict(income=1.981802, return_of_capital=4.0, capital_gain_short=10.099875,
                                 capital_gain_long=0))
    records = [ewy, next(r for r in RECORDS if r["symbol"] == "EWT")]
    verdict = gate(COMPLETE, records)
    assert verdict["paid"]["EWY"] == 16.081677
    assert verdict["compared"] == {"EWY": [distribution_gate.TOGETHER["cash"]]}
    assert distribution_gate.TOGETHER["cash"] == ("income and return of capital checked together, as the price "
                                                  "provider does not split them")
    shown(COMPLETE, records=records)
    assert shown.view["markets"][0]["rank"] == (
        "after a $16.08 distribution ($1.98 income, $4.00 return of capital, $10.10 short-term capital gains, checked "
        "against the issuer; income and return of capital checked together, as the price provider does not split "
        "them); price alone −13.97%")


def test_a_fully_split_agreement_says_nothing_extra(shown):  # noqa: F811
    assert gate(COMPLETE)["compared"] == {}
    shown(COMPLETE)
    assert "checked together" not in shown.view["markets"][0]["rank"]
    assert "distribution_compared" not in shown.record["markets"]["EWY"]


def test_a_payment_filed_for_a_different_processing_date_is_withheld():
    answer = copy.deepcopy(COMPLETE)
    for group in answer["corporate_actions"].values():
        for row in group:
            if row["symbol"] == "EWY":
                row.update(process_date="2026-12-22", payable_date="2026-12-22")
    assert gate(answer)["withheld"]["EWY"] == ("the price provider files it for payment on 2026-12-22, the issuer on "
                                               "2026-12-18")


def test_a_payment_the_provider_dates_ex_another_day_is_withheld():
    answer = copy.deepcopy(COMPLETE)
    for group in answer["corporate_actions"].values():
        for row in group:
            row["ex_date"] = "2026-12-16" if row["symbol"] == "EWY" else row["ex_date"]
    verdict = gate(answer)
    assert verdict["withheld"] == {"EWY": "the price provider dates it ex 2026-12-16"} and "EWT" in verdict["paid"]
    assert gate({"corporate_actions": {}, "next_page_token": None})["withheld"]["EWY"] == PROVIDER_ABSENT


def test_a_revised_issuer_record_governs_from_its_admission_and_never_before():
    revised = record(total=16.131677, revision=2, supersedes=1, admitted_at="2026-12-15T15:00:00Z",
                     components=dict(income=6.031802, return_of_capital=0, capital_gain_short=10.099875,
                                     capital_gain_long=0))
    records = [record(), revised, next(r for r in RECORDS if r["symbol"] == "EWT")]
    after = gate(COMPLETE, records)  # NOW is 16:02 UTC: revision 2 is known and the provider still has revision 1
    why = after["withheld"]["EWY"]
    assert why.startswith("the price provider lists $16.08") and "the issuer's record $16.13" in why
    before = gate(COMPLETE, records, as_of=datetime(2026, 12, 15, 14, 0, tzinfo=timezone.utc))
    assert before["paid"]["EWY"] == 16.081677  # as known at 14:00: revision 1, no look-ahead
    answer = copy.deepcopy(COMPLETE)
    answer["corporate_actions"]["cash_dividends"][1]["rate"] = 6.031802
    assert gate(answer, records)["paid"]["EWY"] == 16.131677
    assert gate(COMPLETE, [record(), record(total=16.081677, admitted_at="2026-12-15T13:00:00Z")])["withheld"][
        "EWY"] == AMBIGUOUS


def test_an_issuer_record_admitted_after_the_run_is_not_used():
    late = [dict(r, admitted_at="2026-12-15T17:00:00Z") for r in RECORDS]
    assert gate(COMPLETE, late)["withheld"] == {"EWT": NO_ISSUER, "EWY": NO_ISSUER}


def test_a_split_on_the_ex_date_withholds_the_adjustment(shown):  # noqa: F811
    records = [record(split=dict(new=2, old=1)), RECORDS[1]]
    assert gate(COMPLETE, records)["withheld"] == {"EWY": SPLIT}
    assert record_problem(records[0], allow_synthetic=True) is None
    texts = shown(COMPLETE, records=records)
    assert texts["EWY"] == "−13.97%" and texts["EWT"] == "−2.45%"
    assert shown.view["markets"][0]["rank"] == KEPT + SPLIT


@pytest.mark.parametrize("row", [dict(rate=None), dict(rate=-1.0), dict(currency="KRW"), dict(rate=float("nan"))])
def test_an_unusable_provider_amount_withholds(row):
    answer = copy.deepcopy(COMPLETE)
    answer["corporate_actions"]["cash_dividends"][1].update(row)
    assert gate(answer)["withheld"]["EWY"] == UNUSABLE


def test_a_capital_gain_whose_total_and_parts_disagree_is_unusable():
    answer = copy.deepcopy(COMPLETE)
    answer["corporate_actions"]["capital_gains_distributions"][1]["rate"] = 12.0
    assert gate(answer)["withheld"]["EWY"] == UNUSABLE


@pytest.mark.parametrize("answer", [{"corporate_actions": {}, "next_page_token": "more"}, {"corporate_actions": []}])
def test_a_multi_page_or_failed_answer_is_refused_and_every_change_stays_price_only(shown, answer):  # noqa: F811
    with pytest.raises(collect.SourceError):
        gate(answer)
    assert shown(collect.SourceError("refused"))["EWY"] == "−13.97%"
    assert shown.record["distributions"] == "not checked: SourceError"


# --- the analyst's prints, on the same funds ----------------------------------------------------------------------

def analyst(monkeypatch, answer, records=RECORDS):
    """SPY unchanged; EWY and EWT at the moves the Dec 15 page printed, on the analyst's path, with the switch on."""
    closes = {"SPY": 697.4, **{s: FIXTURE["funds"][s]["close"] for s in ("EWY", "EWT")}}
    prices = {"SPY": 697.4, **{s: c * (1 + FIXTURE["funds"][s]["printed_pct"] / 100) for s, c in closes.items()
                               if s != "SPY"}}
    bars = {s: [{"t": f"2026-12-{d:02d}T05:00:00Z", "c": c, "o": c, "h": c, "l": c} for d in (10, 11, 14)]
            for s, c in closes.items()}
    snaps = {s: {"latestTrade": {"t": "2026-12-15T16:01:50Z", "p": p}, "prevDailyBar": bars[s][-1]}
             for s, p in prices.items()}

    def request(path, params, *args):
        if path == "/v1/corporate-actions":
            return answer
        return {"bars": bars} if path.endswith("bars") else snaps
    monkeypatch.setattr(collect, "_alpaca_request", request)
    monkeypatch.setattr(distribution_gate, "load_records", lambda *a, **k: [dict(r) for r in records])
    monkeypatch.setattr(collect.experiments, "analysis_enabled", lambda name: name == "distribution_adjusted_prints")
    result = collect.alpaca_collect(NOW, ("SPY", "EWY", "EWT"), "k", "s")
    return {o["topic"]: round(o["value"], 2) for o in result["observations"]}, result


def table(result):
    rows = [dict(symbol=o["topic"], intraday=dict(id=o["id"], observed_at=o["observed_at"], status="AVAILABLE"))
            for o in result["observations"]]
    return table_notes(rows, "Intraday vs prior close", dict(observations=result["observations"]),
                       dict(open="2026-12-15T14:30:00+00:00", close="2026-12-15T21:00:00+00:00"))


# --- prepared, not run against live data: SPY ex Dec 18, the eleven sector funds ex Dec 21 -------------------------

SECTORS = tuple(s for s in collect.ALPACA_UNIVERSE if s.startswith("XL"))


def dated(symbols, day, payable, income, short=0.0, long_=0.0):
    """A provider answer and matching synthetic issuer records. Amounts are invented, not the issuers' figures."""
    cash = [dict(id=f"cd-{s}", symbol=s, ex_date=day, process_date=payable, payable_date=payable, rate=income)
            for s in symbols]
    gains = [dict(id=f"cg-{s}", symbol=s, ex_date=day, process_date=payable, payable_date=payable,
                  short_term_rate=short, long_term_rate=long_) for s in symbols if short or long_]
    records = [record(s, ex_date=day, payable_date=payable, total=round(income + short + long_, 6),
                      components=dict(income=income, return_of_capital=0, capital_gain_short=short,
                                      capital_gain_long=long_), admitted_at=f"{day}T12:00:00Z") for s in symbols]
    answer = {"corporate_actions": {"cash_dividends": cash, "capital_gains_distributions": gains},
              "next_page_token": None}
    return answer, records


@pytest.mark.parametrize("symbols, day, payable", [(("SPY",), "2026-12-18", "2027-01-29"),
                                                   (SECTORS, "2026-12-21", "2026-12-23")])
def test_prepared_check_for_the_next_ex_dates(symbols, day, payable):
    assert len(symbols) in (1, 11)
    as_of = datetime.fromisoformat(f"{day}T15:00:00+00:00")
    answer, records = dated(symbols, day, payable, income=1.0)
    assert gate(answer, records, day, as_of)["paid"] == dict.fromkeys(symbols, 1.0)
    # Today's real state: no issuer record is retained, so every one stays price-only and says so.
    assert gate(answer, [], day, as_of)["withheld"] == dict.fromkeys(symbols, NO_ISSUER)
    # The Dec 15 failure in this shape: the issuer adds a capital gain the provider does not list.
    _, with_gains = dated(symbols, day, payable, income=1.0, long_=0.25)
    assert all(why.startswith("the price provider lists $1.00 ($1.00 income) and the issuer's record $1.25")
               for why in gate(answer, with_gains, day, as_of)["withheld"].values())


def test_the_offline_check_reads_a_saved_answer_and_sends_nothing(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(collect, "_alpaca_request", lambda *a: pytest.fail("the offline check must not send"))
    answer, records = dated(("SPY",), "2026-12-18", "2027-01-29", income=1.0)
    (tmp_path / "a.json").write_text(json.dumps(answer))
    (tmp_path / "r.json").write_text(json.dumps(dict(schema=distribution_gate.SCHEMA, records=records)))
    args = [str(tmp_path / "a.json"), "--day", "2026-12-18", "--as-of", "2026-12-18T13:00:00Z"]
    assert distribution_gate.main([*args, "--records", str(tmp_path / "r.json"), "--allow-synthetic"]) == 0
    assert "REMOVED  SPY $1.0000 ($1.0000 income)" in capsys.readouterr().out
    assert distribution_gate.main(args) == 1  # the shipped file: no issuer record
    assert f"WITHHELD SPY: {NO_ISSUER}" in capsys.readouterr().out
    (tmp_path / "a.json").write_text(json.dumps(dict(answer, next_page_token="more")))
    assert distribution_gate.main(args) == 2


# --- MI-FOUNDATION-02-R1: Astra's DB-01 probes (mailbox d3bbfe7, CHECKS.md) ---------------------------------------

def ewy_gains(*rows):
    """COMPLETE with EWY's capital-gains record replaced by `rows`."""
    answer = copy.deepcopy(COMPLETE)
    gains = answer["corporate_actions"]["capital_gains_distributions"]
    gains[:] = [g for g in gains if g["symbol"] != "EWY"] + [
        dict(id=f"cg-ewy-{i}", symbol="EWY", ex_date="2026-12-15", process_date="2026-12-18",
             payable_date="2026-12-18", **row) for i, row in enumerate(rows)]
    return answer


def test_astra_probe_a_long_gain_against_a_zero_issuer_long_component_is_a_conflict():
    """$1 long plus $9.099875 unsplit sums to the issuer's $10.099875 short; the issuer states long as zero."""
    verdict = gate(ewy_gains(dict(long_term_rate=1.0), dict(rate=9.099875)))
    assert "EWY" not in verdict["paid"] and "EWT" in verdict["paid"]
    assert verdict["withheld"]["EWY"] == ("the price provider assigns $1.0000 to long-term capital gains, which the "
                                          "issuer's record states as zero")
    # Fully split the same way: still the zero component, not a sum that happens to agree.
    split = gate(ewy_gains(dict(long_term_rate=1.0, short_term_rate=9.099875)))
    assert split["withheld"]["EWY"] == verdict["withheld"]["EWY"]


def test_capital_gains_both_split_and_unsplit_cannot_be_reconciled():
    """The provider does split (one record), so the unsplit remainder is not a coarser level it genuinely uses."""
    answer = copy.deepcopy(COMPLETE)
    gains = answer["corporate_actions"]["capital_gains_distributions"]
    ewt = gains[0]
    long_ = ewt.pop("long_term_rate")
    gains.append({**{k: v for k, v in ewt.items() if k != "short_term_rate"}, "id": "cg-ewt-2", "rate": long_})
    assert gate(answer)["withheld"]["EWT"] == ("the price provider states capital gains both split into short and "
                                               "long term and unsplit, which cannot be matched to the issuer's parts")


def test_an_unsplit_gain_against_zero_issuer_gains_is_a_conflict():
    answer = copy.deepcopy(COMPLETE)
    answer["corporate_actions"]["cash_dividends"][1]["rate"] = 15.081677  # EWY cash
    answer = ewy_gains(dict(rate=1.0))
    answer["corporate_actions"]["cash_dividends"][1]["rate"] = 15.081677
    only_income = record(components=dict(income=16.081677, return_of_capital=0, capital_gain_short=0,
                                         capital_gain_long=0))
    assert gate(answer, [only_income])["withheld"]["EWY"] == (
        "the price provider assigns $1.0000 to capital gains, which the issuer's record states as zero")


@pytest.mark.parametrize("first", [True, False])
def test_conflicting_duplicate_provider_ids_are_refused_whatever_their_order(first):
    answer = copy.deepcopy(COMPLETE)
    cash = answer["corporate_actions"]["cash_dividends"]
    other = dict(cash[1], rate=1.0)  # the same id, a different amount
    cash.insert(0 if first else len(cash), other)
    with pytest.raises(collect.SourceError, match="lists record cd-ewy twice with different contents"):
        gate(answer)
    same = copy.deepcopy(COMPLETE)
    same["corporate_actions"]["cash_dividends"].append(dict(same["corporate_actions"]["cash_dividends"][1]))
    assert gate(same)["paid"] == gate(COMPLETE)["paid"]  # an identical repeat is one record


def test_a_source_retrieved_after_its_admission_is_refused():
    late = record(source=dict(record()["source"], retrieved_at="2026-12-15T13:00:00Z"))
    assert record_problem(late, allow_synthetic=True) == "its source was retrieved after its admission"


def test_a_revision_chain_must_be_complete_and_in_admission_order(tmp_path):
    second = record(revision=2, supersedes=1, admitted_at="2026-12-15T13:00:00Z")
    path = tmp_path / "records.json"

    def loaded(*rows):
        path.write_text(json.dumps(dict(schema=distribution_gate.SCHEMA, records=list(rows))))
        return load_records(path, allow_synthetic=True)
    orphan = loaded(second)
    assert orphan[0]["refused"] == "the issuer record is not usable: revision 1 of it is not on file"
    early = loaded(record(admitted_at="2026-12-15T14:00:00Z",
                          source=dict(record()["source"], retrieved_at="2026-12-15T14:00:00Z")), second)
    assert early[1]["refused"] == ("the issuer record is not usable: it was admitted before revision 1, which it "
                                   "corrects")
    good = loaded(record(), second)
    assert not any(r.get("refused") for r in good)
    # Later corrections are new revisions: the run before revision 2's admission still uses revision 1.
    before = gate(COMPLETE, good + [RECORDS[1]], as_of=datetime(2026, 12, 15, 12, 30, tzinfo=timezone.utc))
    assert before["checks"]["EWY"]["issuer"]["revision"] == 1


@pytest.mark.parametrize("change, problem", [
    (dict(source=dict(issuer="x", document="y", retrieved_at="2026-12-15T12:00:00Z", sha256="0" * 64)),
     "its ex-date and amounts are not stated as taken from the issuer's own per-share record"),
])
def test_admission_needs_the_issuers_own_per_share_record(change, problem):
    assert record_problem(record(**change), allow_synthetic=True) == problem


def test_an_omitted_split_is_not_the_same_as_no_split():
    row = record()
    del row["split"]
    assert record_problem(row, allow_synthetic=True) == "its split state is not stated"
    assert record_problem(record(split=None), allow_synthetic=True) is None


def test_provider_payment_and_processing_dates_are_matched_separately():
    answer = copy.deepcopy(COMPLETE)
    for group in answer["corporate_actions"].values():
        for row in group:
            if row["symbol"] == "EWY":
                row["process_date"] = "2026-12-22"  # payment date still agrees
    assert gate(answer)["withheld"]["EWY"] == ("the price provider processes it on 2026-12-22, the issuer pays on "
                                               "2026-12-18")
    for group in answer["corporate_actions"].values():
        for row in group:
            if row["symbol"] == "EWY":
                row.update(process_date="2026-12-18", payable_date=None)
    # A processing date never stands in for a missing payment date.
    assert gate(answer)["withheld"]["EWY"] == "the price provider does not state its payment date"


def test_the_decision_record_is_versioned_and_names_what_was_compared():
    verdict = gate(unsplit(copy.deepcopy(COMPLETE)))
    check = verdict["checks"]["EWT"]
    assert check["schema"] == distribution_gate.CHECK_SCHEMA == "mb-distribution-check/1"
    assert check["decision"] == "removed" and check["reason"] is None
    assert check["issuer"] == dict(schema=distribution_gate.SCHEMA, symbol="EWT", ex_date="2026-12-15", revision=1,
                                   sha256="0" * 64, admitted_at="2026-12-15T12:00:00Z")
    assert check["provider"] == dict(ids=["cd-ewt", "cg-ewt"], payable_dates=["2026-12-18"],
                                     process_dates=["2026-12-18"])
    assert [(c["part"], c["level"]) for c in check["compared"]] == [
        ("income", "together"), ("capital_gain", "together"), ("total", "total")]
    assert check["compared"][0]["parts"] == ["income", "return_of_capital"]
    assert check["tolerance"] == distribution_gate.TOLERANCE
    withheld = gate(PARTIAL)["checks"]["EWY"]
    assert withheld["decision"] == "withheld" and withheld["reason"] == EWY_MISMATCH


# --- structured adjustment end to end (Astra: "less a" prose searched; +1.02% labelled split only) ----------------

def test_an_adjusted_print_carries_its_adjustment_as_structure(monkeypatch):
    _, result = analyst(monkeypatch, COMPLETE)
    ewy = next(o for o in result["observations"] if o["topic"] == "EWY")
    assert ewy["adjustment"] == "split_dividend"
    dist = ewy["distribution"]
    assert set(dist) == {"removed", "components", "verified", "record"}
    assert dist["removed"] == 16.081677 and dist["verified"] is True
    assert dist["components"] == dict(income=5.981802, return_of_capital=0, capital_gain_short=10.099875,
                                      capital_gain_long=0)
    assert dist["record"]["schema"] == distribution_gate.CHECK_SCHEMA and dist["record"]["issuer"]["revision"] == 1
    # The prose is generated from the structure, for readers.
    assert ewy["baseline"] == distribution_gate.baseline_text(PRICE_ONLY, dist)
    spy = next(o for o in result["observations"] if o["topic"] == "SPY")
    assert "adjustment" not in spy and "distribution" not in spy
    collect.DISTRIBUTION_ANSWER.clear()
    ewy_withheld = next(o for o in analyst(monkeypatch, PARTIAL)[1]["observations"] if o["topic"] == "EWY")
    assert "adjustment" not in ewy_withheld
    assert ewy_withheld["distribution"]["removed"] == 0 and ewy_withheld["distribution"]["verified"] is False
    assert ewy_withheld["distribution"]["record"]["reason"] == EWY_MISMATCH


def test_astra_probe_100_prior_99_trade_2_distribution_is_never_labelled_split_only(monkeypatch):
    from test_distribution_basis import GATE as G

    from market_brief.evidence import normalize_observation
    from market_brief.observation_contract import to_observation
    answer = {"corporate_actions": {"cash_dividends": [dict(id="cd-x", symbol="XLU", ex_date="2026-12-15",
                                                            process_date="2026-12-17", payable_date="2026-12-17",
                                                            rate=2.0)]}, "next_page_token": None}
    rec = dict(G["issuer_records"][0], symbol="XLU", payable_date="2026-12-17", total=2.0,
               components=dict(income=2.0, return_of_capital=0, capital_gain_short=0, capital_gain_long=0))
    bars = {"XLU": [{"t": f"2026-12-{d:02d}T05:00:00Z", "c": 100.0} for d in (10, 11, 14)]}
    snaps = {"XLU": {"latestTrade": {"t": "2026-12-15T16:01:50Z", "p": 99.0}, "prevDailyBar": bars["XLU"][-1]}}
    monkeypatch.setattr(collect, "_alpaca_request", lambda path, *a: answer if "corporate" in path else
                        {"bars": bars} if path.endswith("bars") else snaps)
    monkeypatch.setattr(distribution_gate, "load_records", lambda *a, **k: [dict(rec)])
    monkeypatch.setattr(collect.experiments, "analysis_enabled", lambda name: name == "distribution_adjusted_prints")
    (row,) = collect.alpaca_collect(NOW, ("XLU",), "k", "s")["observations"]
    assert round(row["value"], 2) == 1.02
    assert row["adjustment"] == "split_dividend" and row["distribution"]["removed"] == 2.0
    admitted = normalize_observation(row, NOW)
    assert admitted["adjustment"] == "split_dividend" and admitted["distribution"] == row["distribution"]
    contract = to_observation(admitted, dict(observations=[admitted], derived=[]))
    assert contract["baseline"]["adjustment"] == "split_dividend"
    assert contract["baseline"]["distribution"]["removed"] == 2.0
    assert contract["price_basis"].endswith("_less_distribution")
    plain = to_observation(dict(admitted, value=-1.0, baseline=PRICE_ONLY, adjustment=None, distribution=None),
                           dict(observations=[], derived=[]))
    assert "adjustment" not in plain["baseline"] and plain["price_basis"] != contract["price_basis"]


@pytest.mark.parametrize("change", [
    dict(distribution=None),                                       # prose with no structure
    dict(adjustment=None),                                         # structure with no label
    dict(adjustment="split"),                                      # labelled split only
    dict(distribution=dict(removed=2.0, components=None, verified=False, record={})),
])
def test_an_adjustment_without_consistent_structure_is_refused_at_admission(change):
    from market_brief.evidence import normalize_observation
    dist = dict(removed=2.0, components=dict(income=2.0, return_of_capital=0, capital_gain_short=0,
                                             capital_gain_long=0), verified=True,
                record=dict(schema=distribution_gate.CHECK_SCHEMA))
    row = dict(id="XLU-intraday", topic="XLU", metric="premarket return", value=1.02, unit="%",
               baseline=PRICE_ONLY + " less a $2.0000 cash distribution ($2.0000 income, as the issuer states)",
               frequency="intraday", observed_at="2026-12-15T16:01:50Z", retrieved_at="2026-12-15T16:02:00Z",
               source_id="alpaca-iex", status="AVAILABLE", reason="", adjustment="split_dividend", distribution=dist)
    assert normalize_observation(row, NOW)["status"] == "AVAILABLE"
    refused = normalize_observation({k: v for k, v in dict(row, **change).items() if v is not None}, NOW)
    assert refused["status"] == "INVALID" and refused["value"] is None


def test_the_equity_table_reads_the_structure_and_keeps_legacy_prose_distinct():
    session = dict(open="2026-12-15T14:30:00+00:00", close="2026-12-15T21:00:00+00:00")
    dist = dict(removed=0.3, components={}, verified=True, record={})

    def notes(**row):
        row = dict(topic="XLU", frequency="intraday", **row)
        cell = dict(id="XLU-intraday", observed_at="2026-12-15T16:01:50Z", status="AVAILABLE")
        return table_notes([dict(symbol="XLU", intraday=cell)], "Intraday vs prior close", dict(observations=[row]),
                           session)
    assert notes(baseline=PRICE_ONLY + " less a $0.3000 cash distribution", adjustment="split_dividend",
                 distribution=dist) == ["Change leaves out a cash distribution that went ex this session: XLU $0.30. "
                                        "The 20-session and 50DMA columns are price alone."]
    # B8: a row written by the provider-only code (17e32f1 and before) never gets the issuer wording.
    assert notes(baseline=PRICE_ONLY + " less a $0.3000 cash distribution") == [
        "Change leaves out a cash distribution that went ex this session as the price provider listed it, not checked "
        "against the issuer: XLU $0.30. The 20-session and 50DMA columns are price alone."]


# --- B8 and the ex-date sentence on the proxy line ----------------------------------------------------------------

def test_a_record_checked_by_the_provider_only_code_never_gets_the_issuer_wording():
    from market_brief import glance, run_archive
    legacy = dict(status="ok", distributions="checked", markets={
        "EWY": dict(change_pct=-7.25, observed_at="2026-12-15T16:01:50Z", reason="", distribution=10.10,
                    price_change_pct=-13.97)})
    view = glance.view(legacy, {})
    assert view["adjusted"] is False and view["legacy"] is True
    assert view["markets"][0]["rank"] == ("after a $10.10 distribution as the price provider listed it, not checked "
                                          "against the issuer; price alone −13.97%")
    page = render(fixture_packet(), narrative(), glance=view)[1]
    assert "the issuer confirms" not in page and "issuer's own record agree" not in page
    assert "price change, less distributions as the price provider listed them, not checked against the issuer" in page
    archived = run_archive.glance_snapshot(legacy, view, True)
    assert archived["measure"] == run_archive.LEGACY_MEASURE != run_archive.ADJUSTED_MEASURE


def test_the_ex_date_sentence_is_corrected_only_behind_the_switch(shown):  # noqa: F811
    shown()  # switch off: the page as on main, word for word
    off = render(fixture_packet(), narrative(), glance=shown.view)[1]
    assert "On the day a fund pays a distribution its price falls by about that amount" in off
    assert "ex_wording" not in shown.view
    shown(collect.SourceError("refused"))  # switch on, lookup failed: not adjusted, so the sentence shows
    on = render(fixture_packet(), narrative(), glance=shown.view)[1]
    assert "On the day a fund pays" not in on
    assert ("On the day a fund goes ex-distribution its price falls by about the amount distributed, and the change "
            "shown includes that fall") in on


def test_the_proxy_record_keeps_the_gates_decision_records(shown):  # noqa: F811
    shown(COMPLETE)
    assert shown.record["distributions"] == "issuer-checked"
    checks = shown.record["distribution_checks"]
    assert sorted(checks) == ["EWT", "EWY"] and checks["EWY"]["decision"] == "removed"


def test_the_offline_check_validates_a_candidate_record_file_and_its_retained_bytes(tmp_path, capsys, monkeypatch):
    """Prepared for SPY (ex Dec 18) and the sector funds (ex Dec 21): a candidate file is checked before admission."""
    monkeypatch.setattr(collect, "_alpaca_request", lambda *a: pytest.fail("the offline check must not send"))
    original = tmp_path / "issuer-document.bin"
    original.write_bytes(b"SYNTHETIC stand-in bytes, not an issuer document")
    digest = __import__("hashlib").sha256(original.read_bytes()).hexdigest()
    answer, records = dated(("SPY",), "2026-12-18", "2027-01-29", income=1.0)
    records[0]["source"] = dict(records[0]["source"], sha256=digest, retrieved_at="2026-12-18T11:00:00Z")
    (tmp_path / "a.json").write_text(json.dumps(answer))
    candidate = tmp_path / "candidate.json"
    candidate.write_text(json.dumps(dict(schema=distribution_gate.SCHEMA, records=records)))
    args = [str(tmp_path / "a.json"), "--day", "2026-12-18", "--as-of", "2026-12-18T13:00:00Z", "--records",
            str(candidate), "--allow-synthetic"]
    assert distribution_gate.main([*args, "--original", str(original)]) == 0
    out = capsys.readouterr().out
    assert "ADMISSIBLE SPY 2026-12-18 revision 1" in out and "sha256 matches issuer-document.bin" in out
    assert "REMOVED  SPY $1.0000" in out
    other = tmp_path / "other.bin"
    other.write_bytes(b"different bytes")
    assert distribution_gate.main([*args, "--original", str(other)]) == 3
    assert "no retained original has its sha256" in capsys.readouterr().out
    del records[0]["split"]
    candidate.write_text(json.dumps(dict(schema=distribution_gate.SCHEMA, records=records)))
    assert distribution_gate.main(args) == 3
    out = capsys.readouterr().out
    assert "NOT ADMISSIBLE SPY 2026-12-18 revision 1: its split state is not stated" in out
    assert "WITHHELD SPY: the issuer record is not usable: its split state is not stated" in out
