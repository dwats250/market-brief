"""A question followed over days (`developments`): one reading for each completed session, the count, how it ends, and
the page of a question. Every figure is invented."""
import json
import re

import exchange_calendars as xcals
import pytest
import shared_base
from session_cases import case, grown
from test_session_facts import made, whole

from market_brief import developments as V
from market_brief import session_facts, session_record

CAL = xcals.get_calendar("XNYS")
START = "2027-02-08"  # a Monday
RULE = dict(schema="development-rule/1", key="Q1", slug="technology-against-the-market",
            title="Technology against the market", fund="XLK", against="SPY", window=20, side="behind", limit=2.0,
            in_a_row=5, at_most=60, from_session=START)


def sessions(count, start=START):
    return [day.date().isoformat() for day in CAL.sessions_window(start, count)]


def after(day):
    return CAL.next_session(day).date().isoformat()


def morning(closes, day=None, paid=None, **more):
    """The first edition after the last day of `closes` (`{day: reading}`); SPY stands still, so XLK is the reading."""
    last = day or after(max(closes))
    paid = paid or {}
    return case("PREMARKET", 0.1, day=last, read="Words", followed={
        "XLK": [[on, value] for on, value in closes.items()], "SPY": [[on, 0.0] for on in closes]}, followed_payouts={
        symbol: [[on, paid.get((symbol, on), 0.0)] for on in closes] for symbol in ("XLK", "SPY")}, **more)


def follow(readings, rule=RULE, start=START):
    """The lines after these readings, one a session; None is a session on which a payout may decide the reading."""
    lines = []
    for day, value in zip(sessions(len(readings), start), readings):
        facts = morning({day: 2.1 if value is None else value}, paid={("SPY", day): None} if value is None else {})
        line = V.reading(rule, facts, lines)
        if line is None:
            break
        lines.append(line)
    return lines


# --- the count --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("readings, count, state", [
    ([-9.0], 0, "open"), ([2.0, 2.1, 2.5, 2.2], 4, "open"), ([2.0, 2.1, 1.9, 2.2], 1, "open"),
    ([2.0, 2.1, 2.5, 2.2, 2.0], 5, "changed"), ([2.1, None, 2.1], 2, "open"), ([-3.0] * 60, 0, "unchanged"),
    ([-3.0] * 59, 0, "open"), ([-2.4] * 5, 0, "open"), ([2.0] * 4 + [None], 4, "open"),
    ([-3.0] * 55 + [2.0] * 5, 5, "changed")])  # on the last day of all, the change comes first
def test_the_count(readings, count, state):
    lines = follow(readings)
    assert len(lines) == len(readings) and (lines[-1]["count"], lines[-1]["state"]) == (count, state)
    assert lines[-1]["needed"] == 5


def test_a_question_that_was_ahead_changes_on_the_other_side():
    ahead = dict(RULE, side="ahead")
    assert follow([-2.0] * 5, ahead)[-1]["state"] == "changed" and follow([2.4] * 5, ahead)[-1]["count"] == 0


def test_the_drawing_names_the_side_on_which_it_counts():
    drawn = V.question(FOLLOWED, follow([-1.0, -2.0], dict(RULE, side="ahead")), served, dict(RULE, side="ahead"))
    assert "it counts from −2.0" in drawn["now"]["count"] and ">−2.0</text>" in drawn["now"]["count"]


def test_a_closed_question_is_counted_no_further():
    assert len(follow([2.0] * 5 + [2.0, -1.0])) == 5 and len(follow([-1.0] * 63)) == 60


def test_the_reading_is_the_figure_that_is_printed():
    """Read to one decimal, as it is printed: a page never shows 2.0 points that do not count."""
    line, = follow([1.96])
    assert line["rows"] == [dict(measure="XLK minus SPY, 20 sessions", value=2.0, unit="points")]
    assert line["count"] == 1 and "2.0 points ahead" in line["said"]
    assert follow([1.94])[0]["count"] == 0


