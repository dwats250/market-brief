"""Fed decision days on the native page (MI-EDITORIAL-04): the calendar file, each moment of a decision day, silence."""
import copy
import json
import re
from datetime import date, datetime, timedelta, timezone

import pytest
from test_pipeline import fixture_packet, narrative

from market_brief import event_calendar, event_day, experiments
from market_brief.evidence import timestamp
from market_brief.fed_decision import decision_rows
from market_brief.render import render

COMMITTED = json.loads(event_calendar.CONFIG.read_text())
DAY, BEFORE, NEXT = "2026-12-09", "2026-12-08", "2026-12-10"
CLOCKS = {"PREMARKET": "14:02", "HOURLY_1300": "18:02", "HOURLY_1400": "19:02", "HOURLY_1500": "20:02",
          "CLOSE_1M": "21:02"}
PRINTS = {"PREMARKET": (-0.14, None, None), "HOURLY_1300": (-0.24, 0.12, 0.51), "HOURLY_1400": (-0.35, 0.12, 0.09),
          "HOURLY_1500": (-0.53, -0.14, 0.9), "CLOSE_1M": (0.01, 0.57, 2.36)}
STATEMENT = dict(id="fed-item-0", title="Federal Reserve issues FOMC statement", source_id="fed", status="AVAILABLE",
                 published_at=f"{DAY}T19:00:00+00:00")


@pytest.fixture(autouse=True)
def switch(tmp_path, monkeypatch):
    def write(on=True, start=BEFORE, composed=True):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps(dict(flags=dict(event_day=on, brief_composition=composed),
                                        event_day=dict(from_session=start))))
        monkeypatch.setattr(experiments, "CONFIG", path)
    write()
    return write


def packet(checkpoint, day=DAY, previous=BEFORE, following=NEXT, prints=None, statement=None, curve=None, effr=None,
           observed=None):
    target = f"{day}T{CLOCKS[checkpoint]}:30+00:00"
    at = observed or ("20:59" if checkpoint == "CLOSE_1M" else CLOCKS[checkpoint])
    values = zip(event_day.SYMBOLS, PRINTS[checkpoint] if prints is None else prints)
    # As recorded: until the close the next session is this one; after it this session counts as the previous one.
    session = dict(date=day, previous_session=day if checkpoint == "CLOSE_1M" else previous,
                   next_session=following if checkpoint == "CLOSE_1M" else day,
                   open=f"{day}T14:30:00+00:00", close=f"{day}T21:00:00+00:00")
    out = timestamp(target) >= timestamp(STATEMENT["published_at"]) if statement is None else statement
    return dict(
        run=dict(checkpoint=checkpoint, target_time=target, session=session),
        observations=[dict(id=f"{s}-intraday", topic=s, metric="premarket return", value=v, unit="%",
                           baseline="Alpaca IEX latest trade versus previous regular close", frequency="intraday",
                           observed_at=f"{day}T{at}:10+00:00", source_id="alpaca-iex",
                           status="DELAYED" if checkpoint == "CLOSE_1M" else "AVAILABLE")
                      for s, v in values if v is not None],
        context_items=[dict(STATEMENT)] if out else [],
        curve=dict(observed_at=curve or previous),
        rates=dict(funding=dict(effr=dict(date=effr or previous, target=[3.75, 4.0]))), rates_history={})


def day_so_far(*checkpoints, **more):
    return [packet(c, **more) for c in checkpoints]


# --- the calendar ---

