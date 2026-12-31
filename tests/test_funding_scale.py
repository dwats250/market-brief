"""Policy and funding as one picture (`policy_funding_scale`): the wording rules, the picture's positions, the truth
condition on the recent ranges, the conditions under which the former block stays, and what leaves the block."""

import copy
import html
import json
import re

import pytest
from test_pipeline import narrative
from test_rates_intelligence import FIXTURE, packet_for, raw_input, upto

from market_brief import amon_funding, experiments, render
from market_brief.evidence import ROOT

RANGE = [4.0, 4.25]
FED = "the Fed's 4.00–4.25% target range"
OTHERS = ("macro_relationships", "brief_composition")


@pytest.fixture
def switch(tmp_path, monkeypatch):
    """`switch("2026-12-22")` turns the scale on from that session, `switch(None)` off; the composed page is on."""
    monkeypatch.setattr(experiments, "active", lambda: ["macro_relationships"])  # the review line is not under test

    def choose(start, **more):
        path = tmp_path / "flags.json"
        path.write_text(json.dumps(dict(flags={**dict.fromkeys(OTHERS, True), amon_funding.FLAG: start is not None,
                                               **dict.fromkeys(more, True)},
                                        **{amon_funding.FLAG: dict(from_session=start)})))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return choose


def page(packet):
    return render.render(packet, narrative(), target="amon_hen")[1]


def block(html):
    start = html.index('id="rel-funding"')
    return html[start:html.index("</details>", start)]


def prepared(two=None, sofr=None, effr=None):
    """The synthetic edition with the 2-year and both overnight rates on one date, its last entries optionally moved:
    the evidence rows, the funding record and the history are all derived from the same series."""
    data = {k: copy.deepcopy(FIXTURE[k]) for k in ("treasury", "treasury_real", "sofr", "effr")}
    day = data["effr"][-1]["date"]
    data = {k: upto(v, day) for k, v in data.items()}
    if two is not None:
        data["treasury"][-1]["values"]["2Y"] = two
    for key, value in (("sofr", sofr), ("effr", effr)):
        if value is not None:
            data[key][-1]["rate"] = value
    return packet_for(raw_input(data["treasury"], data["treasury_real"], data["sofr"], data["effr"]))


# -- the switch -----------------------------------------------------------------------------------------------------

def test_the_committed_file_has_it_off_and_undated():
    committed = json.loads((ROOT / "config/experiments.json").read_text())
    assert committed["flags"][amon_funding.FLAG] is False
    assert committed[amon_funding.FLAG] == dict(from_session=None)


def test_an_earlier_session_and_a_page_with_the_switch_off_are_byte_identical(switch):
    packet = prepared()
    session = packet["run"]["session"]["date"]
    switch(None)
    off = page(packet)
    switch("2099-01-01")
    assert page(packet) == off and 'class="scalefig"' not in off
    switch(session)
    assert 'class="scalefig"' in page(packet)


# -- the two sentences ------------------------------------------------------------------------------------------------

PREMIUM = "The gap also contains a term premium, so it is not a clean reading of what is expected."


@pytest.mark.parametrize("gap, text", [
    (71, "The 2-year is 71 bp above the overnight rate, consistent with a higher policy rate ahead."),
    (10, "The 2-year is 10 bp above the overnight rate, consistent with a higher policy rate ahead."),
    (9, "The 2-year is within 9 bp of the overnight rate, which points neither way."),
    (0, "The 2-year is level with the overnight rate, which points neither way."),
    (-9, "The 2-year is within 9 bp of the overnight rate, which points neither way."),
    (-10, "The 2-year is 10 bp below the overnight rate, consistent with a lower policy rate ahead.")])
def test_the_gap_is_never_given_without_its_term_premium(gap, text):
    assert amon_funding.gap_sentence(gap) == f"{text} {PREMIUM}"


@pytest.mark.parametrize("effr, sofr, text", [
    (4.14, 4.21, f"both overnight rates were inside {FED}."),
    (4.0, 4.25, f"both overnight rates were inside {FED}."),  # the bounds are inside
    (4.14, 4.37, f"SOFR was 12 bp above the top of {FED}; EFFR was inside it."),
    (4.14, 3.97, f"SOFR was 3 bp below the bottom of {FED}; EFFR was inside it."),
    (4.27, 4.2, f"EFFR was 2 bp above the top of {FED}; SOFR was inside it."),
    (3.99, 4.0, f"EFFR was 1 bp below the bottom of {FED}; SOFR was inside it."),
    (4.27, 4.37, f"SOFR was 12 bp and EFFR 2 bp above the top of {FED}."),
    (3.98, 3.95, f"SOFR was 5 bp and EFFR 2 bp below the bottom of {FED}."),
    (3.98, 4.3, f"SOFR was 5 bp above the top and EFFR 2 bp below the bottom of {FED}."),
    (4.14, None, f"EFFR was inside {FED}."),
    (4.3, None, f"EFFR was 5 bp above the top of {FED}."),
    (3.9, None, f"EFFR was 10 bp below the bottom of {FED}.")])
