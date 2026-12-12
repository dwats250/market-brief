"""MI-CONVERGENCE-05 WP3b round 2: the view adds only what the page does not already say."""

import copy
import importlib.util
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

from market_brief import analysis_depth as ad
from tests.test_mi_conv_05_wp3b_depth import (
    CANARY,
    assess,
    dump,
    edition,
    narrative,
    obs,
    packet,
    record,
    render_macro,
    state,
    two_clocks,
    watch,
)

ROOT = Path(__file__).resolve().parents[1]
GOLD = "GLD-intraday"


def macro(name, *args):
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    names = ", ".join(f"a{i}" for i in range(len(args)))
    return env.from_string("{% from '_amon_depth.html.j2' import " + name + " %}{{ " + name + f"({names}) }}}}").render(
        **{f"a{i}": v for i, v in enumerate(args)}
    )


def six(values, at):
    return [obs(f"S{i}-intraday", v, at) for i, v in enumerate(values)]


# --- 1a: rows only for material changes, capped ---------------------------------------------------------------------


def test_material_rows_are_capped_and_the_rest_is_one_line():
    a = edition("PREMARKET", "2026-12-09T14:02:00+00:00", six([0.0] * 6, "2026-12-09T14:01:00Z"))
    b = edition(
        "OPEN_1M",
        "2026-12-09T14:32:00+00:00",
        six([1.2] * 6, "2026-12-09T14:31:00Z"),
        interpretation=a["interpretation"],
    )
    c = edition("OPEN_30M", "2026-12-09T15:02:00+00:00", six([2.5, 2.6, 2.7, 2.8, 2.9, 3.0], "2026-12-09T15:01:00Z"))
    window = ad.view(c, [b, a])["changed"]["windows"][0]
    assert [r["id"] for r in window["rows"]] == ["S5-intraday", "S4-intraday", "S3-intraday"]  # largest first
    assert len(window["more"]) == 3 and window["statement"].startswith("Material: 6 of 6 compared")
    # a carried edition's window against the analysis shows at most four
    d = edition(
        "HOURLY_1100",
        "2026-12-09T16:02:00+00:00",
        six([4.5] * 6, "2026-12-09T16:01:00Z"),
        interpretation=c["interpretation"],
    )
    e = edition(
        "HOURLY_1200",
        "2026-12-09T17:02:00+00:00",
        six([5.5, 5.6, 5.7, 5.8, 5.9, 6.0], "2026-12-09T17:01:00Z"),
        interpretation=c["interpretation"],
    )
    windows = ad.view(e, [d, c, b, a])["changed"]["windows"]
    assert [w["kind"] for w in windows] == ["preceding", "analysis"]
    assert len(windows[1]["rows"]) == 4 and len(windows[1]["more"]) == 2


def test_a_quiet_window_has_no_rows_and_names_its_largest_routine_moves():
    a, b, c = two_clocks()
    c["packet"]["observations"][0]["value"] = -0.05
    c["interpretation"] = record(c["packet"], narrative(["SPY-intraday", "XLE-intraday"]))
    window = ad.view(c, [b, a])["changed"]["windows"][0]
    assert window["rows"] == [] and window["statement"] == "Nothing cited moved past its test."
    html = macro("depth_changed", ad.view(c, [b, a]))
    assert "tn-row" not in html and "Largest routine moves" in html and "Nothing cited moved past its test." in html
    assert html.count("depth-basis") == 1  # the one-sentence basis; the full rule lives in the disclosure


# --- 1b: the close edition's relabelled data is not lost coverage ----------------------------------------------------


def test_a_relabelled_data_status_is_not_lost_coverage_but_a_missing_cited_print_is():
    a, b, c = two_clocks()
    a["state"] = state(data_status="INTRADAY_OBSERVATIONS")
    c["state"] = state(data_status="PROVISIONAL_NEAR_CLOSE")  # the close edition's label; its prints are all there
    window = ad.view(c, [b, a])["changed"]["windows"][0]
    assert not any("coverage lost" in n for n in window["material_items"])
    gone = edition("HOURLY_1100", "2026-12-09T16:02:00+00:00", [obs("XLE-intraday", 0.1, "2026-12-09T16:01:30Z")])
    gone["interpretation"] = record(gone["packet"], narrative(["SPY-intraday", "XLE-intraday"]))
    lost = ad.view(gone, [c, b, a])["changed"]["windows"][0]
    assert any(n.startswith("coverage lost: no print now of SPY") for n in lost["material_items"])


def real_editions():
    for folder in ("inputs-preview", "inputs"):
        path = Path.home() / "mi-convergence-05/work" / folder
        if path.exists():
            spec = importlib.util.spec_from_file_location("depth_replay_r2", ROOT / "tools/depth/replay.py")
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module.desk_editions(path)
    return None


