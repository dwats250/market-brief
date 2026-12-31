"""The subject record, what refuses it, and the selector (MI-CHRISTMAS-04, page base; nothing here is wired to a page).

`fixtures/subjects/beneath-v2-replay.json` holds 13 records in the form the accepted rule `beneath.v2` gives them, each
with what became of it at the close. Every market move in it and in this file is invented; the official figures
(overnight rate, consumer prices) are the published ones."""

import copy
import json
from datetime import date, timedelta
from pathlib import Path

import pytest

from market_brief import amon_subjects as S

KEPT = json.loads((Path(__file__).parent / "fixtures/subjects/beneath-v2-replay.json").read_text())
DAYS = {row["day"]: row for row in KEPT}
CLOCK = "2026-12-10T15:02:00+00:00"  # 8:02 AM in Vancouver
AT = "2026-12-10T15:00:00+00:00"


def cleared(record, **changes):
    return {**copy.deepcopy(record), "source": dict(record["source"], rights="cleared"), **changes}


def real(day, **changes):
    return cleared(DAYS[day]["record"], **changes)


def clock_of(day):
    return f"{day}T15:02:00+00:00" if day >= "2026-11-01" else f"{day}T14:02:00+00:00"


def row(label="Energy fund", value=-4.93, **changes):
    return dict(dict(label=label, value=value, unit="%", at=AT, horizon="today", basis="measured"), **changes)


def made(key="energy", bar="higher", rows=None, alt=None, instrument="XLE", sign=-1, **changes):
    rows = rows or [row()]
    alt = alt or "; ".join(f"{r['label']} {abs(r['value']):.2f} percent" for r in rows)
    record = dict(schema=S.SCHEMA, rule=f"{key}.v1", key=key, status="qualified", bar=bar, as_of=AT, kind="intraday",
                  baseline="2026-12-09 close", source=dict(id="invented", rights="cleared"),
                  links=dict(instrument=instrument, sign=sign, release_id=None, contains=[key]),
                  title=f"The {key} title", sentence=f"Something {key} moved.", limit="One reading near the open.",
                  basis=dict(figures="measured", sentence="measured"),
                  figure=dict(type="signed_rows", alt=alt, rows=rows),
                  detail=dict(slug=f"{key}-2026-12-10", exists=False), library=dict(slug=None, exists=False))
    return {**record, **changes}


def rate(**changes):
    """The first overnight rate after the December change of the target range (New York Fed)."""
    days = ["2026-12-07", "2026-12-08", "2026-12-09", "2026-12-10"]
    rows = [dict(label="Overnight rate", value=v, unit="%", at="2026-12-11T14:00:00+00:00", on=d, horizon="dated",
                 basis="measured", band_low=lo, band_high=lo + 0.25)
            for d, v, lo in zip(days, (3.88, 3.89, 3.89, 4.14), (3.75, 3.75, 3.75, 4.0))]
    return made("policy_rate", as_of="2026-12-11T14:00:00+00:00", kind="daily_official", rows=rows, instrument=None,
                sign=0, figure=dict(type="steps", rows=rows, band="the Fed’s target range",
                                    alt="The overnight rate: 3.88 to 3.89 percent until Dec 9, then 4.14 percent."),
                **changes)


def prices(**changes):
    """November consumer prices (Bureau of Labor Statistics), 6:30 AM in Vancouver on Dec 10."""
    rows = [dict(at="2026-12-09T19:00:00+00:00", text="The Fed raises its target range by a quarter point.",
                 horizon="dated", on="2026-12-09", basis="measured"),
            dict(at="2026-12-10T13:30:00+00:00", text="Consumer prices for November: −0.1% on the month.",
                 horizon="dated", on="2026-12-10", basis="measured")]
    return made("release", as_of="2026-12-10T13:30:00+00:00", kind="release", rows=rows, instrument=None, sign=0,
                alt="In order: the Fed’s decision, then consumer prices.", title="After the inflation report",
                figure=dict(type="order", rows=rows, alt="In order: the Fed’s decision, then consumer prices."),
                links=dict(instrument=None, sign=0, release_id="cpi-2026-11", contains=["release"]), **changes)


# --- the record and what refuses it ---------------------------------------------------------------------------------

