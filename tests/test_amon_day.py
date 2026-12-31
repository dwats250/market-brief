"""A day drawn from its record alone (`amon_day`), on invented days of February 2027 and one invented early close."""
import random
import re

import pytest
from session_cases import DAY, NEXT, OUT, case, grown, official, play, result, subject

from market_brief import amon_day
from market_brief.schedule import CHECKPOINTS
from market_brief.session_record import append

TUE, EARLY = "2027-02-09", "2027-11-26"
HREF = "sessions/2027-02-10/index.html"
SPY = (0.2, 0.1, -0.5, -1.6, -1.7, -1.8, -1.9, -2.0, -2.75)  # an invented path; from 9:01 more than a point below 8:01
QUIET = (0.2, 0.1, 0.15, 0.3, 0.25, 0.2, 0.35, 0.3, 0.28)
SECTORS = ("XLK", "XLF", "XLE", "XLI", "XLY", "XLP", "XLV", "XLU", "XLB", "XLRE", "XLC")
ENDS = f"{DAY}T21:00:00+00:00"
HOUR = f"{DAY}T15:30:00+00:00"


def served(_):
    return True


def nowhere(_):
    return False


def everywhere(value):
    return dict.fromkeys(SECTORS, value)


def editions(path=SPY, upto=9, reads=("PREMARKET", "OPEN_30M"), day=DAY, only=CHECKPOINTS, **more):
    """The first `upto` editions of a day, `path` its index prices; `more` gives an hour fields of its own."""
    return [case(clock, value, day=day, late=0 if clock == "CLOSE_1M" else 1, **(
        dict(read=f"The {clock[:4].lower()} words") if clock in reads else {}) | more.get(clock, {}))
        for clock, value in zip([c for c in CHECKPOINTS if c in only], path)][:upto]


def lines(*args, of=DAY, after=(), **more):
    return play(*editions(*args, **more), *after)[of]


morning = case("PREMARKET", 0.1, day=NEXT, read="The next words")
SHORT = [clock for clock in CHECKPOINTS if clock not in ("HOURLY_1300", "HOURLY_1400", "HOURLY_1500")]


def text(html):
    return re.sub(r"<[^>]+>", "", html)


# --- where it stands --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("spy, checkpoint, words", [
    (-2.65, "HOURLY_1300", "S&amp;P 500 down 2.65% at 11:01 AM"),
    (0.04, "HOURLY_1100", "S&amp;P 500 almost flat at 9:01 AM"),
    (1.6, "OPEN_30M", "S&amp;P 500 up 1.60% at 8:01 AM"), (-2.65, "CLOSE_1M", "S&amp;P 500 down 2.65% at the close"),
    (None, "PREMARKET", "No index price up to 7:01 AM")])
def test_state(spy, checkpoint, words):
    assert amon_day.state(play(case(checkpoint, spy))[DAY]) == words


def test_closed_without_figures_never_says_at_the_close():
    failed = lines(SPY, 8, after=[case("CLOSE_1M", error="ValueError: x", late=0)])
    assert amon_day.state(failed) == "S&amp;P 500 down 2.00% at 1:01 PM"


def test_the_state_of_a_closed_day_is_that_of_its_seal():
    """A closing edition run again stands below the seal; what the page said at the close, it goes on saying."""
    again = lines(after=[case("CLOSE_1M", -1.1, run="2", late=20)])
    assert amon_day.state(again) == amon_day.state(lines()) == "S&amp;P 500 down 2.75% at the close"


@pytest.mark.parametrize("prints, words", [
    (everywhere(-0.4), "All eleven sector funds lower."), (everywhere(0.4), "All eleven sector funds higher."),
    (everywhere(-0.4) | dict(XLP=0.3, XLU=0.2), "Two of eleven sector funds higher."),
    (everywhere(-0.4) | dict(XLP=0.0), "None of eleven sector funds higher."), (dict(XLK=0.4), "")])
def test_breadth(prints, words):
    assert amon_day.breadth(play(case("HOURLY_1100", -0.5, prints=prints))[DAY]) == words


def test_leads():
    assert [amon_day.leads(lines(SPY, n)) for n in range(1, 5)] == [False, False, False, True]
    assert amon_day.leads(lines(SPY, 8, after=[morning])) and not amon_day.leads(play(*editions(), morning)[NEXT])


def test_hours_and_days_are_vancouvers():
    assert amon_day.clock("2027-02-10T16:02:36.123456+00:00") == "9:02 AM"
    assert amon_day.clock("2027-07-14T15:01:00+00:00") == "8:01 AM" and amon_day.day_name(DAY) == "Wednesday"


# --- the path ---------------------------------------------------------------------------------------------------------

def boxes(html):
    """(left, right, top, bottom) of every label of a drawing, as wide as `text_width` thinks it at most."""
    for x, y, anchor, words in re.findall(
            r'<text[^>]* x="([\d.]+)" y="([\d.]+)"(?: text-anchor="(\w+)")?>([^<]+)</text>', html):
        width = amon_day.label_width(words)
        left = float(x) - (width / 2 if anchor == "middle" else 0)
        yield left, left + width, float(y) - 10, float(y) + 2


def test_index_marks_come_from_the_record_only():
    whole = lines()
    drawn, no_room = amon_day.path(whole)
    assert drawn.count('class="sdp-move"') == 2 and "9:01 −1.60%" in drawn and "8:01 −0.50%" in drawn and not no_room
    without, _ = amon_day.path([line for line in whole if line["kind"] != "index"])
    assert 'class="sdp-move"' not in without and "◆" not in without


def test_the_key_says_only_what_is_drawn():
    assert "○&nbsp;our&nbsp;reads; ◆&nbsp;moved a point or more." in amon_day.path(lines())[0]
    turned = amon_day.path(lines((0.4, 0.3, 0.5, -0.3), 4, reads=("OPEN_30M",)))[0]
    assert "○&nbsp;our&nbsp;read; ◆&nbsp;clearly on the other side." in turned
    assert "○" not in amon_day.path(lines(QUIET, 4, reads=()))[0]


def test_official_closes_are_named_only_of_a_day_that_closed():
    assert "delayed, not official closes. Dotted" in amon_day.path(lines())[0]
    for day in (lines(SPY, 8), lines(SPY, 8, after=[morning])):  # running, and closed by nobody
        assert "delayed. Dotted" in amon_day.path(day)[0]


def test_a_mark_without_room_is_a_sentence_under_the_drawing(monkeypatch):
    monkeypatch.setattr(amon_day, "place", lambda *a: None)
    drawn, no_room = amon_day.path(lines(SPY, 5))
    assert no_room == ["S&amp;P 500 from −0.50% at 8:01 to −1.60% at 9:01."]
    assert "9:01 −1.60%" not in drawn and 'class="sdp-move"' not in drawn and "◆" not in drawn
    turned = amon_day.path(lines((0.4, 0.3, 0.5, -0.3, -0.2), 5))[1]
    assert turned == ["S&amp;P 500 from +0.50% at 8:01 to −0.30% at 9:01, the other side of Tuesday’s close."]