def test_the_range_sentence_names_the_day_it_is_for(effr, sofr, text):
    assert amon_funding.range_sentence(effr, sofr, RANGE, "Tue, Dec 29") == f"On Tue, Dec 29 {text}"


def test_the_closed_block_speaks_of_the_range_only_when_a_rate_was_outside_it(switch):
    packet = prepared()
    switch(packet["run"]["session"]["date"])
    closed, opened = html.unescape(block(page(packet))).split("<details", 1)
    assert "target range" not in closed and "both overnight rates were inside" in opened
    assert "compensation for holding a two-year note" in opened and "observes only their sum" in opened
    packet = prepared(sofr=4.45)
    closed, opened = html.unescape(block(page(packet))).split("<details", 1)
    assert "SOFR was 45 bp above the top of the Fed's 3.75–4.00% target range; EFFR was inside it." in closed
    assert "leans toward" not in closed + opened


@pytest.mark.parametrize("value, where", [
    (-1, "near the low end"), (3, "near the low end"), (4, "near the middle"), (8, "near the middle"),
    (9, "near the high end"), (12, "near the high end"), (13, "at the top")])
def test_the_place_in_the_window(value, where):
    said = f"−{-value}" if value < 0 else str(value)
    assert amon_funding.place_sentence(value, -1, 13) == f"At {said} bp the spread is {where} of its recent range."


def test_a_window_without_a_range_has_no_place():
    assert amon_funding.place_sentence(4, 4, 4) == ""


def test_the_closed_state_carries_no_verdict_on_funding(switch):
    for sofr in (4.45, 3.5, None):
        packet = prepared(sofr=sofr)
        switch(packet["run"]["session"]["date"])
        closed = block(page(packet)).split("<details", 1)[0].lower()
        assert not re.search(r"orderly|calm|strain|stress", closed)


# -- the picture ------------------------------------------------------------------------------------------------------

CASES = [(4.85, 4.14, 4.21), (4.85, 4.14, 4.14), (4.85, 4.14, 4.75), (4.15, 4.14, 4.15), (4.14, 4.14, 4.14),
         (3.4, 4.14, 4.16), (4.85, 4.3, 3.9), (4.85, 4.14, None)]


@pytest.mark.parametrize("two, effr, sofr", CASES)
def test_positions_are_linear_and_labels_never_touch(two, effr, sofr):
    s = amon_funding.scale(two, effr, sofr, RANGE, round(100 * two) - round(100 * effr), "Tue, Dec 29")
    values = dict(effr=effr, sofr=sofr, two=two)
    at = {m["key"]: m["at"] for m in s["marks"]}
    assert s["range"] == "on Tue, Dec 29: 4.00–4.25%" and "target range on Tue, Dec 29 4.00–4.25%" in s["label"]
    assert ("sofr" in at) is (sofr is not None)
    unit = s["band"]["width"] / 0.25
    for key, where in at.items():
        assert where == pytest.approx(s["band"]["left"] + unit * (values[key] - 4.0), abs=0.1)
        assert 0 < where < 100
    centres = sorted(m["label_at"] for m in s["marks"])
    assert all(b - a >= amon_funding.LABEL - 0.2 for a, b in zip(centres, centres[1:]))
    assert centres[0] >= amon_funding.LABEL / 2 - 0.2 and centres[-1] <= 100 - amon_funding.LABEL / 2 + 0.2
    by_mark = [m["key"] for m in sorted(s["marks"], key=lambda m: m["at"])]
    assert by_mark == [m["key"] for m in sorted(s["marks"], key=lambda m: m["label_at"])], "labels keep the order"
    assert amon_funding.range_sentence(effr, sofr, RANGE, "Tue, Dec 29") in s["label"]
    assert f"2-year {two:.2f}%" in s["label"]


# -- the recent ranges ------------------------------------------------------------------------------------------------

