"""The session record (`session_record`) on invented editions of three days in February 2027 (`session_cases`)."""
import json
import re

import pytest
from session_cases import DAY, NEXT, OUT, case, kept, official, play, result, subject

from market_brief.session_record import RULES, append, broken, lines, read, slug

METALS = dict(headline="Metals lead the fall", cites=["SPY", "GLD"], tests=[{}],
              take="Metals lead the fall; it is wrong if metals recover by the close.")
WHOLE = dict(headline="Quiet", take="DIA staying firm through the afternoon would show it wrong.")
FELL = dict(GLD=-2.0, SLV=-3.0)
LATER = ("HOURLY_1100", "HOURLY_1200", "HOURLY_1300", "HOURLY_1400", "HOURLY_1500")
day = [case("PREMARKET", 0.2, read=WHOLE), case("OPEN_1M", 0.1), case("OPEN_30M", -0.5, read=METALS, prints=FELL),
       *(case(hour, -0.6) for hour in LATER), case("CLOSE_1M", -0.7, prints=dict(FELL, GLD=1.0))]
next_premarket = case("PREMARKET", 0.1, day=NEXT)
opening = case("OPEN_30M", -0.5, read=METALS, prints=FELL)
WATCH = f"watch-{opening['run']}-1"


def ids(L, kind, of=DAY):
    return [line["id"] for line in L[of] if line["kind"] == kind]


def only(L, kind, of=DAY):
    found, = [line for line in L[of] if line["kind"] == kind]
    return found


def kinds(L, of=DAY):
    return [line["kind"] for line in L[of]]


# --- ids, order, what never changes -----------------------------------------------------------------------------------

def test_ids_are_fit_for_a_page_and_the_edition_keeps_its_name():
    L = play(case("OPEN_30M", -0.5, read="Metals lower", official=[official()], subjects=[subject()]))
    assert ids(L, "read") == ["2027-02-10-open-30m/read"] and L[DAY][1]["edition"] == "2027-02-10-OPEN_30M"
    assert ids(L, "official") == ["2027-02-10-open-30m/official/bls-cpi-2027-02-10t13-30-00-00-00"]
    assert not any(re.search(r"live-|watch-|[A-Z_]|~/", line["id"]) for line in L[DAY])
    assert slug("Minutes of the FOMC, Jan 26–27") == "minutes-of-the-fomc-jan-26-27"


def test_a_whole_day_in_its_order():
    L = play(*day)
    assert kinds(L) == ["open", "edition", "read", "edition", "edition", "read", *["edition"] * 6, "seal"]
    assert (L[DAY][0]["schema"], L[DAY][0]["previous"], len(L[DAY][0]["expected"])) == (
        "session-record/1", "2027-02-09", 9)
    seal = L[DAY][-1]
    assert (seal["said"], seal["closing"], seal["last_edition"], seal["missing"]) == (
        "Closed.", "2027-02-10-CLOSE_1M", "2027-02-10-CLOSE_1M", [])
    assert {row["symbol"]: row["value"] for row in seal["rows"]} == dict(SPY=-0.7, GLD=1.0)


def test_the_same_edition_twice_adds_nothing():
    one = case("OPEN_30M", -0.5)
    assert play(one, one) == play(one)


def test_every_id_is_there_once():
    L = play(*day, case("CLOSE_1M", -0.8, run="2", late=9), next_premarket, case("PREMARKET", 0.1, run="2", day=NEXT))
    for there in L.values():
        assert len({line["id"] for line in there}) == len(there)


@pytest.mark.parametrize("upto", range(1, len(day)))
def test_later_editions_change_no_earlier_line(upto):
    spoiled = [edition | dict(prints={s: [-3 * value, at] for s, (value, at) in edition["prints"].items()})
               for edition in day[upto:]]
    start = kept(*day[:upto])
    assert kept(*day)[DAY].startswith(start[DAY]) and kept(*day[:upto], *spoiled)[DAY].startswith(start[DAY])


def test_a_line_says_what_the_facts_say_and_no_price_or_word_of_its_own():
    line = only(play(opening), "read")
    assert (line["said"], line["by"], line["cites"], line["page"]) == (
        "Metals lead the fall", "analyst", ["SPY", "GLD"], True)
    assert line["rows"][0] == dict(symbol="SPY", value=-0.5, unit="%", baseline="2027-02-09 close",
                                   source="alpaca-iex", at=opening["known_at"])
    assert line["tests"] == opening["read"]["tests"] and line["known_at"] == opening["known_at"]