def test_a_mark_of_a_run_that_was_done_again_keeps_its_own_figure():
    """The path has one point an hour, the newest run's; the mark of the earlier run would name another figure."""
    twice = play(*editions(SPY, 4), case("HOURLY_1100", -0.7, run="2", late=9))[DAY]
    drawn, no_room = amon_day.path(twice)
    assert no_room == ["S&amp;P 500 from −0.50% at 8:01 to −1.60% at 9:01."] and "−0.70%" in drawn


@pytest.mark.parametrize("seed", range(40))
def test_labels_do_not_touch(seed):
    dice, value, path = random.Random(seed), 0.0, []
    for _ in range(dice.choice((4, 6, 9, 9))):
        value += dice.gauss(0, dice.choice((0.15, 0.6, 1.4)))
        path.append(round(value, 2))
    reads = dice.choice(((), ("OPEN_30M",), ("PREMARKET", "OPEN_30M")))
    late = [case("CLOSE_1M", value, late=23)] if dice.random() < 0.3 and len(path) < 9 else []
    found = list(boxes(amon_day.path(lines(path, len(path), reads=reads, after=late))[0]))
    assert len(found) >= 5
    for number, (left, right, top, bottom) in enumerate(found):
        assert 0 <= left and right <= 358 and top >= 0 and bottom <= 108
        for other in found[number + 1:]:
            assert right <= other[0] or other[1] <= left or bottom <= other[2] or other[3] <= top


def test_an_early_close_ends_the_axis_there_and_says_it():
    short = lines(SPY[:6], 6, day=EARLY, of=EARLY, only=SHORT)
    drawn = amon_day.path(short)[0]
    assert "The exchange closed three hours early." in drawn and ">11 AM</text>" in drawn and "noon" not in drawn
    assert "The exchange closes three hours early." in amon_day.path(lines(
        SPY[:5], 5, day=EARLY, of=EARLY, only=SHORT))[0]
    assert "early" not in amon_day.path(lines())[0] and ">noon</text>" in amon_day.path(lines())[0]


def test_the_axis_follows_the_exchange_when_only_new_york_changes_its_clock():
    drawn = amon_day.path(lines(SPY, 9, day="2027-07-14", of="2027-07-14"))[0]
    assert [t for t in re.findall(r'class="sdp-axis"[^>]*>([^<]+)<', drawn)] == ["7 AM", "9", "11", "1 PM"]


def test_one_price_is_no_path():
    assert amon_day.path(lines(SPY, 1)) == ("", [])


# --- the quiet sentence -----------------------------------------------------------------------------------------------

BESIDE = (0.2, 0.1, 0.15, 1.3, 1.2, 1.25)
quiet_days = {
    "two reads, nothing, closed": (lines(QUIET), "Beyond our two reads, our rules marked nothing on Wednesday."),
    "one read, one mark, open": (lines(BESIDE, 6, reads=("OPEN_30M",)), (
        "Beyond our read and what is marked above, our rules have marked nothing up to 11:01 AM.")),
    "no read": (lines(QUIET, reads=()), "Our rules marked nothing on Wednesday."),
    "a release": (lines(QUIET, reads=(), PREMARKET=dict(official=[official()])), (
        "Beyond what is marked above, our rules marked nothing on Wednesday.")),
    "never closed": (lines(QUIET, 8, after=[morning]), (
        "Beyond our two reads, our rules have marked nothing up to 1:01 PM.")),
    "a subject": (lines(QUIET, OPEN_30M=dict(subjects=[subject("cleared")])), ""),
    "a hidden subject": (lines(QUIET, OPEN_30M=dict(subjects=[subject()])), ""),
    "something that stood out": (lines(QUIET, OPEN_30M=dict(standouts=[dict(key="a/b", text="t", detail="d")])), ""),
    "the rules off": (lines(QUIET, **{c: dict(subject_rules="off") for c in CHECKPOINTS}), ""),
    "one rule failed": (lines(QUIET, OPEN_30M=dict(subject_rules="failed", read="Words")), ""),
    "facts that could not be taken": (lines(QUIET, HOURLY_1200=dict(error="ValueError: x")), ""),
    "no opening edition": (lines(QUIET, 8, only=[c for c in CHECKPOINTS if c != "OPEN_30M"]), "")}


@pytest.mark.parametrize("day", quiet_days)
def test_quiet(day):
    found, words = quiet_days[day]
    assert text(amon_day.quiet(found)) == words


# --- still open, the hours, the foot, the lines that name a day -------------------------------------------------------

def watched(*ends, **more):
    return dict(headline="Words", tests=[dict(condition=f"Condition {n}", confirm=f"Confirm {n}", changes=f"Change {n}",
                                              ends=end, phrase="Through the opening hour" if end == HOUR
                                              else "Into the close") for n, end in enumerate(ends)]) | more


def test_a_watch_runs_until_its_end_has_come():
    day = dict(PREMARKET=dict(read=watched(HOUR, ENDS)), OPEN_30M=dict(read=watched(ENDS)))
    at_eight, at_nine, closed = (amon_day.open_part(lines(SPY, n, **day), served) for n in (3, 4, 9))
    assert "Condition 0" in at_eight and text(at_eight).startswith("Still openas of 8:01 AM")
    assert "The watches of our two reads" in at_eight and "run to the end of the first hour or to the close" in at_eight
    assert "Through the opening hour" not in at_nine and "Confirm 1" in at_nine and "Change 1" in at_nine
    assert "run to the close" in at_nine and closed == ""


def test_the_watches_of_one_read_are_named_by_its_hour():
    one = amon_day.open_part(lines(SPY, 4, reads=(), OPEN_30M=dict(read=watched(ENDS, ENDS))), served)
    assert "The 8:01 read’s watches" in one and "run to the close" in one
    single = amon_day.open_part(lines(SPY, 4, reads=(), OPEN_30M=dict(read=watched(ENDS))), served)
    assert "The 8:01 read’s watch<" in single and "runs to the close" in single


def test_a_watch_that_outlives_the_session_is_still_open_at_its_close():
    after = amon_day.open_part(lines(OPEN_30M=dict(read=watched(ENDS, f"{NEXT}T14:00:00+00:00"))), served)
    assert "Condition 1" in after and "Condition 0" not in after and "as of 2:01 PM" in after
    assert "runs to Thu, Feb 11, 7:00 AM" in after