def test_the_committed_calendar_is_valid_and_holds_what_the_feds_page_says():
    meetings = event_calendar.load()
    assert [m["decision_day"].isoformat() for m in meetings] == [
        "2026-12-09", "2027-01-27", "2027-03-17", "2027-04-28", "2027-06-09", "2027-07-28", "2027-09-15", "2027-10-27",
        "2027-11-17"]
    assert [m["decision_day"].month for m in meetings if m["projections"]] == [12, 3, 6, 9, 11]
    strategy = meetings[7]
    assert strategy["label"] == "Monetary Policy Strategy Meeting"
    assert strategy["statement"] is strategy["press_conference"] is strategy["minutes"] is None
    assert meetings[0]["statement"].astimezone(timezone.utc) == datetime(2026, 12, 9, 19, tzinfo=timezone.utc)
    assert meetings[2]["statement"].astimezone(timezone.utc).hour == 18  # New York's own clock, across the change
    assert meetings[0]["minutes"].isoformat() == "2026-12-30T14:00:00-05:00"
    assert {m["minutes_basis"] for m in meetings} == {"derived", None}
    assert "not stated on the calendar page" in COMMITTED["clocks"] and len(COMMITTED["note"]) == 2


@pytest.mark.parametrize("damage", [
    lambda c: c.update(schema="event-calendar.v2"), lambda c: c.update(extra=1), lambda c: c.pop("note"),
    lambda c: c.update(timezone="America/Chicago"), lambda c: c["source"].update(url="https://example.com/"),
    lambda c: c["source"].update(retrieved_on="30 December"), lambda c: c.update(meetings=[]),
    lambda c: c["meetings"].reverse(), lambda c: c["meetings"].append(dict(c["meetings"][-1])),
    lambda c: c["meetings"][0].update(decision_day="2026-12-32"),
    lambda c: c["meetings"][0].update(first_day="2026-11-8"),
    lambda c: c["meetings"][0].update(statement="2 PM"), lambda c: c["meetings"][0].update(statement=None),
    lambda c: c["meetings"][0].update(press_conference="13:30"), lambda c: c["meetings"][0].update(projections="yes"),
    lambda c: c["meetings"][0].pop("projections"), lambda c: c["meetings"][0].update(chair="x"),
    lambda c: c["meetings"].__setitem__(3, None)])
def test_any_defect_gives_no_calendar_and_no_error(damage, tmp_path, monkeypatch, capsys):
    broken = copy.deepcopy(COMMITTED)
    damage(broken)
    path = tmp_path / "calendar.json"
    path.write_text(json.dumps(broken))
    assert event_calendar.load(path) == () and "not used" in capsys.readouterr().out
    monkeypatch.setattr(event_calendar, "CONFIG", path)
    assert event_day.view(packet("PREMARKET")) is None


def test_a_missing_or_unreadable_calendar_is_quiet(tmp_path):
    assert event_calendar.load(tmp_path / "none.json") == ()
    (tmp_path / "bad.json").write_bytes(b"\xff{")
    assert event_calendar.load(tmp_path / "bad.json") == ()


# --- before ---

@pytest.mark.parametrize("edition", [
    packet("CLOSE_1M", BEFORE, "2026-12-07", DAY), packet("PREMARKET"), packet("HOURLY_1300")])
def test_the_eve_and_the_day_until_the_statement_lead_with_the_decision(edition):
    view = event_day.view(edition)
    assert view["since"] is None and view["ahead"]["first"] and view["ahead"]["title"] == "Fed decision"
    assert view["ahead"]["when"] == ("Wed, Dec 9 · statement 12:00 PM Vancouver time (2:00 PM ET) · press conference "
                                     "12:30 PM")
    assert re.sub(r" on \w{3}, Dec \d+", "", view["ahead"]["text"]) == (
        "The target range was 3.75–4.00%. What the market expects is not observed here. "
        "New economic projections are published with the statement.")


def test_an_ordinary_day_and_the_eve_before_its_close_say_nothing():
    assert event_day.view(packet("HOURLY_1500", BEFORE, "2026-12-07")) is None
    assert event_day.view(packet("CLOSE_1M", "2026-12-07", "2026-12-04", BEFORE)) is None
    assert event_day.view(packet("PREMARKET", "2026-12-11", NEXT, statement=True)) is None


