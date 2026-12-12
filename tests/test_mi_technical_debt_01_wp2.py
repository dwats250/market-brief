"""MI-TECHNICAL-DEBT-01 WP2: long-term resilience of the continuity record.

TD-5. The proportional tally (at most 40 marks, largest remainder, every group at least one mark, a larger count never
fewer marks; the key and the text alternative state every count; the proportional note) had never appeared on a real
page. These tests build long-horizon edition sequences, seeded from the recorded outcome mix
(`fixtures/td01_wp2/outcome-mix.json`), and send them through the real path: `analysis_depth.view` reads the
sequence, the native page renders it with the composition on (`render` -> `compose` -> `_amon_composition.html.j2`),
and the assertions read the served markup. The recorded edition the page is built on comes from the gitignored
`local/inputs`; without it the page tests skip and the analysis-path tests still run.

TD-4. `_ended_prints` finds editions by bisection over one timeline per page instead of re-reading every edition for
every ended watch. The results are unchanged; a test pins that against the straightforward reading.
"""

import json
import random
import re
from datetime import date, timedelta
from pathlib import Path

import pytest
from test_mi_conv_05_wp3b_depth import narrative

from market_brief import amon_composition, experiments
from market_brief import analysis_depth as ad

ROOT = Path(__file__).resolve().parents[1]
MIX = json.loads((ROOT / "tests" / "fixtures" / "td01_wp2" / "outcome-mix.json").read_text())
INPUTS = ROOT / "local" / "inputs"
CAP = amon_composition.MAX_MARKS
VERDICT = {"strengthened", "weakened", "reversed"}


# --- the long-horizon sequence -------------------------------------------------------------------------------------


def outcomes(n, seed, variant="real"):
    """`n` stored outcomes drawn from the recorded mix. 'real' keeps it exactly (no reversal has been stored yet);
    'rare' gives a reversal a small share, so a group far below one mark's share occurs."""
    c = MIX["counts"]
    kinds = ["strengthened", "weakened", "dropped", "none"]
    weights = [c["strengthened"], c["weakened"], c["dropped_by_limit"], c["without_verdict"] - c["dropped_by_limit"]]
    if variant == "rare":
        share = MIX["rare_reversed_share"]
        kinds, weights = kinds + ["reversed"], [w * (1 - share) / sum(weights) for w in weights] + [share]
    return random.Random(seed).choices(kinds, weights=weights, k=n)


def _weekdays_before(last, count):
    days, d = [], last
    while len(days) < count:
        d -= timedelta(days=1)
        if d.weekday() < 5:
            days.append(d)
    return days[::-1]


def _edition(run_id, checkpoint, at, session, live=(), retired=()):
    return dict(
        packet=dict(
            run=dict(run_id=run_id, checkpoint=checkpoint, target_time=at, mode="LIVE", session=dict(date=session)),
            observations=[],
            derived=[],
            events=[],
            context_items=[],
            sources=[],
        ),
        interpretation=dict(
            origin=dict(run_id=run_id, checkpoint=checkpoint, target_time=at), narrative=narrative([]), evidence={}
        ),
        meta={},
        slug=f"{session}-{checkpoint.lower()}",
        data_only=None,
        degraded=None,
        state=dict(assessment=dict(watches=list(live), retired=list(retired), relationships=[])),
        handoff=None,
    )


def _assess(status, run_id, at, origin="analyst", reason=""):
    return dict(
        status=status, run_id=run_id, assessed_at=at, current_refs=[], previous_refs=[], reason=reason, origin=origin
    )