def test_every_kept_record_passes_once_its_rights_are_cleared():
    assert len(KEPT) == 13
    for kept in KEPT:
        assert S.validate(cleared(kept["record"]), clock_of(kept["day"])) == []
        assert S.validate(kept["record"], clock_of(kept["day"])) == ["rights are not cleared"]


BROKEN = [
    (dict(schema="subject.v0"), "schema"), (dict(key="Energy!"), "key"), (dict(rule=""), "no rule"),
    (dict(status="maybe"), "status"), (dict(bar="highest"), "bar"), (dict(kind="weekly"), "kind"),
    (dict(as_of=None), "no clock"), (dict(as_of="2026-12-10T15:00:00"), "no clock"),
    (dict(as_of="2026-12-10T15:03:00+00:00"), "after the edition"), (dict(as_of="2026-12-09T15:00:00+00:00"), "clock"),
    (dict(source=dict(id="x", rights="private")), "rights"), (dict(source=dict(id="x")), "rights"),
    (dict(title="x" * 46), "title"), (dict(sentence="x" * 151), "sentence"), (dict(limit="x" * 121), "limit"),
    (dict(title=""), "title"), (dict(baseline=""), "baseline"), (dict(basis=dict(figures="measured")), "basis"),
    (dict(basis=dict(figures="estimated", sentence="estimated")), "basis"),
    (dict(sentence="It fell to $64.20."), "price"), (dict(sentence="The fund is at 641.20 now."), "price"),
    (dict(sentence="The index fell to 6,812."), "price"), (dict(note=dict(px=3)), "price"),
    (dict(sentence="Energy fell alone."), "“alone”"), (dict(sentence="A safe and normal move."), "“safe”"),
    (dict(links=None), "links"), (dict(detail=dict(slug="../up", exists=True)), "slug"),
]


@pytest.mark.parametrize("change,word", BROKEN)
def test_a_broken_record_is_refused_with_its_reason(change, word):
    reasons = S.validate(made(**change), CLOCK)
    assert reasons and any(word in reason for reason in reasons), reasons


ROWS = [
    (dict(at=None), "clock"), (dict(at="2026-12-10T15:02:01+00:00"), "clock"), (dict(horizon=None), "horizon"),
    (dict(horizon="20D"), "horizon"), (dict(horizon="sessions"), "how many"), (dict(horizon="dated"), "date"),
    (dict(horizon="dated", on="2026-12-11"), "date"), (dict(basis=None), "basis"),
    (dict(basis="estimated"), "estimate"),
    (dict(unit="$"), "unit"), (dict(unit=None), "unit"), (dict(value=None), "number"), (dict(value=True), "number"),
    (dict(value=float("nan")), "number"), (dict(label=""), "label"), (dict(close=4.1), "price"),
]


@pytest.mark.parametrize("change,word", ROWS)
def test_a_broken_row_refuses_the_record(change, word):
    reasons = S.validate(made(rows=[row(**change)], alt="4.93 percent"), CLOCK)
    assert reasons and any(word in reason for reason in reasons), reasons


def test_the_text_alternative_must_say_every_drawn_value():
    assert S.validate(made(alt=" "), CLOCK) == ["the figure has no text alternative"]
    assert any("alternative" in r for r in S.validate(made(alt="Energy fund down 4.25 percent."), CLOCK))


def test_one_figure_holds_one_horizon_and_one_unit():
    late = row("Since", 1.0, horizon="sessions", n=20)
    assert any("mixes" in r for r in S.validate(made(rows=[row(), late]), CLOCK))
    assert any("mixes" in r for r in S.validate(made(rows=[row(), row("Rate", 3.0, unit="bp")]), CLOCK))


def test_a_payroll_count_is_not_a_price():
    assert S.validate(prices(sentence="Employers added 178,000 jobs in November."), CLOCK) == []


def test_a_line_needs_no_figure_and_none_needs_nothing():
    assert S.validate(made(status="line", figure=None), CLOCK) == []
    assert S.validate(dict(schema=S.SCHEMA, key="gold", status="none"), CLOCK) == []


# --- the selector: it refuses, groups, orders and limits; it never qualifies ----------------------------------------

def keys(groups):
    return [[r["key"] for r in g["records"]] for g in groups]