def test_the_range_is_dated_only_from_the_pages_own_history_and_never_from_before_a_meeting():
    edition = packet("PREMARKET", "2027-01-27", "2027-01-26", statement=False, effr="2027-01-25")
    edition["rates"]["funding"]["effr"]["target"] = [4.0, 4.25]
    series = [dict(date="2026-12-09", target=[3.75, 4.0]), dict(date="2026-12-10", target=[4.0, 4.25]),
              dict(date="2027-01-25", target=[4.0, 4.25])]
    edition["rates_history"] = {"nyfed-effr": dict(series=series)}
    text = event_day.view(edition)["ahead"]["text"]
    assert text.startswith(
        "The target range was 4.00–4.25% on Mon, Jan 25, in force since Thu, Dec 10.") and "projections" not in text
    edition["rates_history"]["nyfed-effr"]["series"] = series[1:]
    assert event_day.view(edition)["ahead"]["text"].startswith(
        "The target range was 4.00–4.25% on Mon, Jan 25.")
    edition["rates"]["funding"]["effr"]["date"] = "2026-12-08"  # a rate from before the December decision
    assert event_day.view(edition)["ahead"]["text"] == "What the market expects is not observed here."
    edition["rates"] = {}
    assert event_day.view(edition)["ahead"]["text"] == "What the market expects is not observed here."


def test_minutes_days_have_a_lower_line_until_the_minutes_are_due():
    view = event_day.view(packet("PREMARKET", "2026-12-30", "2026-12-29", statement=False))
    assert not view["ahead"]["first"] and view["since"] is None
    assert view["ahead"]["when"] == "December 8–9 meeting · 12:00 PM Vancouver time (2:00 PM ET)"
    assert "three-week rule" in view["ahead"]["text"]
    assert event_day.view(packet("HOURLY_1400", "2026-12-30", "2026-12-29", statement=False)) is None


def test_a_strategy_meeting_assumes_no_statement_and_no_minutes():
    for edition in (packet("CLOSE_1M", "2027-10-26", "2027-10-25", "2027-10-27", statement=False),
                    packet("PREMARKET", "2027-10-27", "2027-10-26", statement=False),
                    packet("HOURLY_1500", "2027-10-27", "2027-10-26", statement=False),
                    packet("PREMARKET", "2027-11-17", "2027-11-16", statement=False)):
        view = event_day.view(edition)
        assert view is None or view["ahead"]["when"].startswith("Wed, Nov 17")


# --- after ---

def test_the_first_edition_after_the_statement_sets_its_prints_beside_the_last_ones_before():
    since = event_day.view(packet("HOURLY_1400"), day_so_far("HOURLY_1300", "PREMARKET"))["since"]
    assert [(r["topic"], r["then_display"], r["now_display"]) for r in since["rows"]] == [
        ("SPY", "−0.24%", "−0.35%"), ("QQQ", "+0.12%", "+0.12%"), ("GLD", "+0.51%", "+0.09%")]
    assert since["clock"] == "12:00 PM Vancouver time (2:00 PM ET)" and since["title"] == "Latest prints · 12:02 PM"
    assert since["basis"] == "change vs the Tue, Dec 8 close · tick and small figure at 11:02 AM, before the statement"
    assert since["item"] == dict(title=STATEMENT["title"], anchor="evidence-fed-item-0") and since["decision"] is None
    assert since["note"] == ("Prints either side of the 12:00 PM statement; the first edition after it was prepared at "
                             "12:02 PM. Not a measurement of the first minutes, and no cause is implied.")
    assert since["rates"] == ("The Treasury curve this page shows is dated Tue, Dec 8 and predates the statement. The "
                              "target range this page shows, 3.75–4.00%, is the one before it.")
    for r in since["rows"]:  # one scale: the bar runs from the common zero to the print
        assert 0 <= r["start"] <= 100 and 0 <= r["tick"] <= 100 and r["start"] + r["length"] <= 100.0001


