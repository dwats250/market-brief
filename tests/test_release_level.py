"""A revision is not the month's figure (`release-level.v1`).

Dec 4, 2026, 10:02, accepted: "September cut close to flat at {{bls-empsit-revision-2026-09}}" printed -57 thousand.
That was the revision; September stood at +3. The record holds both (`revised_from` 60, `revised_to` 3)."""

import pytest

from market_brief.language import RELEASE_LEVEL, misplaced, repair

ROWS = {
    "rev-sep": dict(metric="payroll revision", value=-57, revised_from=60, revised_to=3, frequency="release"),
    "rev-all": dict(metric="combined payroll revision", value=-78, frequency="release"),
    "rev-up": dict(metric="payroll revision", value=40, revised_from=10, revised_to=50, frequency="release"),
    "jobs": dict(metric="nonfarm payroll change", value=-6, frequency="release"),
    "SPY-daily": dict(metric="daily return", value=-1.2, frequency="daily"),
}


@pytest.mark.parametrize("text", [
    "Both prior months were revised lower, with September cut close to flat at {{rev-sep}}.",
    "September was cut to {{rev-sep}} thousand.", "September stands at {{rev-sep}}.", "September printed {{rev-sep}}.",
    "September was revised down to {{rev-sep}}.", "Payrolls were {{rev-all}} thousand over two months.",
    "Payrolls were revised by {{jobs}} thousand.", "A revision of {{jobs}} hurts.",
    # Independent review, Dec 23: the real Dec 4 sentence with one id exchanged, and its reverse.
    "Payrolls fell by {{rev-all}} thousand.", "September payrolls fell by {{rev-sep}} thousand.",
    "Prior months were revised, while payrolls fell by {{rev-all}} thousand.",
    "After the revisions payrolls fell by {{rev-all}} thousand.", "Revised or not, jobs shrank {{rev-all}} thousand.",
    "Payrolls were revised down {{jobs}} thousand.", "The revision took {{jobs}} thousand off September.",
    "Payrolls were revised {{jobs}} thousand.", "Revisions cut {{jobs}} thousand from September.",
])
def test_a_revision_in_the_place_of_a_level_and_a_level_in_the_place_of_a_revision_are_found(text):
    assert misplaced(text, ROWS)


PAY = dict(metric="nonfarm payroll change", value=12, reference_period="2026-11", frequency="release")
BOTH = dict(ROWS, pay=PAY)


@pytest.mark.parametrize("text", [
    # Second confirmation, Dec 23 (F-27): each of the first kinds was accepted. What was cut says which figure it is.
    "Payrolls were cut by {{rev-all}} thousand.", "Employers cut payrolls by {{rev-all}} thousand.",
    "Employment was trimmed by about {{rev-all}} thousand.", "Firms lowered headcount by {{rev-all}} thousand.",
    "Payrolls rose {{pay}} thousand while employers cut jobs by a net {{rev-sep}} thousand.",
    "September was lowered by {{pay}} thousand.", "Prior months were cut by {{pay}} thousand.",
    "Prior months were trimmed by {{pay}} thousand.", "Prior months were revised by a combined {{pay}} thousand.",
    "Revisions subtracted {{pay}} thousand.", "Downward revisions knocked {{pay}} thousand off.",
    "The report lowered the two prior months by a combined {{pay}} thousand.",
    "The prior two months lost {{pay}} thousand to revisions.", "October was marked down by {{pay}} thousand.",
    "Prior-month payrolls were cut by {{pay}} thousand.",
])
def test_what_was_cut_says_which_of_the_two_figures_belongs_there(text):
    assert misplaced(text, BOTH)


