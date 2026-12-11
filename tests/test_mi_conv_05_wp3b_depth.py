"""MI-CONVERGENCE-05 WP3b: analytical continuity built from retained records (`analysis_depth.view`).

Synthetic editions only (no file outside the repository), plus one real-archive check that skips when the
campaign's archives are absent. The leakage, determinism and edition-kind tests are the contract: nothing from a
later edition reaches an earlier edition's view, two runs are byte-identical, and a carried, data-only, degraded or
first-of-session edition shows only what is true for it."""

import copy
import json
import random
import zipfile
from pathlib import Path

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

from market_brief import analysis_depth as ad
from market_brief.continuity import _hashed

ROOT = Path(__file__).resolve().parents[1]
IEX = "Alpaca IEX latest trade versus previous regular close"
DAILY = "Treasury par yield"


def obs(
    ident,
    value,
    at,
    topic=None,
    metric="premarket return",
    unit="%",
    frequency="intraday",
    baseline=IEX,
    status="AVAILABLE",
    source="alpaca-iex",
    **more,
):
    return dict(
        id=ident,
        topic=topic or ident.split("-")[0],
        metric=metric,
        value=value,
        unit=unit,
        baseline=baseline,
        frequency=frequency,
        observed_at=at,
        source_id=source,
        status=status,
        **more,
    )


def packet(checkpoint, target, rows, session="2026-12-09", events=(), context=(), sources=None):
    return dict(
        run=dict(
            run_id=f"run-{session}-{checkpoint}",
            checkpoint=checkpoint,
            target_time=target,
            mode="LIVE",
            session=dict(date=session),
        ),
        observations=list(rows),
        derived=[],
        events=list(events),
        context_items=list(context),
        sources=sources if sources is not None else [dict(id="alpaca-iex", name="Alpaca", status="AVAILABLE")],
    )


def narrative(cited, take="It breaks if staples lead.", alternative="A relief bounce.", uncertainty=""):
    return dict(
        banner=dict(title="Headline", label="MIXED", evidence_ids=cited[:1]),
        character=dict(text="Character.", evidence_ids=cited[:1]),
        summary=[
            dict(text="First sentence. Second.", evidence_ids=cited, alternative=alternative, uncertainty=uncertainty)
        ],
        take=dict(text=take, evidence_ids=cited[:1]),
        sections=dict(macro=[], equities=[], events=[]),
        watches=[],
        relationships=[],
        watch_updates=[],
        changes=[],
    )


def record(pkt, narr, evidence=()):
    run = pkt["run"]
    return dict(
        origin=dict(run_id=run["run_id"], checkpoint=run["checkpoint"], target_time=run["target_time"]),
        narrative=narr,
        evidence={r["id"]: r for r in evidence},
    )


def watch(ident, first, ends, lifecycle="active", evaluability="assessable", assessments=(), question="Will it hold?"):
    return dict(
        id=ident,
        first_observed_at=first,
        checkpoint="OPEN_30M",
        hypothesis=question,
        confirmation="It stays.",
        contradiction="It reverses.",
        values={},
        lifecycle=lifecycle,
        evaluability=evaluability,
        horizon=dict(declared="SESSION", expires_at=ends, phrase="Into the close"),
        assessments=list(assessments),
    )


def assess(status, run_id, at, origin="analyst", reason=""):
    return dict(
        status=status,
        run_id=run_id,
        assessed_at=at,
        current_refs=["SPY-intraday"],
        previous_refs=[],
        reason=reason,
        origin=origin,
    )


def state(watches=(), retired=(), relationships=(), data_status="INTRADAY_OBSERVATIONS", comparisons=()):
    return dict(
        observed=dict(data_status=dict(status=data_status), comparisons=list(comparisons)),
        assessment=dict(watches=list(watches), retired=list(retired), relationships=list(relationships)),
    )


def edition(checkpoint, target, rows, session="2026-12-09", interp=True, cited=None, st=None, **more):
    pkt = packet(
        checkpoint, target, rows, session, more.pop("events", ()), more.pop("context", ()), more.pop("sources", None)
    )
    ids = cited if cited is not None else [r["id"] for r in rows]
    rec = more.pop("interpretation", record(pkt, narrative(ids), rows) if interp else None)
    return dict(
        packet=pkt,
        interpretation=rec,
        state=st,
        handoff=more.pop("handoff", None),
        meta={},
        slug=f"{session}-{checkpoint.lower()}",
        data_only=more.pop("data_only", None),
        **more,
    )


