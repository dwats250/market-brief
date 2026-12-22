"""MI-CONVERGENCE-05 WP2 round 3: the capture-time gate and the fetch limitation, plausibility ranges, the reading
surface's refusal of /1, the equal-weight fund's own move, and the concentration line for every sign combination."""

import copy
import importlib.util
import json
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

from market_brief import participation as P
from market_brief.evidence import ROOT, timestamp

GOOD = json.loads(json.loads((ROOT / "conformance/mi-participation-digest-2/vectors.json").read_text(
    encoding="utf-8"))["produce"][0]["expect"]["digest"])
V1 = json.loads(json.loads((ROOT / "conformance/mi-participation-digest-1/vectors.json").read_text(
    encoding="utf-8"))["read"][0]["digest"])
ORIGIN = dict(checkpoint="OPEN_30M", target_time="2026-12-08T15:01:00+00:00", run_id="run-open30")
RETAINED = Path.home() / "mi-convergence-05/work/wp2/digests"


def packet(checkpoint="OPEN_30M", target="2026-12-08T15:01:00+00:00", date="2026-12-08"):
    return dict(run=dict(checkpoint=checkpoint, target_time=target, session=dict(date=date)), observations=[],
                derived=[])


def later(checkpoint="HOURLY_1100", target="2026-12-08T16:00:00+00:00"):
    return packet(checkpoint, target)


def mutate(fn, base=GOOD):
    d = copy.deepcopy(base)
    fn(d)
    return d


def at_all(d, stamp):
    for group in ("spreads", "index_moves", "breadth"):
        for item in d[group].values():
            item["as_of"] = stamp
    d["as_of_oldest"] = d["as_of_newest"] = stamp


def render(view):
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    template = env.from_string('{% include "_amon_participation.html.j2" %}')
    return template.render(participation_view=view, site_root="../..", library={})


# --- 1. the capture time ------------------------------------------------------------------------------------------

def test_a_capture_that_began_after_the_checkpoint_refuses_the_whole_digest():
    d = mutate(lambda d: d["source"].update(captured_at="2026-12-08T15:01:30+00:00"))      # 30 s after 15:01:00
    v = P.section(d, packet())
    assert v["status"] == "not_measured" and v["codes"] == ["E_CAPTURED_AFTER_CHECKPOINT"]
    assert "began its capture after this edition's checkpoint" in v["reason"] and v["indexes"] == []
    assert P.carried_reference(d, later(), ORIGIN) is None


def test_the_capture_gate_is_inclusive_at_the_checkpoint_instant():
    exactly = mutate(lambda d: d["source"].update(captured_at="2026-12-08T15:01:00+00:00"))
    assert P.section(exactly, packet())["status"] == "measured"
    over = mutate(lambda d: d["source"].update(captured_at="2026-12-08T15:01:00.000001+00:00"))
    assert P.section(over, packet())["codes"] == ["E_CAPTURED_AFTER_CHECKPOINT"]


def test_a_later_edition_cannot_admit_a_capture_that_postdates_the_analysis():
    d = mutate(lambda d: (at_all(d, "2026-12-08T10:15:00-05:00"),
                          d["source"].update(captured_at="2026-12-08T15:16:00+00:00")))
    edition = later("HOURLY_1100", "2026-12-08T15:30:00+00:00")
    assert P.block(d, "2026-12-08", timestamp(edition["run"]["target_time"]),
                   brief_checkpoint="OPEN_30M")["status"] == "measured"      # by the later edition's own clock
    assert P.carried_reference(d, edition, ORIGIN) is None                   # at the origin instant it is future
    only_capture = mutate(lambda d: d["source"].update(captured_at="2026-12-08T15:20:00+00:00"))
    assert P.carried_reference(only_capture, later(), ORIGIN) is None
    assert P.carried_reference(GOOD, later(), ORIGIN) is not None


@pytest.mark.parametrize("captured", ["missing", None, "", "2026-12-08 10:00:00", "2026-12-08T10:00:00", 5])
def test_a_digest_that_cannot_say_when_it_was_captured_is_refused_for_the_page(captured):
    def drop(d):
        d["source"].pop("captured_at") if captured == "missing" else d["source"].update(captured_at=captured)
    v = P.section(mutate(drop), packet())
    assert v["status"] == "not_measured" and v["codes"] == ["E_CAPTURED_AT"]
    assert "does not say when its capture began" in v["reason"]
    assert P.carried_reference(mutate(drop), later(), ORIGIN) is None