@pytest.mark.parametrize("text", [
    "Prior months were trimmed by a combined {{rev-all}} thousand.",
    "The prior two months lost {{rev-all}} thousand to revisions.",
    "Prior months were cut by a net {{rev-all}} thousand.", "Revisions subtracted {{rev-all}} thousand.",
    "Payrolls for September and October were cut by {{rev-all}} thousand.",
    "Payrolls were cut by a combined {{rev-all}} thousand over the two prior months.",
    "Prior months' payrolls were lowered by {{rev-all}} thousand.", "Both were cut by {{rev-all}} thousand.",
    "October was marked down by {{rev-sep}} thousand.", "Downward revisions knocked {{rev-all}} thousand off.",
    "Payrolls were cut by {{rev-all}} thousand in revisions.",
    # The month's own figure, near the same words.
    "Payrolls were cut by {{pay}} thousand.", "Employers cut payrolls by {{pay}} thousand in November.",
    "November was cut by {{pay}} thousand jobs.", "In September and since, employers cut payrolls by {{pay}} thousand.",
    "Payrolls rose {{pay}} thousand after downward revisions of {{rev-all}} thousand.",
    "Payrolls lost {{pay}} thousand, and revisions to prior months were small.",
    "The revised payrolls rose by {{pay}} thousand.", "Revised or not, growth was {{pay}} thousand.",
])
def test_true_sentences_with_the_same_words_are_not_refused(text):
    assert not misplaced(text, BOTH)


@pytest.mark.parametrize("text", [
    "Payrolls printed {{jobs}} with upward revisions of {{rev-all}} and more.",
    "Payrolls fell by {{jobs}} thousand and prior months were revised by {{rev-all}} thousand.",
    "Prior months were cut by {{rev-all}}, while wages held.", "September was revised {{rev-sep}}.",
    "The combined revision, {{rev-all}}, matters more.", "The combined revision was {{rev-all}}.",
    "A {{rev-all}} thousand revision outweighs it.", "SPY was cut to {{SPY-daily}}.",
    "September was revised down by {{rev-sep}} thousand.", "Prior months were trimmed by {{rev-all}} thousand.",
    "The report lowered the two prior months by {{rev-all}} thousand.", "September was raised by {{rev-up}} thousand.",
    "Payrolls were revised down to {{jobs}} thousand.", "Revisions left September at {{jobs}} thousand.",
    "Revisions aside, payrolls fell by {{jobs}} thousand.", "The revision took {{rev-sep}} thousand off September.",
    "Unknown {{nothing}} at all.",
])
def test_the_ways_the_analyst_has_quoted_them_rightly_pass(text):
    assert not misplaced(text, ROWS)


def fix(text, listed=(RELEASE_LEVEL,)):
    value = dict(sections=dict(events=[dict(text=text)]))
    fixed, repairs = repair(value, ROWS, set(listed))
    return fixed["sections"]["events"][0]["text"], repairs


def test_the_number_is_dropped_where_the_sentence_stands_without_it():
    said = "Both prior months were revised lower, with September cut close to flat at {{rev-sep}}."
    text, repairs = fix(said)
    assert text == "Both prior months were revised lower, with September cut close to flat."
    assert repairs == [{"rule": RELEASE_LEVEL, "path": "sections.events[0].text", "from": said, "to": text}]
    assert fix("September was cut to {{rev-sep}} thousand jobs, a poor sign.")[0] == "September was cut, a poor sign."
    assert fix(said, listed=())[1] == []


@pytest.mark.parametrize("text", [
    "September stands at {{rev-sep}}.",                 # nothing would be left of the claim
    "September was raised to {{rev-sep}}.",             # and the direction is wrong
    "Payrolls were revised by {{jobs}} thousand.",
    "Payrolls fell by {{rev-all}} thousand.", "The revision took {{jobs}} thousand off September.",
])
def test_otherwise_it_is_left_for_the_refusal(text):
    assert fix(text) == (text, [])


def test_the_validator_refuses_what_is_left_only_while_the_rule_is_listed():
    from market_brief.language import problem
    value = dict(sections=dict(events=[dict(text="September stands at {{rev-sep}}.")]))
    assert problem(value, ROWS, {RELEASE_LEVEL}) == \
        "a revision and a level are confused at sections.events[0].text"
    assert problem(value, ROWS, set()) is None