def test_it_speaks_of_the_last_completed_session_and_is_known_the_next_morning():
    line = V.reading(RULE, morning({"2027-02-08": 1.0, "2027-02-09": 1.2}), follow([1.0]))
    assert line["of"] == "2027-02-09" and line["edition"].startswith("2027-02-10")
    assert line["known_at"] == "2027-02-10T14:01:00+00:00" and line["as"] == "added" and line["page"] is True
    assert (line["kind"], line["key"], line["by"], line["rules"]) == ("development", "Q1", "rule", V.rule_hash(RULE))
    assert line["id"] == "2027-02-10-premarket/development/q1/2027-02-09"
    assert line["links"] == ["questions/technology-against-the-market/index.html"]


def test_a_later_edition_of_the_day_has_nothing_to_add():
    facts = morning({START: 1.0})
    first = V.reading(RULE, facts, [])
    later = facts | dict(checkpoint="OPEN_1M", edition="2027-02-09-OPEN_1M", run="other")
    assert V.reading(RULE, later, [first]) is None
    assert V.reading(RULE, facts, []) == first  # the same facts, the same line


def test_a_morning_that_never_came_is_made_up_for_a_line_a_session():
    """Its reading is asked again until there is none left; the hour of each is that of the edition that knew it."""
    facts, lines = morning(dict(zip(sessions(3), (2.0, 2.1, 2.2)))), []
    while line := V.reading(RULE, facts, lines):
        lines.append(line)
    assert [(line["of"], line["count"]) for line in lines] == list(zip(sessions(3), (1, 2, 3)))
    assert {line["edition"] for line in lines} == {"2027-02-11-PREMARKET"}


def test_a_session_without_its_closes_breaks_the_row_and_is_named():
    """Whether it stood in the row is not known, so no row is claimed over it."""
    first, second, third = sessions(3)
    lines = [V.reading(RULE, morning({first: 2.0}), [])]
    line = V.reading(RULE, morning({third: 2.0}), lines)
    assert (line["of"], line["count"], line["unread"]) == (third, 1, [second])
    assert "No closing prices were held for Tue, Feb 9" in line["said"]


def test_the_end_after_sixty_counts_the_sessions_and_not_the_readings():
    lines = follow([-3.0] * 58)
    last = sessions(60)[-1]
    assert V.reading(RULE, morning({last: -3.0}), lines)["state"] == "unchanged"


def test_nothing_before_the_start_date_is_counted():
    before = "2027-02-05"
    assert V.reading(RULE, morning({before: 2.4}), []) is None
    line = V.reading(RULE, morning({before: 2.4, START: 2.4}), [])
    assert (line["of"], line["count"]) == (START, 1)


@pytest.mark.parametrize("facts", [
    case("PREMARKET", error="ValueError: x", day="2027-02-09"), case("PREMARKET", 0.1, day="2027-02-09", read="W"),
    morning({START: 1.0}) | dict(followed={"XLK": [[START, 1.0]]})])
def test_without_the_closes_there_is_no_reading(facts):
    assert V.reading(RULE, facts, []) is None


# --- a payout in the window -------------------------------------------------------------------------------------------

@pytest.mark.parametrize("value, paid, counted, skipped", [
    (2.1, dict(SPY=0.4), 0, True),    # with the payout counted SPY did better: 1.7
    (2.6, dict(SPY=0.4), 1, False),   # 2.2: it stands without the payout too
    (2.1, dict(SPY=None), 0, True),   # nobody knows how much
    (2.1, dict(XLK=None), 1, False),  # its own payout can only add
    (2.1, dict(XLK=0.3, SPY=0.4), 1, False), (1.0, dict(SPY=None), 0, False)])
def test_a_payout_that_may_decide_a_reading_neither_counts_nor_resets(value, paid, counted, skipped):
    row = follow([2.0, 2.0])
    day = sessions(3)[-1]
    line = V.reading(RULE, morning({day: value}, paid={(s, day): p for s, p in paid.items()}), row)
    assert line["count"] == (2 + counted if counted or skipped else 0) and bool(line["skipped"]) is skipped
    assert ("This session is not counted: a payout of the S&P 500 fund may decide it." in line["said"]) is skipped
    assert line["rows"][0]["value"] == value  # the price alone is what is shown


# --- the rule is frozen -----------------------------------------------------------------------------------------------

