"""A week drawn from the record of its sessions alone (`amon_week`). Every day and every figure is invented."""
import re

import pytest
from session_cases import OUT, case, grown, official, play, result, subject
from test_developments import RULE, morning

from market_brief import amon_day, developments, session_record
from market_brief import amon_week as W
from market_brief.outcomes import OPEN, STOOD
from market_brief.schedule import CHECKPOINTS

MON, TUE, WED, THU, FRI = (f"2027-02-{day:02d}" for day in (8, 9, 10, 11, 12))
WEEK, NEXT = (MON, TUE, WED, THU, FRI), "2027-02-16"  # the Monday after it is a holiday
SPY = dict(zip(WEEK, (2.0, -6.0, 0.02, -5.0, 3.0)))  # their sum is −5.98, one after another they make −6.2
ENDS = "{}T21:00:00+00:00".format


def served(_):
    return True


def text(html):
    html = re.sub(r"<(style|script)\b.*?</\1>", " ", html, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html)).replace("&amp;", "&").strip()


def watch(day, number=1, hour="open_30m"):
    return f"watch-live-{hour}-{day}-1-{number}"


def day_of(day, tests=1, close=True, spy=None, results=(), hours=("PREMARKET", "OPEN_30M"), last_hour=None, **more):
    """The editions of one invented day; its opening read sets `tests` watches, answered by `results` at the close."""
    end = SPY.get(day, 0.1) if spy is None else spy
    kinds = [*hours, "HOURLY_1100", *(["CLOSE_1M"] if close else [])]
    out = []
    for clock in kinds:
        fields = dict(late=0) if clock == "CLOSE_1M" else {}
        if clock == "OPEN_30M":
            fields |= dict(read=dict(headline=f"The {day} words", cites=["SPY"],
                                     tests=[dict(ends=ENDS(day), confirm=f"t{n}") for n in range(tests)],
                                     take="SPY turning higher by the close would show it wrong."))
        elif clock == "PREMARKET":
            fields |= dict(read="The early words")
        elif clock == "CLOSE_1M":
            fields |= dict(results=list(results), results_note="Close: delayed.")
        out.append(case(clock, end if clock == "CLOSE_1M" else end / 2, day=day, **fields | more.get(clock, {})))
    return out


def week(*after, skip=(), **days):
    """The record of the invented week; `days` gives a day by its short name other fields, `skip` leaves one out."""
    names = dict(zip(("mon", "tue", "wed", "thu", "fri"), WEEK))
    cases = [edition for name, day in names.items() if name not in skip
             for edition in day_of(day, **days.get(name, {}))]
    return play(*cases, *after)


COUNTED = dict(
    mon=dict(tests=3, results=[result(watch(MON, 1)), result(watch(MON, 2), "Confirmation not met"),
                               result(watch(MON, 3), "Not decided", "payout")]),
    tue=dict(tests=3, results=[result(watch(TUE, n)) for n in (1, 2, 3)]),
    wed=dict(tests=2, results=[result(watch(WED, 1), "“Changes it” met"),
                               result(watch(WED, 2), "Not decided", "payout")]),
    thu=dict(tests=2, results=[result(watch(THU, 1), "Neither condition fully met"),
                               result(watch(THU, 2), "Not decided", "words")]),
    fri=dict(tests=2, results=[result(watch(FRI, 1), "Not decided", "close")]))
first_after = case("PREMARKET", 0.1, day=NEXT, read="The next words", results=[
    result(watch(MON, 3), text="“GLD ends lower”. GLD −0.42%."), result(watch(THU, 2), "Not decided", "words")])


def draft(*after, **days):
    return W.draft(week(*after, **days), FRI, served)


def page(*after, **days):
    return text(grown(draft(*after, **days)))


# --- the days ---------------------------------------------------------------------------------------------------------

def test_the_last_session_of_the_week_is_the_calendars():
    assert W.last_session("2026-12-24") == W.last_session("2026-12-25") == "2026-12-24"  # Friday the 25th is closed
    assert W.last_session("2027-02-08") == FRI and W.sessions_of(FRI) == list(WEEK)
    assert W.sessions_of("2027-02-16") == ["2027-02-16", "2027-02-17", "2027-02-18", "2027-02-19"]


