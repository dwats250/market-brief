"""MI-CONVERGENCE-03 WP3: the shared `mi-observation/1` vectors (frozen interface 3).

`conformance/mi-observation-1/vectors.json` is byte-identical in the Brief and the Lab: the foundation's vectors
verbatim, with the reference validator's codes. `conformance/mi-observation-1/brief-rows.json` (Brief only) pins what
the Brief adapter must produce for a production-shaped evidence row. No runtime library is shared: this suite checks
the Brief's own port against them.
(Integration split the Brief-only keys out so the shared file stays byte-identical.)"""

import hashlib
import json

import pytest

from market_brief import observation_contract as oc
from market_brief.evidence import ROOT

SHARED = ROOT / "conformance/mi-observation-1/vectors.json"
VECTORS = json.loads(SHARED.read_text(encoding="utf-8"))
BRIEF = json.loads((ROOT / "conformance/mi-observation-1/brief-rows.json").read_text(encoding="utf-8"))


def test_the_vector_file_names_its_source_and_the_closed_unit_set():
    assert BRIEF["schema"] == "mi-observation-1-brief-rows/1"
    assert hashlib.sha256(SHARED.read_bytes()).hexdigest() == BRIEF["foundation_source"]["sha256"]
    assert {k: [v["baseline"], v["coverage"]] for k, v in BRIEF["units"].items()} == \
        {k: list(v) for k, v in oc.UNITS.items()}
    assert {k: [v["baseline"], v["coverage"]] for k, v in BRIEF["proposed_units"].items()} == \
        {k: list(v) for k, v in oc.PROPOSED_UNITS.items()}
    assert not set(oc.PROPOSED_UNITS) & set(oc.UNITS)
    assert len(VECTORS["cases"]) == 26 and len(VECTORS["pairs"]) == 6


@pytest.mark.parametrize("case", VECTORS["cases"], ids=lambda c: c["name"])
def test_the_brief_validator_agrees_with_the_reference_on_every_case(case):
    assert oc.validate(case["observation"]) == case["expect"]


@pytest.mark.parametrize("pair", VECTORS["pairs"], ids=lambda p: p["name"])
def test_the_brief_differencing_rule_agrees_with_the_reference(pair):
    assert oc.subtractable(pair["a"], pair["b"]) == pair["expect"]


@pytest.mark.parametrize("case", BRIEF["brief_rows"], ids=lambda c: c["name"])
def test_the_brief_adapter_produces_the_pinned_observation(case):
    packet = case["packet"]
    row = next(r for r in [*packet["observations"], *packet["derived"]] if r["id"] == case["row_id"])
    observation = oc.to_observation(row, packet)
    assert observation == case["observation"]
    assert oc.validate(observation) == case["expect"]
    assert oc.validate(observation, {**oc.UNITS, **oc.PROPOSED_UNITS}) == case["expect_with_proposed_units"]


def test_every_brief_row_kind_is_covered_and_only_proposed_units_fail_the_reference():
    kinds = {(c["packet"]["observations"][0]["unit"], c["packet"]["observations"][0]["metric"])
             for c in BRIEF["brief_rows"]}
    assert len(kinds) == 34  # every (unit, metric) in the 232 retained production run archives
    for case in BRIEF["brief_rows"]:
        unit = case["observation"]["unit"]
        assert case["expect"] == (["E_UNIT"] if unit in oc.PROPOSED_UNITS else [])
        assert case["expect_with_proposed_units"] == []


def test_no_intraday_print_is_named_premarket_in_the_contract():
    prints = [c["observation"] for c in BRIEF["brief_rows"] if c["observation"]["source"] == "alpaca-iex"]
    assert prints and all(o["metric"] == oc.PRINT_METRIC for o in prints)
    assert {o["price_basis"] for o in prints} >= {"alpaca_iex_last_trade_premarket", "alpaca_iex_last_trade_regular",
                                                   "alpaca_iex_last_trade_after_hours"}
