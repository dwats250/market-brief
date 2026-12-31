"""The index in two halves: an estimate that adds up, is right on payout days, or says nothing."""
import importlib.util
import json

import pytest
from shared_base import LATER, history, packet, tables

from market_brief import halves, own_prints
from market_brief.evidence import ROOT, SECTOR_ETFS
from market_brief.payout_guard import Guard

FRI, MON, THU = "2026-12-18", "2026-12-21", "2026-12-17"
WEIGHTS = dict(schema=halves.SCHEMA, fund="SPY", as_of="2026-09-30", filed="2026-11-25", max_age_days=190,
               source=dict(document="invented"),
               sectors=dict.fromkeys(halves.EIGHT, 5.0) | dict.fromkeys(halves.THREE, 20.0))


@pytest.fixture(autouse=True)
def invented(tmp_path, monkeypatch):
    def write(**kw):
        tables(tmp_path, monkeypatch, **kw)
    write()
    return write


def seen(day=MON, spy=0.3, eight=-0.5, at="15:02:00", **other):
    moves = dict(SPY=spy) | dict.fromkeys(halves.EIGHT, eight) | other
    return {s: (v, f"{day}T{at}+00:00") for s, v in moves.items()}


def split(prints=None, day="2026-12-16", after="2026-12-15", weights=WEIGHTS, as_of=LATER, **kw):
    guard = Guard(f"{day}T15:02:00+00:00", history(day, **kw), as_of=as_of)
    return halves.split(prints or seen(day), after, day, guard, weights)


def test_the_two_halves_add_up_to_the_index_and_are_called_an_estimate():
    found = split(seen("2026-12-16", spy=0.36, eight=-0.5))
    assert (found["spy"], found["eight"], found["rest"]) == (0.36, -0.2, 0.56)
    assert found["basis"] == "estimated" and found["weights_as_of"] == "2026-09-30" and found["opposite"]
    assert found["eight_weight_pct"] == 40.0 and found["corrected"] == [] and found["rule"] == "halves.v2"
    for spy, eight in ((-0.123, 0.5512), (0.105, 0.2505), (1.999, -0.4321)):
        found = split(seen("2026-12-16", spy=spy, eight=eight))
        assert round(found["eight"] + found["rest"], 2) == found["spy"]


@pytest.mark.parametrize("spy, eight, opposite", [(0.3, -0.5, True), (0.0, -0.36, False), (0.0, 0.38, True),
                                                  (0.4, 0.5, False), (-0.3, -0.2, False)])
def test_opposite_needs_both_halves_beyond_the_limit(spy, eight, opposite):
    assert split(seen("2026-12-16", spy=spy, eight=eight))["opposite"] is opposite


def test_each_half_states_its_own_error():
    found = split(seen("2026-12-16", spy=0.36, eight=-0.5))
    assert (found["eight_error_pct"], found["rest_error_pct"]) == (0.03, 0.10) and "error_pct" not in found
    assert found["within_error"] == [] and halves.LIMIT > found["rest_error_pct"]


@pytest.mark.parametrize("spy, eight, within, opposite", [
    (-1.34, -3.4, ["rest"], None),     # -1.36 and +0.02, and the rest cannot be told from nothing
    (0.5, 1.0, ["rest"], None),        # +0.40 and +0.10: at the error is still inside it
    (0.51, 1.0, [], False),            # +0.40 and +0.11
    (-0.8, 0.05, ["eight"], None), (0.05, 0.05, ["eight", "rest"], None)])
def test_a_half_inside_its_own_error_is_named_and_no_direction_is_drawn_from_it(spy, eight, within, opposite):
    found = split(seen("2026-12-16", spy=spy, eight=eight))
    assert (found["within_error"], found["opposite"]) == (within, opposite)


def test_the_limit_is_held_against_the_figures_a_page_prints():
    found = split(seen("2026-12-16", spy=-0.58, eight=0.37))  # 0.148 before rounding
    assert (found["eight"], found["rest"], found["opposite"]) == (0.15, -0.73, True)
    small = split(seen("2026-12-16", spy=0.3, eight=-0.01))
    assert str(small["eight"]) == "0.0"  # and never "-0.0"


def test_the_sector_payout_day_no_longer_invents_a_split():
    """Dec 21: all sector funds trade without a payout of 1%, so the eight look down while they are up."""
    raw = seen(MON, spy=0.36, eight=-0.5)
    found = split(raw, MON, FRI)
    assert (found["eight"], found["rest"], found["opposite"]) == (0.2, 0.16, False)
    assert found["corrected"] == sorted(halves.EIGHT) and found["hindsight"] == LATER
    assert split(raw, MON, FRI, as_of=None)["silent"] == "uncovered"