def series(*entries, change=0):
    rows = [dict(date=day, rate=rate, target=target) for day, rate, target in entries]
    return dict(rates=dict(funding=dict(effr=dict(change_bp=change))), rates_history={"nyfed-effr": dict(series=rows)})


OLD = [3.75, 4.0]
HIKE = (("2026-12-08", 3.89, OLD), ("2026-12-09", 3.89, OLD), ("2026-12-10", 4.14, RANGE), ("2026-12-11", 4.14, RANGE))


def test_a_window_says_when_the_target_range_changed_inside_it():
    said = "Within this window the Fed raised its target range: 3.75–4.00% on Wed, Dec 9, 4.00–4.25% from Thu, Dec 10"
    assert amon_funding.window_note(series(*HIKE), "2026-12-08", "2026-12-11") == said + "."
    assert amon_funding.window_note(series(*HIKE), "2026-12-08", "2026-12-11", effect=True) == (
        said + ", so earlier entries compare with a lower overnight rate.")
    cut = series(("2026-12-09", 4.14, RANGE), ("2026-12-10", 3.89, OLD))
    assert amon_funding.window_note(cut, "2026-12-09", "2026-12-10", effect=True) == (
        "Within this window the Fed lowered its target range: 4.00–4.25% on Wed, Dec 9, 3.75–4.00% from Thu, Dec 10, "
        "so earlier entries compare with a higher overnight rate.")
    twice = series(*HIKE, ("2026-12-14", 3.89, OLD))
    assert amon_funding.window_note(twice, "2026-12-08", "2026-12-14", effect=True) == (
        "Within this window the Fed changed its target range: 3.75–4.00% on Wed, Dec 9, 4.00–4.25% from Thu, Dec 10, "
        "3.75–4.00% from Mon, Dec 14.")


def test_a_window_without_a_change_says_nothing_and_one_that_cannot_tell_is_none():
    assert amon_funding.window_note(series(*HIKE), "2026-12-10", "2026-12-11") == ""
    assert amon_funding.window_note(series(*HIKE, change=None), "2026-12-08", "2026-12-11") is None
    assert amon_funding.window_note(series(HIKE[0], ("2026-12-09", 3.89, None), *HIKE[2:]),
                                    "2026-12-08", "2026-12-11") is None
    assert amon_funding.window_note(series(*HIKE[1:]), "2026-12-08", "2026-12-11") is None  # the start is not held
    assert amon_funding.window_note(dict(rates=None), "2026-12-08", "2026-12-11") is None


def test_ranges_are_drawn_with_their_note_and_not_at_all_when_the_range_history_is_missing(switch):
    packet = prepared()
    switch(packet["run"]["session"]["date"])
    drawn = block(page(packet))
    assert drawn.count('class="fs-range"') == 2 and "of its recent range" in drawn
    for entry in packet["rates_history"]["nyfed-effr"]["series"][:-3]:
        entry["target"] = [entry["target"][0] - 0.25, entry["target"][1] - 0.25]
    assert block(page(packet)).count("Within this window the Fed raised its target range") == 2
    packet["rates_history"]["nyfed-effr"]["series"][-5]["target"] = None
    without = block(page(packet))
    assert 'class="scalefig"' in without and 'class="fs-range"' not in without
    assert "of its recent range" not in without and "own recent range" not in without


# -- when the former block stays --------------------------------------------------------------------------------------

def test_without_one_date_or_a_target_range_the_former_block_is_drawn_and_a_newer_decision_is_stated(switch):
    def unknown(packet):
        packet["rates"]["funding"]["effr"]["target"] = None

    def two_dates(packet):
        next(r for r in packet["observations"] if r["id"] == "treasury-2y")["observed_at"] = "2026-01-02"

    def newer_decision(packet):
        base = next(r for r in packet["observations"] if r["id"] == "nyfed-effr")
        target = packet["rates"]["funding"]["effr"]["target"]
        for ident, value in (("fed-target-lower", target[0] + 0.25), ("fed-target-upper", target[1] + 0.25)):
            packet["observations"].append(dict(base, id=ident, value=value, source_id=render.FED_STATEMENT,
                                                 observed_at="2026-11-20T19:00:00+00:00"))

    for change in (unknown, two_dates):
        packet = prepared()
        change(packet)
        switch(packet["run"]["session"]["date"])
        assert 'class="scalefig"' not in page(packet), change.__name__
    packet = prepared()
    newer_decision(packet)
    closed = html.unescape(block(page(packet))).split("<details", 1)[0]
    assert "Then the 2-year was" in closed and "The decision set it at 4.00–4.25%." in closed
    assert "consistent with" not in closed


