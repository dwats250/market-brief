"""Other markets at the close of a large stock day. No price here was ever quoted anywhere."""
import json
import re

import pytest
import test_beneath as live
from shared_base import LATER, clock_of, packet, tables

from market_brief import beneath, experiments, with_stocks
from market_brief.evidence import ROOT, timestamp

DAY, LAST = "2026-12-08", dict(late=1, aged=3)
WAVE = [1.0, -1.0] * 32  # sixty-four moves of the same size: any twenty of them have a spread of 1.03
USUAL = dict(SPY=1.0, TLT=0.8, HYG=0.2, UUP=0.3, GLD=1.8, USO=3.0)
MOVES = dict(SPY=-3.0, TLT=0.4, HYG=-0.5, UUP=1.2, GLD=-4.1, USO=-0.6)
REFUSED = re.compile(r"\b(alone|isolated|contagion|spread\w*|safe\w*|normal\w*|because|caused?)\b", re.I)


@pytest.fixture(autouse=True)
def invented(tmp_path, monkeypatch):
    def write(**kw):
        tables(tmp_path, monkeypatch, **kw)
    write()
    return write


def closes(typical):
    out = [100.0]
    for move in WAVE:
        out.append(out[-1] * (1 + typical * move / 100))
    return out


def run(moves=None, day=DAY, **kw):
    """A closing packet, its prints a second or so before the bell."""
    moves = MOVES if moves is None else moves
    return packet(day, moves, "CLOSE_1M", closes={s: closes(USUAL[s]) for s in USUAL}, **LAST | kw)


def measured(moves=None, day=DAY, as_of=LATER, **kw):
    return with_stocks.of(run(moves, day, **kw), as_of=as_of)


def written(moves=None, **kw):
    return with_stocks.record(measured(moves, **kw))


def test_a_large_day_gives_every_market_with_its_own_usual_day_the_largest_first():
    found = measured()
    assert found["rule"] == with_stocks.RULE and found["spy"]["size"] == round(-3.0 / beneath.deviation(WAVE[:20]), 2)
    assert [row["symbol"] for row in found["markets"]] == ["UUP", "HYG", "GLD", "TLT", "USO"]
    assert [row["change_pct"] for row in found["markets"]] == [1.2, -0.5, -4.1, 0.4, -0.6]
    assert all(row["typical_pct"] and row["size"] and row["at"] for row in found["markets"])
    assert found["not_collected"] == ["FXY"] and not found["absent"]
    assert found["hindsight"]


@pytest.mark.parametrize("spy, speaks", [(-1.53, False), (1.53, False), (-1.55, True), (1.55, True), (0.0, False)])
def test_it_speaks_only_at_one_and_a_half_usual_days(spy, speaks):
    found = measured(dict(MOVES, SPY=spy))
    assert ("silent" not in found) is speaks
    if not speaks:
        assert found["silent"] == "ordinary" and "markets" not in found
        assert with_stocks.record(found)["status"] == "none"


@pytest.mark.parametrize("clock", ["PREMARKET", "OPEN_30M", "HOURLY_1500"])
def test_never_before_the_close(clock):
    found = with_stocks.of(packet(DAY, MOVES, clock, closes={s: closes(USUAL[s]) for s in USUAL}, **LAST),
                           as_of=LATER)
    assert found["silent"] == "clock"


def test_a_print_from_well_before_the_bell_is_no_closing_move():
    assert measured(aged=9)["silent"] == "index"


def test_with_only_what_is_collected_today_it_says_nothing():
    found = measured({"SPY": -3.0, "GLD": -4.1})
    assert found["silent"] == "few" and "dollar: not collected" in found["why"]
    assert with_stocks.record(found)["status"] == "unavailable"


def test_two_missing_markets_are_named_and_three_silence_it():
    record = written({k: v for k, v in MOVES.items() if k not in ("UUP", "HYG")})
    assert "Not collected: high yield, dollar, yen." in record["limit"]
    assert record["sentence"].endswith("Largest of three by that measure: gold fund −4.10% (2.2 times); unknown: "
                                       "high yield, dollar.")
    assert measured({k: v for k, v in MOVES.items() if k not in ("UUP", "HYG", "USO")})["silent"] == "few"