@pytest.mark.parametrize("day, words", [
    (FRI, "The week of February 8 to 12, 2027"), ("2027-02-19", "The week of February 16 to 19, 2027"),
    ("2027-04-02", "The week of March 29 to April 2, 2027"), ("2027-01-01", "The week of December 28 to 31, 2026"),
    ("2026-01-02", "The week of December 29, 2025 to January 2, 2026")])
def test_the_title_is_a_fixed_form(day, words):
    assert W.title(day) == words


def test_it_is_ready_with_the_seal_of_its_last_session_and_not_before():
    whole = week()
    assert W.ready(whole, FRI) and not W.ready(week(fri=dict(close=False)), FRI)
    assert not W.ready({day: rows for day, rows in whole.items() if day != FRI}, FRI)
    with pytest.raises(ValueError, match="not over"):
        W.draft(week(fri=dict(close=False)), FRI, served)


def test_a_friday_without_a_closing_edition_is_over_with_the_next_sessions_first_edition():
    late = week(first_after, fri=dict(close=False))
    assert W.ready(late, FRI) and "No closing edition on Friday." in text(W.draft(late, FRI, served)["first"])


# --- what our tests came to -------------------------------------------------------------------------------------------

def test_both_counts():
    whole = page(first_after, **COUNTED)
    assert "12 tests we set" in whole
    assert "By Friday’s close: 4 met, 3 not met, 5 not decided." in whole
    above, below = whole.split("Added later")
    assert "Outcome · Tue, Feb 16, 7:01 AM" in below and "Set on Mon, Feb 8: Confirmation met" in below
    assert "“GLD ends lower”" in below and "“GLD ends lower”" not in above


def test_later_answers_change_nothing_above_the_seal():
    before, after = draft(**COUNTED), draft(first_after, **COUNTED)
    assert before["first"] == after["first"] and before["now"] == after["now"]
    assert before["seal"] is after["seal"] is True and before["inserts"] == []
    assert [(row[1], row[2]) for row in after["inserts"]] == [("added", None)]


def test_an_edition_that_is_run_again_after_the_week_changes_nothing_above():
    again = case("CLOSE_1M", -1.1, run="2", late=30, day=FRI, results=[result(watch(FRI, 1))])
    before, after = draft(**COUNTED), draft(again, **COUNTED)
    assert before["first"] == after["first"] and len(after["inserts"]) == 1


def test_an_edition_that_comes_late_changes_nothing_above():
    """Its hour is before the close, but it stands in the record after the seal, or was published after it."""
    for day in (THU, FRI):
        short = {("thu" if day == THU else "fri"): dict(hours=("PREMARKET",))}
        late = day_of(day, tests=2)[1]
        before, days = draft(**COUNTED | short), week(late, **COUNTED | short)
        for line in days[day]:
            if line["edition"] == late["edition"] and day == THU:
                line["out_at"] = "2027-02-12T22:30:00+00:00"
        assert any(line["kind"] == "read" and line["tests"] for line in days[day])
        assert W.draft(days, FRI, served)["first"] == before["first"]


def test_what_the_next_sessions_first_edition_answers_is_not_of_the_week_that_it_closes():
    found = draft(first_after, **COUNTED | dict(fri=dict(tests=2, close=False)))
    assert "By Friday’s last edition: 4 met, 3 not met, 5 not decided." in text(found["first"])
    assert "“GLD ends lower”" in text(found["inserts"][0][3])


def test_a_verdict_of_the_analyst_is_not_counted():
    said = dict(PREMARKET=dict(read="x", verdicts=[dict(test=watch(MON, 1), verdict="weakened", text="t")]))
    assert "4 met, 3 not met, 5 not decided." in page(**COUNTED | dict(tue=COUNTED["tue"] | said))