# --- reads that are not there -----------------------------------------------------------------------------------------

def test_a_refused_read_and_an_edition_that_never_came():
    L = play(case("OPEN_30M", -0.5))
    refused, never = [line for line in L[DAY] if line["kind"] == "no_read"]
    assert (refused["id"], refused["of"], refused["said"]) == (
        "2027-02-10-open-30m/no-read", "2027-02-10-OPEN_30M", "No accepted reading.")
    assert (never["id"], never["of"], never["said"]) == (
        "2027-02-10-open-30m/no-read/premarket", "2027-02-10-PREMARKET",
        "No edition came at this hour, and no reading.")
    assert len(ids(play(case("OPEN_30M", -0.5), case("HOURLY_1100", -0.5)), "no_read")) == 2      # said once


@pytest.mark.parametrize("basis, why", [
    ("synthesis_rejected", "refused by our own checks"), ("synthesis_unavailable", "the call failed"),
    ("price_sources_unavailable", "not requested: no prices"),
    ("no_accepted_analysis", "none accepted this session, and none requested"),
    ("synthesis_not_accepted", "not accepted"), (None, "no reason on file"), ("a new basis", "no reason on file")])
@pytest.mark.parametrize("clock", ["PREMARKET", "OPEN_30M"])
def test_a_missing_read_says_which_of_the_reasons_it_was(clock, basis, why):
    """"Analysis not accepted" was said of a call that failed (HTTP 503) as well."""
    line = next(line for line in play(case(clock, -0.5, no_read=basis))[DAY] if line["kind"] == "no_read")
    assert (line["said"], line["why"], line.get("basis")) == ("No accepted reading.", why, basis)


def test_no_hour_after_the_opening_ever_says_that_it_has_no_read():
    assert not ids(play(*day[:4]), "no_read")


# --- the index --------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("path, marks", [
    ([-0.5, -1.6], 1), ([-0.5, -1.5], 1), ([-0.5, -1.4], 0), ([0.3, -0.3], 1), ([0.2, -0.3], 0), ([0.3, -0.2], 0),
    ([-0.5, -1.6, -1.7, -2.6], 2), ([-0.5, None, -1.6], 1)])
def test_index_marks(path, marks):  # the first figure is the 8:01 read's
    L = play(case("OPEN_30M", path[0], read="A"), *(case(c, spy) for c, spy in zip(LATER, path[1:])))
    assert len(ids(L, "index")) == marks


def test_what_a_mark_is_measured_from():
    L = play(case("OPEN_30M", -0.5, read="A"), case("HOURLY_1100", -1.6), case("HOURLY_1200", -2.6))
    first, second = [line for line in L[DAY] if line["kind"] == "index"]
    assert first["since"] == dict(id="2027-02-10-open-30m/read", value=-0.5)
    assert second["since"] == dict(id="2027-02-10-hourly-1100/index", value=-1.6)
    assert (first["rule"], first["page"]) == ("index.v1", False)


def test_a_refused_read_is_no_mark():
    L = play(case("PREMARKET", -0.20, read="A"), case("OPEN_30M", -0.30), case("HOURLY_1100", -0.90),
             case("HOURLY_1200", -1.35))
    assert ids(L, "index") == ["2027-02-10-hourly-1200/index"]
    assert only(L, "index")["since"]["id"] == "2027-02-10-premarket/read"


def test_without_a_read_the_first_price_is_the_start():
    L = play(case("PREMARKET"), case("OPEN_1M", 0.4), case("OPEN_30M", 0.9), case("HOURLY_1100", 1.4))
    assert only(L, "index")["since"] == dict(id="2027-02-10-open-1m/edition", value=0.4)


def test_a_read_states_the_index_itself():
    assert not ids(play(case("PREMARKET", -0.5, read="A"), case("OPEN_30M", -2.0, read="B")), "index")


# --- facts that could not be taken ------------------------------------------------------------------------------------