def test_the_extra_funds_come_from_beneaths_own_answer():
    """`beneath._held_rows` returns `({symbol: observation}, {symbol: series}, ...)`, never in the packet."""
    whole, base = run(), {"SPY", "GLD"}
    extra = ({row["topic"]: row for row in whole["observations"] if row["topic"] not in base},
             {row["symbol"]: row for row in whole["history"] if row["symbol"] in with_stocks.MARKETS[:3] + ("USO",)})
    slim = dict(whole, observations=[r for r in whole["observations"] if r["topic"] in base],
                history=[r for r in whole["history"] if r["symbol"] not in extra[1]])
    kept = json.dumps(slim, sort_keys=True)
    assert with_stocks.of(slim, extra, as_of=LATER) == with_stocks.of(whole, as_of=LATER)
    assert json.dumps(slim, sort_keys=True) == kept


@pytest.mark.parametrize("looked_up, markets", [(("HYG", "UUP"), 5), ((), 3)])
def test_the_collectors_own_rows_are_read(monkeypatch, looked_up, markets):
    """Through the real collector, after the bell: a fund whose closing trade is not looked up has no figure."""
    monkeypatch.setattr(live.Frozen, "moment", timestamp(f"{live.DAY}T21:01:00+00:00"))
    for name in ("APCA_API_KEY_ID", "APCA_API_SECRET_KEY"):
        monkeypatch.setenv(name, "x")
    monkeypatch.setattr(beneath, "CLOSE_LOOKUPS", (*beneath.CLOSE_LOOKUPS, *looked_up))
    monkeypatch.setattr(with_stocks, "LARGE", 0.5)
    result, _, _ = live.collected(monkeypatch, on=True, trades=f"{live.DAY}T20:59:50Z")
    late = live.packet(result)
    late["run"].update(target_time=f"{live.DAY}T21:01:05+00:00", checkpoint="CLOSE_1M")
    extra = beneath._held_rows(late, "CLOSE_1M", timestamp(late["run"]["target_time"]))
    found = with_stocks.of(late, extra, as_of=LATER)
    assert "silent" not in found, found
    assert len(found["markets"]) == markets and found["spy"]["change_pct"] == 1.0
    assert set(found["absent"]) == {"HYG", "UUP"} - set(looked_up)


def test_a_fund_on_its_payout_day_has_no_figure_and_is_named():
    day = "2026-12-01"  # both bond funds began trading without a payout
    found = measured(day=day)
    assert {s: row["kind"] for s, row in found["absent"].items()} == {"TLT": "payout", "HYG": "payout"}
    record = with_stocks.record(found)
    assert record["sentence"].endswith("Largest of three by that measure: dollar fund +1.20% (3.9 times); unknown: "
                                       "Treasuries, high yield.")
    assert "Payout day: Treasuries, high yield." in record["limit"]
    assert not {"TLT", "HYG"} & {row["symbol"] for row in record["figure"]["rows"]}


def test_a_payout_day_left_out_of_the_twenty_is_named_beside_the_size():
    record = written()
    assert measured()["markets"][1]["left_out"] == ["2026-12-01"]
    note = {row["symbol"]: row["note"] for row in record["figure"]["rows"]}
    assert note["HYG"].endswith("without Dec 1 (payout)") and "payout" not in note["GLD"]


@pytest.mark.parametrize("day", ["2026-12-10", "2026-12-23", "2026-12-29"])
def test_while_the_dollar_funds_payout_date_is_unknown_the_sentence_says_so(day):
    found = measured(day=day)
    assert found["absent"]["UUP"]["kind"] == "payout"
    record = with_stocks.record(found)
    assert record["sentence"].endswith("Largest of four by that measure: high-yield fund −0.50% (2.4 times); unknown: "
                                       "dollar (payout date).")
    assert record["figure"]["alt"].endswith("Unknown: dollar (payout date).")