def test_the_thirteen_mornings_give_one_block_each():
    for kept in KEPT:
        chosen = S.select([cleared(kept["record"])], clock=clock_of(kept["day"]))
        assert keys(chosen["blocks"]) == [[kept["record"]["key"]]] and chosen["lines"] == [] == chosen["followed"]


def test_nothing_offered_draws_nothing_and_a_refusal_is_told_only_in_private():
    chosen = S.select([], clock=CLOCK)
    assert chosen == dict(blocks=[], lines=[], followed=[], why=[]) and S.compose(chosen, clock=CLOCK) is None
    chosen = S.select([DAYS["2026-12-04"]["record"]], clock=clock_of("2026-12-04"))
    assert S.compose(chosen, clock=clock_of("2026-12-04")) is None
    assert chosen["why"] == [dict(key="beneath", rule="beneath.v2", outcome="refused",
                                  reasons=["rights are not cleared"])]


@pytest.mark.parametrize("junk", [None, 7, "x", [], {}, dict(key=["a"]), dict(schema=S.SCHEMA, key="a", status={})])
def test_a_malformed_record_never_raises_and_never_costs_another(junk):
    chosen = S.select([junk, made()], clock=CLOCK)
    assert keys(chosen["blocks"]) == [["energy"]] and chosen["why"][0]["outcome"] == "refused"
    json.dumps(chosen["why"])


def test_an_ordinary_day_draws_one_and_the_fixed_order_picks_it():
    chosen = S.select([made("gold", "ordinary", instrument="GLD"), made("beneath", "ordinary", instrument="RSP")],
                      clock=CLOCK)
    assert keys(chosen["blocks"]) == [["beneath"]] and [r["key"] for r in chosen["lines"]] == ["gold"]


def test_a_direction_without_a_place_in_the_order_comes_after_the_known_ones():
    chosen = S.select([made("aaa", "ordinary", instrument=None), made("gold", "ordinary", instrument="GLD")],
                      clock=CLOCK)
    assert keys(chosen["blocks"]) == [["gold"]]


def test_independent_developments_at_the_higher_bar_are_all_drawn_without_a_ceiling():
    several = [made(k, instrument=None) for k in ("one", "two", "three", "four")] + [made("gold", "ordinary")]
    chosen = S.select(several, clock=CLOCK)
    assert len(chosen["blocks"]) == 4 and [r["key"] for r in chosen["lines"]] == ["gold"]


def test_on_an_exceptional_day_todays_moves_come_before_dated_figures():
    clock = "2026-12-11T15:02:00+00:00"
    oil = real("2026-12-11")
    chosen = S.select([rate(), oil], clock=clock)
    assert keys(chosen["blocks"]) == [["oil"], ["policy_rate"]]


def test_the_same_release_makes_one_story():
    fall = made("beneath", "ordinary", links=dict(instrument="RSP", sign=-1, release_id="cpi-2026-11", contains=[]))
    chosen = S.select([fall, prices(bar="higher")], clock=CLOCK)
    assert keys(chosen["blocks"]) == [["release", "beneath"]]
    assert chosen["blocks"][0]["why"] == ["the moves came after the same report"]
    apart = made("energy", links=dict(instrument="XLE", sign=-1, release_id="cpi-2026-11", contains=[]))
    assert len(S.select([apart, prices(bar="higher")], clock=CLOCK)["blocks"]) == 2


def moves(sign):
    days = [(date(2026, 9, 1) + timedelta(days=i)).isoformat() for i in range(70)]
    return dict(TLT={d: ((i * 7) % 5) - 2.0 for i, d in enumerate(days)},
                GLD={d: sign * (((i * 7) % 5) - 2.0) for i, d in enumerate(days)})


def test_usual_companions_share_a_block_only_when_today_fits():
    bonds, gold = made("bonds", instrument="TLT", sign=1), made("gold", instrument="GLD", sign=1)
    assert keys(S.select([bonds, gold], clock=CLOCK, histories=moves(1))["blocks"]) == [["bonds", "gold"]]
    assert len(S.select([bonds, gold], clock=CLOCK, histories=moves(-1))["blocks"]) == 2
    assert len(S.select([bonds, gold], clock=CLOCK)["blocks"]) == 2


def test_one_that_contains_the_other_shares_its_block():
    both = made("beneath", links=dict(instrument="RSP", sign=1, release_id=None, contains=["beneath", "bonds"]))
    assert keys(S.select([made("bonds", instrument="TLT"), both], clock=CLOCK)["blocks"]) == [["beneath", "bonds"]]