def test_facts_that_could_not_be_taken_say_so_and_claim_nothing():
    L = play(case("OPEN_30M", error="ValueError: x"))[DAY]
    assert [line["kind"] for line in L] == ["open", "edition"] and L[1]["why"] == "ValueError: x"
    assert "rows" not in L[1]


def test_the_same_run_with_its_facts_after_all_adds_nothing():
    first = play(case("OPEN_30M", error="ValueError: x"), case("HOURLY_1100", -0.5))
    assert play(case("OPEN_30M", error="ValueError: x"), case("HOURLY_1100", -0.5), opening) == first
    assert [line["of"] for line in first[DAY] if line["kind"] == "no_read"] == ["2027-02-10-PREMARKET"]


def test_a_closing_edition_without_facts_still_closes_its_day():
    broke = case("CLOSE_1M", error="ValueError: x")
    L = play(*day[:-1], broke)
    last = L[DAY][-1]
    assert (last["kind"], last["said"], last["closing"], last["missing"]) == (
        "seal", "Closed.", "2027-02-10-CLOSE_1M", [])
    assert "rows" not in last
    assert "No closing edition." not in str(play(*day[:-1], broke, next_premarket))


def test_a_closing_edition_without_a_price_closes_the_day():
    L = play(*day[:-1], case("CLOSE_1M"))
    assert L[DAY][-1]["said"] == "Closed." and "rows" not in L[DAY][-1]


# --- the close --------------------------------------------------------------------------------------------------------

def test_the_close_does_not_judge_the_words_of_a_read():
    """Only a watch, which says what would confirm it, what would change it and until when, is answered from prices."""
    assert METALS["take"].endswith("it is wrong if metals recover by the close.")
    last = [line for line in play(*day)[DAY] if line["edition"].endswith("CLOSE_1M")]
    assert [line["kind"] for line in last] == ["edition", "seal"] and last[-1]["rows"][1]["value"] == 1.0  # gold did


def test_without_a_closing_edition_the_next_session_seals():
    L = play(*day[:-1], next_premarket)
    seal = L[DAY][-1]
    assert seal["said"] == "No closing edition." and seal["last_edition"] == "2027-02-10-HOURLY_1500"
    assert (seal["id"], seal["missing"], "closing" in seal) == (
        "2027-02-11-premarket/seal/2027-02-10", ["CLOSE_1M"], False)
    assert seal["known_at"] == next_premarket["known_at"] and seal["rows"][0]["value"] == -0.6
    assert kinds(L, NEXT)[0] == "open"


def test_the_last_edition_of_an_unclosed_day_is_the_latest_hour_not_the_last_to_come():
    late = case("HOURLY_1500", -0.6, prints=dict(QQQ=-0.9)), case("HOURLY_1400", -0.4)
    seal = play(opening, *late, next_premarket)[DAY][-1]
    assert seal["last_edition"] == "2027-02-10-HOURLY_1500"
    assert [(row["symbol"], row["value"]) for row in seal["rows"]] == [("SPY", -0.6)]


@pytest.mark.parametrize("rights, named", [
    ("cleared", ["SPY", "QQQ", "GLD", "RSP"]), ("private", ["SPY", "QQQ", "GLD"])])
def test_the_seal_names_no_fund_of_a_hidden_subject(rights, named):
    prints = dict(QQQ=0.1, GLD=0.2, RSP=0.3)
    L = play(case("OPEN_30M", 0.8, read=METALS, prints=prints, subjects=[subject(rights=rights)]),
             case("CLOSE_1M", 0.7, prints=prints))
    assert [row["symbol"] for row in L[DAY][-1]["rows"]] == named


def test_a_price_keeps_the_hour_it_was_traded_at():
    edition = case("CLOSE_1M", -0.7, prints=dict(FELL, GLD=1.0))
    edition["prints"]["GLD"][1] = "2027-02-10T20:58:31+00:00"
    L = play(opening, edition)
    for line in (L[DAY][-1], [line for line in L[DAY] if line["kind"] == "edition"][-1]):
        assert {row["symbol"]: row["at"] for row in line["rows"]}["GLD"] == "2027-02-10T20:58:31+00:00"
    assert {row["symbol"]: row["at"] for row in L[DAY][-1]["rows"]}["SPY"] == edition["known_at"]