def test_an_admitted_digest_states_the_fetch_limitation_and_the_capture_time():
    v = P.section(GOOD, packet())
    [limit] = v["reader_limitations"]
    assert limit["code"] == "FETCH_END_NOT_RECORDED" and limit["seconds_before_checkpoint"] == 58.5
    assert limit["captured_at"].startswith("2026-12-08T15:00:01.512040")
    assert v["limitations"][0] == limit["text"]
    assert "58 seconds before the checkpoint, not when each price was read" in limit["text"]
    assert "capture began 10:00:01 AM ET" in v["source_line"]
    html = render(v)
    assert "not when each price was read" in html and html.index("<details") < html.index("not when each price")
    ref = P.carried_reference(GOOD, later(), ORIGIN)
    assert ref["reader_limitations"] == [limit] and "Its capture began 10:00:01 AM ET" in ref["note"]


def test_the_limitation_is_stated_however_early_the_capture_began_and_no_margin_is_assumed():
    early = mutate(lambda d: d["source"].update(captured_at="2026-12-08T14:50:00+00:00"))
    [limit] = P.section(early, packet())["reader_limitations"]
    assert limit["seconds_before_checkpoint"] == 660.0 and "11 minutes before the checkpoint" in limit["text"]
    near = mutate(lambda d: d["source"].update(captured_at="2026-12-08T15:00:59+00:00"))
    assert P.section(near, packet())["status"] == "measured"      # no invented margin: admitted, and says so
    assert "1 second before" in P.section(near, packet())["limitations"][0]


# --- 3. plausibility ranges ----------------------------------------------------------------------------------------

def _component(view, key):
    return next(i for i in view["indexes"] if i["key"] == key)


@pytest.mark.parametrize("name,change,component", [
    ("share above 100", lambda d: d["breadth"]["SPX"].update(adv_pct=150.0), "breadth:SPX"),
    ("share below 0", lambda d: d["breadth"]["SPX"].update(adv_pct=-5.0), "breadth:SPX"),
    ("tails above the quoted members", lambda d: d["breadth"]["SPX"].update(up_1pct=400, down_1pct=293),
     "breadth:SPX"),
    ("a tail count above the members", lambda d: d["breadth"]["NDX"].update(up_1pct=101), "breadth:NDX"),
    ("a negative tail", lambda d: d["breadth"]["NDX"].update(down_1pct=-1), "breadth:NDX"),
    ("600 members for the S&P 500", lambda d: d["breadth"]["SPX"].update(n=590, of=600), "breadth:SPX"),
    ("a member median beyond 25", lambda d: d["breadth"]["NDX"].update(median_pct=-26.0), "breadth:NDX"),
    ("a member mean beyond 25", lambda d: d["breadth"]["NDX"].update(eqw_mean_pct=26.0), "breadth:NDX"),
    ("SPY +45%", lambda d: d["index_moves"]["SPX"].update(pct=45.0), "index_moves:SPX"),
    ("QQQ -30%", lambda d: d["index_moves"]["NDX"].update(pct=-30.0), "index_moves:NDX"),
    ("a spread beyond 25 pp", lambda d: d["spreads"]["IWM-SPY"].update(pp=26.0), "spreads:IWM-SPY"),
    ("an equal-weight leg beyond 25", lambda d: d["index_moves"]["SPX"]["equal_weight"].update(pct=40.0),
     "index_moves:SPX"),
])
def test_an_implausible_figure_is_not_measured_on_its_own_with_its_reason(name, change, component):
    d = mutate(change)
    refused, missing = P.assess(d, "2026-12-08", timestamp("2026-12-08T15:01:00+00:00"), "OPEN_30M")
    assert refused == [] and list(missing) == [component] and missing[component] == ["E_RANGE"]
    v = P.section(d, packet())
    assert "outside any plausible range" in v["not_measured_note"] if v["status"] != "not_measured" else True
    if component.startswith("breadth:"):
        ix = _component(v, component.split(":")[1])
        assert ix["status"] == "not_measured" and "plausible range" in ix["reason"] and "adv_pct" not in ix
        assert "left:100" not in render(v) and "left:0.00%" not in render(v)      # nothing is clamped onto the scale
    if component.startswith("index_moves:"):
        assert _component(v, component.split(":")[1])["move"] is None


