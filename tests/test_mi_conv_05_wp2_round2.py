"""MI-CONVERGENCE-05 WP2 round 2: the direction-aware concentration line, the one joint read line, and the dated
reference a later edition shows beside its carried OPEN_30M analysis."""

import copy
import json
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

from market_brief import participation as P
from market_brief.evidence import ROOT, timestamp

GOOD = json.loads(json.loads((ROOT / "conformance/mi-participation-digest-2/vectors.json").read_text(
    encoding="utf-8"))["produce"][0]["expect"]["digest"])
ORIGIN = dict(checkpoint="OPEN_30M", target_time="2026-12-08T15:01:00+00:00", run_id="run-open30")
RETAINED = Path.home() / "mi-convergence-05/work/wp2/digests"


def packet(checkpoint="OPEN_30M", target="2026-12-08T15:01:00+00:00", date="2026-12-08"):
    return dict(run=dict(checkpoint=checkpoint, target_time=target, session=dict(date=date)), observations=[],
                derived=[])


def later(checkpoint="HOURLY_1100", target="2026-12-08T16:00:00+00:00", date="2026-12-08"):
    return packet(checkpoint, target, date)


def mutate(fn):
    d = copy.deepcopy(GOOD)
    fn(d)
    return d


def at_all(d, stamp):
    for group in ("spreads", "index_moves"):
        for item in d[group].values():
            item["as_of"] = stamp
    for item in d["breadth"].values():
        item["as_of"] = stamp
    d["as_of_oldest"] = d["as_of_newest"] = stamp


def shape_1210(d):
    d["breadth"]["SPX"].update(adv_pct=9.8, median_pct=-1.18, eqw_mean_pct=-1.21, up_1pct=20, down_1pct=293)
    d["breadth"]["NDX"].update(adv_pct=23.0, median_pct=-1.16, up_1pct=14, down_1pct=55)
    d["index_moves"]["SPX"]["pct"], d["index_moves"]["NDX"]["pct"] = -0.47, 0.09
    d["spreads"]["RSP/SPY"]["pp"], d["spreads"]["QEW/QQQ"]["pp"] = -0.73, -0.91
    d["index_moves"]["SPX"]["equal_weight"] = dict(symbol="RSP", pct=-1.21)
    d["index_moves"]["NDX"]["equal_weight"] = dict(symbol="QEW", pct=-0.82)


def shape_1209(d):
    d["breadth"]["SPX"].update(adv_pct=73.3, median_pct=0.49)
    d["breadth"]["NDX"].update(adv_pct=75.0, median_pct=0.66)
    d["index_moves"]["SPX"]["pct"], d["index_moves"]["NDX"]["pct"] = 0.34, 0.57
    d["spreads"]["RSP/SPY"]["pp"], d["spreads"]["QEW/QQQ"]["pp"] = 0.26, 0.18
    d["index_moves"]["SPX"]["equal_weight"] = dict(symbol="RSP", pct=0.61)
    d["index_moves"]["NDX"]["equal_weight"] = dict(symbol="QEW", pct=0.75)


# --- 1. the concentration line reads the direction ---------------------------------------------------------------

DECLINE_LESS = ("SPY fell 0.47% while the equal-weight fund (RSP) fell 1.21%: the largest weights fell less than the "
                "typical member, so the index understates the decline.")
CASES = [
    ("down, cap-weight ahead", "large_weights_led", -0.73, -0.47, -1.21, DECLINE_LESS),
    ("down, cap-weight behind", "equal_weight_led", 0.30, -0.47, -0.17,
     "SPY fell 0.47% while the equal-weight fund (RSP) fell 0.17%: the largest weights fell more than the typical "
     "member, so the index overstates the decline."),
    ("up, cap-weight ahead", "large_weights_led", -0.40, 0.60, 0.20,
     "SPY rose 0.60% while the equal-weight fund (RSP) rose 0.20%: the largest weights rose more than the typical "
     "member, so the index overstates the advance."),
    ("up, cap-weight behind", "equal_weight_led", 0.26, 0.34, 0.60,
     "SPY rose 0.34% while the equal-weight fund (RSP) rose 0.60%: the largest weights rose less than the typical "
     "member, so the index understates the advance."),
    ("flat, cap-weight ahead", "large_weights_led", -0.91, 0.09, -0.82,
     "SPY was flat (+0.09%) while the equal-weight fund (RSP) fell 0.82%: the largest weights did better than the "
     "typical member, so the flat index hides weaker members."),
    ("flat, cap-weight behind", "equal_weight_led", 0.30, -0.05, 0.25,
     "SPY was flat (\N{MINUS SIGN}0.05%) while the equal-weight fund (RSP) rose 0.25%: the largest weights did worse "
     "than the typical member, so the flat index hides stronger members."),
]