def test_a_changed_rules_file_stops_the_count_and_says_so():
    lines = follow([2.0, 2.1])
    easier = dict(RULE, in_a_row=3)
    day = sessions(3)[-1]
    line = V.reading(easier, morning({day: 2.2}), lines)
    assert (line["state"], line["count"], line["rules"]) == ("stopped", 2, V.rule_hash(easier))
    assert "The rule of this count was changed after it began, so the count stops here" in line["said"]
    assert V.reading(easier, morning({sessions(2)[-1]: 2.1}), lines) is None  # the same morning: nothing new to stop at
    assert V.reading(easier, morning({after(day): 2.2}), [*lines, line]) is None  # said once, and no new count
    assert V.reading(RULE, morning({after(day): 2.2}), [*lines, line]) is None


@pytest.mark.parametrize("change", [
    dict(schema="x"), dict(side="up"), dict(limit=0), dict(in_a_row=0), dict(from_session="soon"), dict(slug="../x"),
    dict(window=1), dict(at_most=4), dict(title=""), dict(fund=None)])
def test_a_rule_that_cannot_be_read_is_refused(change):
    with pytest.raises(ValueError, match="rule"):
        V.reading(dict(RULE, **change), morning({START: 1.0}), [])


# --- the words --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("readings, words", [
    ([-9.0], "Technology against the market: 9.0 points behind the S&P 500 fund over 20 sessions."),
    ([0.0], "Technology against the market: level with the S&P 500 fund over 20 sessions."),
    ([2.0, 2.1, 2.5, 2.1], "Technology against the market: over 20 sessions 2.1 points ahead, fourth session in a row. "
     "Five are needed."),
    ([1.2], "Technology against the market: 1.2 points ahead of the S&P 500 fund over 20 sessions. "
     "It counts from 2.0."),
    ([2.0] * 5, "Technology against the market: over 20 sessions 2.0 points ahead, fifth session in a row. "
     "That closes the question: it has changed."),
    ([-3.0] * 60, "Technology against the market: 3.0 points behind the S&P 500 fund over 20 sessions. "
     "The 60 sessions are over, and that closes the question: it has not changed.")])
def test_the_words_of_a_reading(readings, words):
    assert follow(readings)[-1]["said"] == words


def test_the_number_that_is_needed_is_the_rules():
    line = follow([2.0], dict(RULE, in_a_row=3))[0]
    assert line["needed"] == 3 and line["said"].endswith("first session in a row. Three are needed.")


def test_a_reading_goes_into_the_file_of_its_session_only_when_that_was_opened():
    """A day on which no edition came has no file, and none may begin with a reading."""
    line = follow([1.0])[0]
    opened = dict(kind="open", session=START)
    assert V.file_of(line, {START: [opened]}) == START
    assert V.file_of(line, {}) == V.file_of(line, {START: [dict(kind="note")]}) == "2027-02-09"


def test_a_reading_goes_into_the_file_of_its_session():
    """Below the seal of that day: what a line there needs, it has."""
    line = follow([1.0])[0]
    kept = session_record.read(session_record.append(b"", [line], "2027-02-10T00:00:00+00:00"))[0]
    assert kept["of"] == START and kept["as"] == "added" and set(line) <= set(kept)


# --- what an edition knows of the closes ------------------------------------------------------------------------------

def test_facts_hold_the_changes_over_twenty_sessions_and_no_close():
    closes = [100.0] * 20 + [104.0]
    got = made(whole("2027-02-10", dict(SPY=0.8), closes=dict(XLK=closes)))
    assert got["followed"]["XLK"][-1] == ["2027-02-09", 4.0] and got["followed"]["SPY"][-1] == ["2027-02-09", 0.0]
    days = [day for day, _ in got["followed"]["XLK"]]
    assert days == shared_base.back("2027-02-09", 5) and "104.0" not in json.dumps(got["followed"])
    assert [day for day, _ in got["followed_payouts"]["XLK"]] == days


def test_the_hour_of_the_close_stays_what_it_is():
    """`closes` is the session's closing hour, which the day's page is drawn from."""
    assert made(whole("2027-02-10", dict(SPY=0.8)))["closes"] == "2027-02-10T21:00:00+00:00"