def test_a_print_in_the_press_conference_says_so_and_only_then():
    earlier = day_so_far("HOURLY_1400", "HOURLY_1300")
    inside = event_day.view(packet("HOURLY_1500"), earlier)["since"]["note"]
    assert inside.endswith("This print falls during the press conference.") and "prepared at 12:02 PM" in inside
    assert "press conference" not in event_day.view(packet("CLOSE_1M"), earlier)["since"]["note"]


def test_the_close_is_measured_from_the_same_print_and_the_right_close():
    since = event_day.view(packet("CLOSE_1M"), day_so_far("HOURLY_1500", "HOURLY_1400", "HOURLY_1300"))["since"]
    assert [r["now_display"] for r in since["rows"]] == ["+0.01%", "+0.57%", "+2.36%"]
    assert [r["then_display"] for r in since["rows"]] == ["−0.24%", "+0.12%", "+0.51%"]
    assert since["basis"].startswith("delayed · change vs the Tue, Dec 8 close")


def morning(**more):
    return packet("PREMARKET", NEXT, DAY, statement=True, prints=(-0.92, None, -1.92), curve=DAY, **more)


def test_the_next_premarket_keeps_the_day_and_gives_its_own_prints_on_their_own_basis():
    earlier = day_so_far("CLOSE_1M", "HOURLY_1400", "HOURLY_1300")
    since = event_day.view(morning(), earlier)["since"]
    assert since["title"] == "Wed, Dec 9, near the close · 1:59 PM"
    assert [r["now_display"] for r in since["rows"]] == ["+0.01%", "+0.57%", "+2.36%"]
    assert not any(r["anchor_id"] for r in since["rows"])  # another edition's rows: not in this page's ledger
    assert "vs the Tue, Dec 8 close" in since["basis"]
    assert re.fullmatch(r"Premarket: SPY −0\.92% at 7:02 AM, GLD −1\.92% at 7:02 AM, vs the Wed, Dec 9 close\.",
                        since["premarket"])
    assert "dated Wed, Dec 9 and follows the statement" in since["rates"]
    assert "press conference" not in since["note"]
    quiet = morning()
    quiet["observations"] = []
    assert event_day.view(quiet, earlier)["since"]["premarket"] == ""
    assert event_day.view(morning(), earlier[1:]) is None  # no close edition


# --- silence ---

def test_without_the_earlier_print_nothing_is_estimated():
    now = packet("HOURLY_1500")
    assert event_day.view(now)["since"] is None
    assert event_day.view(now, day_so_far("HOURLY_1400"))["since"] is None   # only an edition after the statement
    assert event_day.view(now, day_so_far("PREMARKET"))["since"] is None     # not a regular-session print
    assert event_day.view(now, day_so_far("HOURLY_1300", day=BEFORE, previous="2026-12-07"))["since"] is None
    assert event_day.view(packet("HOURLY_1300"), [packet("HOURLY_1400")])["since"] is None  # a later edition is dropped


def test_a_row_without_both_prints_is_left_out_and_a_print_from_before_the_statement_is_not_after_it():
    since = event_day.view(packet("HOURLY_1400", prints=(-0.35, None, 0.09)), day_so_far("HOURLY_1300"))["since"]
    assert [r["topic"] for r in since["rows"]] == ["SPY", "GLD"]
    assert event_day.view(packet("HOURLY_1400", observed="18:59"), day_so_far("HOURLY_1300"))["since"] is None
    other = packet("HOURLY_1300")
    for row in other["observations"]:
        row["source_id"] = "another"
    assert event_day.view(packet("HOURLY_1400"), [other])["since"] is None