def test_the_edges_of_every_range_are_measured_and_one_past_is_not():
    ok = [lambda d: d["breadth"]["NDX"].update(adv_pct=100.0), lambda d: d["breadth"]["NDX"].update(adv_pct=0.0),
          lambda d: d["breadth"]["SPX"].update(n=480, of=528), lambda d: d["breadth"]["SPX"].update(n=450, of=478),
          lambda d: d["breadth"]["NDX"].update(n=100, of=106), lambda d: d["index_moves"]["SPX"].update(pct=25.0),
          lambda d: d["index_moves"]["SPX"].update(pct=-25.0), lambda d: d["breadth"]["NDX"].update(up_1pct=50,
                                                                                               down_1pct=50)]
    bad = [lambda d: d["breadth"]["SPX"].update(n=481, of=529), lambda d: d["breadth"]["SPX"].update(n=450, of=477),
           lambda d: d["breadth"]["NDX"].update(n=100, of=107), lambda d: d["index_moves"]["SPX"].update(pct=25.01),
           lambda d: d["breadth"]["NDX"].update(up_1pct=51, down_1pct=50), lambda d: d["breadth"]["NDX"].update(
               adv_pct=100.01)]
    at = timestamp("2026-12-08T15:01:00+00:00")
    for fn in ok:
        assert P.assess(mutate(fn), "2026-12-08", at, "OPEN_30M") == ([], {}), fn
    for fn in bad:
        assert len(P.assess(mutate(fn), "2026-12-08", at, "OPEN_30M")[1]) == 1, fn


def test_the_v1_gate_has_the_same_ranges():
    at = datetime.fromisoformat(V1["as_of"]) + timedelta(minutes=1)
    assert P.problems(V1, V1["session_date"], at) == []
    cases = [(lambda d: d["breadth"]["SPX"].update(adv_pct=150.0), "E_RANGE:SPX"),
             (lambda d: d["breadth"]["SPX"].update(adv_pct=-5.0), "E_RANGE:SPX"),
             (lambda d: d["breadth"]["NDX"].update(up_1pct=d["breadth"]["NDX"]["n"] + 1), "E_RANGE:NDX"),
             (lambda d: d["breadth"]["SPX"].update(of=600, n=590), "E_RANGE:SPX"),
             (lambda d: d["spreads_pp"].update({"IWM-SPY": 26.0}), "E_RANGE:spreads")]
    for change, code in cases:
        assert code in P.problems(mutate(change, V1), V1["session_date"], at), code


# --- 4. /1 on the reading surface ---------------------------------------------------------------------------------

def test_a_v1_digest_is_not_measured_for_the_views_and_still_read_by_the_attach_path():
    at = datetime.fromisoformat(V1["as_of"]) + timedelta(minutes=1)
    target = at.isoformat()
    pk = packet(target=target, date=V1["session_date"])
    v = P.section(V1, pk)
    assert v["status"] == "not_measured" and v["codes"] == ["E_NO_COMPONENT_TIMES"]
    assert v["reason"] == "The digest does not carry a time per component."
    assert P.carried_reference(V1, packet("HOURLY_1100", (at + timedelta(hours=1)).isoformat(), V1["session_date"]),
                               dict(ORIGIN, target_time=target)) is None
    assert P.block(V1, V1["session_date"], at)["status"] == "measured"      # the frozen attach path is unchanged


def test_no_retained_digest_the_preview_uses_is_v1():
    if not RETAINED.exists():
        pytest.skip("the retained digests live in the campaign scratch directory")
    assert {json.loads(p.read_text())["schema"] for p in RETAINED.glob("*-OPEN30.json")} == {P.SCHEMA2}


# --- 5. the equal-weight fund's own move -------------------------------------------------------------------------

def _eq(spx=None, ndx=None, **move):
    def shape(d):
        if spx is not None:
            d["index_moves"]["SPX"]["equal_weight"] = spx
        if ndx is not None:
            d["index_moves"]["NDX"]["equal_weight"] = ndx
    return mutate(shape)


def test_the_sentence_uses_the_labs_equal_weight_move_and_the_disclosure_lists_it():
    v = P.section(GOOD, packet())      # SPY +0.25, RSP -0.10, spread -0.35
    spx = v["indexes"][0]["concentration"]
    assert spx["equal_move_pct"] == -0.1 and "(RSP) fell 0.10%" in spx["text"]
    assert {"label": "Lab RSP move", "display": "\N{MINUS SIGN}0.10%"}.items() <= next(
        x for x in v["values"] if x["label"] == "Lab RSP move").items()