def test_the_hours_lead_to_their_editions_and_name_a_new_read():
    row = amon_day.hours(lines(SPY, 4), served)
    assert re.findall(r'href="([^"]+)"[^>]*>([^<]+)</a>', row) == [
        (f"../../editions/{DAY}-{name}/index.html", clock) for name, clock in
        (("premarket", "7:01"), ("open-1m", "7:32"), ("open-30m", "8:01"), ("hourly-1100", "9:01"))]
    assert row.count('class="sdp-new"') == 2 and "Bold: a new read." in row and "There is no" not in row
    assert "<a" not in amon_day.hours(lines(SPY, 4), nowhere) and "9:01" in amon_day.hours(lines(SPY, 4), nowhere)


def test_missing_hours_are_named():
    gone = [c for c in CHECKPOINTS if c not in ("HOURLY_1300", "HOURLY_1400")]
    assert "When the day closed there was no 11:01 or 12:01 edition." in amon_day.hours(
        lines(SPY[:7], 7, only=gone), served)
    assert "There is no 11:01 or 12:01 edition." in amon_day.hours(lines(SPY[:6], 6, only=gone), served)
    gone = [c for c in CHECKPOINTS if c not in ("OPEN_1M", "HOURLY_1300", "HOURLY_1400")]
    assert "There is no 7:31, 11:01 or 12:01 edition." in amon_day.hours(lines(SPY[:5], 5, only=gone), served)
    # A closed page says it for good, and an edition may yet come: so only how it was at the seal.
    closed = amon_day.hours(lines(SPY, 8, after=[morning]), served)
    assert "When the day closed there was no 2:01 edition." in closed and "There is no" not in closed
    late = lines(SPY, after=[case("HOURLY_1200", -1.8, late=300)], only=[c for c in CHECKPOINTS if c != "HOURLY_1200"])
    assert "When the day closed there was no 10:01 edition." in amon_day.hours(late, served)
    assert "There is no" not in amon_day.hours(lines(SPY, 8), served)                       # the close may yet come


def test_an_hour_that_was_run_twice_is_one_hour():
    twice = play(*editions(SPY, 3), case("OPEN_30M", -0.6, run="2", late=9, read="Other words"))[DAY]
    assert re.findall(r">([\d:]+)</a>", amon_day.hours(twice, served)) == ["7:01", "7:32", "8:09"]


@pytest.mark.parametrize("again", [
    case("HOURLY_1100", error="ValueError: x", run="2", late=8), case("HOURLY_1100", None, run="2", late=8),
    case("HOURLY_1100", None, run="2", late=8, prints=dict(XLK=0.4))])
def test_an_hour_run_again_without_its_prices_takes_nothing_back(again):
    """The page had said 9:01, then said 8:01, and a watch of the first hour that had ended stood open again."""
    day = dict(OPEN_30M=dict(read=watched(HOUR, ENDS)))
    once, twice = (drawn(play(*editions(SPY, 4, **day), *more)[DAY])["now"] for more in ((), (again,)))
    assert "down 1.60% at 9:01 AM" in twice["state"] and "Condition 0" not in twice["open"]
    assert {name for name in once if once[name] != twice[name]} <= {"quiet"}
    with_prices = play(*editions(SPY, 4, **day), case("HOURLY_1100", -1.7, run="2", late=8))[DAY]
    assert "down 1.70% at 9:08 AM" in amon_day.state(with_prices)


def test_a_read_made_again_shows_its_watches_once():
    day = editions(SPY, 3, OPEN_30M=dict(read=watched(ENDS)))
    again = case("OPEN_30M", -0.6, run="2", late=9, read=watched(ENDS))
    one = amon_day.open_part(play(*day, again)[DAY], served)
    assert one.count("Condition 0") == 1 and "The 7:01 read" not in one and "The 8:09 read’s watch<" in one
    both = editions(SPY, 3, PREMARKET=dict(read=watched(ENDS)), OPEN_30M=dict(read=watched(ENDS)))
    assert "The watches of our two reads" in amon_day.open_part(play(*both, again)[DAY], served)
    refused = case("OPEN_30M", -0.6, run="2", late=9)  # no read came in its place: the first one's still run
    assert "The 8:01 read’s watch<" in amon_day.open_part(play(*day, refused)[DAY], served)


def test_foot():
    assert "Closed after the 2:01 PM edition.</b> Nothing above changes." in amon_day.foot(lines())
    sealed = amon_day.foot(lines(SPY, 8, after=[morning]))
    assert ("No closing edition.</b> Last prices 1:01 PM. Closed by the next session’s first edition, Thu, Feb 11, "
            "7:01 AM. Nothing above changes.") in sealed
    failed = amon_day.foot(lines(SPY, 8, after=[case("CLOSE_1M", error="ValueError: x", late=0)]))
    assert "Closed after the 2:01 PM edition.</b> Last prices 1:01 PM." in failed
    running = amon_day.foot(lines(SPY, 4))
    assert "Last prices" not in running and "A line is added, never rewritten" in running
    assert "closes after the last, about 2 PM." in running
    assert "about 11 AM." in amon_day.foot(lines(SPY[:4], 4, day=EARLY, of=EARLY, only=SHORT))


def test_a_day_without_any_price_has_no_last_ones():
    blind = lines([None] * 8, 8, after=[morning])
    assert "Last prices" not in amon_day.foot(blind) and amon_day.state(blind) == "No index price up to 1:01 PM"


def test_naming():
    running = amon_day.naming(lines(SPY, 4), HREF)
    assert "Wednesday so far: S&amp;P 500 down 1.60% at 9:01 AM" in running and f'href="{HREF}"' in running
    closed = amon_day.naming(lines(QUIET, day=TUE, of=TUE), HREF)
    assert "Tuesday: S&amp;P 500 up 0.28% at the close" in closed and "<small" not in closed


def test_the_second_line_names_what_the_day_had():
    release = dict(PREMARKET=dict(official=[official()]))
    assert "<small" in amon_day.naming(lines(**release), HREF)
    assert text(amon_day.naming(lines(**release), HREF)).endswith("at the closeConsumer prices")
    never = amon_day.naming(lines(SPY, 8, after=[morning], **release), HREF)
    assert text(never) == "Wednesday: S&amp;P 500 down 2.00% at 1:01 PMNo closing edition · Consumer prices"
    found = dict(OPEN_30M=dict(subjects=[subject("cleared")]), PREMARKET=dict(official=[official()]))
    assert text(amon_day.naming(lines(**found), HREF)).endswith("The index rose, its average company fell")
    assert "average company" not in amon_day.naming(lines(OPEN_30M=dict(subjects=[subject()])), HREF)
    odd = official(key="x/1", name="A <new> report")
    assert "A &lt;new&gt; report" in amon_day.naming(lines(PREMARKET=dict(official=[odd])), HREF)


def test_what_names_a_day_on_home_carries_its_own_style():
    """Home wears the styles of the newest edition, which know nothing of this block."""
    block = amon_day.naming(lines(), HREF)
    assert "class=" not in block and block.startswith("<a style=") and "var(--teal)" in block
    assert block.count("<a ") == 1 and "min-height:44px" in block