def test_in_january_the_weeks_the_dollar_fund_may_have_paid_in_stand_beside_its_size(invented):
    """Until its issuer's list was read (Dec 30) nothing is known of the days from December 10; the list then names the
    payout of Dec 21 and vouches for the days before its reading, not for Dec 31."""
    invented(covered=("2026-08-20", "2027-03-18"))

    def notes(as_of):
        record = with_stocks.record(measured(day="2027-01-12", as_of=as_of))
        return {row["symbol"]: row["note"] for row in record["figure"]["rows"]}
    assert notes("2026-12-30T00:00:00+00:00")["UUP"].endswith("without Dec 10 to Dec 31 (payout date unknown)")
    note = notes(None)
    assert note["UUP"].endswith("without Dec 21 (payout) and Dec 31 (payout date unknown)")
    assert note["HYG"].endswith("without Dec 18 (payout) and Dec 30 (payout possible)")


def test_a_day_the_issuer_only_reserves_is_called_possible():
    found = measured(day="2026-12-30")  # both bond funds and the dollar: two are left
    assert found["silent"] == "few"
    assert {s: row["said"] for s, row in found["absent"].items()} == dict(TLT="possible", HYG="possible", UUP="date")


def test_a_missing_market_stands_in_the_sentence_that_names_the_largest():
    """The review's case: gold had moved most and had no print, and the sentence called Treasuries the largest."""
    whole = run()
    whole["observations"] = [row for row in whole["observations"] if row["topic"] != "UUP"]
    whole["observations"].append(dict(next(r for r in run()["observations"] if r["topic"] == "UUP"),
                                      observed_at="2026-12-08T20:40:00+00:00"))
    sentence = with_stocks.record(with_stocks.of(whole, as_of=LATER))["sentence"]
    assert sentence.endswith("Largest of four by that measure: high-yield fund −0.50% (2.4 times); unknown: dollar "
                             "(no print).")


def test_two_missing_for_two_reasons_are_both_named_and_the_reasons_kept_in_sight():
    record = written({k: v for k, v in MOVES.items() if k != "HYG"}, day="2026-12-10")
    assert record["sentence"].endswith("; unknown: high yield, dollar.")
    assert "Payout date unknown: dollar." in record["limit"] and "Not collected: high yield, yen." in record["limit"]


def test_a_day_on_which_the_index_fund_paid_is_silent():
    """The page prints the price; the size would be of another figure. One page, one figure for SPY."""
    assert measured(day="2026-12-18")["silent"] == "payout"


def test_without_hindsight_a_run_from_before_the_tables_is_silent_and_a_later_one_speaks(invented):
    assert measured(as_of=None)["silent"] == "payout"
    invented(covered=("2026-08-20", "2027-03-18"))
    found = measured(day="2027-01-12", as_of=None)
    assert len(found["markets"]) == 5 and "hindsight" not in found


def test_a_hole_in_one_history_costs_that_market_only():
    whole = run()
    for row in whole["history"]:
        if row["symbol"] == "USO":
            row["dates"], row["closes"] = row["dates"][:-3] + row["dates"][-2:], row["closes"][:-3] + row["closes"][-2:]
    found = with_stocks.of(whole, as_of=LATER)
    assert found["absent"]["USO"]["kind"] == "history" and len(found["markets"]) == 4


@pytest.mark.parametrize("damage", [
    lambda p: p.update(observations=None), lambda p: p.update(history=[{}]), lambda p: p["run"].pop("session"),
    lambda p: p["run"].update(checkpoint=None), lambda p: p["observations"][0].update(value="x"),
    lambda p: p["observations"][1].update(observed_at="x")])
def test_damage_is_silence_and_never_an_error(damage):
    whole = run()
    damage(whole)
    found = with_stocks.of(whole, as_of=LATER)
    assert "silent" in found or len(found["markets"]) < 5
    assert with_stocks.record(found)["status"] in ("none", "unavailable", "qualified")


# --- the words -------------------------------------------------------------------------------------------------------

