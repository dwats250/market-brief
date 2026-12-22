"""`verdict_check` (flag, off): our own line when the closing prices contradict a watch's stated confirmation.

A wrong line is as bad as a wrong verdict, so most of these tests pin silence. The numbers are invented."""

import copy
import json

import pytest
from test_cadence import TUE, Day
from test_comparison_alias import opening
from test_continuity import carried_setup

from market_brief import ex_dates, experiments, verdict_check
from market_brief.continuity import interpretation_record
from market_brief.evidence import SECTOR_ETFS
from market_brief.render import render
from market_brief.verdict_check import findings, judge, read_test

DAY = "2026-12-15"
RETURNS = {**{s: -1.5 for s in SECTOR_ETFS}, "XLRE": -0.1, "XLU": -0.6, "SPY": -1.2, "QQQ": 0.9, "SLV": 0.5,
           "GLD": -0.4, "GDX": 0.2, "NVDA": 0.02}


TABLE = json.loads(ex_dates.CONFIG.read_text())


def use_table(monkeypatch, tmp_path, **changes):
    """The committed payout table with `changes`; a value of None removes the key."""
    path = tmp_path / "ex_dates.json"
    path.write_text(json.dumps({k: v for k, v in (TABLE | changes).items() if v is not None}))
    monkeypatch.setattr(ex_dates, "CONFIG", path)


@pytest.fixture(autouse=True)
def widely_covered(monkeypatch, tmp_path):
    """The reading is tested on any day; the committed period has its own tests below."""
    use_table(monkeypatch, tmp_path, covered={"from": "2026-01-01", "through": "2027-12-31"})


def packet(returns=RETURNS, averages=(("XLI", -2.0),), day=DAY, target="2026-12-16T14:00:00+00:00"):
    rows = [dict(id=f"{s}-daily", topic=s, value=v, status="BACKGROUND", observed_at=day) for s, v in returns.items()]
    rows += [dict(id=f"{s}-dma50", topic=s, value=v, status="BACKGROUND", observed_at=day) for s, v in averages]
    return dict(run=dict(target_time=target), derived=rows)


def watch(confirmation, **changes):
    return dict(dict(id="w", lifecycle="expired", evaluability="assessable", confirmation=confirmation,
                     horizon=dict(declared="SESSION", expires_session=DAY)), **changes)


def status(confirmation, run=None, rows=None, **changes):
    return judge(watch(confirmation, **changes), run or packet(), rows or {})["status"]


@pytest.mark.parametrize("text, answer", [
    ("QQQ closes stronger than SPY", "met"),
    ("SPY outperforms QQQ into the close.", "not_met"),
    ("SLV stays higher and GLD and GDX trade positive.", "not_met"),
    ("SLV and GDX stay ahead of GLD", "met"),
    ("XLRE and XLU stay atop sector returns into the close", "met"),
    ("XLRE stays the top sector", "met"),
    ("XLU stays the top sector", "not_met"),
    ("XLI closes below its 50DMA.", "met"),
    ("XLI closes above its fifty-session average.", "not_met"),
    ("SPY reclaims its prior close while QQQ stays below", "not_met"),
    ("QQQ stays above the prior close as SPY stays below.", "met"),
])
def test_a_plain_test_is_read_exactly(text, answer):
    assert status(text) == answer


@pytest.mark.parametrize("text", [
    "NVDA closes with most of its gain intact.", "XLF and XLE hold gains near SPY's through the session.",
    "NVDA moves sharply away from its close after the call", "XLK holds its gain", "QQQ closes above 600.",
    "SPY closes above its 50DMA with the opening loss unchanged or smaller.", "SPY does not close higher",
    "GDX keeps falling harder than GLD into the close.", "QQQ stays below", "SPY closes above {{SPY-sma50}}",
    "NVDA matches or beats QQQ into the close.", "GDX and SLV stay the weakest instruments through the session.",
    "NVDA closes the session above its premarket level", "QQQ stays higher after the release", "SPY closes above", "",
    # A word that asks for a change from where things stood, or for the whole day, is not one the code can check.
    "XLK falls further behind SPY into the close", "GDX stays further ahead of GLD", "NVDA turns lower in the session.",
    "QQQ and XLK turn higher", "SPY turns back higher", "XLK falls lower", "XLK falls still behind SPY",
    "SPY stays higher for the full session", "SPY stays higher in the whole session",
])
def test_a_test_with_any_other_word_is_not_read(text):
    assert read_test(text) is None