@pytest.mark.parametrize("level, state, why, group", [
    ("confirmation_met", "met", None, "met"), ("contradiction_met", "not_met", None, "not met"),
    ("contradiction_met", "partly_met", None, "not met"), ("contradiction_met", "evidence_missing", "path", "not met"),
    ("not_decided", "not_met", None, "not met"), ("not_decided", "not_fully_met", None, "not met"),
    ("neither_met", "not_met", None, "not met"), ("neither_met", "partly_met", None, W.PART),
    ("both_partly", "partly_met", None, W.PART), ("not_decided", "partly_met", None, W.PART),
    ("both_met", "met", None, W.PART),
    # "Not true at the close" too: it may have been true in the hours that nobody checked.
    ("not_decided", "evidence_missing", "path", W.PART), ("not_decided", "evidence_missing", "end", W.PART),
    ("not_decided", "evidence_missing", "missing", "not decided"), ("not_decided", "payout", "payout", "not decided"),
    ("not_decided", "needs_judgement", "words", "not decided")])
def test_every_answer_has_its_group_whatever_its_label_says(level, state, why, group):
    confirm = dict(state=state, why=why)
    assert W.group(dict(label="Something new", state=dict(level=level, confirmation=confirm))) == group


def test_a_test_without_an_answer_has_none():
    assert W.group(None) == "not decided"


def test_what_was_true_already_when_it_was_written_is_counted_by_itself():
    found = page(mon=dict(tests=2, results=[
        result(watch(MON, 1)), result(watch(MON, 2), "True when written, and at the close")]))
    assert "By Friday’s close: 1 met, 1 true when written and at the end, 0 not met, 4 not decided." in found
    assert "True when written, and at the end" in found and "when written" not in page(**COUNTED)
    # A test about hours that nobody checked stays with those, true before it was written or not.
    confirm = dict(state="evidence_missing", why="end", stood="true", already=True)
    assert W.group(dict(label="x", state=dict(level="not_decided", confirmation=confirm))) == W.PART


def test_the_newest_answer_to_a_test_counts():
    first = dict(HOURLY_1100=dict(results=[result(watch(MON), "Not decided", "words")]))
    found = page(mon=dict(tests=1, results=[result(watch(MON))]) | first)
    assert "By Friday’s close: 1 met, 0 not met, 4 not decided." in found
    first = dict(HOURLY_1100=dict(results=[result(watch(MON))]))
    found = page(mon=dict(tests=1, results=[result(watch(MON), "Confirmation not met")]) | first)
    assert "By Friday’s close: 0 met, 1 not met, 4 not decided." in found


def twice(*after):
    """The invented week with Monday's opening read made again: its first try set two tests, the second one."""
    first, made = day_of(MON, tests=2), day_of(MON, tests=1)[1]
    made = dict(made, run=made["run"][:-1] + "2", read=dict(made["read"], tests=[
        dict(made["read"]["tests"][0], id=f"watch-again-{MON}")]))
    return play(*first[:2], made, *first[2:], *(edition for day in WEEK[1:] for edition in day_of(day)), *after)


def test_a_read_that_was_made_again_counts_once():
    days = twice()
    assert len([line for line in days[MON] if line["kind"] == "read" and line["tests"]]) == 2
    assert "5 tests we set" in text(W.draft(days, FRI, served)["first"])


def test_a_later_answer_stands_only_to_a_test_that_was_counted():
    then = case("PREMARKET", 0.1, day=NEXT, read="x", results=[
        result(watch(MON, 2), text="OF THE FIRST TRY"), result(f"watch-again-{MON}", text="OF THE SECOND")])
    (*_, html), = W.draft(twice(then), FRI, served)["inserts"]
    assert "OF THE SECOND" in html and "OF THE FIRST TRY" not in html


def test_a_test_met_in_part_is_named_only_when_there_is_one():
    found = page(mon=dict(tests=1, results=[result(watch(MON), "Partly met")]))
    # "In part" alone would stand above a line that reads "Not true at the close" (independent check, Dec 26).
    assert "By Friday’s close: 0 met, 0 not met, 1 met in part or with hours unchecked, 4 not decided." in found
    assert "in part" not in page()


def test_a_week_without_tests_has_no_count():
    found = page(**{name: dict(tests=0) for name in ("mon", "tue", "wed", "thu", "fri")})
    assert "tests we set" not in found and "By Friday’s close:" not in found and "set no test" in found