@pytest.mark.parametrize("headline,named", [
    ("Energy slides after the open", True), ("Oil shares slide", True), ("Turmoil after the open", False)])
def test_what_the_headline_names_is_not_an_extra_subject(headline, named):
    """At either bar, and by a word, not by its meaning: docs/amon-subjects.md says so."""
    chosen = S.select([made()], clock=CLOCK, headline=headline)
    assert bool(chosen["blocks"]) is not named and bool(chosen["lines"]) is named


def test_a_key_offered_twice_is_drawn_once():
    chosen = S.select([made(), made()], clock=CLOCK)
    assert len(chosen["blocks"]) == 1 and [w["outcome"] for w in chosen["why"]] == ["refused", "block"]


# --- one S&P 500 figure per page ------------------------------------------------------------------------------------

def index(value=-0.60, sentence="Most stocks were up while the index was down."):
    rows = [row("S&P 500 fund", value, symbol="SPY"), row("Equal-weight fund", 0.24, symbol="RSP")]
    return made("beneath", rows=rows, sentence=sentence, instrument="RSP", sign=1,
                estimate=dict(label="Our estimate", sentence="Five account for 0.5 points.", note="n", rows=[]))


def drawn(record, value, at="2026-12-10T15:02:00+00:00"):
    chosen = S.select([record], clock=CLOCK, prints=dict(SPY=dict(value=value, at=at)))
    return chosen, (chosen["blocks"][0]["records"][0] if chosen["blocks"] else None)


def test_the_pages_own_index_figure_is_the_one_printed():
    _, record = drawn(index(), -0.73)
    spy = record["figure"]["rows"][0]
    assert spy["value"] == -0.73 and spy["at"].startswith("2026-12-10T15:02") and "0.73" in record["figure"]["alt"]
    assert "0.60" not in record["figure"]["alt"] and record["estimate"]


def beside(record):
    return [(b["symbol"], round(b["value"], 2)) for b in record.get("beside") or ()]


def test_too_far_apart_keeps_the_record_whole_on_its_own_clock():
    for value, at in ((-0.80, "2026-12-10T15:02:00+00:00"), (-0.62, "2026-12-10T14:54:00+00:00")):
        chosen, record = drawn(index(), value, at)
        assert [r["value"] for r in record["figure"]["rows"]] == [-0.60, 0.24] and record["estimate"]
        assert beside(record) == [("SPY", value)]
    assert beside(drawn(index(), -0.62)[1]) == [] == beside(drawn(index(), -0.60, "2026-12-10T14:40:00+00:00")[1])


def test_a_sentence_no_direction_can_write_again_keeps_its_own_clock():
    record = drawn(index(sentence="The index fell 0.60%, most stocks rose."), -0.73)[1]
    assert record["sentence"].startswith("The index fell 0.60%") and beside(record) == [("SPY", -0.73)]


def test_a_page_whose_index_went_the_other_way_refuses_the_record_and_prints_no_line():
    own = dict(SPY=dict(value=-0.12, at="2026-11-19T15:01:00+00:00"))
    for status in ("qualified", "line"):
        chosen = S.select([real("2026-11-19", status=status)], clock=clock_of("2026-11-19"), prints=own)
        assert chosen["blocks"] == chosen["lines"] == [] and chosen["why"][0]["outcome"] == "refused"
        assert "other side of zero" in chosen["why"][0]["reasons"][0]
        assert S.compose(chosen, clock=clock_of("2026-11-19")) is None


# What the page of each day printed for the index fund (percent, invented), or None when it had no price.
PAGE = {"2026-11-05": (-1.5371, "15:02:25"), "2026-11-06": (0.5746, "15:02:23"), "2026-11-19": (1.0498, "15:02:36"),
        "2026-11-24": (-0.6312, "15:02:20"), "2026-12-04": None, "2026-12-07": (-0.8142, "15:01:42")}


def on_its_page(day):
    own = PAGE[day] and dict(SPY=dict(value=PAGE[day][0], at=f"{day}T{PAGE[day][1]}+00:00"))
    clock = f"{day}T15:02:40+00:00"
    chosen = S.select([real(day)], clock=clock, prints=own)
    return chosen, S.compose(chosen, clock=clock)