def test_no_answer_where_the_prices_do_not_give_one():
    assert status("QQQ closes higher", lifecycle="active") == "running"
    for horizon in ("OPENING_HOUR", "NEXT_BRIEF", "EVENT(x)"):
        assert status("QQQ closes higher", horizon=dict(declared=horizon, expires_session=DAY)) == "horizon"
    assert status("NVDA closes higher") == "undecided"  # +0.02 is not one side or the other
    assert status("AMZN closes higher") == "undecided"  # no row
    assert status("QQQ closes higher", packet(day="2026-12-14")) == "undecided"  # another session's bar
    ten = {s: v for s, v in RETURNS.items() if s != "XLB"}
    assert status("XLRE stays the top sector", packet(ten)) == "undecided"
    # "Through the session" can be refuted by the close, never proved by it.
    assert status("QQQ stays higher through the session") == "undecided"
    assert status("SPY stays higher through the session") == "not_met"


def test_the_print_the_analyst_saw_must_agree_with_the_completed_bar():
    refs = dict(horizon_refs=["previous_close:QQQ-intraday"])
    row = {"previous_close:QQQ-intraday": dict(topic="QQQ", value=-0.2)}
    assert status("QQQ closes higher", rows=row, **refs) == "undecided"
    row["previous_close:QQQ-intraday"]["value"] = 0.7
    assert status("QQQ closes higher", rows=row, **refs) == "met"


def test_a_listed_payout_day_is_left_alone():
    """The committed table lists the sector funds for 2026-12-21."""
    late = dict(day="2026-12-21", target="2026-12-22T14:00:00+00:00")
    on = dict(horizon=dict(declared="SESSION", expires_session="2026-12-21"))
    assert status("XLRE stays the top sector", packet(**late), **on) == "payout"
    assert status("SPY closes stronger than XLU", packet(**late), **on) == "payout"
    assert status("QQQ closes stronger than NVDA", packet(**late), **on) == "payout"
    assert status("SLV closes higher", packet(**late), **on) == "met"
    # An average holds the drop for fifty sessions.
    after = packet(day="2026-12-23", target="2026-12-24T14:00:00+00:00")
    on = dict(horizon=dict(declared="SESSION", expires_session="2026-12-23"))
    assert status("XLI closes below its 50DMA.", after, **on) == "payout"
    assert status("XLI closes lower", after, **on) == "met"


def on_day(day, target="2027-12-31T14:00:00+00:00"):
    return dict(run=packet(day=day, target=target), horizon=dict(declared="SESSION", expires_session=day))


@pytest.mark.parametrize("text", ["XLU closes ahead of SPY", "XLU closes higher", "XLI closes below its 50DMA.",
                                  "NVDA closes higher"])
@pytest.mark.parametrize("day", ["2026-12-15", "2027-01-04", "2027-03-22"])
def test_nothing_is_said_outside_the_period_of_the_payout_table(monkeypatch, tmp_path, text, day):
    """A payout the table does not list must never decide a line."""
    use_table(monkeypatch, tmp_path)
    assert TABLE["covered"] == {"from": "2026-12-18", "through": "2026-12-31"}
    # An average in early 2027 still has the December payouts inside its window, and says so.
    assert status(text, **on_day(day)) == ("payout" if day == "2027-01-04" and "50DMA" in text else "uncovered")
    context = dict(prior_state=dict(watches=[watch(text, horizon=on_day(day)["horizon"])], snapshots=[]))
    for verdict in ("strengthened", "weakened"):
        narrative = dict(watch_updates=[dict(carried_id="w", assessment=verdict)])
        assert findings(on_day(day)["run"], narrative, context, enabled=True) == []


def test_inside_the_period_an_average_needs_all_its_sessions_covered(monkeypatch, tmp_path):
    use_table(monkeypatch, tmp_path)
    assert status("SLV closes higher", **on_day("2026-12-23")) == "met"
    assert status("SLV closes higher", **on_day("2026-12-31")) == "met"
    assert status("XLI closes below its 50DMA.", packet(day="2026-12-18"),
                  horizon=dict(declared="SESSION", expires_session="2026-12-18")) == "uncovered"


@pytest.mark.parametrize("changes", [
    dict(covered=None), dict(covered={}), dict(covered="2026"), dict(covered={"from": "2026-01-01"}),
    dict(records=None), dict(schema="other"),
])
def test_a_table_without_a_usable_period_silences_everything(monkeypatch, tmp_path, changes):
    use_table(monkeypatch, tmp_path, **{"covered": {"from": "2026-01-01", "through": "2027-12-31"}} | changes)
    assert status("QQQ closes higher") == "uncovered"


@pytest.mark.parametrize("confirmation, verdict, said", [
    ("XLRE and XLU stay atop sector returns", "reversed", "met"),
    ("XLRE and XLU stay atop sector returns", "weakened", "met"),
    ("SLV and GDX stay ahead of GLD", "unresolved", "met"),
    ("SLV and GDX stay ahead of GLD", "strengthened", None),
    ("SPY closes higher", "strengthened", "not_met"),
    ("SPY closes higher", "weakened", None),
    ("SPY closes higher", "reversed", None),
    ("SPY closes higher", "unresolved", None),
])
def test_only_a_contradiction_is_said(confirmation, verdict, said):
    context = dict(prior_state=dict(watches=[watch(confirmation)], snapshots=[]))
    narrative = dict(watch_updates=[dict(carried_id="w", assessment=verdict, reason="r", evidence_ids=[])])
    assert findings(packet(), narrative, context) == []  # the committed flag is off
    found = findings(packet(), narrative, context, enabled=True)
    assert [f["status"] for f in found] == ([said] if said else [])
    if said:
        assert f"“{confirmation}”" in found[0]["text"] and "Dec 15" in found[0]["text"]