def test_why_most_have_no_answer_is_counted_by_the_record():
    found = page(**COUNTED)
    assert "2 may be blurred by a payout to holders" in found
    assert "1 worded so that no fixed rule can answer it" in found
    assert "1 too close to call" in found and "1 without a result when the week closed" in found
    assert "No answer does not mean that nothing happened." in found


def test_every_reason_of_the_record_has_words():
    assert {why for why, _ in OPEN if why not in STOOD} | {"words"} == set(W.REASONS) - {W.BEYOND, W.UNTOLD}


def test_a_test_that_runs_past_the_week_is_open_and_not_unanswered():
    beyond = dict(headline="Words", cites=["SPY"], take="", tests=[
        dict(ends=ENDS("2027-02-19"), confirm="GLD holds its <gain> into next Friday")])
    found = page(fri=dict(OPEN_30M=dict(read=beyond)))
    open_ = found.split("What stays open for Tuesday")[1]
    assert "“GLD holds its &lt;gain&gt; into next Friday”" in open_ and "to Fri, Feb 19" in open_
    assert "1 runs past the week" in found


# --- what a reader may not be told ------------------------------------------------------------------------------------

def test_what_a_reader_may_not_be_told():
    found = page(first_after, **COUNTED)
    assert not re.search(r"\d+ of \d+ (?:reads|tests)|\bhits?\b|%\s*right|\bsafe\b|\balone\b|\bnormal", found)
    assert "because" not in found.lower() and "caused" not in found


def test_a_take_that_named_the_close_does_not_stay_open_after_it():
    open_ = page(**COUNTED).split("What stays open for")
    assert "would show it wrong" not in open_[-1] and len(open_) == 1


def test_no_price_level_and_no_private_finding():
    private = dict(OPEN_30M=dict(read="Words", subjects=[subject()]))
    found = grown(draft(wed=private))
    assert "average company" not in found and "USD" not in found
    cleared = dict(OPEN_30M=dict(read="Words", subjects=[subject("cleared")]))
    assert "average company fell" in grown(draft(wed=cleared))


# --- a day that is missing --------------------------------------------------------------------------------------------

def test_a_week_with_an_unclosed_day_says_it():
    found = page(wed=dict(close=False))
    assert "No closing edition on Wednesday." in found and "No figure for the whole week" in found
    assert "<svg" not in draft(wed=dict(close=False))["first"].split("</style>")[-1]


def test_a_day_without_any_record_is_named():
    found = draft(skip=("thu",))
    assert "We hold no record of Thursday." in text(found["first"]) and f"sessions/{THU}" not in found["first"]


def followed(*cases):
    """The record as its keeper makes it: the lines of each edition, and after them the readings that it can give."""
    days = {}

    def put(day, line):
        days.setdefault(day, []).append(dict(line, out_at=line["known_at"]))
    for facts in cases:
        for day, line in session_record.lines(facts, days):
            put(day, line)
        while line := developments.reading(RULE, facts, [row for rows in days.values() for row in rows]):
            put(developments.file_of(line, days), line)
    return days


def test_a_day_without_any_edition_stops_neither_the_record_nor_its_pages():
    """Nothing came on Tuesday. The next morning holds its close, and that reading is told where a page can show it."""
    closes = {MON: 2.0, TUE: 2.1, WED: 2.2, THU: 2.3, FRI: 1.0}
    cases = [*day_of(MON), morning({MON: 2.0, TUE: 2.1}, day=WED), *day_of(WED)[1:]]
    for before, day in ((WED, THU), (THU, FRI)):
        cases += [morning({before: closes[before]}, day=day), *day_of(day)[1:]]
    days = followed(*cases, morning({FRI: 1.0}, day=NEXT))
    assert TUE not in days and [line["kind"] for line in days[NEXT]][:2] == ["open", "edition"]
    readings = {(day, line["of"]): line for day in days for line in days[day] if line["kind"] == "development"}
    assert [(where, readings[where]["count"]) for where in sorted(readings, key=lambda row: row[1])] == [
        ((MON, MON), 1), ((WED, TUE), 2), ((WED, WED), 3), ((THU, THU), 4), ((FRI, FRI), 0)]
    pages = {day: text(grown(amon_day.draft(day, days[day], [], served))) for day in days}
    told = "over 20 sessions 2.1 points ahead, second session in a row."
    assert f"After the close of Tue, Feb 9. Technology against the market: {told}" in pages[WED]
    assert all("After the close of" not in pages[day] for day in (MON, THU, FRI)) and told not in pages[MON]
    found = text(W.draft(days, FRI, served)["first"])
    assert "We hold no record of Tuesday." in found and "Followed since February 8 · after the close of Thu" in found