@pytest.fixture(scope="module")
def real():
    found = real_editions()
    if not found:
        pytest.skip("campaign run archives not present")
    return found


def real_view(real, day, checkpoint):
    index = next(
        i
        for i, e in enumerate(real)
        if e["packet"]["run"]["session"]["date"] == day and e["packet"]["run"]["checkpoint"] == checkpoint
    )
    return ad.view(real[index], list(reversed(real[:index])))


def test_real_2026_12_10_close_does_not_claim_coverage_was_lost(real):
    view = real_view(real, "2026-12-10", "CLOSE_1M")
    first = view["changed"]["windows"][0]
    assert not any("coverage lost" in n for n in first["material_items"])
    assert first["statement"] == "Nothing cited moved past its test."
    assert len(view["changed"]["windows"][1]["rows"]) <= 4


def test_real_2026_12_10_close_gives_each_expired_watch_its_cited_prints(real):
    view = real_view(real, "2026-12-10", "CLOSE_1M")
    entries = {e["raw"]: e for e in view["watch_prints"]["entries"]}
    gold = entries["Gold stays weak through the session after reversing yesterday's gain."]
    assert [(p["before"]["display"], p["after"]["display"]) for p in gold["prints"]] == [("−2.34%", "−3.95%")]
    assert (
        gold["later"] == "inside" and gold["prints"][0]["after"]["when"] == "1:01 PM"
    )  # last edition inside the horizon
    assert gold["prints"][0]["before"]["when"] == "8:01 AM" and not gold["prints"][0]["before"]["delayed"]


# --- 2: what the page does not already say ---------------------------------------------------------------------------


def judged_edition(unjudged=True):
    a, b, c = two_clocks()
    run = c["packet"]["run"]["run_id"]
    c["interpretation"]["prior_state"] = dict(
        status="available",
        watches=[dict(id=i, lifecycle="active", hypothesis=i, horizon={}) for i in ("wa", "wb", "wc")],
    )
    ws = [
        watch(
            "wa",
            "2026-12-08T14:00:00+00:00",
            "2026-12-09T21:00:00+00:00",
            assessments=[assess("strengthened", run, "2026-12-09T15:02:00+00:00")],
        ),
        watch(
            "wb",
            "2026-12-08T14:00:00+00:00",
            "2026-12-09T21:00:00+00:00",
            assessments=[assess("strengthened", run, "2026-12-09T15:02:00+00:00")],
        ),
        watch(
            "wc",
            "2026-12-08T14:00:00+00:00",
            "2026-12-09T21:00:00+00:00",
            assessments=[assess("unresolved", run, "2026-12-09T15:02:00+00:00")],
        ),
    ]
    c["state"] = state(watches=ws)
    return a, b, c


def test_the_standing_read_line_says_how_many_calls_were_judged_never_a_bare_label():
    a, b, c = judged_edition()
    prior = ad.view(c, [b, a])["read"]["prior"]
    assert (prior["watches_total"], prior["watches_judged"], prior["watches_not_judged"], prior["label"]) == (
        3,
        2,
        1,
        "held",
    )
    html = macro("depth_read", ad.view(c, [b, a]))
    assert "2 of 3 earlier watches judged: 2 strengthened; 1 not judged." in html


def test_the_read_block_prints_nothing_the_page_already_says():
    a, b, c = two_clocks()
    view = ad.view(c, [b, a])  # has alternatives, a take and watches; none is repeated
    assert view["rival"]["alternatives"] and view["invalidation"]["take"]
    assert macro("depth_read", view).strip() == ""


def test_stored_counter_verdicts_and_new_releases_show_under_honest_labels_once():
    a, b, c = two_clocks()
    c["state"] = state(
        relationships=[
            dict(
                id="rel-1",
                first_observed_at="2026-12-08T14:02:00+00:00",
                statement="Tech leads.",
                assessments=[
                    assess("new", "r", "2026-12-08T14:02:00+00:00"),
                    assess("weakened", "r", "2026-12-09T14:02:00+00:00", reason="Broadened."),
                ],
            )
        ]
    )
    event = dict(
        id="e",
        title="CPI",
        status="RELEASED",
        scheduled_at="2026-12-09T14:50:00+00:00",
        published_at="2026-12-09T14:50:00+00:00",
        source_id="bls",
    )
    due = dict(
        id="d", title="Due and silent", status="SCHEDULED", scheduled_at="2026-12-09T14:55:00+00:00", source_id="bls"
    )
    c["packet"]["events"] = [event, due]
    html = macro("depth_read", ad.view(c, [b, a]))
    assert "Earlier calls the analyst weakened or reversed" in html and "Broadened." in html
    assert "CPI released" in html and "Due and silent" not in html  # a due-but-silent event is already in Events
    assert html.count("not observed") == 1 and "Could also be" not in html and "What would change this read" not in html
    held = macro("depth_held", ad.view(c, [b, a]))
    assert "not observed" not in held  # printed with the Released block, so not again in the disclosure
    a2, b2, c2 = two_clocks()
    quiet = ad.view(c2, [b2, a2])
    assert "not observed" in macro(
        "depth_held", quiet
    )  # nothing released: the sentence appears once, in the disclosure
    assert "How it is compared" in macro("depth_held", quiet) and "Rows are shown for material changes only" in macro(
        "depth_held", quiet
    )


