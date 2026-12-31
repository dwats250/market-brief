"""The notice above a carried headline whose own instruments have turned (MI-FOUNDATION-03, `carried_guard`)."""
import copy
import json
from pathlib import Path

import pytest

from market_brief import carried_guard as guard
from market_brief import experiments

SESSION = "2026-12-30"


def row(value, symbol="QQQ", **extra):
    return dict(dict(id=f"{symbol}-intraday", topic=symbol, value=value, unit="%", status="AVAILABLE", source_id="s",
                     metric="session_move", frequency="intraday", baseline="Dec 29 versus previous regular close",
                     observed_at="2026-12-30T17:02:00+00:00", decimals=2), **extra)


def closes(step):
    """Daily closes that alternate up and down by about `step` %."""
    out = [100.0]
    for i in range(70):
        out.append(out[-1] * (1 + (step if i % 2 else -step) / 100))
    return out


def edition(now, step=1.2, symbol="QQQ"):
    packet = dict(run=dict(run_id="refresh", target_time="2026-12-30T17:02:00+00:00", session=dict(date=SESSION)),
                  history=[dict(symbol=symbol, closes=closes(step))])
    return packet, {f"{symbol}-intraday": now}


def record(then, banner=("QQQ-intraday",), take=()):
    return dict(origin=dict(run_id="open", target_time="2026-12-30T15:02:00+00:00"),
                narrative=dict(banner=dict(evidence_ids=list(banner), title="Software falls"),
                               take=dict(evidence_ids=list(take), text="x")), evidence={then["id"]: then})


@pytest.fixture(autouse=True)
def metric(monkeypatch, tmp_path):
    from market_brief import render
    monkeypatch.setitem(row.__globals__, "METRIC", sorted(render.CURRENT_PRINT_METRICS)[0])
    config = tmp_path / "experiments.json"
    config.write_text(json.dumps(dict(flags=dict(carried_guard=True), carried_guard=dict(from_session=SESSION))))
    monkeypatch.setattr(experiments, "CONFIG", config)


def view(then, now, **kw):
    then, now = (dict(r, metric=METRIC) for r in (then, now))  # noqa: F821 - set by the fixture
    packet, catalog = edition(now, **{k: v for k, v in kw.items() if k in ("step", "symbol")})
    return guard.view(record(then, **{k: v for k, v in kw.items() if k in ("banner", "take")}), packet, catalog)


def test_a_reversal_is_said_with_both_prints_and_the_hour():
    got = view(row(0.27), row(-0.50))
    assert got["clock"] == "8:02 AM" and got["cites"] == "this headline cites"
    assert got["rows"] == [dict(topic="QQQ", then="+0.27%", now="−0.50%", now_at="",
                                then_anchor="interpretation-evidence-QQQ-intraday", now_anchor="evidence-QQQ-intraday")]
    assert got["basis"] == "Changes from the previous regular close; latest print 10:02 AM."


@pytest.mark.parametrize("then, now, step", [
    (0.27, 0.02, 1.2),    # faded, not reversed
    (0.27, 1.40, 1.2),    # further its own way
    (0.09, -1.50, 1.2),   # no direction when it was written
    (0.27, -0.39, 1.2),   # reversed by less than a third of its typical day (1.2)
    (0.27, -0.50, 1.8)])  # the same print is small for a wilder instrument
def test_what_is_not_a_material_reversal_is_silent(then, now, step):
    assert view(row(then), row(now), step=step) is None


def test_both_sizes_are_inclusive_and_read_the_printed_values():
    assert view(row(0.10), row(-0.41)) and view(row(-0.10), row(0.41))


def test_the_instruments_come_from_the_cited_evidence_never_the_prose():
    assert view(row(0.27), row(-0.50), banner=(), take=("QQQ-intraday",))["cites"] == "the take below cites"
    assert view(row(0.27), row(-0.50), banner=(), take=()) is None


@pytest.mark.parametrize("change", [
    dict(status="STALE"), dict(value=None), dict(unit="$"), dict(source_id="t"),
    dict(baseline="Dec 28 versus previous regular close"), dict(metric="other")])
def test_rows_on_another_basis_or_unusable_are_never_compared(change):
    assert view(row(0.27), row(-0.50)) is not None
    then, now = dict(row(0.27), metric=METRIC), dict(dict(row(-0.50), metric=METRIC), **change)  # noqa: F821
    packet, catalog = edition(now)
    assert guard.view(record(then), packet, catalog) is None
    assert guard.view(record(then), packet, {}) is None


def test_too_little_history_an_own_read_a_defect_or_the_flag_off_say_nothing(monkeypatch, capsys):
    then, now = (dict(row(v), metric=METRIC) for v in (0.27, -0.50))  # noqa: F821
    packet, catalog = edition(now)
    stored = record(then)
    before = copy.deepcopy((stored, packet, catalog))
    assert guard.view(stored, packet, catalog)
    assert (stored, packet, catalog) == before
    short = dict(packet, history=[dict(symbol="QQQ", closes=closes(1.2)[:15])])
    assert guard.view(stored, short, catalog) is None
    own = dict(stored, origin=dict(run_id="refresh", target_time=packet["run"]["target_time"]))
    assert guard.view(own, packet, catalog) is None
    assert guard.view(dict(stored, narrative=None), packet, catalog) is None
    assert "left out (AttributeError)" in capsys.readouterr().out
    monkeypatch.setattr(experiments, "dated", lambda flag, session: False)
    assert guard.view(stored, packet, catalog) is None