def test_a_file_that_holds_no_edition_is_no_day_of_the_week():
    """A word of a person may stand in the file of a day on which nothing came."""
    days = week(skip=("thu",))
    days[THU] = [dict(note(), about="x", known_at=f"{THU}T18:00:00+00:00", out_at=OUT)]
    found = text(W.draft(days, FRI, served)["first"])
    assert "We hold no record of Thursday." in found and "no closing price of Thursday" in found


def test_a_closing_edition_without_the_index_gives_no_week():
    assert "No figure for the whole week" not in page()
    blank = week()
    for line in blank[THU]:
        if line["kind"] == "seal":
            line.pop("rows")
    assert "No figure for the whole week: we hold no closing price of Thursday." in text(
        W.draft(blank, FRI, served)["first"])


def test_a_short_week_draws_its_own_days():
    days = ("2027-02-16", "2027-02-17", "2027-02-18", "2027-02-19")
    found = W.draft(play(*(edition for day in days for edition in day_of(day, spy=0.5))), "2027-02-19", served)
    assert found["name"] == "weeks/2027-02-19/index.html"
    assert "The four days" in text(found["first"]) and "rose 2.0%" in text(found["first"])


# --- the page ---------------------------------------------------------------------------------------------------------

def test_the_week_in_one_sentence_and_one_drawing():
    found = draft()
    assert found["name"] == f"weeks/{FRI}/index.html"
    words = text(found["first"])
    assert "The S&P 500 fund fell 6.2% from the close of Fri, Feb 5 to Friday’s close." in words
    assert "The largest move of a day was Tuesday’s, −6.00%." in words
    spoken = re.search(r'<svg class="sdw-path".*?aria-label="([^"]+)"', found["first"])[1]
    assert "Monday +2.00%, +2.0% since then; Tuesday −6.00%, −4.1% since then" in spoken
    assert spoken.endswith("Friday +3.00%, −6.2% since then")  # chained, not added


def test_a_week_that_ends_where_it_began_is_almost_flat():
    flat = {name: dict(spy=0.01) for name in ("mon", "tue", "wed", "thu", "fri")}
    assert "ended almost where it stood" in page(**flat)


def test_a_week_that_ends_just_below_its_start_has_no_minus_before_a_zero():
    below = draft(**{name: dict(spy=-0.01) for name in ("mon", "tue", "wed", "thu", "fri")})["first"]
    assert "−0.0%" not in below and ">0.0%</text>" in below and "Friday −0.01%, 0.0% since then" in below


def test_the_five_days_lead_to_their_pages_with_what_was_found():
    release = dict(PREMARKET=dict(official=[official()]))
    first = draft(wed=release)["first"]
    row = re.search(rf'<li><a href="../../sessions/{WED}/index.html">(.*?)</a>', first)[1]
    assert text(row) == "Wed 10 Consumer prices" and first.count("../../sessions/") == 5
    assert "Mon 8 our two reads" in text(first)
    nowhere = W.draft(week(), FRI, lambda path: False)["first"]
    assert "sessions/" not in nowhere and "Mon 8 our two reads" in text(nowhere)


def test_lost_mornings_are_named_with_their_reason():
    found = page(thu=dict(OPEN_30M=dict(read=None)))
    assert "Lost mornings: Thu, Feb 11: no 8:01 AM read; our own checks refused it." in found
    assert "Lost mornings" not in page()


def test_a_read_that_came_after_all_is_no_lost_morning():
    refused, made_ = (case("OPEN_30M", -2.5, day=THU, run=run, late=late, read=read)
                      for run, late, read in (("1", 1, None), ("2", 9, "The words")))
    days = play(*(e for day in WEEK[:3] for e in day_of(day)), day_of(THU)[0], refused, made_, *day_of(THU)[2:],
                *day_of(FRI))
    assert any(line["kind"] == "no_read" for line in days[THU])
    assert "Lost mornings" not in text(W.draft(days, FRI, served)["first"])


