"""MI-CONVERGENCE-05 WP3b round 3: fixes from the final review (judged label from one set, cutoff on every stored
assessment, delayed on both prints, new-since truth, no repeated verdicts, an unambiguous later print)."""

import copy

import pytest

from market_brief import analysis_depth as ad
from tests.test_mi_conv_05_wp3b_depth import assess, edition, obs, state, two_clocks, watch
from tests.test_mi_conv_05_wp3b_round2 import (
    gold_pair,
    macro,
    real_editions,
    real_view,
)

GOLD = "GLD-intraday"


@pytest.fixture(scope="module")
def real():
    found = real_editions()
    if not found:
        pytest.skip("campaign run archives not present")
    return found


# --- 1: the judged count and the label come from the same set ---


def with_prior(a, b, c, watches, relationships=None):
    relationships = relationships or {}
    run = c["packet"]["run"]["run_id"]
    c["interpretation"]["prior_state"] = dict(
        status="available", watches=[dict(id=w, lifecycle="active", hypothesis=w, horizon={}) for w in watches]
    )
    ws = [
        watch(
            w,
            "2026-12-08T14:00:00+00:00",
            "2026-12-09T21:00:00+00:00",
            assessments=[assess(s, run, "2026-12-09T15:02:00+00:00")],
        )
        for w, s in watches.items()
    ]
    rels = [
        dict(
            id=r,
            first_observed_at="2026-12-08T14:00:00+00:00",
            statement=r,
            assessments=[assess(s, run, "2026-12-09T15:02:00+00:00")],
        )
        for r, s in relationships.items()
    ]
    c["state"] = state(watches=ws, relationships=rels)


def test_a_relationship_verdict_never_colours_the_watch_label():
    a, b, c = two_clocks()
    with_prior(a, b, c, {"wa": "weakened", "wb": "unresolved", "wc": "unresolved"}, {"r1": "strengthened"})
    prior = ad.view(c, [b, a])["read"]["prior"]
    assert prior["label"] == "weakened"  # not "mixed": the strengthened verdict is a relationship's
    assert [(w["word"], w["n"]) for w in prior["watch_words"]] == [("weakened", 1)]
    assert [(w["word"], w["n"]) for w in prior["relationship_words"]] == [("strengthened", 1)]
    html = macro("depth_read", ad.view(c, [b, a]))
    assert "1 of 3 earlier watches judged: 1 weakened; 2 not judged." in html
    assert "1 relationship judged: 1 strengthened." in html and "mixed" not in html and "held" not in html


def test_the_count_and_the_words_agree_when_the_state_lacks_the_verdicts_but_the_analysis_stored_them():
    a, b, c = two_clocks()
    with_prior(a, b, c, {"wa": "strengthened", "wb": "weakened", "wc": "unresolved"})
    c["state"] = state()  # a carried edition's state often lacks the retired watches' verdicts
    c["interpretation"]["narrative"]["watch_updates"] = [
        dict(carried_id="wa", assessment="strengthened", evidence_ids=[], reason="x"),
        dict(carried_id="wb", assessment="weakened", evidence_ids=[], reason="y"),
    ]
    prior = ad.view(c, [b, a])["read"]["prior"]
    assert (prior["watches_judged"], prior["watches_total"], prior["label"]) == (2, 3, "mixed")
    assert [(w["word"], w["n"]) for w in prior["watch_words"]] == [("strengthened", 1), ("weakened", 1)]


def test_real_2026_12_03_and_12_07_pages_say_what_their_watches_were_judged(real):
    for day, cp, words, judged in (
        ("2026-12-03", "OPEN_1M", [("strengthened", 1), ("weakened", 1)], 2),
        ("2026-12-02", "OPEN_1M", [("strengthened", 1), ("weakened", 1)], 2),
        ("2026-12-03", "CLOSE_1M", [("weakened", 1)], 1),
        ("2026-12-07", "CLOSE_1M", [("weakened", 1)], 1),
    ):
        prior = real_view(real, day, cp)["read"]["prior"]
        assert [(w["word"], w["n"]) for w in prior["watch_words"]] == words and prior["watches_judged"] == judged
        assert [(w["word"], w["n"]) for w in prior["relationship_words"]] == [("strengthened", 1)]
        assert prior["label"] == ("mixed" if len(words) == 2 else "weakened")  # from the watches only, never "held"