@pytest.mark.parametrize("day, sentence, printed", [
    ("2026-11-06", "The index rose 0.82%, but its average company fell 0.18%.", ["+0.82%", "−0.18%"]),
    ("2026-11-19", "The index rose 1.05%, but its average company fell 0.35%.", ["+1.05%", "−0.35%"]),
    ("2026-11-24", "The index fell 0.93%, but its average company rose 0.60%.", ["−0.93%", "+0.60%"]),
    ("2026-12-04", "The index fell 0.75%, but its average company rose 0.38%.", ["−0.75%", "+0.38%"])])
def test_the_days_keep_their_subject_beside_the_pages_own_print(day, sentence, printed):
    _, view = on_its_page(day)
    block, = view["blocks"]
    assert block["sentence"] == sentence and [r["display"] for r in block["figures"][0]["rows"]] == printed


@pytest.mark.parametrize("day", PAGE)
def test_a_page_never_holds_two_index_figures_without_saying_so(day):
    _, view = on_its_page(day)
    block, own = view["blocks"][0], PAGE[day]
    shown = [r["display"] for r in block["figures"][0]["rows"] if r["label"] == "S&P 500 fund"]
    if own is None or shown == [S.display(own[0], "%")]:
        assert block["clocks"] is None
    else:
        assert S.display(own[0], "%") in block["clocks"] and "Read at 8:00 AM" in block["clocks"]


def test_the_clock_note_names_the_pages_own_figure_and_its_minute():
    assert on_its_page("2026-11-06")[1]["blocks"][0]["clocks"] == (
        "Read at 8:00 AM. This page’s other figure for the S&P 500 fund, +0.57%, was read at 8:02 AM.")


def test_a_written_again_record_says_only_what_it_draws_and_passes_as_a_record():
    record = on_its_page("2026-11-19")[0]["blocks"][0]["records"][0]
    assert S.validate(record, "2026-11-19T15:02:40+00:00") == [] and "1.03" not in json.dumps(record)
    assert record["estimate"]["sentence"] == "Five large companies account for roughly 0.8 points of the rise."


def test_an_estimate_the_new_figure_would_contradict_keeps_the_record_on_its_own_clock():
    """0.7 points are more than the whole of 0.69, not of 0.81."""
    given = real("2026-10-15")
    own = dict(SPY=dict(value=-0.81, at="2026-10-15T14:01:00+00:00"))
    record = S.select([given], clock=clock_of("2026-10-15"), prints=own)["blocks"][0]["records"][0]
    assert beside(record) == [("SPY", -0.81)] and record["figure"] == given["figure"]


def test_a_second_figure_is_checked_against_the_page_too():
    rows = [row(n, v, symbol=s, **more) for n, s, v, more in (
        ("Energy fund", "XLE", -4.93, dict(lead=True)), ("Materials", "XLB", 0.74, {}), ("Health", "XLV", 0.40, {}),
        ("Financials", "XLF", -0.03, {}))]
    record = made("oil", rows=[row("Oil", -7.35)], second_figure=dict(
        type="strip", rows=rows, others="The others", alt="Energy down 4.93 percent."))
    at = "2026-12-10T15:01:00+00:00"
    chosen = S.select([record], clock=CLOCK, prints=dict(XLB=dict(value=0.75, at=at), XLF=dict(value=0.03, at=at)))
    assert beside(chosen["blocks"][0]["records"][0]) == [("XLB", 0.75), ("XLF", 0.03)]
    assert S.select([record], clock=CLOCK, prints=dict(XLE=dict(value=0.1, at=at)))["why"][0]["outcome"] == "refused"
    many = dict(XLE=dict(value=-5.0, at=at), XLB=dict(value=0.75, at=at), XLV=dict(value=0.3, at=at))
    block, = S.compose(S.select([record], clock=CLOCK, prints=many), clock=CLOCK)["blocks"]
    assert block["clocks"] == ("Read at 8:00 AM. This page’s other figures for 3 of these funds were read at 8:01 AM "
                               "and stand up to 0.10 points away.")