def test_without_the_equal_weight_move_the_leg_is_not_printed_as_an_exact_figure():
    d = mutate(lambda d: [item.pop("equal_weight") for item in d["index_moves"].values()])
    v = P.section(d, packet())
    assert v["status"] == "measured"
    text = v["indexes"][0]["concentration"]["text"]
    assert text == ("SPY rose 0.25% and the equal-weight fund (RSP) trailed it by 0.35 pp: the largest weights did "
                    "better than the typical member, so the index overstates the advance.")
    assert not any(x["label"].startswith("Lab RSP") for x in v["values"])


@pytest.mark.parametrize("leg", [dict(symbol="RSP", pct=0.5), dict(symbol="QEW", pct=-0.1)])
def test_a_leg_that_disagrees_with_the_spread_or_names_another_fund_is_not_used(leg):
    v = P.section(_eq(spx=leg), packet())
    assert v["status"] == "measured"
    assert "equal-weight fund (RSP) trailed it by 0.35 pp" in v["indexes"][0]["concentration"]["text"]


@pytest.mark.parametrize("leg", [dict(symbol="RSP"), dict(pct=-0.1), dict(symbol="RSP", pct="x"), "RSP"])
def test_a_malformed_leg_makes_that_index_move_not_measured_and_nothing_is_derived(leg):
    d = _eq(spx=leg)
    assert P.assess(d, "2026-12-08", timestamp("2026-12-08T15:01:00+00:00"), "OPEN_30M")[1] == {
        "index_moves:SPX": ["E_NUMBER"]}
    text = P.section(d, packet())["indexes"][0]["concentration"]["text"]
    assert "move itself is not measured" in text and "fell" not in text


def test_a_leg_within_rounding_of_the_spread_is_used():
    d = _eq(spx=dict(symbol="RSP", pct=-0.11))        # 0.25 + -0.35 = -0.10; -0.11 is one rounding step away
    assert "(RSP) fell 0.11%" in P.section(d, packet())["indexes"][0]["concentration"]["text"]
    d = _eq(spx=dict(symbol="RSP", pct=-0.13))        # three steps away: more than rounding explains
    assert "trailed it by 0.35 pp" in P.section(d, packet())["indexes"][0]["concentration"]["text"]


# --- 2. every sign combination of (cap move, equal-weight move) --------------------------------------------------

LEVELS = [-1.0, -0.10, -0.0999, 0.0, 0.0999, 0.10, 1.0]


def _line(cap_move, equal_move):
    spread = round(equal_move - cap_move, 2)
    key = P.concentration(spread)["key"]
    return key, P.concentration_sentence(key, spread, cap_move, "SPY", "RSP", equal_move)


@pytest.mark.parametrize("cap_move", LEVELS)
@pytest.mark.parametrize("equal_move", LEVELS)
def test_every_sign_combination_of_the_two_legs_says_only_what_the_figures_show(cap_move, equal_move):
    key, got = _line(cap_move, equal_move)
    cap_way, equal_way = P.direction(cap_move), P.direction(equal_move)
    assert got.startswith("SPY ") and "the equal-weight fund (RSP) " in got
    assert "carried more of the move" not in got
    if key == "in_line":
        assert got.endswith(": within 0.25 pp of each other.") and "typical member" not in got
        return
    ahead = key == "large_weights_led"
    if cap_way == "flat":
        assert "so the flat index hides " + ("weaker" if ahead else "stronger") + " members." in got
    elif equal_way == "flat":
        assert "the typical member did not move with the index" in got
    elif cap_way != equal_way:
        assert "the two moved in opposite directions, so the index move does not show the typical member's " \
               "direction." in got
        assert "fell less" not in got and "rose less" not in got and "fell more" not in got and "rose more" not in got
    else:
        verb = "fell" if cap_way == "down" else "rose"
        assert f"the largest weights {verb} {'less' if (ahead == (cap_way == 'down')) else 'more'} than the typical " \
               "member" in got
        assert ("understates" in got) == (ahead == (cap_way == "down"))