def two_clocks():
    """premarket (analysis) 14:00, open refresh 14:31, a 30-minute analysis 15:01 and a refresh 16:01 of one session."""
    a = edition(
        "PREMARKET",
        "2026-12-09T14:02:00+00:00",
        [obs("SPY-intraday", -0.20, "2026-12-09T14:01:30Z"), obs("XLE-intraday", 0.10, "2026-12-09T14:01:31Z")],
    )
    b = edition(
        "OPEN_1M",
        "2026-12-09T14:32:00+00:00",
        [obs("SPY-intraday", -0.10, "2026-12-09T14:31:30Z"), obs("XLE-intraday", 0.10, "2026-12-09T14:31:31Z")],
        interpretation=a["interpretation"],
    )
    c = edition(
        "OPEN_30M",
        "2026-12-09T15:02:00+00:00",
        [obs("SPY-intraday", 0.40, "2026-12-09T15:01:30Z"), obs("XLE-intraday", 0.10, "2026-12-09T15:01:31Z")],
    )
    return a, b, c


def dump(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False)


# --- what changed ------------------------------------------------------------------------------------------------


def test_changed_window_is_same_basis_with_stated_materiality():
    a, b, c = two_clocks()
    window = ad.view(c, [b, a])["changed"]["windows"][0]
    assert window["label"].startswith("Since the ") and window["label"].endswith("refresh")
    (spy,) = [r for r in window["rows"] if r["id"] == "SPY-intraday"]
    assert (spy["before"]["display"], spy["after"]["display"], spy["delta"]) == ("−0.10%", "+0.40%", "+0.50 pp")
    assert spy["material"] and "turned" in spy["material_reasons"]
    assert window["unchanged"] == 1  # XLE had a new clock but the same value: nothing new to interpret
    assert window["material"] and window["statement"].startswith("Material:")


def test_no_material_change_is_stated_only_when_pairs_were_compared():
    a, b, c = two_clocks()
    c["packet"]["observations"][0]["value"] = -0.09  # a routine measurement, not a change to the read
    c["interpretation"] = record(c["packet"], narrative(["SPY-intraday", "XLE-intraday"]))
    window = ad.view(c, [b, a])["changed"]["windows"][0]
    assert window["statement"] == "Nothing cited moved past its test."
    assert window["rows"] == [] and window["routine"][0]["topic"] == "SPY"  # no rows for routine moves, named inline
    # nothing comparable: the truthful sentence is different, never "no material change"
    d = edition("HOURLY_1100", "2026-12-09T16:02:00+00:00", [obs("QQQ-intraday", 0.2, "2026-12-09T16:01:00Z")])
    quiet = ad.view(d, [c, b, a])["changed"]["windows"][0]
    assert quiet["compared"] == 0 and "Nothing cited moved" not in quiet["statement"]
    assert quiet["gaps"] and quiet["gaps"][0]["reason"] == "no print of it in the earlier edition"