def test_a_verdict_this_edition_stored_is_not_repeated_as_a_counter_verdict():
    a, b, c = two_clocks()
    run = c["packet"]["run"]["run_id"]
    c["state"] = state(
        watches=[
            watch(
                "w1",
                "2026-12-09T14:02:00+00:00",
                "2026-12-09T21:00:00+00:00",
                assessments=[assess("weakened", run, "2026-12-09T15:02:00+00:00")],
            )
        ]
    )
    view = ad.view(c, [b, a])
    assert view["rival"]["against"] == [] and view["changed"]["windows"][0]["verdict_changes"]


def test_closing_text_placeholders_resolve_against_the_analysis_that_wrote_them():
    a8 = edition(
        "OPEN_30M",
        "2026-12-08T15:02:00+00:00",
        [obs("SPY-intraday", 0.5, "2026-12-08T15:01:00Z")],
        session="2026-12-08",
    )
    handoff = dict(
        session=dict(date="2026-12-08", next_session="2026-12-09"),
        assessment=dict(
            closing_character=dict(
                text="SPY {{SPY-intraday}} at the open.",
                label="MIXED",
                provisional=True,
                interpreted_at=a8["packet"]["run"]["target_time"],
                checkpoint="OPEN_30M",
            ),
            watches=[],
            relationships=[],
        ),
    )
    close8 = edition(
        "CLOSE_1M",
        "2026-12-08T21:02:00+00:00",
        [obs("SPY-intraday", 0.9, "2026-12-08T20:59:00Z")],
        session="2026-12-08",
        interpretation=a8["interpretation"],
        handoff=handoff,
    )
    a9 = edition("PREMARKET", "2026-12-09T14:02:00+00:00", [obs("SPY-intraday", -0.2, "2026-12-09T14:01:30Z")])
    text = ad.view(a9, [close8, a8])["sessions"]["inherited"]["closing"]["text"]
    assert text == "SPY +0.50% at the open."  # the analysis's print, not the close's +0.90% or today's −0.20%
    other = copy.deepcopy(close8)
    other["interpretation"] = None  # no retained interpretation made at the recorded clock: nothing is filled in
    assert ad.view(a9, [other])["sessions"]["inherited"]["closing"]["text"] == "SPY — at the open."


# --- 3: cited prints for a watch the page leaves without a verdict ---


def gold_pair(verdict=None, ends="2026-12-09T20:00:00+00:00"):
    a = edition("PREMARKET", "2026-12-09T14:02:00+00:00", [obs(GOLD, -2.0, "2026-12-09T14:01:00Z", topic="GLD")])
    rec = a["interpretation"]
    rec["narrative"]["watches"] = [
        dict(
            condition="Gold stays weak.",
            confirmation="Lower.",
            contradiction="Higher.",
            evidence_ids=[GOLD],
            horizon="SESSION",
        )
    ]
    rec["horizons"] = [dict(declared="SESSION", expires_at=ends, phrase="Into the close")]
    later = edition(
        "HOURLY_1500",
        "2026-12-09T20:32:00+00:00",
        [obs(GOLD, -4.0, "2026-12-09T20:31:00Z", topic="GLD")],
        interpretation=rec,
    )
    item = watch(
        "w1",
        "2026-12-09T14:02:00+00:00",
        ends,
        lifecycle="expired",
        question="Gold stays weak.",
        assessments=[assess("new", a["packet"]["run"]["run_id"], "2026-12-09T14:02:00+00:00")],
    )
    item["evidence_refs"], item["origin_run_id"] = [GOLD], a["packet"]["run"]["run_id"]
    if verdict:
        item["assessments"].append(assess(verdict, "later", "2026-12-09T20:00:00+00:00"))
    later["state"] = state(retired=[item])
    return a, later


def test_an_expired_watch_without_a_verdict_gets_its_cited_prints_and_no_judgement():
    a, later = gold_pair()
    entry = ad.view(later, [a])["watch_prints"]["entries"][0]
    assert entry["raw"] == "Gold stays weak." and entry["index"] == 0 and entry["judged"] is False
    (p,) = entry["prints"]
    assert (p["before"]["display"], p["before"]["when"], p["after"]["display"], p["delta"]) == (
        "−2.00%",
        "7:01 AM",
        "−4.00%",
        "−2.00 pp",
    )
    assert "criteria are prose" in ad.view(later, [a])["watch_prints"]["note"]
    html = macro("depth_watch_prints", ad.view(later, [a]), "Gold stays weak.")
    assert (
        "−2.00% at 7:01 AM → −4.00% at 1:31 PM" in html
        and "Not judged: the criteria are prose." in html
        and html.count("<p") == 1
    )
    assert macro("depth_watch_prints", ad.view(later, [a]), "Another watch.").strip() == ""