def test_connected_subjects_with_two_figures_for_one_fund_keep_two_charts():
    """One chart would drop the second figure while its sentence still quoted it."""
    one = index(-0.60, "The index fell 0.60%, most stocks rose.")
    two = made("gold", rows=[row("S&P 500 fund", -0.73, symbol="SPY"), row("Gold fund", 1.2)], instrument="GLD")
    one["links"]["contains"] = ["gold"]
    block, = S.compose(S.select([one, two], clock=CLOCK), clock=CLOCK)["blocks"]
    assert [[r["display"] for r in f["rows"]] for f in block["figures"]] == [["−0.60%", "+0.24%"], ["−0.73%", "+1.20%"]]


def test_a_share_of_nothing_is_not_a_share():
    share = dict(type="split", alt="90 percent up", rows=[row("Stocks up", 90, n=0)])
    assert any("split" in r for r in S.validate(made(second_figure=share), CLOCK))


def test_a_line_carries_the_clock_note_too():
    record = dict(real("2026-11-06"), status="line")
    own = dict(SPY=dict(value=0.5746, at="2026-11-06T15:02:23+00:00"))
    chosen = S.select([record], clock="2026-11-06T15:02:40+00:00", prints=own)
    line, = S.compose(chosen, clock="2026-11-06T15:02:40+00:00")["lines"]
    assert "+0.57%, was read at 8:02 AM" in line["detail"]


def test_the_pages_own_prints_are_read_from_its_packet():
    rows = [dict(id="SPY-intraday", topic="SPY", value=0.81, observed_at=AT, status="AVAILABLE"),
            dict(id="SPY-close", topic="SPY", value=0.5, observed_at=AT, status="AVAILABLE"),
            dict(id="QQQ-intraday", topic="QQQ", value=1.0, observed_at=AT, status="STALE"),
            dict(id="GLD-intraday", topic="GLD", value=None, observed_at=AT, status="AVAILABLE")]
    assert S.page_prints(dict(observations=rows)) == dict(SPY=dict(value=0.81, at=AT))
    assert S.page_prints({}) == {} == S.page_prints(None)


# --- one bad record never costs the edition --------------------------------------------------------------------------

@pytest.mark.parametrize("links", [
    dict(contains=5), dict(contains="beneath"), dict(contains=[5]), dict(instrument=["TLT"]), dict(instrument=5),
    dict(sign="up"), dict(sign=2), dict(sign=True), dict(release_id=["cpi"])])
def test_links_that_cannot_be_read_refuse_that_record_only(links):
    bad = made("gold", links={**made("gold")["links"], **links})
    assert any("link" in r for r in S.validate(bad, CLOCK))
    chosen = S.select([bad, made()], clock=CLOCK, histories=moves(1))
    assert keys(chosen["blocks"]) == [["energy"]] and chosen["why"][0]["outcome"] == "refused"


def test_histories_that_cannot_be_read_only_lose_the_tie():
    two = [made("bonds", instrument="TLT", sign=1), made("gold", instrument="GLD", sign=1)]
    assert len(S.select(two, clock=CLOCK, histories=dict(TLT=5, GLD=[1]))["blocks"]) == 2


@pytest.mark.parametrize("change", [
    dict(second_figure=dict(type="split", alt="90 percent", rows=[row("Up", 90.0, n=5, words=7)])),
    dict(second_figure=dict(type="strip", alt="x", rows=[row(), row("a", 1.0), row("b", 2.0), row("c", 3.0, lead=[1])],
                            others=5)),
    dict(library=dict(slug="x", exists=True), detail=5)])
def test_a_record_that_cannot_be_drawn_is_refused_before_the_page_is(change):
    chosen = S.select([made("gold", **change), made()], clock=CLOCK)
    S.compose(chosen, clock=CLOCK)
    assert ["energy"] in keys(chosen["blocks"])


# --- what the record may say ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "SPY fell to 712.34.", "SPY fell to 712.34", "SPY at 712", "SPY is at 712 now.", "The index fell below 6800.",
    "The index fund crossed 680 dollars.", "TLT slipped to 87.", "Gold is near 4100 an ounce."])
def test_a_price_in_words_is_refused(text):
    assert any("price" in r for r in S.validate(made(sentence=text), CLOCK)), text


@pytest.mark.parametrize("text", [
    "498 of 503 stocks were read at 8:00 AM.", "It rose on 23 of 49 days since Oct 7, 2026.", "Down to 120 stocks.",
    "The S&P 500 fund fell.", "Claims fell to 219 thousand.", "The gap widened to 118 bp from 101 bp.",
    "The Russell 2000 fell, as in 2024.", "The Fed raised its range at 2:00 PM on Dec 9."])