def test_a_note_before_the_first_edition_stops_neither_the_opening_nor_the_seal():
    """The session is opened by its first edition, whatever stood there before; the next one closes it as ever."""
    stray = dict(id="n/1", kind="note", known_at=f"{DAY}T10:00:00+00:00", page=True, said="x")
    L = play(case("PREMARKET", -0.1), case("PREMARKET", 0.1, day=NEXT),
             files={DAY: append(b"", [stray], OUT)})
    assert [line["kind"] for line in L[DAY][:3]] == ["note", "open", "edition"]
    seal, = (line for line in L[DAY] if line["kind"] == "seal")
    assert seal["said"] == "No closing edition." and seal["missing"] == L[DAY][1]["expected"][1:]


def test_a_file_that_holds_no_edition_owes_no_seal():
    """No edition came on that day, but something stands in its file: the next one goes on all the same."""
    stray = dict(id="n/1", kind="note", known_at=f"{DAY}T18:00:00+00:00", page=True, said="x")
    new = lines(case("PREMARKET", 0.1, day=NEXT, read="W"), {DAY: [stray]})
    assert [(day, line["kind"]) for day, line in new][:2] == [(NEXT, "open"), (NEXT, "edition")]


@pytest.mark.parametrize("more", [{}, dict(edition="2027-02-09-CLOSE_1M")], ids=["bare", "of an earlier edition"])
def test_a_note_after_an_editions_clock_does_not_make_that_edition_late(more):
    """A word of a person is no edition: one that is written minutes after the first edition's clock, before its facts
    are, neither stops the record nor calls the edition late."""
    note = dict(id="n/1", kind="note", known_at=f"{DAY}T14:05:00+00:00", page=True, said="x", **more)
    first = case("PREMARKET", 0.1, read="W")
    assert first["known_at"] < note["known_at"]
    new = [line for _, line in lines(first, {DAY: [note]})]
    assert [line["kind"] for line in new] == ["open", "edition", "read"]
    assert not any("late_after" in line for line in new)


def test_a_closing_edition_after_that_seal_is_an_addition():
    L = play(*day[:-1], next_premarket, day[-1])
    late = L[DAY][-1]
    assert (late["kind"], late["as"], late["late_after"]) == ("edition", "added", "2027-02-11-PREMARKET")
    assert len(ids(L, "seal")) == 1


def test_the_missing_hours_of_a_short_session():
    L = play(*(case(c, 0.1, day="2026-11-27") for c in ("PREMARKET", "OPEN_30M", "HOURLY_1100", "CLOSE_1M")))
    assert L["2026-11-27"][-1]["missing"] == ["OPEN_1M", "HOURLY_1200"]


# --- a checkpoint run again, an edition that comes late ---------------------------------------------------------------

def test_a_second_run_of_a_checkpoint_stands_beside_the_first():
    L = play(case("OPEN_30M", -0.5, run="1", read="A"), case("OPEN_30M", -0.5, run="2", read="B"))
    assert ids(L, "read") == ["2027-02-10-open-30m/read", "2027-02-10-open-30m~2/read"]
    assert (L[DAY][-1]["as"], L[DAY][-1]["about"]) == ("replaced", "2027-02-10-open-30m/read")
    assert L[DAY][-2]["about"] == "2027-02-10-open-30m/edition"


def test_a_second_run_that_carries_the_first_read_does_not_deny_it():
    carried = case("OPEN_30M", -0.5, run="2", carries=opening["run"])
    assert len(ids(play(opening, carried), "no_read")) == 1                    # the 7:01 edition that never came
    refused = play(opening, case("OPEN_30M", -0.5, run="2"))[DAY][-1]
    assert (refused["kind"], refused["as"], refused["about"]) == ("no_read", "replaced", "2027-02-10-open-30m/read")


def test_an_edition_after_a_later_one_is_marked_and_measured_from_before_its_own_hour():
    L = play(opening, case("HOURLY_1200", -1.6), case("HOURLY_1100", -1.7))
    late = [line for line in L[DAY] if line["edition"].endswith("1100")]
    assert {line["late_after"] for line in late} == {"2027-02-10-HOURLY_1200"}
    assert late[-1]["since"]["id"] == "2027-02-10-open-30m/read"
    # The next hour is measured from the 12:00 mark, though the 11:00 one stands below it.
    more = play(opening, case("HOURLY_1200", -1.6), case("HOURLY_1100", -2.7), case("HOURLY_1300", -1.7))
    assert len(ids(more, "index")) == 2