def test_no_statement_in_the_evidence_no_block_and_one_line_that_says_so():
    late = event_day.view(packet("HOURLY_1400", statement=False), day_so_far("HOURLY_1300"))
    assert late == dict(ahead=None, since=None, notice=dict(
        lead="Fed statement", when="due 12:00 PM Vancouver time (2:00 PM ET) · press conference 12:30 PM", link="",
        anchor="", text="This page was prepared before its sources held the statement.", same_day=True))
    projections = packet("HOURLY_1400")
    projections["context_items"][0]["title"] = "FOMC release economic projections from the December 8-9 FOMC meeting"
    assert event_day.view(projections, day_so_far("HOURLY_1300")) == late
    # the day is over for it: a next morning without the statement claims nothing
    assert event_day.view(packet("PREMARKET", NEXT, DAY, "2026-12-11", statement=False), day_so_far("CLOSE_1M")) is None


def test_a_statement_without_earlier_prints_keeps_its_clock_and_the_decision_the_run_read():
    bare = packet("HOURLY_1400")
    line = event_day.view(bare)["notice"]
    assert line["when"].startswith("12:00 PM Vancouver time") and line["link"] == ""
    assert line["text"] == "This page has no prints from both sides of the statement."
    at = timestamp(STATEMENT["published_at"])
    bare["observations"] += decision_rows(dict(lower=4.0, upper=4.25, change=25, prior=(3.75, 4.0)), at,
                                          at + timedelta(minutes=2))
    assert event_day.view(bare)["notice"]["text"] == "The target range is 4.00–4.25%, raised 25 bp from 3.75–4.00%."


def test_the_decision_is_stated_when_the_run_read_it():
    at = timestamp(STATEMENT["published_at"])

    def said(change, prior, target):
        now = packet("HOURLY_1400")
        now["observations"] += decision_rows(dict(lower=target[0], upper=target[1], change=change, prior=prior), at,
                                             at + timedelta(minutes=2))
        return event_day.view(now, day_so_far("HOURLY_1300"))["since"]
    raised = said(25, (3.75, 4.0), (4.0, 4.25))
    assert raised["decision"] == dict(text="The target range is 4.00–4.25%, raised 25 bp from 3.75–4.00%.",
                                      anchor="evidence-fed-target-upper")
    assert raised["rates"].endswith("predates the statement.")
    held = said(0, (3.75, 4.0), (3.75, 4.0))
    assert held["decision"]["text"] == "The target range is 3.75–4.00%, unchanged."
    assert "one before it" not in held["rates"]


def test_the_switch_and_its_date(switch):
    earlier = day_so_far("HOURLY_1300")
    for off in (dict(on=False), dict(start=NEXT), dict(start=None)):
        switch(**off)
        assert event_day.view(packet("HOURLY_1400"), earlier) is None and event_day.view(packet("PREMARKET")) is None


def test_a_defect_is_quiet(capsys):
    broken = packet("HOURLY_1400")
    broken["observations"][0]["observed_at"] = "not a time"
    assert event_day.view(broken, day_so_far("HOURLY_1300")) is None
    assert "Event day: left out" in capsys.readouterr().out


# --- under the deck ---

def test_one_line_under_the_deck_points_at_the_part_below():
    eve = event_day.view(packet("CLOSE_1M", BEFORE, "2026-12-07", DAY))["notice"]
    assert eve == dict(lead="Fed decision", when="Wed, Dec 9 · statement 12:00 PM Vancouver time (2:00 PM ET) · press "
                       "conference 12:30 PM", link="What this page holds", anchor="fed-ahead", same_day=False)
    today = event_day.view(packet("PREMARKET"))["notice"]
    assert today["lead"] == "Fed decision today" and today["when"].startswith("statement 12:00 PM Vancouver time")
    after = event_day.view(packet("HOURLY_1400"), day_so_far("HOURLY_1300"))["notice"]
    assert after == dict(lead="Fed statement", link="Prints before and after", anchor="fed-statement", same_day=True,
                         when="12:00 PM Vancouver time (2:00 PM ET) · press conference 12:30 PM")
    begun = event_day.view(packet("HOURLY_1500"), day_so_far("HOURLY_1300"))["notice"]
    assert begun["when"] == "12:00 PM Vancouver time (2:00 PM ET)"  # it is no longer ahead
    next_day = event_day.view(morning(), day_so_far("CLOSE_1M", "HOURLY_1400", "HOURLY_1300"))["notice"]
    assert next_day["when"].startswith("Wed, Dec 9 · 12:00 PM") and not next_day["same_day"]
    minutes = event_day.view(packet("PREMARKET", "2026-12-30", "2026-12-29", statement=False))
    assert minutes["ahead"] and minutes["notice"] is None  # a lower-rank line gets no notice