def test_a_count_a_date_or_a_name_is_not_a_price(text):
    assert not any("price" in r for r in S.validate(made(sentence=text), CLOCK)), text


@pytest.mark.parametrize("value, unit", [(6812.34, "points"), (681.2, "%"), (-101.0, "%"), (6812.0, "bp")])
def test_a_level_in_a_row_of_changes_is_refused(value, unit):
    record = made(rows=[row(value=value, unit=unit)], alt=f"{abs(value):.2f}")
    assert any("too large to be a change" in r for r in S.validate(record, CLOCK))


def test_a_row_of_another_day_cannot_stand_under_today():
    old = row("Equal-weight fund", 0.24, at="2026-12-09T15:00:00+00:00")
    assert any("another day" in r for r in S.validate(made(rows=[row(), old]), CLOCK))
    now = {**DAYS["2026-11-19"]["now"]}
    now["rows"] = [dict(r, then_at="2026-11-18T10:00:00-05:00") for r in now["rows"]]
    chosen = S.select([real("2026-11-19", followed=now)], clock="2026-11-19T21:10:00+00:00")
    assert chosen["followed"] == [] and "another day" in chosen["why"][0]["reasons"][0]


def test_a_record_is_not_older_than_the_rows_it_draws():
    record = made(as_of="2026-12-10T14:31:00+00:00")
    assert any("before its figures" in r for r in S.validate(record, CLOCK))


def test_judging_words_are_refused_wherever_they_would_be_printed():
    follow = dict(DAYS["2026-11-19"]["now"], sentence="A normal day.")
    assert any("“normal”" in r for r in S.validate(real("2026-11-19", followed=follow), "2026-11-19T21:10:00+00:00"))
    for change in (dict(estimate=dict(rows=[], note="n", sentence="No contagion.")), dict(rows=[row("Safe stocks")]),
                   dict(rows=[row(note="alone")]), dict(library=dict(slug="x", exists=True, title="A safe day"))):
        assert any("it says “" in r for r in S.validate(made(**change), CLOCK)), change


@pytest.mark.parametrize("sentence, held", [
    ("Energy fell 7.90%.", False), ("Energy fell 4.93%.", True), ("Energy fell 4.9%.", True),
    ("Energy fell 5%, or 5 percent.", True), ("Energy fell 0.5%.", False)])
def test_a_percentage_in_the_sentence_is_one_the_figure_holds(sentence, held):
    reasons = S.validate(made(sentence=sentence), CLOCK)
    assert (reasons == []) is held and (held or "no row holds" in reasons[0])


def test_a_line_without_a_figure_quotes_no_percentage():
    assert any("no row holds" in r for r in S.validate(made(status="line", figure=None, sentence="It fell 4.93%."),
                                                       CLOCK))


@pytest.mark.parametrize("baseline", ["banana", "Thursday", "2026-13-40 close", "2026-12-10 close", "2026-12-11 close"])
def test_a_baseline_is_an_earlier_day(baseline):
    assert any("baseline" in r for r in S.validate(made(baseline=baseline), CLOCK))
    assert S.validate(made(baseline="previous close"), CLOCK) == []


# --- what became of it ----------------------------------------------------------------------------------------------

def later(day):
    return S.select(S.from_beneath(dict(records=[], followed=[dict(record=real(day), now=DAYS[day]["now"])])),
                    clock=f"{day}T21:10:00+00:00")


def test_a_later_page_draws_one_line_for_what_became_of_it_and_no_block():
    for day in DAYS:
        chosen = later(day)
        assert chosen["blocks"] == chosen["lines"] == [] and len(chosen["followed"]) == 1
        view = S.compose(chosen, clock=f"{day}T21:10:00+00:00")
        line, = view["followed"]
        assert line["sentence"] == DAYS[day]["now"]["sentence"] and len(line["rows"]) == len(DAYS[day]["now"]["rows"])


def test_a_turned_index_says_so_first():
    line, = S.compose(later("2026-11-19"), clock="2026-11-19T21:10:00+00:00")["followed"]
    assert line["turned"] and "The index has since turned" in line["sentence"]
    assert line["words"] == "8:00 AM to 2:05 PM" and [r["now"] for r in line["rows"]] == ["−2.65%", "−2.09%"]


