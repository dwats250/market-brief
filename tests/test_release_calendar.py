"""Economic releases by consequence, from reviewed dates (MI-FOUNDATION-03, `economic_events`)."""
import copy
import json
from datetime import date

import pytest

from market_brief import event_calendar, experiments
from market_brief import release_calendar as rc

RAW = json.loads(event_calendar.CONFIG.read_text(encoding="utf-8"))
RELEASES = rc.parse(RAW["releases"])


@pytest.fixture(autouse=True)
def on(monkeypatch, tmp_path):
    config = tmp_path / "experiments.json"
    config.write_text(json.dumps(dict(flags=dict(economic_events=True),
                                      economic_events=dict(from_session="2026-11-03"))))
    monkeypatch.setattr(experiments, "CONFIG", config)


def packet(day, clock, checkpoint="PREMARKET", events=(), following=None):
    return dict(run=dict(run_id="r", checkpoint=checkpoint, target_time=f"{day}T{clock}:00+00:00", session=dict(
        date=day, next_session=following or day, open=f"{day}T14:30:00+00:00", close=f"{day}T21:00:00+00:00")),
        events=list(events))


def event(ident, title, at, source="bls", passed=""):
    return dict(id=ident, title=title, source_id=source, scheduled_at=at, scheduled_label="x", relation_label="y",
                passed=passed, refs=[])


# -- the reviewed file ------------------------------------------------------------------------------------------------

def test_the_file_holds_a_year_of_each_release_and_only_official_addresses():
    count = {}
    for r in RELEASES:
        if r["day"].year == 2027:
            count[r["id"]] = count.get(r["id"], 0) + 1
    assert count == dict(employment=12, cpi=12, pce=12, gdp=12, ppi=12, jolts=12, eci=4, productivity=8, trade=12,
                         refunding=2, **{"retail-sales": 12, "auction-2y": 4, "auction-10y": 4, "auction-30y": 4})
    assert {r["tier"] for r in RELEASES if r["id"] in ("employment", "cpi", "pce", "gdp")} == {1}
    assert not any("ISM" in r["title"] for r in RELEASES)
    assert all(r["source"]["tentative"] for r in RELEASES if r["id"].startswith("auction"))
    january = next(r for r in RELEASES if r["id"] == "employment" and r["day"] == date(2027, 1, 8))
    assert january["period"] == "December 2026"


@pytest.mark.parametrize("break_it", [
    lambda s: s["series"][0].update(tier=3), lambda s: s["series"][0].update(source="ism"),
    lambda s: s["series"][0].update(clock="8:30"), lambda s: s["series"][0]["dates"].update({"2027-01-09": "x"}),
    lambda s: s["series"].append(s["series"][0]), lambda s: s["sources"]["bls"].update(url="https://example.com/"),
    lambda s: s.pop("tiers"), lambda s: s["series"][0].update(dates={})])
def test_a_defect_costs_the_section_and_never_the_feds_meetings(break_it, tmp_path, capsys):
    raw = copy.deepcopy(RAW)
    break_it(raw["releases"])
    path = tmp_path / "calendar.json"
    path.write_text(json.dumps(raw))
    assert rc.load(path) == [] and "not used" in capsys.readouterr().out
    assert event_calendar.load(path) == event_calendar.load() != ()


def test_a_defect_in_the_meetings_never_costs_the_releases(tmp_path):
    raw = dict(RAW, meetings=[])
    path = tmp_path / "calendar.json"
    path.write_text(json.dumps(raw))
    assert event_calendar.load(path) == () and rc.load(path) == RELEASES


# -- order ------------------------------------------------------------------------------------------------------------

CENSUS = "Census of Fatal Occupational Injuries"