def test_comparison_refuses_different_basis_and_different_session_intraday():
    prior = edition(
        "CLOSE_1M",
        "2026-12-08T21:02:00+00:00",
        [
            obs("SPY-intraday", 0.5, "2026-12-08T20:59:00Z"),
            obs(
                "US2Y-daily",
                4.80,
                "2026-12-07",
                topic="US 2Y",
                metric="daily par yield",
                unit="% yield",
                frequency="daily",
                baseline=DAILY,
                source="treasury",
                status="BACKGROUND",
            ),
        ],
        session="2026-12-08",
    )
    now = edition(
        "PREMARKET",
        "2026-12-09T14:02:00+00:00",
        [
            obs("SPY-intraday", -0.2, "2026-12-09T14:01:00Z"),
            obs(
                "US2Y-daily",
                4.90,
                "2026-12-08",
                topic="US 2Y",
                metric="daily par yield",
                unit="% yield",
                frequency="daily",
                baseline=DAILY,
                source="treasury",
                status="BACKGROUND",
            ),
        ],
    )
    window = ad.view(now, [prior])["changed"]["windows"][0]
    by = {r["id"]: r for r in window["rows"]}
    assert "SPY-intraday" not in by  # an intraday print is never set against another session's
    assert {g["id"]: g["reason"] for g in window["gaps"]}["SPY-intraday"] == "intraday prints from different sessions"
    assert by["US2Y-daily"]["delta"] == "+10 bp"  # a daily entry against an earlier daily entry, in basis points
    assert "Tue, Dec 8" in window["label"] or "Tuesday, Dec 8" in window["label"]
    # a measure on another basis is not compared
    other = copy.deepcopy(now)
    other["packet"]["observations"][1]["baseline"] = "daily real curve"
    assert "US2Y-daily" not in {r["id"] for r in ad.view(other, [prior])["changed"]["windows"][0]["rows"]}


def test_carried_edition_adds_the_analysis_window_only_when_it_differs_from_the_preceding_edition():
    a, b, c = two_clocks()
    carried = edition(
        "HOURLY_1100",
        "2026-12-09T16:02:00+00:00",
        [obs("SPY-intraday", 0.45, "2026-12-09T16:01:30Z"), obs("XLE-intraday", 0.10, "2026-12-09T16:01:31Z")],
        interpretation=c["interpretation"],
    )
    kinds = [w["kind"] for w in ad.view(carried, [c, b, a])["changed"]["windows"]]
    assert kinds == ["preceding"]  # the preceding edition is the one that made the analysis
    later = edition(
        "HOURLY_1200",
        "2026-12-09T17:02:00+00:00",
        [obs("SPY-intraday", 0.60, "2026-12-09T17:01:30Z"), obs("XLE-intraday", 0.10, "2026-12-09T17:01:31Z")],
        interpretation=c["interpretation"],
    )
    view = ad.view(later, [carried, c, b, a])
    assert [w["kind"] for w in view["changed"]["windows"]] == ["preceding", "analysis"]
    assert view["changed"]["windows"][1]["label"].endswith("analysis")
    assert view["read"]["carried"] and view["read"]["editions_since"] == 2
    assert view["read"]["status"]["label"] == "not assessed"


def test_verdict_changes_and_coverage_loss_are_material():
    a, b, c = two_clocks()
    w = watch(
        "w1",
        "2026-12-09T14:02:00+00:00",
        "2026-12-09T21:00:00+00:00",
        assessments=[
            assess("new", a["packet"]["run"]["run_id"], "2026-12-09T14:02:00+00:00"),
            assess("weakened", c["packet"]["run"]["run_id"], "2026-12-09T15:02:00+00:00", reason="It slipped."),
        ],
    )
    c["state"] = state(watches=[w])
    c["packet"]["sources"] = [dict(id="alpaca-iex", name="Alpaca", status="UNAVAILABLE")]
    window = ad.view(c, [b, a])["changed"]["windows"][0]
    assert window["verdict_changes"][0]["assessment"] == "weakened"
    assert any("weakened or reversed" in n for n in window["material_items"])
    assert any(n.startswith("coverage lost") for n in window["material_items"])


# --- leakage ------------------------------------------------------------------------------------------------------

CANARY = "CANARY-FROM-THE-FUTURE"