def test_sweep_label_and_count_agree_on_every_admitted_edition(real):
    checked = 0
    for index, e in enumerate(real):
        view = ad.view(e, list(reversed(real[:index])))
        record = e.get("interpretation")
        if not view or not view["read"] or not view["read"]["prior"]:
            continue
        prior = view["read"]["prior"]
        ids = [w["id"] for w in (record["prior_state"].get("watches") or [])]
        stated = {}
        for u in record["narrative"].get("watch_updates", []):
            if u.get("assessment") in ad.VERDICTS and u["carried_id"] in ids:
                stated[u["carried_id"]] = u["assessment"]
        for w in (e.get("state") or {}).get("assessment", {}).get("watches", []) + (e.get("state") or {}).get(
            "assessment", {}
        ).get("retired", []):
            for x in w["assessments"]:
                if (
                    x.get("origin") == "analyst"
                    and x["run_id"] == record["origin"]["run_id"]
                    and x["status"] in ad.VERDICTS
                    and w["id"] in ids
                ):
                    stated.setdefault(w["id"], x["status"])
        assert prior["watches_judged"] == len(stated) == sum(w["n"] for w in prior["watch_words"]), e["packet"]["run"]
        assert prior["watches_total"] == len(ids) and prior["watches_judged"] + prior["watches_not_judged"] == len(ids)
        assert (
            prior["label"]
            == ad.status_from_verdicts([dict(assessment=v, evaluability=None) for v in stated.values()])["label"]
        )
        checked += 1
    assert checked > 20


# --- 2: a stored assessment dated after the cutoff never reaches the page ---


def test_a_later_dated_assessment_is_not_listed_in_carried_across_sessions():
    a = edition("PREMARKET", "2026-12-09T14:02:00+00:00", [obs("SPY-intraday", -0.2, "2026-12-09T14:01:30Z")])
    rel = dict(
        id="rel-1",
        first_observed_at="2026-12-07T14:02:00+00:00",
        statement="Tech leads.",
        assessments=[
            assess("new", "r", "2026-12-07T14:02:00+00:00"),
            assess("reversed", "later", "2030-01-01T00:00:00+00:00", reason="FUTURE"),
        ],
    )
    w = watch(
        "w1",
        "2026-12-08T14:02:00+00:00",
        "2026-12-09T21:00:00+00:00",
        assessments=[
            assess("new", "r", "2026-12-08T14:02:00+00:00"),
            assess("weakened", "later", "2030-01-01T00:00:00+00:00", reason="FUTURE"),
        ],
    )
    a["state"] = state(watches=[w], relationships=[rel])
    block = ad.view(a, [])["sessions"]
    assert all(row["assessments"] == [] for row in block["carried"])
    import json

    assert "FUTURE" not in json.dumps(ad.view(a, []), ensure_ascii=False)


# --- 3: delayed is marked on whichever print was delayed ---


def delayed_pair():
    a = edition(
        "PREMARKET", "2026-12-09T14:02:00+00:00", [obs("SPY-intraday", -2.0, "2026-12-09T14:01:00Z", status="DELAYED")]
    )
    b = edition("OPEN_30M", "2026-12-09T15:02:00+00:00", [obs("SPY-intraday", -3.5, "2026-12-09T15:01:00Z")])
    return a, b


def test_a_delayed_earlier_print_is_marked_in_the_windows():
    a, b = delayed_pair()
    row = ad.view(b, [a])["changed"]["windows"][0]["rows"][0]
    assert row["before"]["delayed"] is True and row["after"]["delayed"] is False
    html = macro("depth_changed", ad.view(b, [a]))
    assert "7:01 AM · delayed" in html


def test_a_delayed_earlier_print_is_marked_in_watch_prints_and_earlier_calls():
    a, later = gold_pair()
    a["packet"]["observations"][0]["status"] = "DELAYED"
    entry = ad.view(later, [a])["watch_prints"]["entries"][0]
    assert entry["prints"][0]["before"]["delayed"] is True
    html = macro("depth_watch_prints", ad.view(later, [a]), "Gold stays weak.")
    assert "−2.00% at 7:01 AM, delayed → −4.00% at 1:31 PM" in html


# --- 4: new since the preceding edition means published after its cutoff ---


def test_a_context_item_published_before_the_preceding_cutoff_is_not_new_since_it():
    a, b, c = two_clocks()
    b["packet"]["context_items"] = []
    c["packet"]["context_items"] = [
        dict(id="o", title="Old", source_id="fed", published_at="2026-12-09T14:00:00+00:00"),  # before b's 14:32 cutoff
        dict(id="n", title="New", source_id="fed", published_at="2026-12-09T14:45:00+00:00"),
    ]
    block = ad.view(c, [b, a])["scheduled"]
    assert [x["title"] for x in block["new_context"]] == ["New"]
    assert [x["title"] for x in block["first_collected"]] == ["Old"]