def test_the_index_payout_day_is_corrected_on_the_other_side():
    found = split(seen(FRI, spy=-0.15, eight=0.5), FRI, THU)
    assert (found["spy"], found["spy_price"], found["eight"], found["rest"]) == (0.25, -0.15, 0.2, 0.05)
    assert found["corrected"] == ["SPY"] and not found["opposite"]


def test_the_answer_says_how_long_the_payout_dates_reach_and_is_silent_after_them():
    assert split(as_of=LATER)["payout_dates_through"] == "2026-12-31"
    after = split(seen("2027-01-04"), "2027-01-04", "2026-12-31")
    assert (after["silent"], after["payout_dates_through"]) == ("uncovered", None)


def test_one_unknown_payout_silences_the_whole_figure(invented):
    invented(dates={("XLU", "2026-12-16"): "possible"})
    found = split()
    assert found["silent"] == "possible" and "XLU" in found["why"] and not {"eight", "rest"} & set(found)


@pytest.mark.parametrize("prints, code", [
    ({k: v for k, v in seen("2026-12-16").items() if k != "XLU"}, "print"),
    ({k: v for k, v in seen("2026-12-16").items() if k != "SPY"}, "print"),
    (seen("2026-12-16") | dict(XLRE=(0.1, "2026-12-16T14:56:00+00:00")), "clock"),
    (seen("2026-12-16") | dict(XLRE=(None, "2026-12-16T15:02:00+00:00")), "print")])
def test_a_missing_or_late_print_is_silence(prints, code):
    assert split(prints)["silent"] == code


def test_old_absent_or_malformed_weights_are_silence(tmp_path):
    assert split(weights=dict(WEIGHTS, as_of="2026-05-31"))["silent"] == "weights"
    assert split(weights=dict(WEIGHTS, as_of="2026-12-17"))["silent"] == "weights"
    early = halves.split(seen("2026-11-24"), "2026-11-23", "2026-11-24", Guard("2026-11-24T15:02:00+00:00"), WEIGHTS)
    assert early["silent"] == "weights" and "not public" in early["why"]
    unfiled = {k: v for k, v in WEIGHTS.items() if k != "filed"}
    for spoiled in (dict(WEIGHTS, schema="x"), unfiled, dict(WEIGHTS, sectors=dict(XLF=5.0)),
                    dict(WEIGHTS, sectors=WEIGHTS["sectors"] | dict(XLF="5"))):
        (tmp_path / "w.json").write_text(json.dumps(spoiled))
        assert halves.load(tmp_path / "w.json") is None
    assert halves.load(tmp_path / "none.json") is None


def grown(day="2026-12-16", count=65):
    """Closes in which one sector fund rises by a fifth on Oct 1, the day after the invented filing."""
    rows = history(day)
    at = rows[0]["dates"].index("2026-10-01")
    for row in rows:
        own = row["closes"][:at] + [120.0] * (65 - at) if row["symbol"] == "XLF" else row["closes"]
        row.update(dates=row["dates"][-count:], closes=own[-count:])
    return rows


def told(rows, reference=None, day="2026-12-16", after="2026-12-15"):
    guard = Guard(f"{day}T15:02:00+00:00", rows, as_of=LATER)
    return halves.split(seen(day), after, day, guard, WEIGHTS, reference)


def test_weights_are_carried_by_price_from_the_filings_day():
    found = told(grown())
    assert (found["weights"], found["weights_from"], found["eight_weight_pct"]) == ("carried", "run", 41.0)


def test_weights_that_cannot_be_carried_are_silence_and_never_the_filed_ones():
    for rows in (grown(count=30),                                             # the run does not reach the filing's day
                 [row for row in grown() if row["symbol"] != "XLU"],          # one fund without its closes
                 [dict(row, closes=row["closes"][:-1] + [None]) if row["symbol"] == "XLU" else row for row in grown()],
                 [dict(row, adjustment="all") if row["symbol"] == "SPY" else row for row in grown()]):
        found = told(rows)
        assert found["silent"] == "weights" and "carried" in found["why"]
        assert not {"eight", "rest", "opposite", "eight_weight_pct"} & set(found)


def test_a_private_closing_reference_carries_the_weights_when_the_run_no_longer_reaches_the_filing(tmp_path):
    kept = halves.reference(grown("2026-12-09"), WEIGHTS)
    own_prints.save(tmp_path / "reference.json", kept)
    kept = halves.load_reference(tmp_path / "reference.json")
    found = told(grown(count=30), kept)
    assert found["weights_from"] == "reference"
    assert {**found, "weights_from": "run"} == told(grown())
    assert told(grown(), kept) == told(grown())  # the run's own closes come first
    # XLU has no closes at all, so the reference cannot say what it is worth now
    assert told([row for row in grown(count=30) if row["symbol"] != "XLU"], kept)["silent"] == "weights"