def test_an_hour_that_never_came_is_named_as_such():
    found = page(tue=dict(hours=("OPEN_30M",)))
    assert "Tue, Feb 9: no 7:01 AM read; no edition came at this hour." in found


def test_the_tests_with_an_answer_stand_in_our_words_with_their_day():
    whole = page(**COUNTED)
    answered = whole.split("The tests with an answer")[1].split("What stays open")[0]
    assert "Mon, Feb 8 · 8:01 AM Confirmation met “GLD stays lower”. GLD −3.10%." in answered
    assert answered.count("Confirmation met") == 4 and "Not decided" not in answered
    assert "The tests with an answer" not in page()


# --- what stays open --------------------------------------------------------------------------------------------------

QUESTION = dict(id=f"{WED}-open-30m/question/gold", kind="question", edition=f"{WED}-OPEN_30M", run="r", page=False,
                known_at=f"{WED}T15:01:00+00:00", by="person", key="gold", said="What does gold answer to?",
                due="2027-04-06", links=["questions/gold/index.html"], **{"as": "added", "out_at": OUT})


def test_an_open_question_stays_until_it_is_answered():
    days = week()
    days[WED].append(QUESTION)
    found = W.draft(days, FRI, served)["first"]
    assert "Open question · answer due April 6, 2027" in text(found)
    assert '<a href="../../questions/gold/index.html">What does gold answer to?</a>' in found
    days[THU].append(dict(id="n/1", kind="note", known_at=f"{THU}T18:00:00+00:00", page=True, by="person",
                          said="It is.", about=QUESTION["id"], edition="", run="", out_at=OUT) | {"as": "outcome"})
    assert "Open question" not in text(W.draft(days, FRI, served)["first"])


def test_a_question_of_an_earlier_week_is_open_too_and_one_of_a_later_week_is_not():
    days = week()
    days["2027-02-03"] = [dict(QUESTION, known_at="2027-02-03T15:01:00+00:00")]
    assert "Open question" in text(W.draft(days, FRI, served)["first"])
    days["2027-02-03"] = [dict(QUESTION, known_at=f"{NEXT}T15:01:00+00:00")]
    assert "Open question" not in text(W.draft(days, FRI, served)["first"])


def test_the_open_question_that_is_due_next_stands_first():
    days = week()
    days[MON].append(dict(QUESTION, id="q/late", key="late", said="THE LATER ONE", due="2027-05-06"))
    days[TUE].append(dict(QUESTION, id="q/none", key="none", said="THE ONE WITHOUT A DAY", due=None))
    days[WED].append(QUESTION)
    found = text(W.draft(days, FRI, served)["first"])
    places = [found.index(words) for words in (QUESTION["said"], "THE LATER ONE", "THE ONE WITHOUT A DAY")]
    assert places == sorted(places)


FOLLOWED = dict(QUESTION, id="q/followed", key="Q1", said="DOES THAT END?", due=None)


def test_a_followed_question_is_listed_once():
    """Until its first reading by its title, then by its newest reading alone."""
    days, line = week(), developments.reading(RULE, morning({MON: -1.2}), [])
    days[MON].append(FOLLOWED)
    assert "DOES THAT END?" in text(W.draft(days, FRI, served)["first"])
    days[MON].append(dict(line, out_at=OUT))
    found = text(W.draft(days, FRI, served)["first"])
    assert "Followed since February 8" in found and "DOES THAT END?" not in found


def test_a_followed_question_that_a_person_has_closed_is_not_open():
    days, line = week(), developments.reading(RULE, morning({MON: 2.2}), [])
    days[MON] += [FOLLOWED, dict(line, out_at=OUT)]
    assert "Five are needed" in text(W.draft(days, FRI, served)["first"])
    days[THU].append(dict(id="n/1", kind="note", known_at=f"{THU}T18:00:00+00:00", page=True, by="person",
                          said="It ended.", about=FOLLOWED["id"], edition="", run="", out_at=OUT) | {"as": "outcome"})
    found = text(W.draft(days, FRI, served)["first"])
    assert "Followed since" not in found and "are needed" not in found and "DOES THAT END?" not in found


