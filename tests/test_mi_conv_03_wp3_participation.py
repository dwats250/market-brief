"""MI-CONVERGENCE-03 WP3: the Brief reads the Lab's `mi-participation-digest/1` (frozen interface 2), flag off."""

import copy
import json
from datetime import datetime

import pytest

from market_brief import observation_contract as oc
from market_brief import participation
from market_brief.evidence import ROOT, model_packet

# The Lab-authored canonical vectors (byte-identical in market-lab and market-brief; copied in at integration).
# `read` cases carry the digest as exact JSON text; `produce` cases carry the digest the Lab must emit.
VECTORS = json.loads((ROOT / "conformance/mi-participation-digest-1/vectors.json").read_text(encoding="utf-8"))
GOOD = json.loads(VECTORS["read"][0]["digest"])


def parse(text):
    try:
        return json.loads(text)
    except ValueError:
        return None


@pytest.mark.parametrize("case", VECTORS["read"], ids=lambda c: c["name"])
def test_reader_gates(case):
    digest = parse(case["digest"])
    result = participation.block(digest, case["session_date"], datetime.fromisoformat(case["checkpoint_at"]),
                                 reason=None if digest is not None else "digest is not valid JSON")
    assert (result["status"] == "measured") is case["expect"]["accept"], result["reasons"]
    if result["status"] == "not_measured":
        assert result["rows"] == [] and result["text"].endswith("not measured") and result["reasons"]


@pytest.mark.parametrize("case", [c for c in VECTORS["produce"] if "digest" in c["expect"]], ids=lambda c: c["name"])
def test_every_digest_the_lab_must_produce_is_canonical_and_admitted_at_its_own_checkpoint(case):
    text = case["expect"]["digest"]
    digest = json.loads(text)
    assert participation.canonical(digest) == text.encode("utf-8")
    at = datetime.fromisoformat(digest["as_of"])
    assert participation.problems(digest, digest["session_date"], at) == []


def test_the_gate_boundaries_are_in_the_vectors():
    names = {c["name"]: c["expect"]["accept"] for c in VECTORS["read"]}
    assert names["as_of exactly 20 minutes before the checkpoint is accepted"] is True
    assert names["as_of more than 20 minutes before the checkpoint"] is False
    assert names["coverage exactly 90% is accepted"] is True and names["coverage below 90%"] is False
    assert participation.MAX_AGE.total_seconds() == 20 * 60 and participation.MIN_COVERAGE == 0.90


def test_canonical_serialisation_is_sorted_compact_utf8():
    text = participation.canonical(dict(b=1, a="é")).decode("utf-8")
    assert text == '{"a":"é","b":1}'


def brief_packet(target="2026-12-08T15:01:00+00:00"):
    return dict(run=dict(target_time=target, session=dict(date="2026-12-08")), observations=[], derived=[],
                sources=[dict(id="alpaca-iex", llm_allowed=True)], events=[], context_items=[], attention=[],
                coverage={}, sector_leadership={})


def test_no_digest_is_not_measured_and_adds_nothing(tmp_path):
    packet = participation.attach(brief_packet(), path=tmp_path / "absent.json")
    assert packet["participation"]["status"] == "not_measured"
    assert packet["participation"]["reasons"] == ["no digest"] and packet["derived"] == []


def test_a_malformed_digest_is_not_measured(tmp_path):
    path = tmp_path / "digest.json"
    path.write_bytes(b"{not json")
    assert participation.attach(brief_packet(), path=path)["participation"]["status"] == "not_measured"


def test_an_admitted_digest_becomes_page_only_lab_rows_the_analyst_never_reads(tmp_path):
    path = tmp_path / "digest.json"
    path.write_bytes(participation.canonical(GOOD))
    packet = participation.attach(brief_packet(), path=path)
    rows = packet["derived"]
    assert packet["participation"]["status"] == "measured" and len(rows) == 8
    assert all(r["page_only"] and r["source_id"] == "market-lab" for r in rows)
    assert all(r["price_basis"] == "market_lab:yahoo_5m_regular" for r in rows)
    spx = next(r for r in rows if r["id"] == "participation-spx-advancers")
    want = GOOD["breadth"]["SPX"]
    assert (spx["value"], spx["up_1pct"], spx["down_1pct"], spx["coverage_n"], spx["coverage_of"]) == \
        (want["adv_pct"], want["up_1pct"], want["down_1pct"], want["n"], want["of"])
    assert {r["value"] for r in rows if r["unit"] == "pp"} == set(GOOD["spreads_pp"].values())
    assert model_packet(packet)["derived"] == []
    observations = [oc.to_observation(r, packet) for r in rows]
    assert all(oc.validate(o) == [] for o in observations), [oc.validate(o) for o in observations]
    assert {o["unit"] for o in observations} == {"pct_of_members", "member_pct_change", "pp"}


def test_a_stale_digest_leaves_the_brief_saying_not_measured(tmp_path):
    path = tmp_path / "digest.json"
    path.write_bytes(participation.canonical(dict(copy.deepcopy(GOOD), as_of="2026-12-08T09:39:00-05:00")))
    packet = participation.attach(brief_packet(), path=path)
    assert packet["participation"]["reasons"] == ["E_AS_OF_STALE"] and packet["derived"] == []


def test_the_reader_never_reads_a_brief_price():
    source = (ROOT / "src/market_brief/participation.py").read_text()
    assert "observations" not in source.split("def attach", 1)[0]