def sequence(stored, before, seed=7):
    """Editions (newest first) in which the `stored` outcomes end, at the recorded rate of ended watches a session:
    each weekday's PREMARKET and OPEN_30M set the session's watches (horizon: the close) and the next PREMARKET carries
    them as expired with what the analyst stored. All of it is strictly before `before` (a date)."""
    rng = random.Random(seed)
    per_session, todo, batches = MIX["ended_per_session"], list(stored), []
    while todo:  # 3 or 4 watches a session, averaging the recorded rate
        k = min(len(todo), 3 + (rng.random() < per_session - 3))
        batches.append(todo[:k])
        todo = todo[k:]
    days = _weekdays_before(before, len(batches) + 1)
    editions, carried = [], []
    for i, day in enumerate(days):
        s = day.isoformat()
        pre, opn = f"run-{s}-pre", f"run-{s}-open"
        pre_at, open_at, close = f"{s}T14:01:00+00:00", f"{s}T15:01:00+00:00", f"{s}T21:00:00+00:00"
        retired = []
        for item, kind in carried:  # what ended at the last close, as the analyst stored it at this premarket
            history = [_assess("new", item["origin_run_id"], item["first_observed_at"])]
            if kind in VERDICT:
                history.append(_assess(kind, pre, pre_at, reason="As stored."))
            elif kind == "dropped":
                history += [
                    _assess("unresolved", pre, pre_at),
                    _assess("unresolved", pre, pre_at, "deterministic", "dropped: at most three watches are carried"),
                ]
            retired.append(dict(item, lifecycle="expired", assessments=history))
        carried = []
        batch = batches[i] if i < len(batches) else []
        live = {pre: [], opn: []}
        for j, kind in enumerate(batch):
            run, at = (pre, pre_at) if j < 2 else (opn, open_at)
            item = dict(
                id=f"watch-{run}-{j}",
                origin_run_id=run,
                first_observed_at=at,
                checkpoint="PREMARKET",
                hypothesis=f"Watch {s} #{j}",
                confirmation="It holds.",
                contradiction="It reverses.",
                values={},
                lifecycle="active",
                evaluability="assessable",
                horizon=dict(declared="SESSION", expires_at=close, phrase="Into the close"),
                assessments=[_assess("new", run, at)],
            )
            live[run].append(item)
            carried.append((item, kind))
        editions.append(_edition(pre, "PREMARKET", pre_at, s, live[pre], retired))
        editions.append(_edition(opn, "OPEN_30M", open_at, s, live[pre] + live[opn]))
    return editions[::-1]


def expected(stored):
    words = {k: stored.count(k) for k in ("strengthened", "weakened", "reversed")}
    return dict(
        ended=len(stored),
        with_verdict=sum(words.values()),
        without_verdict=len(stored) - sum(words.values()),
        dropped_by_limit=stored.count("dropped"),
        words={k: n for k, n in words.items() if n},
    )


# --- the analysis path: stored records to counts to marks ----------------------------------------------------------

HORIZONS = [  # (stored outcomes, variant): today's size, the cap's boundary, then three months, one year, five years
    (33, "real"),
    (40, "real"),
    (41, "real"),
    (41, "rare"),
    (231, "real"),
    (231, "rare"),
    (925, "real"),
    (925, "rare"),
    (4620, "rare"),
]


def newest(stored, seed=7):
    """The view of a synthetic edition (Tue, Dec 8, 2026) that reads the whole sequence, as the desk builds it."""
    earlier = sequence(stored, date(2026, 12, 8), seed)
    page = _edition("run-2026-12-08-pre", "PREMARKET", "2026-12-08T14:01:00+00:00", "2026-12-08")
    return ad.view(page, earlier)


def check_marks(k, counts):
    """The tally's stated invariants, on what `continuity` hands the template."""
    groups = k["groups"]
    assert k["total"] == counts["ended"] == sum(g["n"] for g in groups)
    drawn = sum(g["drawn"] for g in groups)
    if counts["ended"] <= CAP:
        assert not k["scaled"] and all(g["drawn"] == g["n"] for g in groups)
        return
    assert k["scaled"] and drawn == CAP
    assert all(g["drawn"] >= 1 for g in groups), "every stored outcome is still seen"
    for a in groups:
        for b in groups:
            assert not (a["n"] > b["n"] and a["drawn"] < b["drawn"]), "a larger count never draws fewer marks"
    raised = [g for g in groups if g["n"] * CAP / k["total"] < 1]
    for g in groups:
        share = g["n"] * CAP / k["total"]
        if g in raised:
            assert g["drawn"] == 1
        else:  # largest remainder: within one mark of its share, less what the raised groups were paid by
            assert abs(g["drawn"] - share) < 1 + len(raised)


@pytest.mark.parametrize("n, variant", HORIZONS)
def test_long_horizon_counts_reach_the_tally_exactly_and_are_drawn_in_proportion(n, variant):
    stored = outcomes(n, seed=n, variant=variant)
    depth = newest(stored)
    calls, want = depth["earlier_calls"], expected(stored)
    assert {k: calls["counts"][k] for k in ("ended", "with_verdict", "without_verdict", "dropped_by_limit")} == {
        k: want[k] for k in ("ended", "with_verdict", "without_verdict", "dropped_by_limit")
    }
    assert {w["word"]: w["n"] for w in calls["verdict_words"]} == want["words"]
    assert len(calls["rows"]) == ad.MAX_EARLIER and calls["more"] == n - ad.MAX_EARLIER  # the listing stays bounded
    k = amon_composition.continuity(depth)
    check_marks(k, calls["counts"])
    # the composition view the page reads is the same tally
    assert amon_composition.compose(dict(analysis_depth=depth))["continuity"]["groups"] == k["groups"]