@pytest.mark.parametrize("change", [
    dict(state="better"), dict(sentence=""), dict(rows=[]), dict(rows=[dict(label="x", then=1, now=2)])])
def test_a_broken_follow_up_is_refused(change):
    now = {**DAYS["2026-11-19"]["now"], **change}
    chosen = S.select([real("2026-11-19", followed=now)], clock="2026-11-19T21:10:00+00:00")
    assert chosen["followed"] == [] and chosen["why"][0]["outcome"] == "refused"


def test_the_desks_answer_becomes_records_with_its_own_count_beside_them():
    record = real("2026-12-04", count=dict(up_pct=66.1, median_pct=0.7, n=498, of=503, at=DAYS["2026-12-04"]["record"][
        "as_of"]))
    given, = S.from_beneath(dict(records=[record], followed=[]))
    assert given["second_figure"]["type"] == "split" and "66 percent of 498" in given["second_figure"]["alt"]
    assert S.validate(given, clock_of("2026-12-04")) == [] and S.from_beneath(None) == []


def follow_up(day, now, minute="21:05"):
    clock = f"{day}T21:06:00+00:00"
    got = S.select([real(day, followed=DAYS[day]["now"])], clock=clock,
                   prints={"SPY": dict(value=now, at=f"{day}T{minute}:00+00:00")})
    return got, S.compose(got, clock=clock)


@pytest.mark.parametrize("day, now", [("2026-11-19", -2.65), ("2026-12-04", -1.26)])
def test_the_later_pages_own_print_never_costs_the_line_for_what_became_of_it(day, now):
    """The opening sentence quotes the opening figure; the later page's print is meant to differ from that one."""
    got, view = follow_up(day, now)
    assert [r["key"] for r in got["followed"]] == ["beneath"] and got["blocks"] == got["lines"] == []
    assert got["followed"][0]["followed"] == DAYS[day]["now"] and view["followed"][0]["clocks"] is None


def test_a_follow_up_beside_another_index_figure_says_when_each_was_read():
    _, view = follow_up("2026-11-19", -2.574, "20:59")
    assert view["followed"][0]["clocks"] == (
        "Read at 2:05 PM. This page’s other figure for the S&P 500 fund, −2.57%, was read at 1:59 PM.")


def test_a_follow_up_names_the_opening_figure_readers_saw_where_it_differs():
    """The closing page repeats its session's opening print beside the new one."""
    day, clock = "2026-12-07", "2026-12-07T21:06:00+00:00"
    given = real(day, followed=DAYS[day]["now"])
    own = dict(SPY=dict(value=-1.31, at=f"{day}T21:05:00+00:00"))
    opened = dict(SPY=dict(value=-0.8142, at=f"{day}T15:01:42+00:00"))
    line, = S.compose(S.select([given], clock=clock, prints=own, opened=opened), clock=clock)["followed"]
    assert line["clocks"] == ("The opening edition’s own figure for the S&P 500 fund was −0.81%, read at 8:01 AM; "
                              "here it is −0.90%, read at 8:00 AM.")
    same = dict(SPY=dict(value=-0.90, at=f"{day}T15:01:42+00:00"))
    line, = S.compose(S.select([given], clock=clock, prints=own, opened=same), clock=clock)["followed"]
    assert line["clocks"] is None


def test_a_follow_up_the_page_contradicts_is_refused():
    got, view = follow_up("2026-11-19", 0.20)
    assert view is None and "other side of zero" in got["why"][0]["reasons"][0]


def test_the_view_names_every_subject_it_draws_so_no_other_part_of_the_page_repeats_it():
    release, below = made("release", baseline="2026-12-04 close", links=dict(
        instrument=None, sign=0, contains=["beneath"])), real("2026-12-07")
    clock = clock_of("2026-12-07")
    release["figure"]["rows"][0]["at"] = release["as_of"] = "2026-12-07T15:00:00+00:00"
    view = S.compose(S.select([release, below], clock=clock), clock=clock)
    assert len(view["blocks"]) == 1 and view["drawn"] == ["beneath", "release"]
    assert S.compose(later("2026-11-19"), clock="2026-11-19T21:10:00+00:00")["drawn"] == ["beneath"]
