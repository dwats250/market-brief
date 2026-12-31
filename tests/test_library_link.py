"""MI-CHRISTMAS-04: one link from the rates panel to the Library entry that explains what the figures show. Off by
default and dated; chosen by figures only, never by a word of the analysis."""

import json

import pytest
from test_official_rates import pages
from test_rates_intelligence import packet_for

from market_brief import experiments, library_link
from market_brief.evidence import ROOT

DAY = "2026-12-21"


def packet(session="2026-12-22", day=DAY, rule="parallel", freshness="current", targets=((4.0, 4.25),) * 3, **values):
    """Only what the four rules read; `values` are rows by id with `_` for `-`."""
    days = ["2026-12-17", "2026-12-18", day]
    return dict(
        run=dict(session=dict(date=session), target_time=f"{session}T14:02:00+00:00"),
        curve=dict(rule=rule, freshness=freshness, observed_at=day),
        observations=[dict(id=k.replace("_", "-"), value=v, status="BACKGROUND", observed_at=day)
                      for k, v in values.items()], derived=[],
        rates=dict(funding=dict(effr=dict(change_bp=0))),
        rates_history={"nyfed-effr": dict(series=[dict(date=d, target=list(t)) for d, t in zip(days, targets)])})


def rule(p):
    found = library_link.choose(p)
    return found and found["id"]


APART = dict(treasury_real_10y_change_20s=12, treasury_10y_inflation_comp_change_20s=-10)


def test_the_committed_file_has_it_off_and_undated():
    committed = json.loads((ROOT / "config/experiments.json").read_text())
    assert committed["flags"]["library_link"] is False and committed["library_link"] == dict(from_session=None)


@pytest.mark.parametrize("given, expected", [
    ({}, None),
    (dict(targets=((3.75, 4.0), (3.75, 4.0), (4.0, 4.25))), "policy"),       # seen on the latest day
    (dict(targets=((3.75, 4.0), (4.0, 4.25), (4.0, 4.25))), "policy"),       # and on the one after
    (dict(targets=((4.25, 4.5), (4.25, 4.5), (4.0, 4.25))), None),           # a cut: the entry explains a raise
    (dict(nyfed_sofr_effr=8), "funding"), (dict(nyfed_sofr_effr=7), None), (dict(nyfed_sofr_effr=-9), None),
    (APART, "parts"), (dict(APART, treasury_10y_inflation_comp_change_20s=-9), None),
    (dict(APART, treasury_10y_inflation_comp_change_20s=12), None),
    (dict(treasury_real_10y_change=3, treasury_10y_inflation_comp_change=-3), "parts"),
    (dict(treasury_real_10y_change=3, treasury_10y_inflation_comp_change=-2), None),
    (dict(rule="twist"), "curve"), (dict(rule="steepness"), "curve"), (dict(rule="broad"), None),
    (dict(rule="twist", freshness="older"), None),
])
def test_each_rule_by_its_figures(given, expected):
    assert rule(packet(**given)) == expected


def test_one_link_the_first_that_holds():
    everything = dict(APART, nyfed_sofr_effr=9, rule="twist", targets=((3.75, 4.0), (3.75, 4.0), (4.0, 4.25)))
    assert rule(packet(**everything)) == "policy"
    assert rule(packet(**dict(everything, targets=((4.0, 4.25),) * 3))) == "funding"


def test_an_older_day_or_a_row_not_admitted_shows_nothing():
    assert rule(packet(session="2026-12-23", nyfed_sofr_effr=9, **APART)) is None  # the 22nd is what a reader expects
    late = packet(nyfed_sofr_effr=9)
    late["observations"][0]["status"] = "STALE"
    assert rule(late) is None


@pytest.fixture
def switch(tmp_path, monkeypatch):
    def turn(start, flag=True):
        path = tmp_path / "e.json"
        path.write_text(json.dumps(dict(flags=dict(library_link=flag), library_link=dict(from_session=start))))
        monkeypatch.setattr(experiments, "CONFIG", path)
    monkeypatch.setattr(experiments, "active", lambda: [])
    return turn


def test_the_page_has_it_once_in_the_rates_panel_and_only_when_on(switch, monkeypatch):
    p = packet_for()
    session = p["run"]["session"]["date"]
    off = pages(p)
    monkeypatch.setattr(library_link, "choose", lambda _: dict(library_link.LINKS[1]))
    assert pages(p) == off, "off, not one byte"
    switch("2027-06-01")
    assert pages(p) == off, "an earlier session's page does not change"
    switch(session)
    on = pages(p)
    assert (on["brief"], on["markdown"]) == (off["brief"], off["markdown"])
    link = library_link.LINKS[1]
    assert on["amon"].count(link["to"]) == 1 and on["amon"].count(link["title"]) == 1
    macro = on["amon"].index('id="macro"')
    assert macro < on["amon"].index(link["to"]) < on["amon"].index("</section>", macro)


def test_a_fault_costs_the_link_and_not_the_page(switch, monkeypatch, capsys):
    p = packet_for()
    off = pages(p)
    switch(p["run"]["session"]["date"])
    monkeypatch.setattr(library_link, "choose", lambda _: 1 / 0)
    assert pages(p) == off and "Library link left out (ZeroDivisionError)" in capsys.readouterr().out


def test_it_reads_no_word_of_the_analysis():
    assert library_link.shown.__code__.co_varnames[:library_link.shown.__code__.co_argcount] == ("packet",)