def test_the_served_opposite_direction_sentences_say_so_with_both_legs():
    assert _line(-0.92, 0.54)[1] == (
        "SPY fell 0.92% while the equal-weight fund (RSP) rose 0.54%: the two moved in opposite directions, so the "
        "index move does not show the typical member's direction.")
    assert _line(0.33, -0.23)[1] == (
        "SPY rose 0.33% while the equal-weight fund (RSP) fell 0.23%: the two moved in opposite directions, so the "
        "index move does not show the typical member's direction.")
    assert _line(-2.04, 0.01)[1] == (
        "SPY fell 2.04% while the equal-weight fund (RSP) was flat (+0.01%): the typical member did not move with "
        "the index, so the index move does not show how the typical member fared.")
    assert _line(0.50, 0.05)[1] == (
        "SPY rose 0.50% while the equal-weight fund (RSP) was flat (+0.05%): the typical member did not move with "
        "the index, so the index move does not show how the typical member fared.")


# --- the served lines on the real sessions -----------------------------------------------------------------------

# adv% SPX, NDX; median SPX, NDX; SPY move, RSP move, RSP/SPY spread; QQQ move, QEW move, QEW/QQQ spread; joint; text
REAL = {
    "2026-12-04": ((65.9, 43.0), (0.74, -0.27), (-0.92, 0.54, 1.46), (-2.04, 0.01, 2.05),
                   "The two indexes read differently: the S&P 500 shows a falling index that hides strong breadth; "
                   "the Nasdaq-100 shows a decline without clear breadth.",
                   "SPY fell 0.92% while the equal-weight fund (RSP) rose 0.54%: the two moved in opposite "
                   "directions, so the index move does not show the typical member's direction. QQQ fell 2.04% "
                   "while the equal-weight fund (QEW) was flat (+0.01%): the typical member did not move with the "
                   "index, so the index move does not show how the typical member fared."),
    "2026-12-02": ((78.7, 51.5), (0.85, 0.12), (0.13, 0.81, 0.69), (-0.49, 0.42, 0.92),
                   "The two indexes read differently: the S&P 500 shows a broad advance; the Nasdaq-100 shows a "
                   "decline without clear breadth.",
                   "SPY rose 0.13% while the equal-weight fund (RSP) rose 0.81%: the largest weights rose less than "
                   "the typical member, so the index understates the advance. QQQ fell 0.49% while the equal-weight "
                   "fund (QEW) rose 0.42%: the two moved in opposite directions, so the index move does not show "
                   "the typical member's direction."),
    "2026-11-30": ((37.7, 46.5), (-0.35, -0.36), (0.33, -0.23, -0.56), (0.55, 0.53, -0.03),
                   "The two indexes read differently: the S&P 500 shows a rising index that hides weak breadth; the "
                   "Nasdaq-100 shows an advance without clear breadth.",
                   "SPY rose 0.33% while the equal-weight fund (RSP) fell 0.23%: the two moved in opposite "
                   "directions, so the index move does not show the typical member's direction. QQQ rose 0.55% and "
                   "the equal-weight fund (QEW) rose 0.53%: within 0.25 pp of each other."),
    "2026-12-08": ((35.7, 49.0), (-0.43, -0.01), (0.28, -0.14, -0.41), (0.60, 0.36, -0.24),
                   "The two indexes read differently: the S&P 500 shows a rising index that hides weak breadth; the "
                   "Nasdaq-100 shows an advance without clear breadth.",
                   "SPY rose 0.28% while the equal-weight fund (RSP) fell 0.14%: the two moved in opposite "
                   "directions, so the index move does not show the typical member's direction. QQQ rose 0.60% and "
                   "the equal-weight fund (QEW) rose 0.36%: within 0.25 pp of each other."),
    "2026-12-10": ((9.8, 23.0), (-1.18, -1.16), (-0.47, -1.21, -0.73), (0.09, -0.82, -0.91),
                   "The two indexes read differently: the S&P 500 shows a broad decline; the Nasdaq-100 shows a flat "
                   "index that hides weak breadth.",
                   "SPY fell 0.47% while the equal-weight fund (RSP) fell 1.21%: the largest weights fell less than "
                   "the typical member, so the index understates the decline. QQQ was flat (+0.09%) while the "
                   "equal-weight fund (QEW) fell 0.82%: the largest weights did better than the typical member, so "
                   "the flat index hides weaker members."),
    "2026-12-09": ((73.3, 75.0), (0.49, 0.66), (0.34, 0.61, 0.26), (0.57, 0.75, 0.18),
                   "The two indexes agree: both show a broad advance.",
                   "SPY rose 0.34% while the equal-weight fund (RSP) rose 0.61%: the largest weights rose less than "
                   "the typical member, so the index understates the advance. QQQ rose 0.57% and the equal-weight "
                   "fund (QEW) rose 0.75%: within 0.25 pp of each other."),
}


