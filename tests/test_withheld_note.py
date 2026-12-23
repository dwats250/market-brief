"""A withheld record is noted beside the list it is missing from, with the detail still in Sources & coverage
(MI-CHRISTMAS-02, review of the first release)."""

import json

import pytest
from test_optional_record_containment import UNKNOWN, admit, bad_relationship, bad_watch, opening, with_fault
from test_optional_record_containment import setup as setup  # the shared fixture

from market_brief import amon_composition, experiments
from market_brief.continuity import WITHHELD_REASONS, interpretation_record
from market_brief.render import render

NOTE = 'class="fine withheld-note"'


def contained(setup, key, record):
    packet, context = setup
    accepted, withheld = admit(with_fault(key, record), setup)
    return packet, accepted, context, interpretation_record(packet, accepted, context, repairs=withheld), withheld


def pages(packet, accepted, context, record, withheld, **kwargs):
    markdown, legacy = render(packet, accepted, context, interpretation=record, repairs=withheld, **kwargs)
    return markdown, legacy, render(packet, accepted, context, interpretation=record, repairs=withheld,
                                    target="amon_hen", **kwargs)[1]


@pytest.mark.parametrize("key, record, words, before", [
    ("watches", bad_watch(), "One watch was withheld from this analysis: it held a number not tied to the evidence.",
     '<div class="watch'),
    ("attention", dict(id=UNKNOWN, why="Silver lags."),
     "One attention item was withheld from this analysis: it named an item that was not in the evidence.",
     '<span class="eyebrow">Flagged')])
def test_a_withheld_record_is_noted_beside_its_list(setup, key, record, words, before):
    markdown, *designs = pages(*contained(setup, key, record))
    assert markdown.index("## What matters next") < markdown.index(words) < markdown.index("## Sources & coverage")
    for page in designs:
        assert page.count(words) == page.count(NOTE) == 1
        assert page.index(before) < page.index(words) < page.index('id="sources-coverage"')
        assert "in this analysis was withheld because it failed an evidence check (" in page  # the drawer's detail


@pytest.mark.parametrize("passed", [False, True])
def test_the_composed_page_keeps_the_note_with_the_watches_of_its_read(setup, monkeypatch, tmp_path, passed):
    """Ahead while a watch of the read is open, in the record once every one of them has passed; never both."""
    flags = tmp_path / "experiments.json"
    flags.write_text(json.dumps({"version": "v1", "flags": {"brief_composition": True}}))
    monkeypatch.setattr(experiments, "CONFIG", flags)
    split = amon_composition.ahead

    def ahead(view):
        for watch in view["next"]["watches"]:
            watch["expired"] = passed
        return split(view)
    monkeypatch.setattr(amon_composition, "ahead", ahead)
    page = pages(*contained(setup, "watches", bad_watch()))[2]
    assert page.count(NOTE) == 1
    assert (page.index('id="record"') < page.index(NOTE)) is passed
    # An attention item left out is noted with the flagged names, where the composed page keeps them.
    page = pages(*contained(setup, "attention", dict(id=UNKNOWN, why="Silver lags.")))[2]
    assert page.count(NOTE) == 1 and page.index('id="equities"') < page.index(NOTE)


def test_a_withheld_relationship_is_on_no_list_so_only_the_drawer_says_it(setup):
    for page in pages(*contained(setup, "relationships", bad_relationship()))[1:]:
        assert NOTE not in page and "One relationship in this analysis was withheld" in page


def test_the_note_changes_no_record_and_a_whole_analysis_has_none(setup):
    """Amon Hen recomputes the record from the run's archive and matches it by hash: it must not gain a key."""
    packet, accepted, context, record, _ = contained(setup, "watches", bad_watch())
    assert record["withheld"] == [dict(path="watches[0]", reason=WITHHELD_REASONS[6])]
    for page in pages(packet, opening(), context, interpretation_record(packet, opening(), context), []):
        assert "withheld" not in page


def test_a_reason_without_plain_words_is_said_in_general(setup):
    packet, accepted, context, _, withheld = contained(setup, "watches", bad_watch())
    unlisted = [dict(withheld[0], reason="a rule added later")]
    record = interpretation_record(packet, accepted, context, repairs=unlisted)
    for page in pages(packet, accepted, context, record, unlisted):
        assert "One watch was withheld from this analysis: it failed an evidence check." in page
