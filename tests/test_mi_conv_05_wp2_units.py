"""MI-CONVERGENCE-05 WP2 (O4): the proposed unit extension is pinned by shared vectors and applies only on request."""
import hashlib
import json

import pytest

from market_brief import observation_contract as oc
from market_brief.evidence import ROOT

FILE = ROOT / "conformance/mi-observation-1/extension-units.json"
VECTORS = json.loads(FILE.read_text(encoding="utf-8"))
# the same bytes are in market-lab (conformance/mi-observation-1/extension-units.json); the foundation file is untouched
EXTENSION_SHA = "7bf42392f5e9d0033cd8ba03d18db13831c6ee457def317e307c916d69bea550"
FOUNDATION_SHA = "68a04fd66e0576e5573be3301182ec85ee7eb85ea7b1717f4f54bd0e6e91931a"


def sha(path):
    return hashlib.sha256((ROOT / path).read_bytes()).hexdigest()


def test_shared_files_have_the_pinned_bytes():
    assert sha("conformance/mi-observation-1/extension-units.json") == EXTENSION_SHA
    assert sha("conformance/mi-observation-1/vectors.json") == FOUNDATION_SHA


def test_the_extension_file_matches_the_code_and_the_closed_set_is_unchanged():
    assert {k: [v["baseline"], v["coverage"]] for k, v in VECTORS["units"].items()} == \
        {k: list(v) for k, v in oc.PROPOSED_UNITS.items()}
    assert not set(oc.PROPOSED_UNITS) & set(oc.UNITS) and len(oc.UNITS) == 11
    assert VECTORS["status"] == "proposed"


@pytest.mark.parametrize("case", VECTORS["cases"], ids=lambda c: c["name"])
def test_every_case_under_the_closed_set_and_under_the_proposed_extension(case):
    assert oc.validate(case["observation"]) == case["expect"]
    assert oc.validate(case["observation"], proposed=True) == case["expect_proposed"]


def test_the_extension_is_off_by_default():
    names = {c["observation"]["unit"] for c in VECTORS["cases"]} & set(oc.PROPOSED_UNITS)
    assert names == set(oc.PROPOSED_UNITS)
    for case in VECTORS["cases"]:
        if case["observation"]["unit"] in oc.PROPOSED_UNITS and case["observation"]["status"] == "ok":
            assert "E_UNIT" in oc.validate(case["observation"])