def test_the_heading_names_the_day_when_the_preceding_edition_was_a_session_earlier():
    prior = edition(
        "CLOSE_1M",
        "2026-12-08T21:02:00+00:00",
        [obs("SPY-intraday", 0.5, "2026-12-08T20:59:00Z")],
        session="2026-12-08",
    )
    now = edition("PREMARKET", "2026-12-09T14:02:00+00:00", [obs("SPY-intraday", -0.2, "2026-12-09T14:01:30Z")])
    now["packet"]["context_items"] = [
        dict(id="n", title="Fresh", source_id="fed", published_at="2026-12-09T13:00:00+00:00")
    ]
    view = ad.view(now, [prior])
    assert view["scheduled"]["since_day"] == "Tue, Dec 8"
    assert "since the Tue, Dec 8, " in macro("depth_read", view)
    same = ad.view(two_clocks()[2], list(reversed(two_clocks()[:2])))
    assert (same["scheduled"] or {"since_day": ""})["since_day"] == ""


# --- 5: verdicts the page already prints are not repeated; no doubled period ---


def test_the_origin_runs_verdicts_are_not_repeated_on_a_carried_page():
    a, b, c = two_clocks()
    origin = c["packet"]["run"]["run_id"]
    carried = edition(
        "HOURLY_1100",
        "2026-12-09T16:02:00+00:00",
        [obs("SPY-intraday", 0.45, "2026-12-09T16:01:30Z")],
        interpretation=c["interpretation"],
    )
    carried["state"] = state(
        watches=[
            watch(
                "w1",
                "2026-12-09T14:02:00+00:00",
                "2026-12-09T21:00:00+00:00",
                assessments=[assess("weakened", origin, "2026-12-09T15:02:00+00:00", reason="Slipped.")],
            )
        ]
    )
    view = ad.view(carried, [c, b, a])
    assert view["rival"]["against"] == []
    other = copy.deepcopy(carried)
    other["state"]["assessment"]["watches"][0]["assessments"][0]["run_id"] = "some-other-run"
    assert len(ad.view(other, [c, b, a])["rival"]["against"]) == 1  # a verdict the page does not print stays


def test_no_doubled_period_when_the_text_already_ends_with_one():
    view = dict(
        read=None,
        scheduled=None,
        rival=dict(
            against=[
                dict(
                    kind="watch",
                    text="Spreads out of tech.",
                    assessment="weakened",
                    reason="Broadened.",
                    assessed_at=dict(short="8:02 AM"),
                )
            ]
        ),
    )
    html = macro("depth_read", view)
    assert "Spreads out of tech. Broadened." in html and ".." not in html


# --- 6: the watch line says which later print it shows; duplicates name the measure ---


def test_the_watch_line_uses_the_last_edition_inside_the_horizon_when_there_is_one():
    a, later = gold_pair(ends="2026-12-09T20:00:00+00:00")  # `later` is at 20:32, after the horizon
    inside = edition("HOURLY_1400", "2026-12-09T19:32:00+00:00", [obs(GOLD, -3.0, "2026-12-09T19:31:00Z", topic="GLD")])
    entry = ad.view(later, [inside, a])["watch_prints"]["entries"][0]
    assert entry["later"] == "inside" and entry["prints"][0]["after"]["display"] == "−3.00%"  # not the later −4.00%
    assert "the last edition inside its horizon" in macro(
        "depth_watch_prints", ad.view(later, [inside, a]), "Gold stays weak."
    )
    alone = ad.view(later, [a])["watch_prints"]["entries"][0]  # no retained edition inside the horizon
    assert alone["later"] == "after" and alone["prints"][0]["after"]["display"] == "−4.00%"
    assert "the latest print, after its horizon ended" in macro(
        "depth_watch_prints", ad.view(later, [a]), "Gold stays weak."
    )


def test_an_instrument_that_moves_twice_names_its_measure():
    rows = [
        dict(topic="QQQ", measure="premarket return"),
        dict(topic="QQQ", measure="20-session return"),
        dict(topic="SPY", measure="premarket return"),
    ]
    labelled = ad._label_duplicates(rows)
    assert [r["label"] for r in labelled] == ["QQQ (premarket return)", "QQQ (20-session return)", "SPY"]


# --- 7: the change note wraps inside its column ---


def test_the_stylesheet_lets_the_change_note_wrap_and_stays_scoped_to_its_own_blocks():
    import re
    from pathlib import Path

    css = (Path(__file__).resolve().parents[1] / "templates/_amon_brief_depth.css").read_text()
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    assert re.search(r"\.depth-window \.tn-row \.step small\{[^}]*white-space:normal", css)
    assert re.search(r"\.depth-window \.tn-row \.step\{[^}]*min-width:0", css)
    selectors = [s.strip() for block in re.findall(r"(?:^|\})\s*([^{}@]+)\{", css) for s in block.split(",")]
    assert selectors and all(s.startswith(".depth") for s in selectors)  # never a shared rule such as .tn-row alone