def test_a_reference_that_does_not_fit_the_run_is_silence():
    kept = halves.reference(grown("2026-12-09"), WEIGHTS)
    split_since = [dict(row, closes=[c / 2 for c in row["closes"]]) if row["symbol"] == "XLE" else row
                   for row in grown(count=30)]
    assert "XLE" in told(split_since, kept)["why"] and told(split_since, kept)["silent"] == "weights"
    assert told(grown(count=3), kept)["silent"] == "weights"  # the day that joins them is no longer held
    assert told(grown(count=30), dict(kept, as_of="2026-06-30"))["silent"] == "weights"
    with pytest.raises(ValueError, match="filing"):
        halves.reference(grown(count=30), WEIGHTS)


def test_a_reference_and_a_run_with_different_closes_are_silence_and_the_reason_is_named():
    """Without the mark this read as a share split or a restatement, and on a quiet day it would have passed."""
    marked = [dict(row, feed="sip") for row in grown("2026-12-09")]
    old, new = halves.reference(grown("2026-12-09"), WEIGHTS), halves.reference(marked, WEIGHTS)
    assert (old["close_feed"], new["close_feed"]) == ("iex", "sip")
    run = [dict(row, feed="sip") for row in grown(count=30)]
    assert told(run, old)["silent"] == "weights" and "all US exchanges" in told(run, old)["why"]
    assert told(grown(count=30), new)["silent"] == "weights"
    assert told(run, new)["weights_from"] == "reference" and told(run, new)["close_feed"] == "sip"
    with pytest.raises(ValueError, match="two closes"):
        halves.reference([*marked[1:], grown("2026-12-09")[0]], WEIGHTS)


@pytest.mark.parametrize("spoil", [
    lambda r: r.pop("close_feed"), lambda r: r.update(close_feed="x"),
    lambda r: r.update(schema="x"), lambda r: r["closes"].pop("XLU"), lambda r: r["closes"].update(SPY=0),
    lambda r: r["joint"]["closes"].update(XLF="120"), lambda r: r["joint"].pop("session"),
    lambda r: r.pop("as_of")])
def test_a_malformed_reference_is_none(tmp_path, spoil):
    kept = halves.reference(grown(), WEIGHTS)
    spoil(kept)
    (tmp_path / "r.json").write_text(json.dumps(kept))
    assert halves.load_reference(tmp_path / "r.json") is None and halves.load_reference(tmp_path / "none") is None


def test_a_packet_is_read_as_it_stands():
    pack = packet("2026-12-16", {s: v for s, (v, _) in seen("2026-12-16").items()})
    found = halves.of(pack, as_of=LATER, weights=WEIGHTS)
    assert found["eight"] == -0.2 and found["at"] == "2026-12-16T15:02:00+00:00" and found["session"] == "2026-12-16"
    assert halves.of(pack, weights=WEIGHTS)["silent"] == "uncovered"
    pack["observations"] = []
    assert halves.of(pack, as_of=LATER, weights=WEIGHTS)["silent"] == "print"


def test_the_kept_weights_are_the_filings_and_hold_no_price():
    table = halves.load()
    assert set(table["sectors"]) == set(SECTOR_ETFS) and 99.5 < sum(table["sectors"].values()) < 100.1
    companies = json.loads((ROOT / "config/index_weights.json").read_text())
    assert table["source"]["sha256"] == companies["source"]["sha256"] and table["as_of"] == companies["as_of"]
    assert "price" not in json.dumps(table["sectors"])


def test_the_weights_tool_adds_up_a_filing_and_refuses_one_with_an_unlabelled_share():
    spec = importlib.util.spec_from_file_location("sector_weights", ROOT / "tools/sector_weights.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    row = ('<invstOrSec><name>N</name><identifiers><isin value="{}"/></identifiers><pctVal>{}</pctVal>'
           '<assetCat>{}</assetCat></invstOrSec>')
    xml = ('<edgarSubmission xmlns="http://www.sec.gov/edgar/nport"><formData><genInfo><regCik>0000884394</regCik>'
           '<repPdDate>2026-09-30</repPdDate></genInfo><invstOrSecs>' + row.format("A", 60, "EC")
           + row.format("B", 30, "EC") + row.format("C", 9.9, "EC") + row.format("D", 0.0001, "DE")
           + '</invstOrSecs></formData></edgarSubmission>').encode()
    labels = dict(A="XLK", B="XLF", C="XLF")
    table = tool.build(xml, labels, "2026-11-25", "0-1-2")
    assert table["sectors"]["XLF"] == 39.9 and table["sectors"]["XLK"] == 60 and table["companies"] == 3
    with pytest.raises(ValueError, match="no sector"):
        tool.build(xml, dict(A="XLK"), "2026-11-25", "0-1-2")