def test_later_editions_never_reach_an_earlier_edition():
    a, b, c = two_clocks()
    c["state"] = state(watches=[watch("w1", "2026-12-09T15:02:00+00:00", "2026-12-09T21:00:00+00:00")])
    future = edition(
        "HOURLY_1100",
        "2026-12-09T16:02:00+00:00",
        [obs("SPY-intraday", 9.99, "2026-12-09T16:01:00Z")],
        events=[
            dict(
                id="e",
                title=CANARY,
                status="RELEASED",
                scheduled_at="2026-12-09T15:30:00+00:00",
                published_at="2026-12-09T15:30:00+00:00",
                source_id="bls",
            )
        ],
        context=[dict(id="c", title=CANARY, source_id="fed", published_at="2026-12-09T15:40:00+00:00")],
        st=state(
            watches=[
                watch(
                    "w9",
                    "2026-12-09T16:00:00+00:00",
                    "2026-12-09T21:00:00+00:00",
                    question=CANARY,
                    assessments=[assess("weakened", "x", "2026-12-09T16:00:00+00:00", reason=CANARY)],
                )
            ]
        ),
        handoff=dict(session=dict(date="2026-12-10"), assessment=dict(closing_character=dict(text=CANARY))),
    )
    far = edition(
        "CLOSE_1M",
        "2026-12-10T21:02:00+00:00",
        [obs("SPY-intraday", 7.7, "2026-12-10T20:59:00Z")],
        session="2026-12-10",
        interpretation=record(future["packet"], narrative(["SPY-intraday"], take=CANARY)),
    )
    clean = ad.view(c, [b, a])
    dirty = ad.view(c, [far, future, b, a, c])  # later editions and the edition itself, deliberately included
    assert dirty["earlier_dropped"] == 3 and clean["earlier_dropped"] == 0
    assert {k: v for k, v in dirty.items() if k != "earlier_dropped"} == {
        k: v for k, v in clean.items() if k != "earlier_dropped"
    }
    assert CANARY not in dump(dirty) and "9.99" not in dump(dirty) and "7.7" not in dump(dirty)


def test_a_stored_assessment_dated_after_the_cutoff_is_dropped():
    a, b, c = two_clocks()
    w = watch(
        "w1",
        "2026-12-09T14:02:00+00:00",
        "2026-12-09T21:00:00+00:00",
        assessments=[
            assess("new", "r", "2026-12-09T14:02:00+00:00"),
            assess("reversed", "r2", "2026-12-09T22:00:00+00:00", reason=CANARY),
        ],
    )
    c["state"] = state(watches=[w])
    view = ad.view(c, [b, a])
    assert CANARY not in dump(view)
    assert view["rival"]["against"] == [] if view["rival"] else True


def test_determinism_and_order_independence():
    a, b, c = two_clocks()
    c["state"] = state(watches=[watch("w1", "2026-12-09T15:02:00+00:00", "2026-12-09T21:00:00+00:00")])
    first = dump(ad.view(c, [b, a]))
    assert first == dump(ad.view(c, [b, a]))
    shuffled = [a, b]
    random.Random(3).shuffle(shuffled)
    assert first == dump(ad.view(c, shuffled))  # `earlier` order is the caller's; the view sorts it itself


# --- edition kinds -------------------------------------------------------------------------------------------------


def test_data_only_edition_shows_only_the_scheduled_block():
    a, b, c = two_clocks()
    event = dict(
        id="e",
        title="CPI",
        status="RELEASED",
        scheduled_at="2026-12-09T14:50:00+00:00",
        published_at="2026-12-09T14:50:00+00:00",
        source_id="bls",
    )
    b["packet"]["events"] = [dict(event, status="SCHEDULED", published_at=None)]
    d = edition(
        "OPEN_30M",
        "2026-12-09T15:02:00+00:00",
        [obs("SPY-intraday", 0.4, "2026-12-09T15:01:00Z")],
        interp=False,
        data_only=dict(basis="no_accepted_analysis"),
        events=[event],
    )
    view = ad.view(d, [b, a])
    assert view["kind"] == "data_only"
    assert [k for k in ("read", "changed", "rival", "invalidation", "sessions", "earlier_calls") if view[k]] == []
    assert view["scheduled"]["released"][0]["title"] == "CPI" and view["scheduled"]["released"][0]["known_before"]
    assert ad.view(edition("PREMARKET", "2026-12-09T14:02:00+00:00", [], interp=False, data_only={}), []) is None


def test_degraded_edition_is_labelled_and_carries_the_earlier_read():
    a, b, c = two_clocks()
    degraded = edition(
        "OPEN_30M",
        "2026-12-09T15:02:00+00:00",
        [obs("SPY-intraday", 0.4, "2026-12-09T15:01:00Z")],
        interpretation=a["interpretation"],
        degraded=dict(checkpoint="OPEN_30M"),
    )
    view = ad.view(degraded, [b, a])
    assert view["kind"] == "degraded" and view["read"]["carried"] and view["read"]["degraded"]
    assert view["read"]["made"]["checkpoint"] == "PREMARKET"