@pytest.mark.parametrize("name,key,spread,move,equal,text", CASES, ids=[c[0] for c in CASES])
def test_the_concentration_line_for_every_direction_and_side(name, key, spread, move, equal, text):
    assert P.concentration(spread)["key"] == key
    assert P.concentration_sentence(key, spread, move, "SPY", "RSP", equal) == text


def test_a_decline_with_cap_weight_ahead_never_says_the_largest_weights_carried_the_move():
    for _, key, spread, move, equal, _ in CASES:
        got = P.concentration_sentence(key, spread, move, "SPY", "RSP", equal)
        assert "carried more of the move" not in got and "spread across members" not in got


def test_the_equal_weight_leg_is_the_labs_own_figure_never_the_index_move_plus_the_spread():
    got = P.concentration_sentence("large_weights_led", -0.73, -0.47, "SPY", "RSP", -1.21)
    assert got.count("%") == 2 and "0.47%" in got and "1.21%" in got and "1.20%" not in got
    bare = P.concentration_sentence("large_weights_led", -0.73, -0.47, "SPY", "RSP")      # the leg is absent
    assert "1.20" not in bare and "1.21" not in bare and "trailed it by 0.73 pp" in bare
    assert bare.count("%") == 1 and "did better than the typical member" in bare


@pytest.mark.parametrize("move,way", [(0.10, "rose"), (0.0999, "was flat"), (-0.0999, "was flat"), (-0.10, "fell")])
def test_the_direction_band_is_the_edge_of_the_cap_weight_leg(move, way):
    got = P.concentration_sentence("equal_weight_led", 0.30, move, "SPY", "RSP", move + 0.30)
    assert got.startswith(f"SPY {way}")


@pytest.mark.parametrize("spread,key,needle", [(-0.25, "large_weights_led", "so the index understates the decline"),
                                               (-0.2499, "in_line", "within 0.25 pp of each other"),
                                               (0.2499, "in_line", "within 0.25 pp of each other"),
                                               (0.25, "equal_weight_led", "so the index overstates the decline")])
def test_the_concentration_edge_decides_the_line(spread, key, needle):
    assert P.concentration(spread)["key"] == key
    assert needle in P.concentration_sentence(key, spread, -0.47, "SPY", "RSP", -0.47 + spread)


def test_without_the_index_move_the_line_makes_no_claim_about_direction():
    got = P.concentration_sentence("large_weights_led", -0.73, None, "SPY", "RSP")
    assert got == ("The cap-weight fund (SPY) was ahead of the equal-weight fund (RSP) by 0.73 pp; the Lab's SPY move "
                   "itself is not measured.")
    assert "fell" not in got and "rose" not in got
    assert "not measured" in P.concentration_sentence("not_measured", None, -0.47, "SPY", "RSP")


# --- the served lines, 2026-12-10 and 2026-12-09 ----------------------------------------------------------------

SERVED_1210 = (
    "The two indexes read differently: the S&P 500 shows a broad decline; the Nasdaq-100 shows a flat index that "
    "hides weak breadth.")
CONCENTRATION_1210 = (
    DECLINE_LESS + " QQQ was flat (+0.09%) while the equal-weight fund (QEW) fell 0.82%: the largest weights did "
    "better than the typical member, so the flat index hides weaker members.")
SERVED_1209 = "The two indexes agree: both show a broad advance."
CONCENTRATION_1209 = (
    "SPY rose 0.34% while the equal-weight fund (RSP) rose 0.61%: the largest weights rose less than the typical "
    "member, so the index understates the advance. QQQ rose 0.57% and the equal-weight fund (QEW) rose 0.75%: "
    "within 0.25 pp of each other.")


def test_the_served_lines_on_the_shape_of_2026_12_10_and_2026_12_09():
    v = P.section(mutate(shape_1210), packet())
    assert (v["sentence"], v["concentration_sentence"]) == (SERVED_1210, CONCENTRATION_1210)
    v = P.section(mutate(shape_1209), packet())
    assert (v["sentence"], v["concentration_sentence"]) == (SERVED_1209, CONCENTRATION_1209)