def test_a_window_with_a_payout_that_is_not_held_says_so():
    """The payout dates of these funds are held to the end of 2026 only: for February nobody knows."""
    got = made(whole("2027-02-10", dict(SPY=0.8)))
    assert got["followed_payouts"]["XLK"][-1] == ["2027-02-09", None]


def test_a_payout_in_the_window_is_told_with_the_window_it_is_in(monkeypatch):
    asked = []
    monkeypatch.setattr(session_facts.Guard, "payout", lambda self, symbol, after, through: asked.append(
        (symbol, after, through)) or dict(payout_pct=0.3, ex_dates=[]))
    packet = whole("2027-02-10", dict(SPY=0.8))
    packet["history"].append(dict(packet["history"][0], symbol="GLD"))
    got = made(packet)
    assert got["followed_payouts"]["XLK"][-1] == ["2027-02-09", 0.3]
    assert ("XLK", shared_base.back("2027-02-09", 21)[0], "2027-02-09") in asked
    assert "GLD" not in got["followed"]  # only funds that a rule may name


def test_a_fund_without_the_close_its_window_starts_from_has_no_reading():
    packet = whole("2027-02-10", dict(SPY=0.8))
    row = next(h for h in packet["history"] if h["symbol"] == "XLK")
    row.update(dates=row["dates"][-20:], closes=row["closes"][-20:])  # one short
    got = made(packet)
    assert "XLK" not in got["followed"] and len(got["followed"]["SPY"]) == 5
    for wrong in (None, 0.0):
        packet = whole("2027-02-10", dict(SPY=0.8))
        row = next(h for h in packet["history"] if h["symbol"] == "XLK")
        row["closes"] = [wrong] * (len(row["closes"]) - 5) + row["closes"][-5:]
        assert "XLK" not in made(packet)["followed"]


def test_closes_that_cannot_be_read_cost_the_closes_only():
    packet = whole("2027-02-10", dict(SPY=0.8))
    packet["history"] = [dict(row, closes="x") if row["symbol"] == "XLK" else row for row in packet["history"]]
    got = made(packet)
    assert "XLK" not in got["followed"] and got["prints"]["SPY"][0] == 0.8


# --- the page of a question -------------------------------------------------------------------------------------------

ASKED = dict(
    schema="question/1", key="gold", slug="gold", title="What does gold answer to: real yields, the dollar, or shares?",
    dek="Gold fell on February 10. One day cannot say why.", asked="2027-02-10", due="2027-04-06",
    raised_by="2027-02-10-OPEN_30M", window="sessions Feb 11 to Mar 31", counts="counts to Feb 5",
    sections=[dict(heading="Three ideas", text=["Real yields, the dollar, shares."])],
    test=[dict(name="Which days", text="Every session on which the gold fund moves 1.5% or more."),
          dict(name="Too few", text="With fewer than 12 such days there is no answer.")],
    library=[dict(slug="real-yields-and-breakevens", text="Real yields")])
FOLLOWED = dict(ASKED, key="Q1", slug=RULE["slug"], title="Technology has trailed the index. Does that end?",
                due=None, raised_by=None, asked=START, window=None, rule="Q1", library=[], counts=None)


def served(_):
    return True


def text(html):
    return re.sub(r"\s+", " ", re.sub(r"<(style|script)\b.*?</\1>|<[^>]+>", " ", html, flags=re.S)).strip()


def opened(question=ASKED):
    return V.opening(question, case("OPEN_30M", -0.5, read="Words"))


def answered(as_="outcome", **more):
    return dict(id="2027-04-06-1/note", kind="note", known_at="2027-04-06T17:00:00+00:00", page=True, by="person",
                said="Shares fitted 12 of 15 large days.", about=opened()["id"]) | {"as": as_} | more


def test_a_question_opens_with_the_edition_that_raised_it_and_once():
    line = opened()
    assert (line["kind"], line["key"], line["due"], line["page"]) == ("question", "gold", "2027-04-06", False)
    assert line["said"] == ASKED["title"] and line["links"] == ["questions/gold/index.html"]
    assert line["edition"] == "2027-02-10-OPEN_30M" and line["rules"] == V.rule_hash(ASKED)
    assert V.opening(ASKED, case("HOURLY_1100", -0.5)) is None
    assert V.opening(ASKED, case("OPEN_30M", -0.5, read="Words", day="2027-02-11")) is None


