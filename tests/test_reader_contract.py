"""Amon Hen can still read what this program writes.

Amon Hen reads every run archive with its own copy of this code. It does not take the stored analysis record: it works
the record out again from the archive's evidence, answer and context, and refuses a page that carries another one. One
refused page stops every later page there. So a change to `interpretation_record`, to anything it calls, or to how a
record is hashed is harmless here and stops publication there. It nearly happened twice in December 2026.

`fixtures/reader_contract.json` holds one archive's inputs (fictional) and the record they gave. The inputs are frozen,
so a change to collection or to the analyst's context does not touch this test; only a change to the record does.

**When this fails:** that is not a defect by itself. Release the change in Amon Hen first and run its
`tools/brief_compat.py --gate`; then write the new record with `PYTHONPATH=src:tests python
tests/test_reader_contract.py` and commit it with the change, naming the Amon Hen commit that reads it."""

import copy
import json

from market_brief.continuity import interpretation_record
from market_brief.evidence import ROOT, digest

FIXTURE = ROOT / "tests/fixtures/reader_contract.json"
WATCH = dict(id="watch-from-premarket", lifecycle="active", evaluability="assessable",
             hypothesis="QQQ holds {{QQQ-daily}}.", confirmation="QQQ stays near {{QQQ-daily}}.",
             contradiction="QQQ falls below {{QQQ-daily}}.", evidence_refs=["QQQ-daily"],
             horizon=dict(phrase="Through the close", expires_at="2026-11-16T21:00:00+00:00"))


def worked_out(inputs):
    given = copy.deepcopy(inputs)
    return interpretation_record(given["packet"], given["narrative"], given["context"], "0.0.0-contract",
                                 digest(given["context"]), repairs=given["repairs"])


def differences(old, new, at="record"):
    if isinstance(old, dict) and isinstance(new, dict):
        return [line for key in sorted(old.keys() | new.keys()) for line in (
            differences(old[key], new[key], f"{at}.{key}") if key in old and key in new else
            [f"{at}.{key} is {'gone' if key in old else 'new'}"])]
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [line for n, pair in enumerate(zip(old, new)) for line in differences(*pair, f"{at}[{n}]")]
    return [] if old == new else [f"{at} was {old!r}, is {new!r}"[:200]]


def test_the_record_amon_hen_works_out_again_is_unchanged():
    kept = json.loads(FIXTURE.read_text())
    found = differences(kept["record"], json.loads(json.dumps(worked_out(kept["inputs"]))))
    assert not found, "Amon Hen refuses pages with another record. Release it there first (see above). " + "; ".join(
        found[:6])


def test_the_fixture_reaches_the_parts_that_have_broken_before():
    """Carried watches, attention, a withheld record and the market state each have a place in the record."""
    record = json.loads(FIXTURE.read_text())["record"]
    assert record["prior_state"]["watches"] and record["withheld"] and record["horizons"]
    assert set(record["market_state"]["rows"]) >= {"SPY", "QQQ", "XLK"} and record["attention"]
    assert record["evidence"] and record["content_hash"] == digest(
        {key: value for key, value in record.items() if key != "content_hash"})


def write():
    from test_market_state import OPEN_CLOCK, OPEN_NOW, OPENING, prints
    from test_pipeline import narrative

    from market_brief.context import analyst_context, edition_profile
    packet = prints(OPEN_NOW, "OPEN_30M", OPENING, OPEN_CLOCK)
    context = analyst_context(packet, edition_profile("OPEN_30M"))
    context["prior_state"] = dict(status="available", reason="", anchors={}, watches=[WATCH])
    inputs = dict(packet=packet, narrative=narrative(), context=context, repairs=[
        dict(path="watches[2]", record=dict(hypothesis="withheld"), reason="cites evidence outside the packet")])
    FIXTURE.write_text(json.dumps(dict(inputs=inputs, record=worked_out(inputs)), indent=1, sort_keys=True) + "\n")


if __name__ == "__main__":
    write()