# --- releases, subjects, results --------------------------------------------------------------------------------------

def test_a_release_is_named_once_and_an_old_one_not_at_all():
    old = official("bls-cpi/2027-01-13T13:30:00+00:00", published="2027-01-13T13:30:00+00:00")
    L = play(case("PREMARKET", official=[official(), old]), case("OPEN_1M", 0.1, official=[official()]),
             case("PREMARKET", day=NEXT, official=[official()]))
    line = only(L, "official")
    assert (line["said"], line["by"], line["period"], line["rows"][0]["at"]) == (
        "Consumer Price Index", "issuer", "January 2027", f"{DAY}T13:30:00+00:00")
    assert not ids(L, "official", NEXT)


def test_a_subject_and_the_hour_it_turned():
    L = play(case("OPEN_30M", 0.8, subjects=[subject(rights="cleared")]), case("HOURLY_1100", -0.2),
             case("HOURLY_1200", -0.3), case("HOURLY_1300", -0.9))
    chosen, turned = [line for line in L[DAY] if line["kind"] == "subject"]
    assert (chosen["page"], chosen["rule"], len(chosen["rows"])) == (True, "beneath.v2/P1", 2)
    assert (turned["id"], turned["as"], turned["about"], turned["was"], turned["page"], turned["rule"]) == (
        "2027-02-10-hourly-1200/subject/beneath/turned", "later", chosen["id"], 0.8, True, "turned.v1")


def test_a_subject_with_private_rights_is_kept_hidden_and_so_is_what_became_of_it():
    L = play(case("OPEN_30M", 0.8, subjects=[subject()]), case("HOURLY_1100", -0.3))
    chosen, turned = [line for line in L[DAY] if line["kind"] == "subject"]
    assert chosen["page"] is False and chosen["rights"] == "private" and turned["page"] is False


@pytest.mark.parametrize("clock, late, turns", [("OPEN_1M", 1, 0), ("OPEN_1M", 45, 1), ("HOURLY_1100", 1, 1)])
def test_a_subject_turns_only_after_its_hour(clock, late, turns):
    """An edition of before that comes later holds a price from before it."""
    L = play(case("OPEN_30M", 0.8, subjects=[subject()]), case(clock, -0.6, late=late))
    assert len([line for line in L[DAY] if line["kind"] == "subject" and line.get("as") == "later"]) == turns


@pytest.mark.parametrize("state", ["ran", "off", "failed"])
def test_an_edition_says_whether_its_rules_ran(state):
    assert only(play(case("OPEN_30M", 0.1, subject_rules=state)), "edition")["subject_rules"] == state


def test_what_stands_out_is_kept_once():
    out = [dict(key="Rates/curve", text="2s10s +9 bp", detail="highest of 9")]
    L = play(case("OPEN_30M", 0.1, standouts=out), case("HOURLY_1100", 0.1, standouts=out))
    assert ids(L, "standout") == ["2027-02-10-open-30m/standout/1"]


def test_results_stand_with_the_session_that_set_the_test_and_only_when_new():
    first = result(WATCH, "Not decided", "payout")
    L = play(opening, case("CLOSE_1M", -0.7, results=[first], results_note="Close: the last trades before it."),
             case("PREMARKET", 0.1, day=NEXT, results=[first]),
             case("OPEN_30M", 0.1, day=NEXT, results=[result(WATCH), result("watch-unknown-1")]))
    undecided, met = [line for line in L[DAY] if line["kind"] == "result"]
    assert undecided["items"] == [dict(test=WATCH, label="Not decided", said=first["text"], state=first["state"])]
    assert undecided["items"][0]["state"]["confirmation"] == dict(state="payout", why="payout")
    assert (undecided["note"], undecided["about"], undecided["rule"]) == (
        "Close: the last trades before it.", ["2027-02-10-open-30m/read"], RULES["results"])
    assert (met["id"], met["as"], met["page"], met["items"][0]["state"]["level"]) == (
        "2027-02-11-open-30m/result/2027-02-10/rule", "outcome", True, "confirmation_met")
    assert not ids(L, "result", NEXT)