def test_a_watch_the_rules_left_undecided_is_not_marked():
    context = dict(prior_state=dict(watches=[watch("SLV closes higher", evaluability="missing_evidence")]))
    narrative = dict(watch_updates=[dict(carried_id="w", assessment="unresolved")])
    assert findings(packet(), narrative, context, enabled=True) == []


def test_it_never_raises_on_a_malformed_record():
    context = dict(prior_state=dict(watches=[watch("SPY closes higher", horizon=dict(declared="SESSION"))]))
    narrative = dict(watch_updates=[dict(carried_id="w", assessment="strengthened"),
                                    dict(carried_id="gone", assessment="strengthened")])
    assert findings(packet(), narrative, context, enabled=True) == []


@pytest.fixture
def judged():
    """The continuity fixture with its one carried watch expired at a completed close that did not meet its test."""
    run, context, _ = carried_setup()
    context = copy.deepcopy(context)
    carried = context["prior_state"]["watches"][0]
    day = next(r["observed_at"] for r in run["derived"] if r["id"] == "SPY-daily")
    down = next(r["value"] for r in run["derived"] if r["id"] == "SPY-daily") < 0
    carried.update(lifecycle="expired", evaluability="assessable",
                   confirmation="SPY closes higher" if down else "SPY closes lower",
                   horizon=dict(carried["horizon"], declared="SESSION", expires_session=day))
    narrative = dict(opening(), watch_updates=[dict(carried_id=carried["id"], assessment="strengthened",
                                                    reason="The index held its ground.", evidence_ids=["SPY-daily"])])
    return run, context, narrative


@pytest.mark.parametrize("target", ["brief", "amon_hen"])
def test_the_line_stands_under_the_verdict_and_changes_nothing_else(judged, target, monkeypatch):
    run, context, narrative = judged
    before = json.dumps(narrative)
    off = interpretation_record(run, narrative, context)
    kwargs = dict(target=target) if target != "brief" else {}
    plain = render(run, narrative, context, interpretation=off, **kwargs)
    monkeypatch.setattr(experiments, "enabled", lambda name: name == verdict_check.FLAG)
    on = interpretation_record(run, narrative, context)
    monkeypatch.undo()  # a page is written from the stored record, whatever the flag says by then
    assert "verdict_checks" not in off and set(on) - set(off) == {"verdict_checks"}
    assert {k: v for k, v in on.items() if k not in ("verdict_checks", "content_hash")} \
        == {k: v for k, v in off.items() if k != "content_hash"}
    markdown, page = render(run, narrative, context, interpretation=on, **kwargs)
    line = on["verdict_checks"][0]["text"]
    assert page.count(line) == 1 and line in markdown and "The index held its ground." in page
    span = f'<span class="judged"><span class="role">Check</span>{line}</span>'
    assert page.replace(span, "") == plain[1]
    assert json.dumps(narrative) == before


def test_an_unresolved_verdict_carries_the_line_where_it_stands(judged):
    run, context, narrative = judged
    carried = context["prior_state"]["watches"][0]
    carried["confirmation"] = carried["confirmation"].replace("higher", "UP").replace("lower", "higher").replace(
        "UP", "lower")
    narrative["watch_updates"][0]["assessment"] = "unresolved"
    checks = findings(run, narrative, context, enabled=True)
    assert [c["status"] for c in checks] == ["met"]
    record = dict(interpretation_record(run, narrative, context), verdict_checks=checks)
    markdown, page = render(run, narrative, context, interpretation=record)
    assert page.count(checks[0]["text"]) == 1 and checks[0]["text"] in markdown


def test_a_production_day_logs_the_place_alone_and_every_later_page_keeps_the_line(monkeypatch, tmp_path, capsys):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    day = Day(monkeypatch, tmp_path)
    seen = []

    def one(run, narrative, context, enabled=None):
        seen.append(narrative)
        return [dict(path="watch_updates[0]", carried_id="w", assessment="strengthened", status="not_met",
                     session=DAY, facts=[], text="On closing prices, a line.")]

    monkeypatch.setattr(verdict_check, "findings", one)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    out = capsys.readouterr().out
    assert "Verdict check: watch_updates[0] strengthened, confirmation not_met" in out and "a line" not in out
    first = day.bundle()["interpretation"]["verdict_checks"]
    monkeypatch.setattr(verdict_check, "findings", lambda *a, **k: [])
    assert day.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
    assert len(seen) == 1 and day.bundle()["interpretation"]["verdict_checks"] == first