# --- the page ---

VIEW = dict(ahead=None, since=None)


def page(desk=None):
    built = fixture_packet()
    return render(built, narrative(), target="amon_hen", recorded=True, desk=desk)[1]


def test_the_page_draws_what_it_is_handed_and_not_a_byte_otherwise(switch):
    plain = page()
    assert page(dict(event_day=None)) == page(dict(event_day=dict(VIEW))) == plain and 'id="fed-' not in plain
    since = event_day.view(packet("HOURLY_1400"), day_so_far("HOURLY_1300"))["since"]
    drawn = page(dict(event_day=dict(VIEW, since=since)))
    block = re.search(r'<aside class="standouts" id="fed-statement".*?</aside>', drawn, re.S)[0]
    assert block.count('<div class="signed-row">') == 3 and 'role="img" aria-label="Latest prints · 12:02 PM' in block
    assert 'href="#evidence-fed-item-0"' in block and "The decision itself is not collected here." in block
    assert drawn.index(block) < drawn.index('<h2>What matters next</h2>')
    ahead = event_day.view(packet("PREMARKET"))["ahead"]
    first = page(dict(event_day=dict(VIEW, ahead=ahead)))
    assert '<h2>What matters next</h2><div class="para" id="fed-ahead"><b>Fed decision</b>' in first
    lower = page(dict(event_day=dict(VIEW, ahead=event_day.view(
        packet("PREMARKET", "2026-12-30", "2026-12-29", statement=False))["ahead"])))
    assert '<ul class="events" id="fed-ahead"><li><b>Fed minutes</b>' in lower
    noticed = page(dict(event_day=event_day.view(packet("HOURLY_1400"), day_so_far("HOURLY_1300"))))
    line = re.search(r'<p class="fine" id="fed-notice">.*?</p>', noticed, re.S)[0]
    assert line.startswith('<p class="fine" id="fed-notice"><b>Fed statement</b> · '
                           '12:00 PM Vancouver time (2:00 PM ET) · press conference 12:30 PM.')
    assert line.endswith('<a href="#fed-statement">Prints before and after</a></p>')
    assert noticed.index(line) < noticed.index('<div class="ah-clocks">') < noticed.index('id="fed-statement"')
    switch(composed=False)  # the parts belong to the composed page only
    assert 'id="fed-' not in page(dict(event_day=event_day.view(packet("HOURLY_1400"), day_so_far("HOURLY_1300"))))


def test_no_reader_word_names_a_cause_a_forecast_or_the_machinery():
    earlier = day_so_far("CLOSE_1M", "HOURLY_1500", "HOURLY_1400", "HOURLY_1300")
    views = [event_day.view(packet("PREMARKET")), event_day.view(packet("HOURLY_1500"), earlier),
             event_day.view(morning(), earlier)]
    text = json.dumps([v for v in views if v], default=str, ensure_ascii=False).lower()
    assert len([v for v in views if v]) == 3
    for word in ("because", "due to", "reaction", "in response", "after the fed raised", "switch", "flag", "campaign"):
        assert word not in text


def test_committed_switch_is_off():
    listed = json.loads((event_calendar.ROOT / "config/experiments.json").read_text())
    assert listed["flags"]["event_day"] is False and listed["event_day"] == {"from_session": None}
    assert date.fromisoformat(COMMITTED["source"]["retrieved_on"]) == date(2026, 12, 30)