def answers(*results):
    """What the record and the page of the session keep of these answers to its watch, one an edition."""
    editions = zip(("CLOSE_1M", "PREMARKET", "OPEN_1M"), (DAY, NEXT, NEXT), results, strict=False)
    return [(line["edition"][11:], line["page"], line["items"][0]["label"]) for line in play(opening, *(
        case(hour, -0.7, day=on, results=[found]) for hour, on, found in editions))[DAY] if line["kind"] == "result"]


def test_an_answer_is_new_by_its_state_and_reason_and_not_by_its_words():
    """The label alone was kept and compared: another reason was lost, and another word for one answer was a new one."""
    assert answers(result(WATCH, "Not decided", "payout"), result(WATCH, "Not decided", "close")) == [
        ("CLOSE_1M", True, "Not decided"), ("PREMARKET", False, "Not decided")]
    # Neither side came true: the label tells of both, so a change of the other one is a change of the answer.
    neither = result(WATCH, "Neither condition fully met")
    turned = dict(neither, state=dict(neither["state"], contradiction=dict(state="partly_met")))
    assert len(answers(neither, turned)) == 2 and len(answers(neither, dict(neither))) == 1
    assert answers(result(WATCH), result(WATCH, "True when written, and at the close")) == [
        ("CLOSE_1M", True, "Confirmation met")]
    true, false = result(WATCH, "True at the close"), result(WATCH, "Not true at the close")
    assert answers(true, false, false) == [
        ("CLOSE_1M", True, "True at the close"), ("PREMARKET", True, "Not true at the close")]
    other = result(WATCH)
    other["state"] = dict(other["state"], basis="completed_bars", contradiction=dict(state="payout", why="payout"))
    assert answers(result(WATCH), other) == [("CLOSE_1M", True, "Confirmation met")]  # its line would say the same


def test_only_undecided_watches_at_the_close_are_a_line_of_the_page():
    open_ = dict(results=[result(WATCH, "Not decided", "words")])
    at_noon, closing = (only(play(opening, case(c, -0.5, **open_)), "result") for c in ("HOURLY_1200", "CLOSE_1M"))
    assert closing["page"] is True and {item["label"] for item in closing["items"]} == {"Not decided"}
    assert at_noon["page"] is False
    next_day = play(opening, case("CLOSE_1M", -0.5), case("CLOSE_1M", -0.5, day=NEXT, **open_))
    assert only(next_day, "result")["page"] is False                           # not this session's own close


def on_a_page(L, test, of=DAY):
    return [(line["edition"][11:], item["label"]) for line in L[of] if line["kind"] == "result" and line["page"]
            for item in line["items"] if item["test"] == test]


def test_a_watch_undecided_before_the_close_is_told_there_once():
    """Its line at eleven is no line of the page, and at the close its label was not new: no page ever told it."""
    two = case("OPEN_30M", -0.5, read=dict(headline="A", tests=[{}, {}]))
    first, second = (f"watch-{two['run']}-{number}" for number in (1, 2))
    open_ = result(first, "Not decided", "payout")
    met = result(second)
    closing = case("CLOSE_1M", -0.7, results=[open_, met])
    eleven = case("HOURLY_1100", -0.6, results=[open_])
    L = play(two, eleven, case("HOURLY_1200", -0.6, results=[open_, met]), closing)
    assert on_a_page(L, first) == [("CLOSE_1M", "Not decided")]
    assert on_a_page(L, second) == [("HOURLY_1200", "Confirmation met")]
    again = play(two, eleven, closing, case("CLOSE_1M", -0.7, run="2", late=9, results=[open_, met]),
                 case("PREMARKET", 0.1, day=NEXT, results=[open_]))
    assert on_a_page(again, first) == [("CLOSE_1M", "Not decided")]
    # Another session's close is not its own, and says nothing it has not learned.
    later = play(two, eleven, case("CLOSE_1M", 0.1, day=NEXT, results=[open_]))
    assert on_a_page(later, first) == [] and len(ids(later, "result")) == 1