def test_a_followed_question_opens_with_the_first_edition_of_its_first_day():
    assert V.opening(FOLLOWED, case("PREMARKET", 0.1, day=START, read="W"))["due"] is None
    assert V.opening(FOLLOWED, case("OPEN_1M", 0.1, day=START)) is not None  # the first that came
    assert V.opening(FOLLOWED, case("PREMARKET", 0.1, day="2027-02-09", read="W")) is None


def test_a_question_page_opens_says_when_it_is_due_and_closes_once():
    draft = V.question(ASKED, [opened()], served)
    page = grown(draft)
    assert draft["name"] == "questions/gold/index.html" and draft["seal"] is False and draft["inserts"] == []
    assert "Asked Feb 10, 2027 counts to Feb 5 Answer due Tue, April 6, 2027 sessions Feb 11 to Mar 31" in text(page)
    assert "Answer due on this page on Tuesday, April 6, 2027, whatever it is." in text(page)
    assert "The test, fixed on February 10, 2027" in text(page) and "Open" in text(draft["now"]["state"])
    closed = V.question(ASKED, [opened(), answered()], served)
    assert closed["seal"] is True and closed["first"] == draft["first"]
    assert "Answered Tue, Apr 6" in text(closed["now"]["state"])
    assert "Outcome · Tue, Apr 6, 10:00 AM Shares fitted 12 of 15 large days." in text(grown(closed))
    late = V.question(ASKED, [opened(), answered(), answered("correction", id="2027-04-07-1/note", said="It was 11.",
                                                             known_at="2027-04-07T17:00:00+00:00")], served)
    assert late["now"] == closed["now"] and [row[1] for row in late["inserts"]] == ["answer", "added"]


def test_what_a_reader_came_for_stands_first():
    """The answer, then where the count stands, then the steps on the way; what is asked and tested below."""
    page = grown(V.question(FOLLOWED, follow([2.0, 1.0] + [2.0] * 5), served, RULE))
    places = [page.index(words) for words in (
        "Closed, changed", "That closes the question", "<h2>The count</h2>", "first session in a row",
        "The test, fixed")]
    assert places == sorted(places)


def test_an_addition_before_the_answer_is_no_addition_to_a_closed_page():
    draft = V.question(ASKED, [opened(), answered("added", id="2027-02-11-1/note", said="The real yield is out.",
                                                  known_at="2027-02-11T17:00:00+00:00")], served)
    assert [row[1] for row in draft["inserts"]] == ["later"] and not draft["seal"]
    assert "Later · Thu, Feb 11, 10:00 AM The real yield is out." in text(grown(draft))


def test_the_frame_of_a_question_never_moves_and_says_nothing_that_ends():
    frames = {V.question(FOLLOWED, lines, served, RULE)["first"] for lines in (
        [], follow([2.0]), follow([2.0] * 5))}
    frame, = frames
    assert "open question" not in text(frame).lower() and frame.count('id="sources-coverage"') == 0
    marks = set(re.findall(r'data-(?:now|end)="(\w+)"', frame))
    assert marks == {"state", "count", "links", "later", "answer", "added"}


def test_the_first_style_serves_every_line_of_a_question():
    draft = V.question(FOLLOWED, [*follow([2.0] * 3 + [1.0] + [2.0] * 5), answered("added")], served, RULE)
    used = {c for html in [*draft["now"].values(), *(row[3] for row in draft["inserts"])]
            for group in re.findall(r'class="([^"]*)"', html) for c in group.split()}
    head = draft["first"][:draft["first"].index("</head>")]
    assert used and [name for name in used if not re.search(rf"\.{name}\b", head)] == []