@pytest.mark.parametrize("part", [
    amon_day.state, amon_day.breadth, lambda d: amon_day.path(d)[0], amon_day.quiet, amon_day.foot,
    lambda d: amon_day.open_part(d, served), lambda d: amon_day.hours(d, served)])
def test_words_from_the_record_cannot_be_markup(part):
    bad = "<b>x</b>&\"'"
    day = lines(SPY, 5, OPEN_30M=dict(read=watched(ENDS, headline=bad) | dict(tests=[dict(
        condition=bad, confirm=bad, changes=bad, ends=ENDS, phrase=bad)])))
    assert "<b>x</b>" not in part(day)


# --- the page: lines that are added, free parts, a frame that never moves ---------------------------------------------

NEAR = [("day", TUE), ("day", NEXT), ("week", "2027-02-12")]
RISE = (0.2, 0.3, 0.8, 0.6, -0.4, -0.45, -0.5, -0.55, -0.7)
METALS = dict(headline="Metals lead the fall", cites=["SPY", "GLD", "XLI"], tests=[dict(ends=ENDS)],
              take="Gold leads the fall; GLD recovering by the close would show it wrong.")
FELL = everywhere(-0.4) | dict(GLD=-2.0)
WATCH = f"watch-live-open_30m-{DAY}-1-1"
CPI = "bls-cpi-2027-02-10t13-30-00-00-00"
ident = "2027-02-10-{}".format


def every_hour(upto=9, gold=-3.1, **more):
    """A day with a release, a refused and an accepted read, a finding that turns, and an answer to all of it."""
    prints = {clock: dict(prints=FELL) for clock in CHECKPOINTS}
    prints["CLOSE_1M"] = dict(prints=FELL | dict(GLD=gold), results=[result(WATCH)], results_note="Close: delayed.")
    prints["PREMARKET"] |= dict(official=[cpi()])
    prints["OPEN_30M"] |= dict(read=METALS, subjects=[subject("cleared")], standouts=[
        dict(key="a/b", text="t", detail="d")])
    return editions(RISE, upto, reads=(), **{clock: row | more.get(clock, {}) for clock, row in prints.items()})


def cpi(**more):
    return official(rows=[dict(measure="CPI-U all items, monthly change", value=0.9, unit="percent change"), dict(
        measure="CPI-U all items less food and energy, monthly change", value=0.6, unit="percent change")]) | more


tomorrow = case("PREMARKET", 0.1, day=NEXT, read="The next words", results=[result(WATCH, "Not decided", "x")],
                verdicts=[dict(test=WATCH, verdict="strengthened", text="Gold ended lower.")])
too_late = case("HOURLY_1400", -0.5, run="2", late=200, results=[])
whole_day = play(*every_hour(), tomorrow)[DAY]


def drawn(found=whole_day, near=(), at=served):
    return amon_day.draft(found[0]["session"], found, list(near), at)


def html_of(draft, name):
    return next(html for ident, _, _, html in draft["inserts"] if ident == name)


def test_lines_and_their_places():
    got = drawn()
    assert [(i[0].removeprefix(f"{DAY}-"), i[1]) for i in got["inserts"]] == [
        ("premarket/no-read", "said"), ("premarket/official/" + CPI, "releases"), ("open-30m/read", "said"),
        ("open-30m/subject/beneath", "found"), ("hourly-1200/subject/beneath/turned", "found"),
        ("close-1m/result/2027-02-10/rule", "ended"), ("close-1m/seal", "foot"), ("close-1m/seal#beneath", "found"),
        (f"{NEXT}-premarket/result/2027-02-10/analyst", "added")]
    assert got["name"] == f"sessions/{DAY}/index.html" and got["seal"] is True
    assert not drawn(play(*every_hour(8))[DAY])["seal"]


def test_only_lines_with_page_true_become_inserts():
    by_id = {line["id"]: line for line in whole_day}
    assert {line["kind"] for line in whole_day} == {
        "open", "edition", "read", "no_read", "official", "index", "subject", "standout", "result", "seal"}
    assert {i[0].split("#")[0] for i in drawn()["inserts"]} == {k for k, line in by_id.items() if line["page"]}
    hidden = lines(RISE, OPEN_30M=dict(subjects=[subject()]))
    assert not any("beneath" in i[0] for i in drawn(hidden)["inserts"])


def test_a_line_that_nobody_can_word_is_not_left_out_in_silence():
    with pytest.raises(ValueError, match="no words for a line of the kind riddle"):
        drawn([*whole_day, dict(whole_day[-1], id="2027-02-11-premarket/riddle", kind="riddle")])


@pytest.mark.parametrize("upto", range(1, 9))
def test_an_hour_later_the_old_lines_are_the_same_text(upto):
    early, late = drawn(play(*every_hour(upto))[DAY]), drawn()
    assert early["inserts"] and early["first"] == late["first"]
    for ident, part, after, html in early["inserts"]:
        assert (ident, part, after, html) in late["inserts"]


def test_ids_and_hours_pass_the_scans():
    page = grown(drawn(near=NEAR))
    for never in (r"PREMARKET|OPEN_\d|HOURLY_|CLOSE_1M", r"live-|watch-", r"\d+\.\d+ points \(", r"T\d\d:\d\d:\d\d\.\d",
                  r"\d USD\b", r"/home/|~/"):
        assert not re.search(never, page), never
    for ident, _, _, html in drawn()["inserts"]:
        line = next(line for line in whole_day if line["id"] == ident.split("#")[0])
        assert re.search(r'<time datetime="([^"]*)"', html)[1] == line["known_at"][:19] + "+00:00", ident


def test_a_later_line_follows_its_finding_and_the_closing_figure_follows_it():
    after = {i[0].partition("/")[2]: i[2] for i in drawn()["inserts"]}
    assert after["subject/beneath/turned"] == ident("open-30m/subject/beneath")
    assert after["seal#beneath"] == ident("hourly-1200/subject/beneath/turned")
    page = drawn()
    assert "Later. The index had turned lower: −0.40%." in text(html_of(page, after["seal#beneath"]))
    assert text(html_of(page, ident("close-1m/seal#beneath"))) == "2:01At the close −0.70%."
    stayed = drawn(lines(QUIET, OPEN_30M=dict(subjects=[subject("cleared")])))
    assert not any("#" in i[0] for i in stayed["inserts"])


def test_the_title_and_heading_never_move():
    first = drawn()["first"]
    assert "<title>Wednesday, February 10, 2027 · Amon Hen</title>" in first
    assert re.findall(r"<h1[^>]*>(.*?)</h1>", first) == ["Wednesday, Feb 10"]


def test_the_form_of_a_page_that_grows():
    first = drawn()["first"]
    assert re.findall(r'data-(?:now|part|end)="(\w+)"', first) == [
        "pill", "state", "releases", "releases", "found", "found", "quiet", "open", "said", "said", "since", "ended",
        "ended", "figures", "hours", "foot", "foot", "added", "added"]
    assert first.count("<nav data-near") == 1 and "data-line" not in first and "data-seal" not in re.sub(
        r"<style.*?</style>", "", first, flags=re.S)
    assert set(drawn()["now"]) == {"pill", "state", "quiet", "open", "since", "figures", "hours"}