@pytest.mark.parametrize("then", [result(WATCH, "Not decided", "payout"), result(WATCH, "Partly met")])
@pytest.mark.parametrize("late", ["HOURLY_1100", "HOURLY_1200"])
def test_a_late_edition_does_not_take_back_a_result_and_it_is_not_told_twice(then, late):
    """Met at one o'clock; an earlier edition came after it and said "Not decided"; the next one said "met" again."""
    met = result(WATCH)
    L = play(opening, case("HOURLY_1300", -0.6, results=[met]), case(late, -0.6, results=[then]),
             case("HOURLY_1400", -0.6, results=[met]), case("CLOSE_1M", -0.6, results=[met]))
    told = [(line["edition"][11:], item["label"]) for line in L[DAY] if line["kind"] == "result"
            for item in line["items"]]
    assert told == [("HOURLY_1300", "Confirmation met")]


def test_a_late_edition_tells_what_no_later_one_has_told():
    L = play(opening, case("HOURLY_1200", -0.6), case("HOURLY_1100", -0.6, results=[result(WATCH)]),
             case("HOURLY_1300", -0.6, results=[result(WATCH)]))
    assert on_a_page(L, WATCH) == [("HOURLY_1100", "Confirmation met")]


def test_a_closing_edition_that_comes_after_the_next_morning_tells_no_older_answer():
    L = play(opening, case("PREMARKET", 0.1, day=NEXT, results=[result(WATCH)]),
             case("CLOSE_1M", -0.6, results=[result(WATCH, "Not decided", "missing")]))
    assert on_a_page(L, WATCH) == [("PREMARKET", "Confirmation met")] and len(ids(L, "result")) == 1


@pytest.mark.parametrize("label, page", [("reversed", True), ("unresolved", False)])
def test_the_analyst_s_own_verdicts(label, page):
    said = dict(verdicts=[dict(test=WATCH, verdict=label, text="Gold rose.")])
    line = only(play(opening, case("PREMARKET", 0.1, day=NEXT, read="A", **said)), "result")
    assert (line["by"], line["page"], line["items"]) == (
        "analyst", page, [dict(test=WATCH, label=label, said="Gold rose.")])
    same_day = only(play(opening, case("HOURLY_1200", 0.1, read="A", **said)), "result")
    assert same_day["page"] is False


def test_hidden_kinds():
    out = [dict(key="Rates/curve", text="t", detail="d")]
    every = play(case("OPEN_30M", 0.8, read=METALS, prints=FELL, subjects=[subject()], standouts=out,
                      official=[official()]), case("HOURLY_1100", -1.0), case("CLOSE_1M", -1.0))[DAY]
    assert {line["kind"] for line in every if not line["page"]} == {"open", "edition", "index", "standout", "subject"}
    assert {line["kind"] for line in every if line["page"]} == {"read", "no_read", "official", "seal"}


# --- the file ---------------------------------------------------------------------------------------------------------

def test_the_chain():
    rows = [line for _, line in lines(opening, {})]
    data = append(b"", rows, OUT)
    assert broken(data) is None and broken(data.replace(b"-0.5", b"-0.4", 1)) == 3
    assert [line["out_at"] for line in read(data)] == [OUT] * len(rows) and read(data)[0]["before"] is None
    whole = data.splitlines(keepends=True)
    assert broken(b"".join([*whole[:2], *whole[3:]])) == 3 and broken(whole[0] + b"{torn") == 2 and broken(b"") is None


def test_lines_are_added_at_the_end_and_in_one_go_or_several_they_are_the_same():
    rows = [line for _, line in lines(opening, {})]
    one, two = append(b"", rows, OUT), append(append(b"", rows[:2], OUT), rows[2:], OUT)
    assert one == two and append(one, [], OUT) == one


def test_a_sentence_with_a_line_separator_is_still_one_line():
    data = append(b"", [dict(id="a", said="one\u2028two\u0085three\nfour")], OUT)
    assert data.count(b"\n") == 1 and read(data)[0]["said"] == "one\u2028two\u0085three\nfour" and broken(data) is None


def test_a_figure_that_is_no_number_is_refused_and_not_written():
    with pytest.raises(ValueError):
        append(b"", [dict(value=float("nan"))], OUT)


def test_the_function_reads_nothing_but_its_arguments():
    first = json.dumps(lines(opening, {}))
    assert json.dumps(lines(json.loads(json.dumps(opening)), {})) == first and "out_at" not in first