def test_a_headline_release_leads_and_the_rest_is_one_line():
    events = [event("a", CENSUS, "2027-02-11T13:30:00+00:00"), event("b", "Real Earnings", "2027-02-11T13:30:00+00:00"),
              event("c", "Consumer Price Index", "2027-02-11T13:30:00+00:00"),
              event("d", "An issuer's call", "2027-02-11T22:00:00+00:00", source="nvidia-ir")]
    shown, extra = rc.arrange(events, packet("2027-02-11", "13:00", events=events), [])
    assert [e["id"] for e in shown] == ["c", "d", "reviewed-auction-30y"]
    assert [e["id"] for e in extra["folded"]] == ["a", "b"]
    assert shown[2]["local_label"] == "Tentative schedule" and "no time given" in shown[2]["scheduled_label"]


def test_the_runs_own_row_stands_and_a_reviewed_date_fills_only_what_it_lacks():
    shown, _ = rc.arrange([], packet("2027-01-13", "13:00"), [])
    assert [e["id"] for e in shown] == ["reviewed-cpi", "reviewed-auction-30y"]
    own = event("bls-event-0", "Consumer Price Index", "2027-01-13T13:30:00+00:00")
    shown, _ = rc.arrange([own], packet("2027-01-13", "13:00", events=[own]), [])
    assert [e["id"] for e in shown] == ["bls-event-0", "reviewed-auction-30y"]
    shown, _ = rc.arrange([], packet("2027-01-13", "14:00", events=[own]), [])  # read into a card: not listed again
    assert [e["id"] for e in shown] == ["reviewed-auction-30y"]


def test_the_close_looks_to_the_next_session_and_drops_the_days_untimed_auction():
    shown, extra = rc.arrange([], packet("2027-01-13", "21:01", "CLOSE_1M", following="2027-01-14"), [])
    assert [e["id"] for e in shown] == ["reviewed-ppi"] and shown[0]["relation_label"] == "next session"
    assert [x["titles"] for x in extra["coming"]] == [["Fed decision"]]


def test_the_next_two_weeks_name_only_headline_releases():
    _, extra = rc.arrange([], packet("2026-12-30", "14:00"), [])
    assert extra["coming"] == [dict(titles=["Employment Situation (December 2026)"], when="Fri, Jan 8, 6:30 AM"),
                               dict(titles=["Consumer Price Index (December 2026)"], when="Wed, Jan 13, 6:30 AM")]
    _, extra = rc.arrange([], packet("2027-01-20", "14:00"), [])
    assert [x["titles"][0] for x in extra["coming"]] == ["Fed decision", "Personal Income and Outlays (December 2026)"]
    assert len(extra["coming"][1]["titles"]) == 2  # GDP comes out in the same minute


# -- a release morning ------------------------------------------------------------------------------------------------

CARD = dict(title="Employment Situation", period="December 2026", released="2027-01-08T13:30:00+00:00",
            ids=["bls-payrolls"], lines=[dict(label="Payrolls", values=["+101k"]),
                                         dict(label="Unemployment", values=["4.3%"]), dict(label="x", values=["y"])])


def test_a_read_release_gives_its_values_and_no_expectation():
    _, extra = rc.arrange([], packet("2027-01-08", "14:00"), [CARD])
    line = extra["notice"][0]
    assert line["state"] == "released 6:30 AM" and line["values"] == ["Payrolls +101k", "Unemployment 4.3%"]
    assert line["anchor"] == "evidence-bls-payrolls"


def test_a_passed_time_is_never_called_a_release_and_is_said_once():
    own = event("bea-event-1", "Personal Income and Outlays, December 2026", "2027-01-28T13:30:00+00:00", "bea",
                "scheduled time passed")
    shown, extra = rc.arrange([own], packet("2027-01-28", "14:00", events=[own]), [])
    assert [(n["title"], n["state"]) for n in extra["notice"]] == [
        ("Personal Income and Outlays", "scheduled 6:30 AM, time passed; values not collected here"),
        ("Gross Domestic Product", "scheduled 6:30 AM, time passed; values not collected here")]
    assert "bea-event-1" not in [e["id"] for e in shown]
    _, extra = rc.arrange([own], packet("2027-01-28", "13:00", events=[own]), [])
    assert {n["state"] for n in extra["notice"]} == {"scheduled 6:30 AM"}