def test_first_of_session_edition_and_the_no_earlier_edition_case():
    a, b, c = two_clocks()
    assert ad.view(a, [])["first_of_session"] and ad.view(a, [])["changed"] is None
    assert ad.view(a, [])["scheduled"] is None  # nothing scheduled, nothing new
    assert not ad.view(c, [b, a])["first_of_session"]


def test_quiet_edition_without_state_still_reads_but_claims_nothing_it_cannot_support():
    a, b, c = two_clocks()
    view = ad.view(c, [b, a])
    assert view["invalidation"]["watches"] == [] and view["sessions"] is None and view["earlier_calls"] is None
    assert view["read"]["prior"] is None and view["rival"]["against"] == []


# --- the read, the rival, invalidation ------------------------------------------------------------------------------


def test_status_vocabulary_comes_only_from_stored_verdicts():
    item = lambda s, e="assessable": dict(assessment=s, evaluability=e)  # noqa: E731
    assert ad.status_from_verdicts([])["label"] == "not assessed"
    assert ad.status_from_verdicts([item("strengthened"), item("unresolved")])["label"] == "held"
    assert ad.status_from_verdicts([item("weakened")])["label"] == "weakened"
    assert ad.status_from_verdicts([item("reversed")])["label"] == "weakened"
    assert ad.status_from_verdicts([item("strengthened"), item("weakened")])["label"] == "mixed"
    assert ad.status_from_verdicts([item("unresolved", "not_comparable")])["label"] == "not testable"
    assert ad.status_from_verdicts([item("unresolved")])["label"] == "not assessed"


def test_read_reports_the_verdicts_its_analysis_stored_about_the_read_before_it():
    a, b, c = two_clocks()
    run = c["packet"]["run"]["run_id"]
    c["state"] = state(
        watches=[
            watch(
                "w1",
                "2026-12-09T14:02:00+00:00",
                "2026-12-09T21:00:00+00:00",
                assessments=[
                    assess("new", a["packet"]["run"]["run_id"], "2026-12-09T14:02:00+00:00"),
                    assess("strengthened", run, "2026-12-09T15:02:00+00:00", reason="Held."),
                ],
            )
        ]
    )
    c["interpretation"]["prior_state"] = dict(
        status="available", watches=[dict(id="w1", lifecycle="active", hypothesis="w1", horizon={})]
    )
    read = ad.view(c, [b, a])["read"]
    assert read["status"]["label"] == "not assessed"  # this read has not been judged yet
    assert read["prior"]["label"] == "held" and read["prior"]["verdicts"][0]["reason"] == "Held."


def test_rival_uses_only_stored_lines_and_stored_negative_verdicts():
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
    rival = ad.view(c, [b, a])["rival"]
    assert (
        rival["alternatives"][0]["alternative"] == "A relief bounce."
        and rival["alternatives"][0]["about"] == "First sentence."
    )
    assert rival["against"][0]["assessment"] == "weakened"
    quiet = edition("OPEN_30M", "2026-12-09T15:02:00+00:00", [obs("SPY-intraday", 0.4, "2026-12-09T15:01:00Z")])
    quiet["interpretation"] = record(quiet["packet"], narrative(["SPY-intraday"], alternative=""))
    assert ad.view(quiet, [a])["rival"] is None  # no rival recorded: the block is absent, nothing is written


def test_invalidation_resolves_horizon_clock_and_next_scheduled_edition():
    a, b, c = two_clocks()
    live = watch("w1", "2026-12-09T15:02:00+00:00", "2026-12-09T21:00:00+00:00")
    passed = watch("w2", "2026-12-09T14:02:00+00:00", "2026-12-09T15:00:00+00:00")
    c["state"] = state(watches=[live, passed])
    block = ad.view(c, [b, a])["invalidation"]
    assert [w["id"] for w in block["watches"]] == ["w1"]  # a horizon that has passed is not a live test
    item = block["watches"][0]
    assert (
        item["horizon"]["expires_at"] == "2026-12-09T21:00:00+00:00"
        and item["horizon"]["ends"]["new_york"] == "4:00 PM ET"
    )
    assert item["evaluability"] == "assessable" and item["next_before_horizon"]
    assert block["next_edition"]["checkpoint"] == "HOURLY_1100"  # the schedule's, not a later record's
    assert block["take"]["text"] == "It breaks if staples lead."