def test_home_links_find_their_place():
    first = drawn()["first"]
    assert first.count('id="sources-coverage"') == 1 and first.index('id="sources-coverage"') < first.index("</main>")
    assert ("Interpretation is model-assisted; observed rows are deterministic. Each edition lists its own sources."
            in first)


def test_first_style_serves_every_later_line():
    known = set(re.findall(r"\.([a-zA-Z][\w-]*)", "".join(re.findall(r"<style>(.*?)</style>", drawn()["first"], re.S))))
    kinds = [whole_day, play(*every_hour(gold=1.0), tomorrow, too_late)[DAY], failed_day, never_closed,
             lines(SPY, 5, OPEN_30M=dict(read=watched(ENDS)))]
    for day in kinds:
        page = drawn(day)
        body = "".join([*page["now"].values(), *(i[3] for i in page["inserts"])])
        assert {name for names in re.findall(r'class="([^"]*)"', body) for name in names.split()} <= known


def test_every_figure_of_the_free_parts_is_in_the_record():
    figures = {amon_day.signed(row["value"]) for line in whole_day for row in line.get("rows") or []}
    free = text("".join(drawn()["now"].values()))
    found = set(re.findall(r"[−+]\d+\.\d\d%", free))
    assert len(found) >= 5 and found <= figures


failed_day = play(*every_hour(8), case("CLOSE_1M", error="ValueError: x", late=0))[DAY]
never_closed = play(*every_hour(8), tomorrow)[DAY]


@pytest.mark.parametrize("day, words", [
    (whole_day, "Closed 2:01 PM"), (play(*every_hour(4))[DAY], "So far, to 9:01 AM"),
    (never_closed, "No closing edition"), (failed_day, "Closed 2:01 PM")])
def test_the_word_beside_the_date(day, words):
    assert text(drawn(day)["now"]["pill"]) == words


# --- what each line says ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("basis, words", [
    ("synthesis_rejected", "No read. Our own checks refused it."),  # this one alone is a refusal of ours
    ("synthesis_unavailable", "No read. The analysis could not be completed."),
    ("price_sources_unavailable", "No read. The price sources were unavailable, so none was asked for."),
    ("synthesis_not_accepted", "No read. The analysis was not accepted."),
    ("no_accepted_analysis", "No read. No analysis of this session had been accepted."), (None, "No read."),
    ("a new one", "No read.")])
def test_a_missing_read_gives_its_own_reason(basis, words):
    day = play(case("PREMARKET", 0.2, no_read=basis))[DAY]
    assert text(html_of(drawn(day), ident("premarket/no-read"))) == "What we said7:01" + words


def test_an_hour_that_never_came_is_no_refusal():
    day = play(case("OPEN_30M", -0.5, read="Words"))[DAY]
    said = [i for i in drawn(day)["inserts"] if i[1] == "said"]
    assert text(said[0][3]) == "What we said7:01No edition came at this hour, and no reading. Noted at 8:01 AM."
    assert "Our own checks" not in said[0][3] and "<h2" not in said[1][3] and "Words" in said[1][3]


def test_the_words_of_a_read_are_quoted_and_lead_to_their_edition():
    html = html_of(drawn(), ident("open-30m/read"))
    assert text(html) == ("8:01“Metals lead the fall”“Gold leads the fall; GLD recovering by the close would show it "
                          "wrong.”")
    assert f'href="../../editions/{DAY}-open-30m/index.html"' in html
    assert "<a " not in html_of(drawn(at=nowhere), ident("open-30m/read"))
    bare = play(case("OPEN_30M", -0.5, read=dict(headline="Only <b>words</b>", take="")))[DAY]
    bare = html_of(drawn(bare), ident("open-30m/read"))
    assert text(bare).endswith("“Only &lt;b&gt;words&lt;/b&gt;”")


def test_a_run_done_again_says_so_beside_the_first():
    twice = play(*every_hour(3), case("OPEN_30M", 0.7, run="2", late=9, read="Other words"))[DAY]
    said = [text(i[3]) for i in drawn(twice)["inserts"] if i[1] == "said"]
    assert said[-1] == "8:09“Other words”The 8:01 edition was made again at 8:09 AM, with this read."


@pytest.mark.parametrize("name, rows, period, words", [
    ("Consumer Price Index", [("CPI-U all items, monthly change", 0.9, "percent change"), (
        "CPI-U all items less food and energy, monthly change", 0.6, "percent change")], "January 2027",
     "Out at 6:30: consumer prices +0.9% in January, +0.6% without food and energy; on our 7:01 page."),
    ("Consumer Price Index", [("CPI-U all items, monthly change", 0.9, "percent change")], "January 2027",
     "Out at 6:30: consumer prices +0.9% in January; on our 7:01 page."),
    ("Consumer Price Index", [("CPI-U all items, 12-month change", 0.9, "percent change")], "January 2027",
     "Out at 6:30: Consumer Price Index, January 2027; on our 7:01 page."),
    ("Producer Price Index", [("PPI final demand, monthly change", -0.7, "percent change"), (
        "PPI final demand less foods, energy and trade services, monthly change", 0.8, "percent change")],
     "January 2027", "Out at 6:30: producer prices −0.7% in January, +0.8% without foods, energy and trade services; "
     "on our 7:01 page."),
    ("Employment Situation", [("nonfarm payroll change", 11, "thousand jobs"), ("unemployment rate", 7.7, "percent")],
     "January 2027", "Out at 6:30: payrolls +11k in January, unemployment 7.7%; on our 7:01 page."),
    ("Job Openings and Labor Turnover", [("job openings level", 3.3, "million openings")], "December 2026",
     "Out at 6:30: 3.3m job openings in December; on our 7:01 page."),
    ("Productivity and Costs", [("nonfarm business labor productivity", 5.5, "percent change"), (
        "nonfarm business unit labor costs", -4.4, "percent change")], "Q4 2026",
     "Out at 6:30: labor productivity +5.5% in Q4 2026, unit labor costs −4.4%; on our 7:01 page."),
    ("Gross Domestic Product", [("real GDP, annual rate", 6.6, "percent change")], "Q4 2026",
     "Out at 6:30: real GDP +6.6% in Q4 2026, at an annual rate; on our 7:01 page."),
    ("Personal Income and Outlays", [("personal income", 0.9, "percent change"), (
        "personal consumption expenditures", 0.8, "percent change")], "December 2026",
     "Out at 6:30: personal income +0.9% in December, consumer spending +0.8%; on our 7:01 page."),
    ("International Trade in Goods and Services", [("goods and services balance", -11.1, "USD billions")],
     "December 2026", "Out at 6:30: the balance of trade −$11.1bn in December; on our 7:01 page."),
    ("Statistics Canada Labour Force Survey", [("Canadian employment change", 1100, "persons"), (
        "Canadian unemployment rate", 9.9, "percent")], "January 2027",
     "Out at 6:30: Canadian employment +1,100 persons in January, unemployment 9.9%; on our 7:01 page."),
    ("FOMC target range", [("federal funds target range, lower limit", 7.25, "% target rate"), (
        "federal funds target range, upper limit", 7.5, "% target rate"), ("target range change", 25, "bp")],
     "February 2027", "Out at 6:30: the Fed’s statement. It raised its target range by 25 bp, to 7.25–7.50%; on our "
     "7:01 page."),
    ("FOMC target range", [("federal funds target range, lower limit", 7.25, "% target rate"), (
        "federal funds target range, upper limit", 7.5, "% target rate"), ("target range change", 0, "bp")],
     "February 2027", "Out at 6:30: the Fed’s statement. It left its target range at 7.25–7.50%; on our 7:01 page."),
    ("Federal Reserve issues FOMC statement", [], None,
     "Out at 6:30: the Fed’s statement. Our 7:01 page listed it and did not say what was decided."),
    ("Minutes of the Federal Open Market Committee, invented", [], None,
     "Out at 6:30: Minutes of the Federal Open Market Committee, invented; on our 7:01 page.")])