def test_the_sentence_is_figures_and_names_the_two_largest():
    assert written()["sentence"] == ("The index fell 3.00%, 2.9 times its usual day. Largest of five by that "
                                     "measure: dollar fund +1.20% (3.9 times), high-yield fund −0.50% (2.4 times).")


def test_on_a_day_when_nothing_else_moved_much_the_figures_stand_and_no_verdict():
    record = written(dict(SPY=-3.90, TLT=0.1, HYG=-0.02, UUP=0.01, GLD=0.8, USO=-0.6))
    assert record["sentence"] == ("The index fell 3.90%, 3.8 times its usual day. Largest of five by that measure: "
                                  "gold fund +0.80% (0.4 times), oil fund −0.60% (0.2 times).")
    assert len(record["figure"]["rows"]) == 6


SIGNS = [dict(MOVES), {k: -v for k, v in MOVES.items()}, dict(MOVES, TLT=12.34, HYG=-11.11, SPY=-10.55),
         dict(MOVES, UUP=0.0, TLT=0.0)]


@pytest.mark.parametrize("day", [DAY, "2026-12-01", "2026-12-10"])
@pytest.mark.parametrize("moves", SIGNS)
@pytest.mark.parametrize("gone", [(), ("TLT",), ("HYG", "UUP"), ("GLD", "USO"), ("TLT", "HYG")])
def test_every_record_says_it_says_nothing_about_tomorrow_and_judges_nothing(moves, gone, day):
    record = written({k: v for k, v in moves.items() if k not in gone}, day=day)
    if record["status"] != "qualified":
        return
    assert "This says nothing about tomorrow." in record["limit"] and "yen" in record["limit"]
    assert len(record["title"]) <= 45 and len(record["sentence"]) <= 150 and len(record["limit"]) <= 120
    assert not REFUSED.search(json.dumps(record, ensure_ascii=False))
    away = [with_stocks.SHORT[s] for s in record["measures"]["absent"]]
    count = {3: "three", 4: "four", 5: "five"}[5 - len(away)]
    assert f"Largest of {count} by that measure: " in record["sentence"]
    assert ("; unknown: " in record["sentence"]) is bool(away)
    assert all(name in record["sentence"].partition("; unknown: ")[2] for name in away)
    for row in record["figure"]["rows"]:
        assert f"{abs(row['value']):.2f}" in record["figure"]["alt"] and "times its usual" in row["note"]


def test_the_record_holds_no_price_and_has_the_page_bases_fields():
    record = written()
    assert set(record) >= {"schema", "rule", "key", "status", "bar", "as_of", "kind", "baseline", "source", "links",
                           "title", "sentence", "limit", "basis", "figure", "estimate", "detail", "library"}
    assert (record["schema"], record["bar"], record["kind"]) == ("subject.v1", "ordinary", "intraday")
    assert record["baseline"] == "2026-12-07 close" and record["links"]["contains"] == ["bonds", "gold", "oil"]
    assert record["source"]["rights"] == experiments.section("beneath")["rights"] == "private"
    assert record["detail"]["exists"] is False


def test_the_page_base_accepts_it():
    """Runs where `mi4-page` is merged; until then the lane's own check did it (`docs/with-stocks.md`)."""
    subjects = pytest.importorskip("market_brief.amon_subjects")
    record = written()
    record["source"]["rights"] = "cleared"
    clock = clock_of(DAY, "CLOSE_1M")
    assert subjects.validate(record, clock) == []
    prints = {row["symbol"]: dict(value=row["value"], at=row["at"]) for row in record["figure"]["rows"]}
    chosen = subjects.select([record], clock=clock, prints=prints)
    assert [r["key"] for g in chosen["blocks"] for r in g["records"]] == ["markets"]
    view = subjects.compose(chosen, clock=clock)["blocks"][0]
    assert len(view["figures"][0]["rows"]) == 6


def test_nothing_reads_it_yet():
    for folder in ("src", "templates", "config", "prompts", "scripts"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and path.suffix in (".py", ".j2", ".json", ".md", ".css", ".sh"):
                assert path.name == "with_stocks.py" or "with_stocks" not in path.read_text(), path