@pytest.mark.parametrize("session,joint,concentration", [("2026-12-10", SERVED_1210, CONCENTRATION_1210),
                                                         ("2026-12-09", SERVED_1209, CONCENTRATION_1209)])
def test_the_served_lines_on_the_retained_digest(session, joint, concentration):
    path = RETAINED / f"{session}-OPEN30.json"
    if not path.exists():
        pytest.skip("the retained digests live in the campaign scratch directory")
    digest, reason = P.read(path)
    v = P.section(digest, packet(target=f"{session}T15:01:42+00:00", date=session), reason=reason)
    assert v["status"] == "measured"
    assert (v["sentence"], v["concentration_sentence"]) == (joint, concentration)


# --- 2. one joint read line --------------------------------------------------------------------------------------

def _joint(spx_move, spx_adv, ndx_move, ndx_adv):
    def shape(d):
        d["index_moves"]["SPX"]["pct"], d["index_moves"]["NDX"]["pct"] = spx_move, ndx_move
        d["breadth"]["SPX"]["adv_pct"], d["breadth"]["NDX"]["adv_pct"] = spx_adv, ndx_adv
    return P.section(mutate(shape), packet())["sentence"]


def test_the_joint_line_says_agree_or_read_differently_and_names_what_the_index_move_hides():
    assert _joint(0.5, 70, 0.4, 65) == "The two indexes agree: both show a broad advance."
    assert _joint(-0.5, 20, -0.3, 30) == "The two indexes agree: both show a broad decline."
    assert _joint(0.0, 70, 0.05, 80) == "The two indexes agree: both show a flat index that hides strong breadth."
    assert _joint(0.5, 30, -0.5, 70) == (
        "The two indexes read differently: the S&P 500 shows a rising index that hides weak breadth; the Nasdaq-100 "
        "shows a falling index that hides strong breadth.")
    assert "an advance without clear breadth" in _joint(0.5, 50, 0.5, 70)


def test_the_joint_line_does_not_repeat_the_figures_labels():
    v = P.section(mutate(shape_1210), packet())
    assert "members rising" not in v["sentence"] and "Lab SPY" not in v["sentence"]
    assert v["sentence"].count(".") == 1


def test_one_index_measured_leaves_no_joint_line():
    def shape(d):
        d["breadth"]["NDX"]["n"] = 80          # under 90% coverage: that index alone is not measured
    v = P.section(mutate(shape), packet())
    assert v["status"] == "partial" and v["sentence"] == ""
    assert 'class="partic-read"' not in render(v)


def test_without_an_index_move_the_joint_line_states_both_without_a_verdict_comparison():
    def shape(d):
        d["index_moves"]["SPX"]["pct"] = None
    v = P.section(mutate(shape), packet())
    assert "no index move to set that against" in v["sentence"] and "agree" not in v["sentence"]


def render(view):
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    template = env.from_string('{% include "_amon_participation.html.j2" %}')
    return template.render(participation_view=view, site_root="../..", library={})


# --- 3. the dated reference for a carried edition ----------------------------------------------------------------

def test_a_later_edition_of_the_same_session_gets_the_dated_reference():
    v = P.carried_reference(mutate(shape_1210), later(), ORIGIN)
    assert v["kind"] == "carried_reference" and v["route"] == "2026-12-08-open-30m" and v["status"] == "measured"
    assert [i["text"] for i in v["indexes"]] == [
        "S&P 500: 9.8% of members rising · Lab SPY \N{MINUS SIGN}0.47% · Broad decline",
        "Nasdaq-100: 23.0% of members rising · Lab QQQ +0.09% · Flat index, weak breadth underneath"]
    assert v["clock"].startswith("10:00 AM ET (") and v["clock"].endswith(" Vancouver time)")
    assert "not a current one" in v["note"] and v["clock"] in v["note"]
    assert P.section(mutate(shape_1210), later()) is None            # the full section stays OPEN_30M only
    assert P.section(mutate(shape_1210), packet())["kind"] == "section"