def test_the_cap_boundary_is_one_mark_per_watch_at_40_and_proportional_at_41():
    at = amon_composition.continuity(newest(outcomes(40, seed=40)))
    over = amon_composition.continuity(newest(outcomes(41, seed=41)))
    assert not at["scaled"] and sum(g["drawn"] for g in at["groups"]) == 40
    assert over["scaled"] and sum(g["drawn"] for g in over["groups"]) == 40 and over["total"] == 41


def test_the_drawn_shares_follow_the_stored_mix_as_the_record_grows():
    """Over five years the marks track the stored shares: no group drifts by a mark beyond the rounding rule."""
    for n in (231, 925, 4620):
        k = amon_composition.continuity(newest(outcomes(n, seed=n)))
        for g in k["groups"]:
            assert abs(g["drawn"] - g["n"] * CAP / k["total"]) < 1


def test_the_long_horizon_sequence_is_deterministic():
    a, b = newest(outcomes(231, seed=5, variant="rare")), newest(outcomes(231, seed=5, variant="rare"))
    assert json.dumps(a, sort_keys=True, default=str) == json.dumps(b, sort_keys=True, default=str)


# --- the served page ----------------------------------------------------------------------------------------------


@pytest.fixture
def flags(tmp_path, monkeypatch):
    path = tmp_path / "experiments.json"  # a labelled local flag file; the repository's is never edited
    path.write_text(json.dumps({"version": "v1", "flags": {"brief_composition": True, "analysis_depth": True}}))
    monkeypatch.setattr(experiments, "CONFIG", path)


def recorded_page(stored, seed=7):
    """The recorded Dec 8 close edition's native page, its continuity read from the long-horizon sequence before it."""
    if not (INPUTS / "close.zip").is_file():
        pytest.skip("recorded editions are not present (local/inputs is gitignored)")
    from test_amon_brief_03 import edition

    from market_brief.render import render

    ed = edition("close.zip")
    run = ed["packet"]["run"]
    member = dict(
        packet=ed["packet"],
        interpretation=ed["kwargs"].get("interpretation"),
        meta=ed["meta"],
        slug="2026-12-08-close-1m",
        data_only=ed["kwargs"].get("data_only"),
        degraded=ed["kwargs"].get("degraded"),
        **ad.members(INPUTS / "close.zip"),
    )
    assert run["session"]["date"] == "2026-12-08"
    depth = ad.view(member, sequence(stored, date(2026, 12, 8), seed))
    html = render(ed["packet"], **ed["kwargs"], target="amon_hen", recorded=True, desk=dict(analysis_depth=depth))[1]
    return html, depth


def served(html):
    block = re.search(r'<div class="continuity" id="continuity">.*?</p></div>', html, re.S)
    assert block, "the composed page carries the earlier-watches tally"
    block = block.group(0)
    tally = re.search(r'<div class="tally" role="img" aria-label="([^"]*)">(.*?)</div>', block, re.S)
    marks = re.findall(r'<i class="t-([a-z-]+)"></i>', tally.group(2))
    key = re.findall(r'<li><i class="t-([a-z-]+)" aria-hidden="true"></i><b>(\d+)</b> ([^<]*)</li>', block)
    note = re.search(r'<p class="fine">(.*?)</p>', block, re.S).group(1)
    return dict(label=tally.group(1), marks=marks, key=[(k, int(n), label) for k, n, label in key], note=note)


@pytest.mark.parametrize("n, variant", [(40, "real"), (41, "real"), (925, "rare"), (4620, "rare")])
def test_the_served_page_draws_the_bounded_tally_and_states_every_count(flags, n, variant):
    stored = outcomes(n, seed=n, variant=variant)
    html, depth = recorded_page(stored)
    page = served(html)
    counts = depth["earlier_calls"]["counts"]
    groups = amon_composition.continuity(depth)["groups"]
    total = counts["ended"]
    assert total >= n  # the sequence's outcomes, plus any the recorded edition's own state ended
    # the marks: bounded, one per watch up to the cap, in key order, each group's own count of marks
    assert len(page["marks"]) == min(total, CAP)
    drawn = {}
    for m in page["marks"]:
        drawn[m] = drawn.get(m, 0) + 1
    assert drawn == {g["key"]: g["drawn"] for g in groups}
    assert list(dict.fromkeys(page["marks"])) == [g["key"] for g in groups]
    # every count, in the key and in the text alternative
    assert [(k, c) for k, c, _ in page["key"]] == [(g["key"], g["n"]) for g in groups]
    assert sum(c for _, c, _ in page["key"]) == total
    label = ", ".join(f"{g['n']} {g['label']}" for g in groups)
    assert page["label"] == f"{total} earlier watches ended: {label}"
    # the note says when the marks are proportional
    if total > CAP:
        assert page["note"].startswith(f"The marks are drawn in proportion, at most {CAP}; the key gives every count.")
    else:
        assert page["note"].startswith("One mark per ended watch")
    check_marks(amon_composition.continuity(depth), counts)