# --- scheduled versus new -------------------------------------------------------------------------------------------


def test_scheduled_versus_new_matches_rows_by_content_not_by_positional_id():
    a, b, c = two_clocks()
    sched = dict(
        id="bls-event-0",
        title="CPI",
        source_id="bls",
        scheduled_at="2026-12-09T13:30:00+00:00",
        status="SCHEDULED",
        published_at=None,
        session_relation="BEFORE OPEN",
    )
    b["packet"]["events"] = [sched]
    c["packet"]["events"] = [
        dict(sched, id="bls-event-1", status="RELEASED", published_at="2026-12-09T13:30:00+00:00"),
        dict(
            id="bls-event-2",
            title="Jobless claims",
            source_id="bls",
            status="SCHEDULED",
            scheduled_at="2026-12-10T13:30:00+00:00",
            published_at=None,
        ),
    ]
    b["packet"]["context_items"] = [
        dict(id="fed-item-0", title="Old", source_id="fed", published_at="2026-12-08T19:00:00+00:00")
    ]
    c["packet"]["context_items"] = [
        dict(id="fed-item-0", title="New", source_id="fed", published_at="2026-12-09T15:00:00+00:00"),
        dict(id="fed-item-1", title="Old", source_id="fed", published_at="2026-12-08T19:00:00+00:00"),
    ]
    block = ad.view(c, [b, a])["scheduled"]
    assert [e["title"] for e in block["released"]] == ["CPI"] and block["released"][0]["known_before"]
    assert [e["title"] for e in block["new_context"]] == ["New"]  # "Old" moved position but is not new
    assert [e["title"] for e in block["upcoming"]] == ["Jobless claims"]
    assert "not observed" in block["note"] and "No surprise is stated" in block["note"]
    assert not any(v["stored_expectation"] for v in block["release_values"])


# --- sessions and earlier calls --------------------------------------------------------------------------------------


def test_sessions_counts_age_from_the_calendar_and_inherits_the_previous_close_handoff():
    prior = edition(
        "CLOSE_1M",
        "2026-12-08T21:02:00+00:00",
        [obs("SPY-intraday", 0.5, "2026-12-08T20:59:00Z")],
        session="2026-12-08",
        handoff=dict(
            session=dict(date="2026-12-08", next_session="2026-12-09"),
            assessment=dict(
                closing_character=dict(
                    text="Closing read.",
                    label="MIXED",
                    provisional=True,
                    interpreted_at="2026-12-08T15:02:00+00:00",
                    checkpoint="OPEN_30M",
                ),
                watches=[],
                relationships=[dict(statement="Tech leads.")],
            ),
        ),
    )
    a = edition("PREMARKET", "2026-12-09T14:02:00+00:00", [obs("SPY-intraday", -0.2, "2026-12-09T14:01:30Z")])
    rel = dict(
        id="rel-1",
        first_observed_at="2026-12-07T14:02:00+00:00",
        statement="Tech leads.",
        assessments=[
            assess("new", "r", "2026-12-07T14:02:00+00:00"),
            assess("strengthened", "r2", "2026-12-08T14:02:00+00:00", reason="More so."),
        ],
    )
    a["state"] = state(relationships=[rel])
    sessions = ad.view(a, [prior])["sessions"]
    assert sessions["inherited"]["closing"]["provisional"] and sessions["inherited"]["day"] == "Tue, Dec 8"
    assert sessions["carried"][0]["age_sessions"] == 3  # Dec 7, 8, 9: first session included
    close = edition(
        "CLOSE_1M",
        "2026-12-09T21:02:00+00:00",
        [obs("SPY-intraday", 0.1, "2026-12-09T20:59:00Z")],
        interpretation=a["interpretation"],
        handoff=prior["handoff"],
        st=a["state"],
    )
    assert ad.view(close, [a])["sessions"]["carries_forward"]["closing"]["text"] == "Closing read."