def test_a_fault_in_the_block_never_costs_the_page(switch, monkeypatch, capsys):
    packet = prepared()
    switch(None)
    off = page(packet)
    switch(packet["run"]["session"]["date"])
    monkeypatch.setattr(amon_funding, "scale", None)
    day, target = (packet["rates"]["funding"]["effr"][k] for k in ("date", "target"))
    said = f"FOMC target range {target[0]:.2f}–{target[1]:.2f}%"
    assert page(packet) == off.replace(said, f"{said} on {render.short_date(day)}")  # the former block, its range dated
    assert "left out (TypeError)" in capsys.readouterr().out


def test_sofr_of_another_date_is_named_and_not_drawn(switch):
    packet = prepared()
    row = next(r for r in packet["observations"] if r["id"] == "nyfed-sofr")
    row["observed_at"] = packet["rates"]["funding"]["sofr"]["date"] = packet["rates"]["funding"]["trend"][-2]["date"]
    switch(packet["run"]["session"]["date"])
    drawn = block(page(packet))
    assert 'fs-sofr"' not in drawn and "another date, so it is not drawn" in drawn
    assert "both overnight rates" not in drawn and "EFFR was inside" in drawn
    assert drawn.count('class="fs-range"') == 1


# -- a decision after the rates' date ---------------------------------------------------------------------------------

def meeting(day, hour=14):
    from datetime import date, datetime, time

    from market_brief.evidence import ET
    decision = date.fromisoformat(day)
    return dict(decision_day=decision, statement=datetime.combine(decision, time(hour), tzinfo=ET))


def test_rates_from_before_a_fed_decision_are_said_to_be_so_and_nothing_is_stated_as_current(switch, monkeypatch):
    packet = prepared()
    switch(packet["run"]["session"]["date"])
    day = packet["rates"]["funding"]["effr"]["date"]
    usual = block(page(packet))
    assert "consistent with" in usual

    monkeypatch.setattr(amon_funding.event_calendar, "load", lambda: (meeting(day),))  # decided on the rates' own day
    drawn = html.unescape(block(page(packet)))
    closed = drawn.split("<details", 1)[0]
    when, low, high = render.short_date(day), *packet["rates"]["funding"]["effr"]["target"]
    assert (f"These rates are for {when}, before the Fed's {when} decision applied. Then the 2-year was "
            in closed) and f"and the target range was {low:.2f}–{high:.2f}%." in closed
    assert "consistent with" not in closed and "were inside" not in drawn and "was inside" not in drawn
    assert 'class="pv-date"' in closed and f"Fed target range on {when}: {low:.2f}–{high:.2f}%" in drawn
    assert "inside" not in re.search(r'<figure class="scalefig" role="img" aria-label="([^"]*)"', drawn)[1]

    for other in (meeting("2020-01-29"),            # before the rates' date: they already reflect it
                  meeting("2099-01-27")):           # not yet made
        monkeypatch.setattr(amon_funding.event_calendar, "load", lambda m=other: (m,))
        assert block(page(packet)) == usual
    monkeypatch.setattr(amon_funding.event_calendar, "load", lambda: ())  # no calendar: nothing known, nothing claimed
    assert block(page(packet)) == usual
    assert not re.search(r"\b(is|are|sits?|sit) inside", usual)  # and none about the range is in the present tense


def item(day, hour="19:00"):
    return dict(id="fed-9", title="Federal Reserve issues FOMC statement", source_id="fed-press",
                published_at=f"{day}T{hour}:00+00:00", class_="OFFICIAL")


def test_a_meeting_the_calendar_lacks_is_known_from_the_feds_own_item(monkeypatch):
    monkeypatch.setattr(amon_funding.event_calendar, "load", lambda: ())
    packet = dict(run=dict(target_time="2026-12-10T17:00:00+00:00"), context_items=[item("2026-12-09")])
    assert amon_funding.decision_since(packet, "2026-12-09") == "2026-12-09"
    assert amon_funding.decision_since(packet, "2026-12-10") is None  # rates from after it already reflect it
    packet["run"]["target_time"] = "2026-12-09T17:00:00+00:00"  # not yet out
    assert amon_funding.decision_since(packet, "2026-12-08") is None