# --- TD-4: one timeline per page ----------------------------------------------------------------------------------


def _straightforward(item, editions, history):
    """`_ended_prints` as it read before TD-4, every edition re-read for every ended watch: the run ids of the edition
    that set the watch and of the last edition inside its horizon, or None."""
    refs = item.get("evidence_refs") or []
    made = next((e for e in editions if ad._run_id(e) == item.get("origin_run_id")), None)
    ends = [(item.get("horizon") or {}).get("expires_at")] + [
        a["assessed_at"] for a in history if a.get("origin") == "deterministic" and a.get("assessed_at")
    ]
    ends = [ad.timestamp(x) for x in ends if x]
    if not made or not refs or not ends:
        return None
    inside = [e for e in editions if ad._target(made) < ad._target(e) <= min(ends)]
    return (ad._run_id(made), ad._run_id(inside[-1])) if inside else None


def test_the_timeline_finds_the_same_editions_as_reading_every_one(monkeypatch):
    """Ties in evidence time, a missing origin, an end before or after every edition, a dropped watch: the bisection
    picks exactly the two editions the straightforward reading picked, so every page prints the same."""
    rng = random.Random(11)
    base = date(2026, 6, 1)

    def instant(days, clocks):
        return f"{(base + timedelta(days=days)).isoformat()}T{rng.choice(clocks)}:00+00:00"

    times = sorted(instant(rng.randrange(40), ["14:01", "15:01", "21:00"]) for _ in range(60))
    editions = []
    for i, t in enumerate(times):
        e = _edition(f"run-{i}", "PREMARKET", t, t[:10])
        e["packet"]["observations"] = [dict(id="SPY-intraday", run=f"run-{i}")]  # names its edition in a catalog
        editions.append(e)
    seen = []
    monkeypatch.setattr(
        ad,
        "_prints",
        lambda refs, then, now, session: (
            seen.append((then["SPY-intraday"]["run"], now["SPY-intraday"]["run"])) or ([refs], 0)
        ),
    )
    timeline = ad._timeline(editions)
    picked = []
    for trial in range(400):
        origin = rng.choice([ad._run_id(e) for e in editions] + ["run-missing"])
        end = instant(rng.randrange(-3, 45), ["14:01", "21:00"])
        history = [_assess("new", origin, times[0])]
        if trial % 3 == 0:  # set aside by the carry limit: an earlier end than its horizon, or a later one
            history.append(_assess("unresolved", origin, instant(rng.randrange(-3, 45), ["15:01"]), "deterministic"))
        item = dict(origin_run_id=origin, evidence_refs=["SPY-intraday"], horizon=dict(expires_at=end))
        seen.clear()
        shown, _ = ad._ended_prints(item, editions, history, timeline)
        got = seen[0] if shown else None
        assert got == _straightforward(item, editions, history), (origin, end)
        assert ad._ended_prints(item, editions, history) == (shown, 0)  # the timeline is computed when not given
        picked.append(got)
    assert sum(p is not None for p in picked) > 100 and sum(p is None for p in picked) > 50  # both paths exercised


def test_an_edition_sharing_the_origins_time_is_never_inside_its_horizon(monkeypatch):
    """The tie the random draw rarely reaches: the edition that set the watch has a later partner at the same evidence
    time. That partner is not after the origin, so a horizon ending before the next distinct time prints nothing, and
    a later end reaches the next distinct edition only (the independent review's fixed case)."""
    editions = []
    for run, at in (("run-0", "2026-06-01T14:01:00+00:00"), ("run-1", "2026-06-01T14:01:00+00:00"),
                    ("run-2", "2026-06-02T14:01:00+00:00")):
        e = _edition(run, "PREMARKET", at, at[:10])
        e["packet"]["observations"] = [dict(id="SPY-intraday", run=run)]
        editions.append(e)
    seen = []
    monkeypatch.setattr(ad, "_prints", lambda refs, then, now, session: (
        seen.append((then["SPY-intraday"]["run"], now["SPY-intraday"]["run"])) or ([refs], 0)))
    history = [_assess("new", "run-0", "2026-06-01T14:01:00+00:00")]
    for end, expected in (("2026-06-01T20:00:00+00:00", None), ("2026-06-02T15:00:00+00:00", ("run-0", "run-2"))):
        item = dict(origin_run_id="run-0", evidence_refs=["SPY-intraday"], horizon=dict(expires_at=end))
        seen.clear()
        shown, _ = ad._ended_prints(item, editions, history)
        assert (seen[0] if shown else None) == expected == _straightforward(item, editions, history), end