def test_a_release_has_one_sentence_a_family(name, rows, period, words):
    found = official(key="x/1", name=name, period=period, rows=[
        dict(measure=measure, value=value, unit=unit) for measure, value, unit in rows])
    day = play(case("PREMARKET", 0.2, official=[found]))[DAY]
    assert text(html_of(drawn(day), ident("premarket/official/x-1"))) == words


@pytest.mark.parametrize("order", [1, -1])
def test_a_revised_figure_of_an_earlier_month_is_not_the_new_one(order):
    rows = [dict(measure="nonfarm payroll change", value=11, unit="thousand jobs"),
            dict(measure="nonfarm payroll change", value=-77, unit="thousand jobs", period="December 2026")]
    day = play(case("PREMARKET", 0.2, official=[official(key="x/1", name="Employment Situation", rows=rows[::order])]))
    said = text(html_of(drawn(day[DAY]), ident("premarket/official/x-1")))
    assert "payrolls +11k in January;" in said and "77" not in said


def test_a_release_of_the_day_before_carries_its_day():
    day = play(case("PREMARKET", 0.2, official=[cpi(published="2027-02-09T21:30:00+00:00")]))[DAY]
    assert "Out Tue, Feb 9, 2:30 PM: consumer prices" in text(
        html_of(drawn(day), ident("premarket/official/" + CPI)))


def test_every_family_of_the_cards_has_a_sentence_of_its_own():
    from market_brief import actuals, bea_values, fed_decision
    cards = {*(family["title"] for family in actuals.FAMILIES.values()), fed_decision.TOPIC, *bea_values.METRICS,
             "Statistics Canada Labour Force Survey"}
    assert cards == set(amon_day.RELEASES)


def test_only_undecided_watches_are_one_folded_line():
    undecided = [result(WATCH, "Not decided", "x", text="No price was held.")]
    day = play(*every_hour(CLOSE_1M=dict(results=undecided)))[DAY]
    html = html_of(drawn(day), ident("close-1m/result/2027-02-10/rule"))
    assert "None of the watches could be decided" in html and "each with its reason" in html
    assert "No price was held." in html and "Not decided" not in html
    assert [name.partition("each")[0] for name in folds(html)[0]] == [
        "None of the watches could be decided", "How this was checkedwhich prices, and of what hour"]


def test_decided_watches_stand_and_the_others_are_one_folded_line():
    two = METALS | dict(tests=[dict(ends=ENDS), dict(ends=ENDS)])
    found = [result(WATCH), result(WATCH[:-1] + "2", "Not decided", "x", text="No price was held.")]
    day = play(*every_hour(OPEN_30M=dict(read=two), CLOSE_1M=dict(results=found)))[DAY]
    html = html_of(drawn(day), ident("close-1m/result/2027-02-10/rule"))
    assert text(html).startswith("How the watches ended2:01 PMConfirmation met“GLD stays lower”. GLD −3.10%.")
    assert html.index("Confirmation met") < html.index("The others could not be decided") < html.index("No price was")


def folds(html):
    """`{title: its words}` of the folds of a line, and the words that stand open."""
    found = {text(title): text(body) for title, body in re.findall(
        r"<details[^>]*><summary>(.*?)</summary><div>(.*?)</div></details>", html)}
    return found, text(re.sub(r"<details.*?</details>", "", html))


def test_how_it_was_checked_is_folded_and_said_once():
    """Under an answer of twelve words stood fifty on the method, and at the close the same once more."""
    two = METALS | dict(tests=[dict(ends=HOUR), dict(ends=ENDS), dict(ends=ENDS)])
    about, own = "This is about each test.", "Opening hour: prices at 8:01 AM and 9:01 AM."
    third = result(WATCH[:-1] + "3", "Not decided", "x", text="No price was held.")
    day = play(*every_hour(OPEN_30M=dict(read=two), HOURLY_1100=dict(
        results=[result(WATCH)], results_note=f"{own} {about}"), CLOSE_1M=dict(
        results=[result(WATCH), result(WATCH[:-1] + "2"), third], results_note=f"Close: delayed. {own} {about}")))[DAY]
    first, second = (folds(i[3]) for i in drawn(day)["inserts"] if i[1] == "ended")
    title = "How this was checked"
    assert [name.startswith(title) for name in first[0]] == [True] and [*first[0].values()] == [f"{own} {about}"]
    assert [name.startswith(title) for name in second[0]] == [False, True]
    assert [*second[0].values()] == ["No price was held.", "Close: delayed."]
    assert not any(said in found[1] for found in (first, second) for said in (about, own, "delayed"))
    alike = {clock: dict(results=[result(WATCH[:-1] + n)], results_note=about)
             for clock, n in (("HOURLY_1100", "1"), ("CLOSE_1M", "2"))}
    same = play(*every_hour(OPEN_30M=dict(read=two), **alike))[DAY]
    assert [len(folds(i[3])[0]) for i in drawn(same)["inserts"] if i[1] == "ended"] == [1, 0]
    # A line that the page does not show has told the reader nothing.
    unseen = [line | dict(page=False) if line["id"] == ident("hourly-1100/result/2027-02-10/rule") else line
              for line in same]
    assert [len(folds(i[3])[0]) for i in drawn(unseen)["inserts"] if i[1] == "ended"] == [1]