def statement_rows(day, low, high, change):
    base = dict(source_id=render.FED_STATEMENT, status="AVAILABLE", observed_at=f"{day}T19:00:00+00:00")
    return [dict(base, id="fed-target-lower", value=low), dict(base, id="fed-target-upper", value=high)]


def test_a_decision_this_run_read_is_stated_beside_the_earlier_range():
    packet = dict(observations=statement_rows("2026-12-09", 4.0, 4.25, 25))
    assert amon_funding.decision_read(packet, "2026-12-09") == ("2026-12-09", [4.0, 4.25])
    assert amon_funding.decision_read(packet, "2026-12-10") is None
    said = amon_funding.earlier_sentence(89, "Wed, Dec 9", "Wed, Dec 9", [3.75, 4.0], [4.0, 4.25])
    assert said.endswith("the target range was 3.75–4.00%. The decision set it at 4.00–4.25%.")
    said = amon_funding.earlier_sentence(89, "Wed, Dec 9", "Wed, Dec 9", [3.75, 4.0], [3.75, 4.0])
    assert said.endswith("The decision left it unchanged.")


def test_without_both_legs_on_one_day_the_former_block_says_so_and_dates_its_range(switch):
    packet = prepared()
    for row in packet["observations"]:
        if row["id"] == "treasury-2y":
            row["observed_at"] = "2026-01-02"
    switch(packet["run"]["session"]["date"])
    drawn = html.unescape(block(page(packet)))
    day = render.short_date(packet["rates"]["funding"]["effr"]["date"])
    assert amon_funding.MISSING in drawn.split("<details", 1)[0] and "consistent with" not in drawn
    assert f"FOMC target range 3.75–4.00% on {day}" in html.unescape(page(packet))


# -- what leaves the block, and what stays ----------------------------------------------------------------------------

def test_the_date_returns_to_the_closed_block_only_when_it_is_not_the_sections_own(switch):
    packet = prepared()
    switch(packet["run"]["session"]["date"])
    assert 'class="pv-date"' not in block(page(packet)).split("<details", 1)[0]
    view = dict(composition=True, macro=dict(panel=dict(funding=render.funding_view(
        packet["rates"]["funding"], render.timestamp(packet["run"]["target_time"]).date()))),
        macro_view=dict(basis="another day", funding_line=dict(sofr="x"), rel=dict(policy=dict(not_observed="n"))))
    composed = amon_funding.compose(view, packet, render.evidence_catalog(packet))
    assert composed["date"] == render.short_date(packet["rates"]["funding"]["effr"]["date"])


def test_every_figure_that_leaves_the_block_is_in_the_funding_figures(switch):
    packet = prepared()
    funding, short = packet["rates"]["funding"], render.short_date
    switch(None)
    before = block(page(packet))
    switch(packet["run"]["session"]["date"])
    html = page(packet)
    group = html[html.index('id="values-funding"'):]
    group = group[:group.index('class="values-group"')] if 'class="values-group"' in group else group
    trend = funding["trend"]
    for text in (f"{min(t['sofr'] for t in trend):.2f}–{max(t['sofr'] for t in trend):.2f}%",
                 f"{short(trend[0]['date'])} to {short(trend[-1]['date'])}", short(funding["sofr"]["prior_date"]),
                 short(funding["effr"]["prior_date"]), f"{funding['sofr']['rate']:.2f}",
                 f"{funding['effr']['rate']:.2f}",
                 f"{funding['effr']['target'][0]:.2f}–{funding['effr']['target'][1]:.2f}%"):
        assert text in before and text in group, text
    kept = block(html)
    for text in ("published the next business day", "not evidence of reserve stress",
                 "fed funds futures or overnight index swaps",
                 'href="#values-funding"', "in the Reference Library", "Federal Reserve Bank of New York"):
        assert text in kept, text


def test_the_stylesheet_names_only_the_blocks_own_classes_and_known_tokens():
    css = re.sub(r"/\*.*?\*/", "", (ROOT / "templates/_amon_brief_funding.css").read_text(), flags=re.S)
    for selector in re.findall(r"([^{}]+)\{", css):
        assert all(re.match(r"\.(fs-|scalefig)", part.strip()) for part in selector.split(",")), selector
    known = "".join((ROOT / "templates" / n).read_text() for n in ("amon-foundation.css", "_amon_brief.css",
                                                                  "brief.html.j2"))
    assert all(f"{token}:" in known for token in set(re.findall(r"var\((--[a-z0-9-]+)\)", css)))
    assert not re.search(r"#[0-9a-f]{3,6}\b|url\(|@import", css)