def test_a_followed_question_stands_with_its_last_reading_known_when_the_week_closed():
    days, line = week(), developments.reading(RULE, morning({MON: -1.2}), [])
    days[MON].append(dict(line, out_at=OUT))
    days[FRI].append(dict(line, of=FRI, known_at=f"{NEXT}T14:01:00+00:00", said="LATER", out_at=OUT))
    found = W.draft(days, FRI, served)
    assert "Followed since February 8 · after the close of Mon, Feb 8" in text(found["first"])
    assert "Technology against the market" in text(found["first"]) and "LATER" not in grown(found)


def test_a_followed_question_that_ended_in_an_earlier_week_is_not_open():
    days, line = week(), dict(developments.reading(RULE, morning({MON: -1.2}), []), out_at=OUT, state="changed")
    days["2027-02-03"] = [dict(line, of="2027-02-03")]
    assert "Followed since" not in text(W.draft(days, FRI, served)["first"])
    days[MON].append(line)
    assert "Followed since" in text(W.draft(days, FRI, served)["first"])


# --- below the seal ---------------------------------------------------------------------------------------------------

def note(as_="correction", **more):
    return dict(id="2027-02-17-1/note", kind="note", known_at="2027-02-17T18:00:00+00:00", page=True, by="person",
                said="Tuesday’s <count> was three.", about=f"{TUE}-open-30m/read", edition="", run="",
                out_at="2027-02-17T18:05:00+00:00") | {
                    "as": as_} | more


def test_a_note_on_a_day_of_the_week_stands_below():
    days = week()
    days[TUE].append(note())
    found = W.draft(days, FRI, served)
    (ident, part, after, html), = found["inserts"]
    assert (ident, part, after) == ("2027-02-17-1/note", "added", None)
    assert "Correction · Wed, Feb 17, 11:00 AM On Tue, Feb 9: Tuesday’s &lt;count&gt; was three." in text(html)
    assert re.search(r'datetime="([^"]+)"', html)[1] == "2027-02-17T18:00:00+00:00"


def test_additions_stand_in_the_order_in_which_they_came():
    days = week(first_after, **COUNTED)
    days[MON].append(note())
    found = W.draft(days, FRI, served)["inserts"]
    assert [row[0] for row in found] == [f"{NEXT}-premarket/result/2027-02-08/rule", "2027-02-17-1/note"]


def test_a_later_answer_that_answers_nothing_is_no_addition():
    def then(*results):
        return draft(case("PREMARKET", 0.1, day=NEXT, read="x", results=results), **COUNTED)["inserts"]
    open_ = result(watch(FRI, 2), "Not decided", "words", text="NOTHING")
    assert then(open_) == [] and "NOTHING" not in then(open_, result(watch(FRI, 1)))[0][3]
    days = week()
    days[TUE].append(note(page=False))
    assert W.draft(days, FRI, served)["inserts"] == []


def test_the_first_style_serves_every_line():
    found = draft(first_after, **COUNTED)
    used = {name for html in [found["first"].split("<body>")[1], *found["now"].values(), *(
        row[3] for row in found["inserts"])]
        for group in re.findall(r'class="(sd[^"]*)"', html) for name in group.split()}
    head = found["first"][:found["first"].index("</head>")]
    assert used and [name for name in used if not re.search(rf"\.{name}\b", head)] == []


def test_the_same_record_gives_the_same_page():
    assert draft(first_after, **COUNTED) == draft(first_after, **COUNTED)


def test_the_other_hours_of_a_day_change_nothing():
    more = [case(clock, 0.1, day=MON) for clock in CHECKPOINTS
            if clock.startswith("HOURLY") and clock != "HOURLY_1100"]
    cases = [*day_of(MON)[:3], *more, day_of(MON)[3], *(e for day in WEEK[1:] for e in day_of(day))]
    assert W.draft(play(*cases), FRI, served)["first"] == draft()["first"]