def test_the_others_are_others_only_beside_an_answer_the_page_shows():
    two = METALS | dict(tests=[dict(ends=HOUR), dict(ends=ENDS)])
    day = play(*every_hour(OPEN_30M=dict(read=two), HOURLY_1100=dict(results=[result(WATCH)]), CLOSE_1M=dict(
        results=[result(WATCH), result(WATCH[:-1] + "2", "Not decided", "x")])))[DAY]
    unseen = [line | dict(page=False) if line["id"] == ident("hourly-1100/result/2027-02-10/rule") else line
              for line in day]
    assert ["The others could" in i[3] for i in drawn(day)["inserts"] if i[1] == "ended"] == [False, True]
    assert ["None of the watches could" in i[3] for i in drawn(unseen)["inserts"] if i[1] == "ended"] == [True]


def test_a_second_line_on_the_watches_knows_that_one_was_decided_before():
    two = METALS | dict(tests=[dict(ends=HOUR), dict(ends=ENDS)])
    day = play(*every_hour(OPEN_30M=dict(read=two), HOURLY_1100=dict(results=[result(WATCH)]), CLOSE_1M=dict(
        results=[result(WATCH), result(WATCH[:-1] + "2", "Not decided", "x")])))[DAY]
    first, second = [i[3] for i in drawn(day)["inserts"] if i[1] == "ended"]
    assert text(first).startswith("How the watches ended9:01 AM") and "<h2" not in second
    assert "The others could not be decided" in second and text(second).startswith("2:01 PM")


def test_below_the_seal_stands_what_came_later_with_its_day():
    added = [i for i in drawn()["inserts"] if i[1] == "added"]
    assert len(added) == 1 and added[0][0].startswith(NEXT)
    assert text(added[0][3]) == ("Outcome · Thu, Feb 11, 7:01 AMThe next read on this day’s watches.“c”: "
                                 "strengthened. “Gold ended lower.”")
    late = play(*every_hour(8), case("PREMARKET", 0.1, day=NEXT, results=[result(WATCH)]))[DAY]
    late = [i for i in drawn(late)["inserts"] if i[1] == "added"]
    assert text(late[0][3]).startswith("Outcome · Thu, Feb 11, 7:01 AMConfirmation met“GLD stays lower”.")


def test_the_next_read_is_the_one_of_the_next_morning():
    said = dict(read="Words", verdicts=[dict(test=WATCH, verdict="strengthened", text="Gold ended lower.")])
    for clock, words in (("PREMARKET", "The next read on"), ("OPEN_30M", "A later read on")):
        day = play(*every_hour(), case(clock, 0.1, day=NEXT, **said))[DAY]
        assert words in drawn(day)["inserts"][-1][3]


def test_an_edition_that_comes_after_the_close_stands_below_it():
    day = play(*every_hour(7), *every_hour()[8:], case("HOURLY_1500", -0.55, late=100, official=[cpi(
        key="x/2", published=f"{DAY}T20:30:00+00:00")]))[DAY]
    added = drawn(day)["inserts"][-1]
    assert added[1] == "added" and text(added[3]).startswith("Later · 2:40 PMOut at 1:30: consumer prices")
    assert drawn(day)["now"] == drawn(day[:next(n for n, x in enumerate(day) if x["kind"] == "seal") + 1])["now"]


def test_a_line_that_comes_late_says_so():
    late = play(*every_hour(2), *every_hour(4)[3:], case("OPEN_30M", 0.5, read="Late words"))[DAY]
    said = next(i for i in drawn(late)["inserts"] if i[0] == ident("open-30m/read"))
    assert text(said[3]).endswith("Put on this page late, after the 9:01 edition.")
    slow = play(*every_hour(2), *every_hour(4)[3:], case("OPEN_30M", 0.5, late=95, read="Slow words"))[DAY]
    said = html_of(drawn(slow), ident("open-30m/read"))  # its own hour is a later one, and stands beside it
    assert text(said) == "9:35“Slow words”"
    from_elsewhere = [line | dict(late_after="2027-02-10-CLOSE_1M") if line["kind"] == "official" else line
                      for line in play(*every_hour(2))[DAY]]
    assert text(html_of(
        drawn(from_elsewhere), ident("premarket/official/" + CPI))).endswith("Put on this page late.")


def test_then_and_now_is_the_last_reads_index_and_what_it_cites():
    since = drawn()["now"]["since"]
    assert re.findall(r'class="sdp-who">([^<]+)<', since) == ["S&amp;P 500", "Gold", "Industrials"]
    assert text(since).count("−2.00% → −3.10%") == 1 and "○ at the read" in since and "● the close" in since
    assert "● at 9:01 AM" in drawn(play(*every_hour(4))[DAY])["now"]["since"]
    assert drawn(play(*every_hour(3))[DAY])["now"]["since"] == ""  # the read's own hour
    alone = every_hour(4, OPEN_30M=dict(read=METALS | dict(cites=["SPY"])))
    assert drawn(play(*alone)[DAY])["now"]["since"] == ""  # the path shows it


def test_then_and_now_starts_from_the_last_read():
    first = dict(read=dict(headline="Early", cites=["SPY", "XLK"]), prints=FELL | dict(XLK=0.9))
    since = drawn(play(*every_hour(4, PREMARKET=first))[DAY])["now"]["since"]
    assert "Gold" in since and "Technology" not in since and "+0.80% → +0.60%" in text(since)


@pytest.mark.parametrize("field, other", [("source", "another"), ("baseline", "another close"), ("unit", "pp")])
def test_then_and_now_compares_like_with_like_only(field, other):
    changed = [dict(line, rows=[dict(row, **{field: other}) if row["symbol"] == "GLD" else row for row in line["rows"]])
               if line["id"] == ident("close-1m/edition") else line for line in whole_day]
    assert re.findall(r'class="sdp-who">([^<]+)<', drawn(changed)["now"]["since"]) == ["S&amp;P 500", "Industrials"]


def test_sectors_and_rates_are_one_fold():
    prints = {symbol: 0.1 * number for number, symbol in enumerate(SECTORS)}
    day = play(case("HOURLY_1100", 0.5, prints=prints, rates={
        "treasury-2y": dict(value=9.11, day=TUE), "treasury-10y": dict(value=9.33, day=TUE),
        "nyfed-effr": dict(value=9.55, day=TUE)}))[DAY]
    found = drawn(day)["now"]["figures"]
    assert re.findall(r'class="sdp-who">([^<]+)<', found)[:2] == ["Communication", "Real Estate"]
    assert "2-year 9.11%, 10-year 9.33%; the gap is +22 bp. Tue, Feb 9: official, one figure a day." in text(found)
    assert text(found).startswith("Sectors and ratesat 9:01 AM") and "9.55" not in found
    assert "at the close" in drawn()["now"]["figures"]
    assert drawn(play(case("HOURLY_1100", 0.5, rates={}))[DAY])["now"]["figures"] == ""