def test_every_later_checkpoint_gets_it_and_no_other_does():
    for checkpoint, target in (("HOURLY_1100", "2026-12-08T16:00:00+00:00"),
                               ("HOURLY_1500", "2026-12-08T20:00:00+00:00"),
                               ("CLOSE_1M", "2026-12-08T21:01:00+00:00")):
        assert P.carried_reference(GOOD, later(checkpoint, target), ORIGIN) is not None
    assert P.carried_reference(GOOD, packet(), ORIGIN) is None                      # the origin edition itself
    assert P.carried_reference(GOOD, later("PREMARKET", "2026-12-08T13:00:00+00:00"), ORIGIN) is None
    assert P.carried_reference(GOOD, later("OPEN_1M", "2026-12-08T14:31:00+00:00"), ORIGIN) is None  # before the origin
    assert P.carried_reference(GOOD, later("NOT_A_CHECKPOINT"), ORIGIN) is None


def test_the_wrong_session_is_none():
    assert P.carried_reference(GOOD, later(date="2026-12-09", target="2026-12-09T16:00:00+00:00"), ORIGIN) is None
    other = dict(ORIGIN, target_time="2026-12-07T15:01:00+00:00")
    assert P.carried_reference(GOOD, later(), other) is None                   # the origin is another session's
    assert P.carried_reference(mutate(lambda d: d.update(session_date="2026-12-07")), later(), ORIGIN) is None


def test_a_component_that_postdates_the_analysis_is_refused_through_a_later_edition():
    d = mutate(lambda d: at_all(d, "2026-12-08T10:15:00-05:00"))
    edition = later("HOURLY_1100", "2026-12-08T15:30:00+00:00")
    # judged by the later edition's own time the digest would be admitted ...
    own = P.block(d, "2026-12-08", timestamp(edition["run"]["target_time"]), brief_checkpoint="OPEN_30M")
    assert own["status"] == "measured"
    # ... but the reference is judged at the OPEN_30M instant, where 10:15 is future
    assert P.carried_reference(d, edition, ORIGIN) is None
    one = mutate(lambda d: (d["spreads"]["IWM-SPY"].update(as_of="2026-12-08T10:15:00-05:00"),
                            d.update(as_of_newest="2026-12-08T10:15:00-05:00")))
    assert P.carried_reference(one, later(), ORIGIN) is None


def test_a_stale_digest_is_judged_at_the_origin_too():
    d = mutate(lambda d: at_all(d, "2026-12-08T09:35:00-05:00"))
    assert P.carried_reference(d, later(), ORIGIN) is None


@pytest.mark.parametrize("origin", [dict(ORIGIN, checkpoint="PREMARKET"), dict(ORIGIN, checkpoint="HOURLY_1100"),
                                    dict(ORIGIN, checkpoint=None), {}, None, "OPEN_30M",
                                    dict(ORIGIN, target_time="not a time")])
def test_an_origin_that_is_not_open_30m_is_none(origin):
    assert P.carried_reference(GOOD, later(), origin) is None


def test_a_missing_or_unmeasured_digest_says_nothing():
    assert P.carried_reference(None, later(), ORIGIN, reason="no digest") is None      # also a data-only edition
    assert P.carried_reference({"schema": "x"}, later(), ORIGIN) is None
    assert P.carried_reference(mutate(lambda d: d["source"].update(producer="other")), later(), ORIGIN) is None
    assert P.carried_reference(mutate(lambda d: d.update(checkpoint="MIDDAY")), later(), ORIGIN) is None


def test_one_unmeasured_index_leaves_the_other_line():
    def shape(d):
        d["breadth"]["NDX"]["n"] = 80
    v = P.carried_reference(mutate(shape), later(), ORIGIN)
    assert [i["key"] for i in v["indexes"]] == ["SPX"]


def test_the_carried_block_is_short_dated_and_links_to_the_origin_edition():
    html = render(P.carried_reference(mutate(shape_1210), later(), ORIGIN))
    assert 'id="participation-reference"' in html and "Participation at the open" in html
    assert html.count("<li>") == 2 and "not a current one" in html and "10:00 AM ET" in html
    assert 'href="../../editions/2026-12-08-open-30m/index.html"' in html and "opening structure edition" in html
    for absent in ("partic-track", "partic-fig", "<details", "<script", "http", "partic-read"):
        assert absent not in html


def test_the_section_template_is_unchanged_for_the_section_view():
    html = render(P.section(mutate(shape_1210), packet()))
    assert 'id="participation"' in html and "participation-reference" not in html and "<details" in html
