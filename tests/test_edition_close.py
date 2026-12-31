"""`edition_close` (flag, off): an edition of the reading desk ends with its hour and the way to its day, and the
watches nobody could decide stand in one fold. Every figure is invented."""
import json
import re

import pytest
from test_session_facts import DAY, drawn, whole

from market_brief import amon_day, amon_replay, experiments
from market_brief.render import render

ENDS = ('<p class="recorded">A record of 9:01 AM, sealed. <a href="../../sessions/2027-02-10/index.html" '
        'style="display:inline-flex;align-items:center;min-height:44px">The whole of Wednesday</a></p></main>')
VIEW = dict(day=dict(clock="9:01 AM", name="Wednesday", href="sessions/2027-02-10/index.html"))
LINES = [dict(label="Confirmation met", text="“Gold stays lower”. Gold −3.10%."),
         dict(label="Not decided", text="“Silver turns”. No price was held."),
         dict(label="Not decided", text="2 other watches: not tests a rule can read.")]


@pytest.fixture
def switch(monkeypatch, tmp_path):
    """Turns the flag on from a day on, in a copy of the committed file."""
    committed = json.loads(experiments.CONFIG.read_text())

    def on(start, flag=True):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps(dict(committed, flags=dict(committed["flags"], edition_close=flag),
                                        edition_close=dict(from_session=start))))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return on


def one(clock="HOURLY_1100", day=DAY):
    return drawn(whole(day, dict(SPY=0.8, GLD=-3.1), clock))[0]


def views(*editions):
    return amon_replay.desk_views([dict(e, entry=dict(file="none.tar")) for e in editions], None)


def page(monkeypatch, desk=VIEW, target="amon_hen", lines=None, **more):
    """The page of an edition with these results of its watches."""
    edition = one()
    if lines is not None:
        group = dict(heading="How this session’s watches ended", lines=lines, note="Close: delayed.")
        edition["packet"]["continuity"] = dict(edition["packet"].get("continuity") or {},
                                               watch_outcomes=dict(groups=[group]))
    fields = dict(site_root="../..", recorded=True, desk=desk) if target == "amon_hen" else {}
    return render(edition["packet"], target=target, **fields, **edition["kwargs"], **more)[1]


def test_the_committed_flag_is_off_and_has_no_date():
    listed = json.loads(experiments.CONFIG.read_text())
    assert listed["flags"]["edition_close"] is False and listed["edition_close"] == dict(from_session=None)


def test_off_changes_no_byte(monkeypatch):
    """The page without the view is what it was: no line, no fold, and the undecided watches one under another."""
    plain = page(monkeypatch, desk=None, lines=LINES)
    assert plain == page(monkeypatch, desk={}, lines=LINES)
    assert "A record of" not in plain and 'The others could not be decided' not in plain
    assert ("<ul>" + "".join(f"<li><b>{line['label']}</b> — {line['text']}</li>" for line in LINES)
            + '</ul><p class="fine">Close: delayed.</p></section>') in plain
    assert views(one()) == [None]


@pytest.mark.parametrize("start, flag, there", [
    ("2027-02-10", True, True), ("2027-02-09", True, True), ("2027-02-11", True, False), ("2027-02-10", False, False),
    (None, True, False), ("soon", True, False)])
def test_only_from_its_day_on(switch, start, flag, there):
    switch(start, flag)
    assert views(one()) == [dict(day=VIEW["day"] | dict(clock="9:02 AM")) if there else None]


def test_a_day_without_trading_has_no_page_of_its_own(switch):
    switch(DAY)
    edition = one()
    edition["packet"]["run"]["session"]["trading_day"] = False
    assert views(edition) == [None]


def test_the_hour_is_that_of_the_day_page(switch):
    switch(DAY)
    edition = one()
    clock = views(edition)[0]["day"]["clock"]
    assert clock == amon_day.clock(edition["packet"]["run"]["target_time"]) == "9:02 AM"


def test_the_line(monkeypatch):
    assert ENDS in page(monkeypatch)
    without = page(monkeypatch).replace(ENDS, "</main>")
    assert without == page(monkeypatch, desk=None)


def test_undecided_tests_are_one_fold_and_decided_ones_stand(monkeypatch):
    found = page(monkeypatch, lines=LINES)
    assert found.count('<details class="proof">') - page(monkeypatch, desk=None, lines=LINES).count(
        '<details class="proof">') == 1
    part = re.search(r'<section class="since changed ended">.*?</section>', found, re.S)[0]
    assert part == (
        '<section class="since changed ended"><h2>How this session’s watches ended</h2><ul><li><b>Confirmation met</b> '
        '— “Gold stays lower”. Gold −3.10%.</li></ul><details class="proof"><summary style="padding:13px 0">The others '
        'could not be decided, each with its reason</summary><ul><li>“Silver turns”. No price was held.</li><li>2 '
        'other watches: not tests a rule can read.</li></ul></details><p class="fine">Close: delayed.</p></section>')


def test_only_undecided_tests_are_the_fold_alone(monkeypatch):
    part = re.search(r'<section class="since changed ended">.*?</section>', page(monkeypatch, lines=LINES[1:]), re.S)[0]
    assert "None of the watches could be decided, each with its reason" in part and part.count("<ul>") == 1


def test_decided_tests_alone_have_no_fold(monkeypatch):
    part = re.search(r'<section class="since changed ended">.*?</section>', page(monkeypatch, lines=LINES[:1]), re.S)[0]
    assert "<details" not in part


def test_the_legacy_page_never_has_it(monkeypatch, switch):
    before = page(monkeypatch, target="legacy", lines=LINES)
    switch(DAY)
    assert page(monkeypatch, target="legacy", lines=LINES) == before
    assert "A record of" not in before
    with pytest.raises(ValueError, match="desk views belong"):
        render(one()["packet"], desk=VIEW, **one()["kwargs"])