def test_sectors_are_those_of_the_last_hour_with_prices():
    blind = [case("HOURLY_1100", error="ValueError: x"), case("HOURLY_1100", None)]
    for hour in blind:
        found = drawn(play(*editions(SPY, 3, OPEN_30M=dict(prints=FELL)), hour)[DAY])["now"]["figures"]
        assert "at 8:01 AM" in found and found.count("−0.40%") == 11, hour


def test_rates_of_two_days_make_no_gap():
    day = play(case("HOURLY_1100", 0.5, rates={"treasury-2y": dict(value=9.11, day="2027-02-08"),
                                               "treasury-10y": dict(value=9.33, day=TUE)}))[DAY]
    assert "2-year 9.11% (Mon, Feb 8), 10-year 9.33% (Tue, Feb 9). Official, one figure a day." in text(
        drawn(day)["now"]["figures"])


def test_the_links_to_other_days_have_the_one_form_that_a_closed_page_may_take():
    assert drawn(near=NEAR)["near"] == (
        f'<a href="../{TUE}/index.html">Tue, Feb 9</a> <a href="../{NEXT}/index.html">Thu, Feb 11</a> '
        '<a href="../../weeks/2027-02-12/index.html">The week</a>')
    assert drawn()["near"] == ""


def css(selector, first=None):
    """The declarations of one selector in the page's own sheet."""
    sheet = (first or drawn()["first"]).rpartition("<style>")[2]
    return ";".join(body for names, body in re.findall(r"([^{}]+)\{([^}]*)\}", sheet) if selector in [
        name.strip() for name in names.split(",")])


def test_the_hours_of_the_open_watches_can_be_touched():
    both = amon_day.open_part(lines(SPY, 4, PREMARKET=dict(read=watched(ENDS)), OPEN_30M=dict(read=watched(ENDS))),
                              served)
    assert both.count('<p class="sdp-by"><a ') == 2
    found = css(".sdp-by a")
    assert "min-width:44px" in found and "min-height:44px" in found and "display:inline-flex" in found


def test_what_came_later_has_a_heading_that_shows_only_with_it():
    first = drawn()["first"]
    assert '<div data-part="added" id="added"><h2 class="sdp-more">Added later</h2><i data-end="added">' in first
    assert css("[data-part] .sdp-more") == "display:none"
    assert css("main:has([data-part=added] article) .sdp-more") == "display:flex;margin:18px 0 6px"


def test_no_heading_stands_under_a_part_it_is_not_of():
    """"Sectors" was a third heading under whatever part came before it."""
    levels = [int(n) for n in re.findall(r"<h(\d)", grown(drawn(near=NEAR)))]
    assert all(after <= before + 1 for before, after in zip(levels, levels[1:]))
    found = drawn()["now"]["figures"]
    assert re.findall(r"<h\d>[^<]*", found) == ["<h2>Sectors and rates", "<h3>Sectors", "<h3>Treasury yields"]
    alone = drawn(lines(SPY, 4))["now"]["figures"]  # the title of the fold has said it
    assert re.findall(r"<h\d>[^<]*", alone) == ["<h2>Treasury yields"] and "10-year 4.12%" in alone


def test_the_way_to_the_additions_shows_only_when_there_are_any():
    first = drawn()["first"]
    assert first.count('href="#added"') == 1 and 'id="added"' in first
    assert re.search(r"\.sdp-jump\{[^}]*display:none", first)
    assert "main:has([data-part=added] article) .sdp-jump{display:block}" in first


def test_marks_without_room_stand_under_the_drawing(monkeypatch):
    monkeypatch.setattr(amon_day, "place", lambda *a: None)
    assert "S&amp;P 500 from +0.80% at 8:01 to −0.40% at 10:01" in drawn(play(*every_hour(6))[DAY])["now"]["state"]


def test_the_same_lines_give_the_same_page():
    assert grown(drawn(near=NEAR)) == grown(drawn(near=NEAR))


def test_a_close_without_figures_leaves_the_watches_open():
    """Nothing answered them: they stand as the last figures left them, not as if they had never been."""
    still = drawn(failed_day)["now"]["open"]
    assert "as of 1:01 PM" in still and "The 8:01 read’s watch<" in still


# --- what a followed question and a person add to a day ---------------------------------------------------------------

def told(kind, as_="added", **more):
    return dict(id=f"{DAY}-later/{kind}", kind=kind, edition=f"{NEXT}-PREMARKET", run="r", page=True, by="rule",
                known_at="2027-02-11T14:01:00+00:00", said="It stands <2.1> points ahead.") | {"as": as_} | more


@pytest.mark.parametrize("line, words", [
    (told("development"), "Later · Thu, Feb 11, 7:01 AM"), (told("note"), "Later · Thu, Feb 11, 7:01 AM"),
    (told("note", "correction"), "Correction · Thu, Feb 11, 7:01 AM"),
    (told("note", "outcome"), "Outcome · Thu, Feb 11, 7:01 AM")])
def test_a_reading_and_a_note_stand_below_the_seal_of_their_day(line, words):
    found = drawn([*whole_day, line])
    ident, part, _, html = found["inserts"][-1]
    assert (ident, part) == (line["id"], "added") and text(html) == f"{words}It stands &lt;2.1&gt; points ahead."
    assert found["inserts"][:-1] == drawn()["inserts"]


def test_a_reading_leads_to_its_question_where_the_site_has_it():
    line = told("development", links=["questions/x/index.html"])
    there, gone = (drawn([*whole_day, line], at=at)["inserts"][-1][3] for at in (served, nowhere))
    assert '<a href="../../questions/x/index.html">The question</a>' in there and "<a " not in gone


def test_a_note_on_a_day_that_still_runs_stands_with_what_we_said():
    note = told("note", "correction", id="2027-02-10-n/note", known_at=f"{DAY}T17:30:00+00:00")
    running = play(*every_hour(5))[DAY]
    rows = {ident: (part, html) for ident, part, _, html in drawn([*running, note])["inserts"]}
    assert rows[note["id"]][0] == "said" and "Correction · 10:30 AM" in text(rows[note["id"]][1])
    grown(drawn([*running, note]))


# --- a file that no edition has opened --------------------------------------------------------------------------------

@pytest.mark.parametrize("there", [[], [told("note")], [told("note"), told("development")]], ids=len)
def test_a_record_that_no_edition_has_opened_gives_no_page(there):
    """A word of a person may stand alone in the file of a day. That is no fault, and no day to draw."""
    assert not amon_day.begun(there) and amon_day.draft(DAY, there, [], served) is None


def test_a_note_before_the_first_edition_costs_the_day_no_page():
    note = told("note", "correction", id="2027-02-10-n/note", known_at=f"{DAY}T13:30:00+00:00")
    there = play(*editions(), files={DAY: append(b"", [note], OUT)})[DAY]
    assert [line["kind"] for line in there[:3]] == ["note", "open", "edition"] and amon_day.begun(there)
    page = text(grown(amon_day.draft(DAY, there, [], served)))
    assert "Correction · 6:30 AM" in page and "Closed 2:01 PM" in page