def test_no_prints_for_a_watch_that_has_a_verdict_or_a_live_horizon_or_no_data():
    a, judged = gold_pair(verdict="weakened")
    assert ad.view(judged, [a])["watch_prints"] is None
    a, live = gold_pair(ends="2026-12-09T21:00:00+00:00")
    assert ad.view(live, [a])["watch_prints"] is None  # 20:32 is inside a horizon that ends at 21:00
    a, bare = gold_pair()
    bare["packet"]["observations"] = []  # this edition has no print of it: nothing is filled in
    assert ad.view(bare, [a])["watch_prints"] is None


def test_prints_never_come_from_an_edition_after_the_cutoff():
    a, later = gold_pair()
    future = edition(
        "CLOSE_1M",
        "2026-12-09T21:02:00+00:00",
        [obs(GOLD, 9.99, "2026-12-09T21:01:00Z", topic="GLD")],
        events=[
            dict(
                id="x",
                title=CANARY,
                status="RELEASED",
                scheduled_at="2026-12-09T20:40:00+00:00",
                published_at="2026-12-09T20:40:00+00:00",
                source_id="bls",
            )
        ],
    )
    future["interpretation"]["narrative"]["take"]["text"] = CANARY
    clean = ad.view(later, [a])
    dirty = ad.view(later, [future, a, later])
    assert dirty["earlier_dropped"] == 2 and clean["earlier_dropped"] == 0
    assert dump({k: v for k, v in dirty.items() if k != "earlier_dropped"}) == dump(
        {k: v for k, v in clean.items() if k != "earlier_dropped"}
    )
    assert CANARY not in dump(dirty) and "9.99" not in dump(dirty)
    # a stored assessment dated after the cutoff is not a verdict the page may use
    a2, held = gold_pair()
    held["state"]["assessment"]["retired"][0]["assessments"].append(
        assess("strengthened", "x", "2026-12-09T22:00:00+00:00")
    )
    assert ad.view(held, [a2])["watch_prints"] is not None


def test_prints_for_a_watch_that_ended_in_an_earlier_edition_ride_with_its_earlier_calls_row():
    a, b, c = two_clocks()
    item = watch(
        "wr",
        "2026-12-09T14:02:00+00:00",
        "2026-12-09T14:50:00+00:00",
        lifecycle="expired",
        question="SPY recovers.",
        assessments=[assess("new", a["packet"]["run"]["run_id"], "2026-12-09T14:02:00+00:00")],
    )
    item["evidence_refs"], item["origin_run_id"] = ["SPY-intraday", "XLE-intraday"], a["packet"]["run"]["run_id"]
    c["state"] = state(retired=[item])
    (row,) = ad.view(c, [b, a])["earlier_calls"]["rows"]
    # set at the 14:02 edition, against the last edition inside its horizon (14:32), not the later one
    assert [(p["topic"], p["before"]["display"], p["after"]["display"]) for p in row["prints"]] == [
        ("SPY", "−0.20%", "−0.10%"),
        ("Energy · XLE", "+0.10%", "+0.10%"),
    ]
    assert "last edition inside its horizon: SPY −0.20% at 7:01 AM → −0.10% at 7:31 AM" in macro(
        "depth_held", ad.view(c, [b, a])
    )
    # a watch that has its own line on the page is not listed again
    c["interpretation"] = copy.deepcopy(a["interpretation"])  # c now carries a's analysis
    c["interpretation"]["narrative"]["watches"] = [
        dict(
            condition="SPY recovers.",
            confirmation="x",
            contradiction="y",
            evidence_ids=["SPY-intraday"],
            horizon="SESSION",
        )
    ]
    c["interpretation"]["horizons"] = [dict(declared="SESSION", expires_at="2026-12-09T14:50:00+00:00", phrase="Soon")]
    view = ad.view(c, [b, a])
    assert view["watch_prints"]["entries"][0]["raw"] == "SPY recovers." and view["earlier_calls"]["rows"] == []


def test_determinism_and_flag_off_zero_bytes():
    a, later = gold_pair()
    assert dump(ad.view(later, [a])) == dump(ad.view(later, [a]))
    for name in ("depth_changed", "depth_read", "depth_held"):
        assert macro(name, None) == ""
    assert macro("depth_watch_prints", None, "Gold stays weak.") == ""
    assert render_macro("depth_read", None) == "" and packet is not None and copy is not None