def test_off_before_its_date_or_on_a_defect_the_former_list_stands(monkeypatch, capsys):
    assert rc.arrange([], packet("2026-11-02", "14:00"), []) is None
    assert rc.arrange([dict(id="x")], dict(packet("2027-01-08", "14:00"), run=None), []) is None
    assert "former list is kept" in capsys.readouterr().out
    assert experiments.FLAGS.count("economic_events") == 1


def test_the_curves_note_names_only_what_could_bear_on_it():
    minor = dict(kind="release", id="e0", title="Metropolitan Area Employment and Unemployment (Monthly)",
                 at="2026-12-30T15:00:00+00:00")
    major = dict(kind="release", id="e1", title="Consumer Price Index", at="2026-12-30T13:30:00+00:00")
    edition = packet("2026-12-30", "17:02", "HOURLY_1200", [
        event(r["id"], r["title"], r["at"]) for r in (minor, major)])
    edition["curve"] = dict(observed_at="2026-12-29", releases=[major, minor], release_note="stored")
    before = copy.deepcopy(edition)
    assert rc.with_curve_note(edition)["curve"]["release_note"] == (
        "Curve predates the 6:30 AM Vancouver time Consumer Price Index release.")
    assert edition == before
    edition["curve"]["releases"] = [minor]
    assert rc.with_curve_note(edition)["curve"]["release_note"] == ""
    edition["curve"]["releases"] = [major]
    assert rc.with_curve_note(edition) is edition


def test_the_folded_line_never_starts_with_its_separator():
    from pathlib import Path

    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(Path(__file__).parents[1] / "templates"), autoescape=True)
    also = env.get_template("_amon_releases.html.j2").module.also
    folded = [dict(title=title, scheduled_label=label, refs=[]) for title, label in ("Ax", "By")]
    text = str(also(dict(folded=folded, coming=[]), lambda refs: "§"))
    assert "Also scheduled: A, x; § B, y. §" in text and "<p" not in text  # a mark cannot stand inside a paragraph


@pytest.mark.parametrize("event, release, paragraphs, before", [
    (None, None, [], True), (None, None, ["Read."], True),                       # as it was: straight under the title
    (None, dict(folded=[], coming=[dict(titles=["CPI"], when="Thu")]), [], False),
    (None, dict(folded=[], coming=[dict(titles=["CPI"], when="Thu")]), ["Read."], True),
    (dict(ahead=dict(first=False, title="Fed minutes", when="x", text="y")), None, [], False)])
def test_a_date_from_the_calendar_never_stands_under_the_label_of_the_read(event, release, paragraphs, before):
    from pathlib import Path

    from jinja2 import Environment, FileSystemLoader
    folder = Path(__file__).parents[1] / "templates"
    source = (folder / "_amon_composed.html.j2").read_text(encoding="utf-8")
    section = source[:source.index("</section>{% endif %}") + len("</section>{% endif %}")]
    env = Environment(loader=FileSystemLoader(folder), autoescape=True)
    text = str(env.from_string(section).render(
        composition=dict(equity={}, ahead=dict(watches=["w"], earlier=[], events=[], paragraphs=paragraphs, past={})),
        next=dict(withheld=dict(watches=[])), interpretation_clock="8:02 AM Vancouver time", carried=True,
        event_day=event, release_view=release, marker=lambda refs: "", paragraph=lambda p: p,
        watch_card=lambda w: "card", events_block=lambda events: "", withheld_note=lambda note: "",
        earlier_card=lambda c: ""))
    label = "From the 8:02 AM read"
    assert text.count(label) == 1 and text.index(label) < text.index("Watches")
    if before:
        assert text.index(label) == text.index("<h2>What matters next</h2>") + len(
            '<h2>What matters next</h2>\n<p class="ah-basis">')
    else:
        dated = text.index("Coming up" if release else "Fed minutes")
        assert dated < text.index(label)