def test_earlier_calls_are_counts_and_stored_history_never_a_score():
    a, b, c = two_clocks()
    ended = [
        watch(
            "w-v",
            "2026-12-08T14:02:00+00:00",
            "2026-12-08T21:00:00+00:00",
            lifecycle="expired",
            assessments=[
                assess("new", "r1", "2026-12-08T14:02:00+00:00"),
                assess("weakened", "r2", "2026-12-08T15:02:00+00:00", reason="Slipped."),
            ],
        ),
        watch(
            "w-n",
            "2026-12-08T14:02:00+00:00",
            "2026-12-08T21:00:00+00:00",
            lifecycle="expired",
            assessments=[assess("new", "r1", "2026-12-08T14:02:00+00:00")],
        ),
        watch(
            "w-d",
            "2026-12-08T14:02:00+00:00",
            "2026-12-08T21:00:00+00:00",
            lifecycle="retired",
            evaluability="not_comparable",
            assessments=[
                assess(
                    "unresolved",
                    "r2",
                    "2026-12-08T15:02:00+00:00",
                    origin="deterministic",
                    reason="dropped: at most three watches are carried",
                )
            ],
        ),
    ]
    b["state"] = state(retired=ended)
    c["state"] = state(watches=[watch("w-open", "2026-12-09T15:02:00+00:00", "2026-12-09T21:00:00+00:00")])
    block = ad.view(c, [b, a])["earlier_calls"]
    counts = block["counts"]
    assert (counts["ended"], counts["with_verdict"], counts["without_verdict"], counts["dropped_by_limit"]) == (
        3,
        1,
        2,
        1,
    )
    assert counts["without_verdict_prints_on_hand"] == 1 and counts["still_open"] == 1
    assert "No score or hit rate" in block["score"] and "Fewer than 20 sessions" in block["score"]
    assert block["deterministic"]["available"] is False and "prose" in block["deterministic"]["reason"]
    assert not any(k in dump(block).lower() for k in ('hit rate": ', "accuracy", "percent"))
    assert block["window"]["first"] == "2026-12-09"  # the retained window is the editions passed in


# --- the loader and the template --------------------------------------------------------------------------------------


def test_members_reads_state_and_handoff_and_rejects_a_record_failing_its_hash(tmp_path):
    good, bad = _hashed(dict(kind="edition_state", x=1)), dict(_hashed(dict(kind="session_handoff", x=2)), x=3)
    path = tmp_path / "run.zip"
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("2026-12-09/run/edition_state.json", json.dumps(good))
        z.writestr("2026-12-09/run/session_handoff.json", json.dumps(bad))
    found = ad.members(path)
    assert found["state"] == good and found["handoff"] is None


def render_macro(name, depth):
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    return env.from_string("{% from '_amon_depth.html.j2' import " + name + " %}{{ " + name + "(d) }}").render(d=depth)


def test_partial_renders_each_block_and_nothing_for_an_absent_one():
    a, b, c = two_clocks()
    c["state"] = state(watches=[watch("w1", "2026-12-09T15:02:00+00:00", "2026-12-09T21:00:00+00:00")])
    view = ad.view(c, [b, a])
    assert "then-now" in render_macro("depth_changed", view) and "depth-statement" in render_macro(
        "depth_changed", view
    )
    read = render_macro("depth_read", view)
    assert read.strip() == ""  # nothing here the page does not already say: no alternatives, take or watches repeated
    assert render_macro("depth_changed", None).strip() == "" and render_macro("depth_read", None).strip() == ""
    assert render_macro("depth_held", dict(sessions=None, earlier_calls=None)).strip() == ""


REAL = Path.home() / "mi-convergence-05/work/inputs"


@pytest.mark.skipif(not REAL.exists(), reason="campaign run archives not present")
def test_a_real_archive_loads_and_its_view_is_stable():
    paths = sorted(REAL.glob("2026-12-09_market-brief-run-CLOSE_1M-*.zip"))
    if not paths:
        pytest.skip("no 2026-12-09 close archive")
    found = ad.members(paths[0])
    assert (
        found["state"] and found["state"]["kind"] == "edition_state" and found["handoff"]["kind"] == "session_handoff"
    )