def _real_shape(session):
    (adv_s, adv_n), (med_s, med_n), (spy, rsp, gap_s), (qqq, qew, gap_n), _, _ = REAL[session]

    def shape(d):
        d["breadth"]["SPX"].update(adv_pct=adv_s, median_pct=med_s)
        d["breadth"]["NDX"].update(adv_pct=adv_n, median_pct=med_n)
        d["breadth"]["SPX"]["eqw_mean_pct"] = rsp   # rule /2 reads RSP against its members
        d["index_moves"]["SPX"].update(pct=spy, equal_weight=dict(symbol="RSP", pct=rsp))
        d["index_moves"]["NDX"].update(pct=qqq, equal_weight=dict(symbol="QEW", pct=qew))
        d["spreads"]["RSP/SPY"]["pp"], d["spreads"]["QEW/QQQ"]["pp"] = gap_s, gap_n
    return mutate(shape)


@pytest.mark.parametrize("session", sorted(REAL))
def test_the_served_lines_for_the_real_sessions_on_their_figures(session):
    v = P.section(_real_shape(session), packet())
    assert v["status"] == "measured"
    assert (v["sentence"], v["concentration_sentence"]) == REAL[session][4:]


@pytest.mark.parametrize("session", sorted(REAL))
def test_the_served_lines_for_the_real_sessions_on_the_retained_digests(session):
    path = RETAINED / f"{session}-OPEN30.json"
    if not path.exists():
        pytest.skip("the retained digests live in the campaign scratch directory")
    digest, reason = P.read(path)
    target = json.loads((RETAINED.parent / "open30-replay.json").read_text())
    when = next(r["brief_target_time"] for r in target["rows"] if r["session"] == session)
    v = P.section(digest, packet(target=when, date=session), reason=reason)
    assert v["status"] == "measured"
    assert (v["sentence"], v["concentration_sentence"]) == REAL[session][4:]
    assert P.carried_reference(digest, packet("CLOSE_1M", f"{session}T21:01:00+00:00", session),
                               dict(ORIGIN, target_time=when)) is not None


# --- the replay's selection --------------------------------------------------------------------------------------

def _replay():
    spec = importlib.util.spec_from_file_location("replay_open30", ROOT / "tools/participation/replay_open30.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_selection_never_picks_a_variant_captured_after_the_checkpoint_when_another_is_admitted():
    replay = _replay()
    archive = (dict(variant="github-lab:archive:1", admitted=False, reasons=["E_CAPTURED_AFTER_CHECKPOINT"]), {"d": 1})
    laptop = (dict(variant="laptop-fallback", admitted=True, reasons=[]), {"d": 2})
    main = (dict(variant="github-lab:main", admitted=False, reasons=["E_AS_OF_AFTER_CHECKPOINT"]), {"d": 3})
    assert replay.pick([main, archive, laptop])[0]["variant"] == "laptop-fallback"
    assert replay.pick([archive, laptop])[0]["variant"] == "laptop-fallback"
    assert replay.pick([main, archive])[0]["variant"] == "github-lab:main"      # none admitted: the first produced


# --- the exact-value rows stay inside a 390 px screen ---------------------------------------------------------------

def _rule(css, selector):
    match = re.search(re.escape(selector) + r"\{([^}]*)\}", css)
    assert match, selector
    return {k.strip(): v.strip() for k, v in (d.split(":", 1) for d in match.group(1).split(";") if d.strip())}


def test_the_exact_value_rows_let_the_label_wrap_and_the_value_keep_its_width():
    """The shared `.x-rows` grid sizes its first column to its content (`max-content`), so a long label with its clock
    pushed the page past 390 px with the disclosure open. Measured in a real 390 px layout by
    tools/participation/measure_width.cjs; this guards the rule that fixes it, which needs no browser."""
    css = (ROOT / "templates/_amon_brief_participation.css").read_text(encoding="utf-8")
    assert _rule(css, ".participation .x-rows div")["grid-template-columns"] == "minmax(0,1fr) auto"
    assert _rule(css, ".participation .x-rows dt")["min-width"] == "0"
    assert _rule(css, ".participation .x-rows dt")["overflow-wrap"] == "anywhere"
    assert _rule(css, ".participation .x-rows dd")["white-space"] == "nowrap"
    shared = (ROOT / "templates/_amon_brief.css").read_text(encoding="utf-8")
    assert "max-content" in shared          # the shared rule is not edited here; the override is scoped to the section
    assert "max-content" not in css