def test_a_followed_question_shows_its_count_and_a_line_only_where_the_row_begins_breaks_or_ends():
    """Sixty readings are one drawing and one sentence, not sixty lines."""
    lines = follow([-1.0, 2.0, 2.1, 1.0, 2.0, 2.1, None, 2.2, 2.3, 2.4])
    draft = V.question(FOLLOWED, lines, served, RULE)
    kinds = [next(line for line in lines if line["id"] == row[0])["of"] for row in draft["inserts"]]
    days = sessions(10)
    assert kinds == [days[1], days[3], days[4], days[6], days[9]]
    assert draft["seal"] and "fifth session in a row" in text(draft["inserts"][-1][3])
    assert draft["inserts"][-1][1] == "answer" and draft["now"]["count"].count("<svg") == 1
    spoken = re.search(r'aria-label="([^"]+)"', draft["now"]["count"])[1]
    assert "from −1.0 points on Mon, Feb 8 to +2.4 points on Mon, Feb 22" in spoken


def test_an_open_count_says_up_to_which_session_it_knows():
    draft = V.question(FOLLOWED, follow([2.0, 2.1]), served, RULE)
    assert "After the close of Tue, Feb 9" in text(draft["now"]["state"])
    assert "2.1 points ahead, second session in a row. Five are needed." in text(draft["now"]["count"])
    ended = V.question(FOLLOWED, follow([2.0] * 5), served, RULE)
    assert "That closes" in text(ended["inserts"][-1][3]) and "That closes" not in text(ended["now"]["count"])  # once
    waiting = V.question(FOLLOWED, [], served, RULE)
    assert "The count begins with the close of Mon, Feb 8, 2027" in text(waiting["now"]["count"])


def test_the_page_of_a_question_says_its_newest_reading_once():
    """In the count while the row only goes on; where it begins, breaks or stands still, that is a line of its own."""
    lines = follow([-1.0, 2.0, 2.1, 1.2, 2.3, None, 2.4])
    for number in range(1, len(lines) + 1):
        page = text(grown(V.question(FOLLOWED, lines[:number], served, RULE)))
        assert page.count(text(V.words_of(lines[number - 1]["said"]))) == 1, number


def test_a_question_that_did_not_change_is_closed_in_these_words():
    ended = V.question(FOLLOWED, follow([-3.0] * 60), served, RULE)
    assert text(ended["now"]["state"]).startswith("Closed, not changed ")


def test_after_a_persons_answer_a_question_takes_no_further_reading():
    first, second, third = follow([2.0, 2.1, 1.2])
    end = answered(id="n/1", known_at="2027-02-10T18:00:00+00:00")
    closed = V.question(FOLLOWED, [first, second, end], served, RULE)
    late = answered("correction", id="n/2", known_at="2027-02-12T18:00:00+00:00")
    after_all = V.question(FOLLOWED, [first, second, end, third, late], served, RULE)
    assert after_all["now"] == closed["now"]
    assert [row[0] for row in after_all["inserts"]] == [first["id"], "n/1", "n/2"]


def test_a_followed_question_is_due_the_morning_after_sixty_sessions_at_the_latest():
    """The reading of the last session is known with the next one's first edition: that is the day a reader can hold."""
    page = V.question(FOLLOWED, [], served, RULE)["first"]
    known = follow([-3.0] * 60)[-1]["known_at"][:10]
    assert known == after(sessions(60)[-1]) and f"Answer due {V.written(known)}" in text(page)
    assert "at the latest" in text(page)


def test_links_to_the_library_only_where_the_site_has_the_page():
    assert "Real yields" in V.question(ASKED, [], served)["now"]["links"]
    assert V.question(ASKED, [], lambda path: False)["now"]["links"] == ""


def test_the_words_of_a_question_are_text_and_never_markup():
    page = grown(V.question(dict(ASKED, title="<b>x</b>", dek="<script>x"), [answered(said="<i>y")], served))
    assert "<b>x" not in page and "<script>x" not in page and "<i>y" not in page


@pytest.mark.parametrize("change", [dict(schema="x"), dict(slug="../x"), dict(due="soon"), dict(asked=None),
                                    dict(title=""), dict(test=[]), dict(sections=3), dict(due="2027-02-09"),
                                    dict(dek="Gold stood at $4,100.")])
def test_a_question_that_cannot_be_read_is_refused(change):
    with pytest.raises(ValueError, match="question"):
        V.question(dict(ASKED, **change), [], served)