def test_the_repository_ships_it_off():
    data = json.loads((Path(__file__).parents[1] / "config/experiments.json").read_text())
    assert data["flags"]["carried_guard"] is False and data["carried_guard"] == dict(from_session=None)


def test_the_notice_names_each_instrument_and_links_both_rows():
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(Path(__file__).parents[1] / "templates"), autoescape=True)
    say = env.get_template("_amon_carried_guard.html.j2").module.notice
    one = str(say(view(row(0.27), row(-0.50))))
    assert "Written at 8:02 AM, not a description of now." in one and "QQQ, which this headline cites, has gone" in one
    assert 'href="#interpretation-evidence-QQQ-intraday">+0.27%' in one and 'href="#evidence-QQQ-intraday"' in one
    two = dict(view(row(0.27), row(-0.50)))
    two["rows"] = two["rows"] * 2
    assert "this headline cites both." in str(say(two))


# ---- the market beside what the headline cites: SPY is given once, by this notice, when it speaks

OPENED = "2026-12-30T15:02:00+00:00"


def with_spy(then=-0.08, now=-0.90, cited=False, qqq=None, **later):
    """The QQQ reversal, on a page whose read also froze SPY's print; `now` None: this page holds no SPY print."""
    rows = [dict(r, metric=METRIC) for r in (  # noqa: F821 - set by the fixture
        row(0.27, observed_at=OPENED), dict(row(-0.50), **qqq or {}), row(then, "SPY", observed_at=OPENED))]
    packet, catalog = edition(rows[1])
    packet["history"].append(dict(symbol="SPY", closes=closes(0.6)))
    stored = record(rows[0], banner=("QQQ-intraday", *(("SPY-intraday",) if cited else ())))
    stored["evidence"]["SPY-intraday"] = rows[2]
    if now is not None:
        catalog["SPY-intraday"] = dict(row(now, "SPY"), metric=METRIC, **later)  # noqa: F821
    return guard.view(stored, packet, catalog)


def said(view):
    import re

    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(Path(__file__).parents[1] / "templates"), autoescape=True)
    page = str(env.get_template("_amon_carried_guard.html.j2").module.notice(view))
    return page, re.sub("<[^>]+>", "", page)


def test_spy_is_given_beside_a_headline_that_does_not_cite_it_and_is_called_the_market():
    page, words = said(with_spy())
    assert words == (
        "Written at 8:02 AM, not a description of now. Since then QQQ, which this headline cites, has gone from +0.27% "
        "to −0.50%. The broad market (SPY) has gone from −0.08% to −0.90%. Changes from the previous regular close; "
        "latest print 10:02 AM.")
    # the publisher's own line stays out by this link (experiments/amon-hen/read_since.py, `place`)
    assert 'href="#evidence-SPY-intraday"' in page and 'href="#interpretation-evidence-SPY-intraday"' in page


def test_spy_that_turned_and_is_cited_is_named_once_and_as_cited():
    got = with_spy(then=0.30, cited=True)
    assert [r["topic"] for r in got["rows"]] == ["QQQ", "SPY"] and got["market"] is None
    page, words = said(got)
    assert words.count("SPY") == 1 and "this headline cites both." in words and "broad market" not in words
    assert 'href="#evidence-SPY-intraday"' in page


def test_spy_that_is_cited_and_did_not_turn_is_given_without_being_called_a_reversal():
    got = with_spy(cited=True)
    assert [r["topic"] for r in got["rows"]] == ["QQQ"] and got["market"]["now"] == "−0.90%"


@pytest.mark.parametrize("change", [
    dict(now=None), dict(status="STALE"), dict(status="PROVISIONAL"), dict(source_id="t"), dict(value=None),
    dict(observed_at=OPENED)])  # the very print the read saw is no second one
def test_without_a_usable_later_spy_print_the_notice_says_only_what_it_has(change):
    got = with_spy(**change)
    assert got["market"] is None and got["rows"][0]["topic"] == "QQQ"
    page, words = said(got)
    assert "SPY" not in page
    assert words.endswith("−0.50%. Changes from the previous regular close; latest print 10:02 AM.")


def test_spy_alone_never_makes_the_notice_speak():
    assert with_spy(then=0.90, now=-0.90, qqq=dict(value=0.20)) is None


def test_a_print_well_before_the_latest_and_one_that_is_delayed_say_so_themselves():
    assert "at 10:01 AM" not in said(with_spy(observed_at="2026-12-30T17:01:00+00:00"))[1]  # the page's own tolerance
    words = said(with_spy(observed_at="2026-12-30T16:47:00+00:00", status="DELAYED"))[1]
    assert "(SPY) has gone from −0.08% to −0.90% at 9:47 AM." in words
    assert words.endswith("latest print 10:02 AM, SPY delayed.")
    words = said(with_spy(status="DELAYED", qqq=dict(status="DELAYED")))[1]
    assert words.endswith("latest print 10:02 AM, delayed.") and words.count("delayed") == 1
