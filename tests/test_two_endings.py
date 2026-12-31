"""One watch, one ending (MI-CHRISTMAS-04): where our own block settles a watch, no line on the page may say that it
ended without a verdict; where it does not, the line says what is missing, a read from after its horizon. The numbers
are invented."""

import copy
import re

import pytest
from page_endings import faults, statements, unread, watches_of
from test_comparison_alias import opening
from test_continuity import carried_setup, run_packet

from market_brief import amon_composition, experiments, outcomes
from market_brief.continuity import interpretation_record
from market_brief.render import render

OLD = "ended without a verdict"


@pytest.fixture
def pages():
    """The page of a read that carried two earlier watches no further: one expired, one over the limit of three."""
    packet, context, _ = carried_setup()
    value = opening()
    value["watches"] = [dict(value["watches"][0]), dict(value["watches"][0], condition="A second new question.")]
    record = interpretation_record(packet, value, context)
    ids = [watch["id"] for watch in context["prior_state"]["watches"]]

    def draw(states=None, target="legacy", where="previous", absent=False):
        """`states` gives `{number of the watch: (level, the confirmation's state)}` in the outcome record."""
        run = copy.deepcopy(packet)
        if states is not None:
            items = [dict(id=ids[at], hypothesis="h", level=level, confirmation=dict(state=state),
                          contradiction=dict(state="not_met"))
                     for at, (level, state) in states.items()]
            run.setdefault("continuity", {})["watch_outcomes"] = None if absent else dict(
                rule=outcomes.RULE, pending=[], groups=[], today=items if where == "today" else [],
                previous=dict(session="2026-09-04", items=items) if where == "previous" else None)
        return render(run, interpretation=record, target=target)
    return draw, ids


def lines(markdown):
    return [line.split(":")[0] for line in markdown.splitlines() if line.startswith("- Earlier watches")]


def summaries(page):
    return [re.sub("<[^>]+>", "", found) for found in re.findall(
        r'<details class="drawer retired"><summary>(.*?)</summary>', page)]


def every(ids):
    return range(len(ids))


MET, OPEN = ("confirmation_met", "met"), ("not_decided", "too_close")
UNREAD = ("ended; no read judged it after its horizon", "ended; no read judged them after their horizons")


def test_without_the_block_the_old_line_stands(pages):
    draw, _ = pages
    markdown, page = draw()
    assert lines(markdown) == [f"- Earlier watches · 2 {OLD}"] and summaries(page) == [f"Earlier watches · 2 {OLD}"]


@pytest.mark.parametrize("where", ["previous", "today"])
@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
def test_a_watch_the_block_settles_is_not_said_to_have_ended_without_a_verdict(pages, target, where):
    draw, ids = pages
    markdown, page = draw({at: MET for at in every(ids)}, target, where)
    assert OLD not in page + markdown and "read judged" not in page + markdown
    assert lines(markdown) == ["- Earlier watches · 2 ended; their results stand above"]
    assert summaries(page) == ["Earlier watches · 2 ended; their results stand above"]


@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
def test_a_watch_the_block_leaves_open_was_judged_by_no_later_read(pages, target):
    draw, ids = pages
    for states, absent in (({at: OPEN for at in every(ids)}, False), ({}, False), ({}, True)):
        markdown, page = draw(states, target, absent=absent)
        assert OLD not in page + markdown and "stand above" not in page + markdown
        assert summaries(page) == [f"Earlier watches · 1 {UNREAD[0]}",
                                   "Earlier watches · 1 set aside before the horizon"]
        assert lines(markdown) == [f"- {text}" for text in summaries(page)]


@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
def test_the_two_kinds_stand_apart_and_no_watch_is_lost(pages, target):
    draw, ids = pages
    whole = draw(target=target)[1]
    counts = set()
    for at in every(ids):
        markdown, page = draw({at: MET}, target)
        found = summaries(page)
        counts.add(tuple(found))
        assert OLD not in page + markdown and [f"- {text}" for text in found] == lines(markdown)
        assert page.count('<div class="question">') == whole.count('<div class="question">')
    assert counts == {(f"Earlier watches · 1 {UNREAD[0]}",
                       "Earlier watches · 1 set aside before the horizon")} | {
        ("Earlier watches · 1 ended; its result stands above", f"Earlier watches · 1 {rest}")
        for rest in (UNREAD[0], "set aside before the horizon")}


@pytest.mark.parametrize("level, state, why, settled", [
    ("confirmation_met", "met", None, True), ("contradiction_met", "too_close", "close", True),
    ("both_met", "met", None, True), ("both_partly", "partly_met", None, True), ("neither_met", "not_met", None, True),
    ("not_decided", "partly_met", None, True), ("not_decided", "not_met", None, True),
    ("not_decided", "not_fully_met", None, True),
    ("not_decided", "evidence_missing", "path", True),  # "True at every price held", "True at the close"
    ("not_decided", "evidence_missing", "end", True),  # "True at the prices before and after the hour ended"
    ("not_decided", "evidence_missing", "missing", False), ("not_decided", "evidence_missing", "start", False),
    ("not_decided", "payout", "payout", False), ("not_decided", "needs_judgement", "words", False),
    ("not_decided", "too_close", "close", False),
])
def test_settled_is_what_the_block_gives_a_result_for(level, state, why, settled):
    assert outcomes.gives_a_result(dict(level=level, confirmation=dict(state=state, why=why))) is settled
    if why is None:
        assert outcomes.gives_a_result(dict(level=level, confirmation=dict(state=state))) is settled


@pytest.mark.parametrize("told, label", [
    (dict(editions=3, true=3, open=[], first="2026-09-08T16:02:00Z", against=[], apart=False),
     "True at every price held"),
    (dict(editions=3, true=2, open=["close"], first="2026-09-08T16:02:00Z", against=[], apart=False),
     "True at the close"),
    (None, "True at the close")])
def test_what_is_settled_is_what_the_lines_label_says(told, label):
    """The page's own label and `gives_a_result` agree for a test about the whole way: neither says "Not decided"."""
    item = dict(level="not_decided", basis="closing_prints",
                contradiction=dict(state="not_met", why=None, words="c", parts=[], evidence=[]),
                confirmation=dict(state="evidence_missing", why="path", words="GLD stays lower", evidence=[],
                                  parts=[dict(symbol="GLD", why="path", holds=True, answer=None, beside=False)],
                                  **(dict(along=told) if told else {})))
    assert outcomes.reader_line(item)["label"] == label and outcomes.gives_a_result(item)


def test_the_composed_amon_hen_page_says_the_same(pages, monkeypatch):
    draw, ids = pages
    real = experiments.enabled
    monkeypatch.setattr(experiments, "enabled", lambda name: name == "brief_composition" or real(name))
    assert summaries(draw(target="amon_hen")[1]) == [f"2 more from earlier reads · {OLD}"]
    assert summaries(draw({at: MET for at in every(ids)}, "amon_hen")[1]) == [
        "2 more from earlier reads · their results stand above"]
    assert summaries(draw({}, "amon_hen")[1]) == ["1 more from earlier reads · no read judged it after its horizon",
                                                  "1 more from earlier reads · set aside before the horizon"]


def test_the_tally_of_the_record_counts_reads_and_says_so_beside_the_block():
    depth = dict(earlier_calls=dict(counts=dict(ended=3, with_verdict=1, without_verdict=2), window={}, score=None,
                                    verdict_words=[dict(word="weakened", n=1)]))
    assert [g["label"] for g in amon_composition.continuity(depth)["groups"]] == ["weakened", OLD]
    assert [g["label"] for g in amon_composition.continuity(depth, True)["groups"]] == [
        "weakened", "judged by no later read"]


def test_an_edition_with_nothing_to_tell_still_says_that_the_block_is_on(monkeypatch, capsys):
    """The old words stood on the eleven o'clock page of a day whose ten o'clock page had said "Confirmation met"."""
    def fault(*args):
        raise RuntimeError
    for engine in (lambda *args: None, fault):
        monkeypatch.setattr(outcomes, "_record", engine)
        packet = dict(continuity={})
        assert outcomes.attach(packet, {}, enabled=False)["continuity"] == {}
        assert outcomes.attach(packet, {}, enabled=True)["continuity"] == dict(watch_outcomes=None)
        assert outcomes.kept(packet, enabled=True) == {}


def test_the_detailed_record_of_the_amon_hen_page_says_the_same():
    """Its row of a watch with a result above said "no verdict · ended without a verdict · unresolved 8:01 AM", and the
    prints under it, and under its card, "Not judged: the criteria are prose". The read's "unresolved" from before the
    horizon goes under "Not decided" too."""
    past = [dict(status="weakened", when="7:31 AM"), dict(status="unresolved", when="8:01 AM")]
    dropped = "dropped: at most three watches are carried"
    depth = dict(earlier_calls=dict(rows=[
        dict(kind="watch", text=text, outcome=outcome, detail=detail, history=past, prints=["SPY"])
        for text, outcome, detail in (("Told?", "no verdict", OLD), ("Told too?", "no verdict", dropped),
                                      ("Open?", "no verdict", OLD), ("Open too?", "no verdict", dropped),
                                      ("Judged?", "verdict", ""), ("Running?", "no verdict", dropped))]
        + [dict(kind="take", text="Told?", outcome="no verdict", detail=dropped, history=past, prints=["SPY"])]),
        watch_prints=dict(entries=[dict(raw="Told?"), dict(raw="Open?")], note="n"))
    before = copy.deepcopy(depth)
    items = [dict(id=text, hypothesis=text, level=level, confirmation=dict(state=state))
             for text, (level, state) in (("Told?", MET), ("Told too?", MET), ("Open?", OPEN), ("Open too?", OPEN),
                                          ("Judged?", MET))]
    packet = dict(continuity=dict(watch_outcomes=dict(previous=None, today=items)))
    told = outcomes.depth_beside(depth, packet)
    assert [(row["outcome"], row["detail"], [read["status"] for read in row["history"]], row["prints"])
            for row in told["earlier_calls"]["rows"]] == [
        ("our result stands above", "", ["weakened"], []), ("our result stands above", "", ["weakened"], []),
        ("no verdict", "no read judged it after its horizon", ["weakened"], ["SPY"]),
        ("no verdict", dropped, ["weakened"], ["SPY"]), ("verdict", "", ["weakened"], []),
        *[("no verdict", dropped, ["weakened", "unresolved"], ["SPY"])] * 2]  # no line of ours, and no watch
    assert [entry["raw"] for entry in told["watch_prints"]["entries"]] == ["Open?"]
    assert depth == before and outcomes.depth_beside(None, packet) is None
    assert outcomes.depth_beside(dict(watch_prints=None), packet) == dict(watch_prints=None)


# --- the whole page, read as a reader reads it (`page_endings`) -------------------------------------------------------

AFTERNOON, CLOSE = "2026-09-08T19:10:00Z", "2026-09-08T20:01:40Z"
READ_SAID = ("Only the close can test the first.", "The miners have not traded enough.", "No fresh sector print came.")
LINES = {"met": ("Confirmation met", *MET, None), "open": ("Not decided", *OPEN, "close"),
         "held": ("True at every price held", "not_decided", "evidence_missing", "path"),
         "at the end": ("True at the close", "not_decided", "evidence_missing", "path")}


@pytest.fixture
def read_and_page():
    """A read of the afternoon that left three earlier watches unresolved, two that run to the close and one whose hour
    has passed, and a page of it: `draw(clock, new, outcomes)`. With `new` = 1 the first two stay on the page as cards,
    with 2 the second is over the limit of three and joins the third in the drawer."""
    _, context, _ = carried_setup()
    carried = context["prior_state"]["watches"]
    for watch, question, test in zip(carried, ("Does the first hold?", "Do miners follow?", "Does the third widen?"),
                                     ("SPY closes higher", "GDX beats GLD", "XLK leads SPY"), strict=True):
        watch.update(hypothesis=question, confirmation=f"{test}.", contradiction="")

    def draw(clock, new, told, target="legacy", assessments=("unresolved",) * 3, on=True, reads=()):
        """`told` is what our block says of each watch, one of `LINES` or None for no line."""
        packet = run_packet(clock, "sample-later", checkpoint="CLOSE_1M" if clock == CLOSE else "OPEN_30M")
        value = opening()
        value["watches"] = [dict(value["watches"][0], condition=f"New question {n}.") for n in range(new)]
        value["watch_updates"] = [
            dict(carried_id=watch["id"], assessment=word, reason=said, evidence_ids=["SPY-intraday"])
            for watch, word, said in zip(carried, assessments, READ_SAID, strict=True)]
        record = interpretation_record(carried_setup()[0], value, context)
        items = [dict(id=watch["id"], hypothesis=watch["hypothesis"], horizon=watch["horizon"], level=LINES[said][1],
                      confirmation=dict(state=LINES[said][2], why=LINES[said][3],
                                        words=watch["confirmation"].rstrip(".")),
                      contradiction=dict(state="needs_judgement", words=""),
                      reader=dict(label=LINES[said][0], text=f"“{watch['confirmation'].rstrip('.')}”. SPY +6.50%."))
                 for watch, said in zip(carried, told, strict=True) if said]
        if on:
            block = dict(heading="How this session’s watches ended", lines=[item["reader"] for item in items], note="N")
            packet["continuity"] = dict(watch_outcomes=dict(
                rule=outcomes.RULE, previous=None, today=items, pending=[], groups=[block] if items else []))
        markdown, page = render(packet, interpretation=record, target=target)
        return markdown, page, watches_of(packet, record, reads)
    return draw


@pytest.mark.parametrize("target", ["legacy", "amon_hen", "composed"])
@pytest.mark.parametrize("new, line", [(1, "met"), (2, "met"), (1, "held"), (2, "held"), (2, "at the end")])
def test_no_place_of_the_page_denies_the_result_our_block_gives(read_and_page, monkeypatch, target, new, line):
    """"Confirmation met", and below it, of the same watch, "unresolved ... the session test runs to the close"."""
    if target == "composed":
        real, target = experiments.enabled, "amon_hen"
        monkeypatch.setattr(experiments, "enabled", lambda name: name == "brief_composition" or real(name))
    markdown, page, watches = read_and_page(CLOSE, new, (line,) * 3, target)
    for text in (markdown, page):
        assert faults(text, watches) == []
        assert not any(said in text for said in READ_SAID) and "unresolved" not in text.lower()
        told = [statements(text, watches)[ident] for ident in list(watches)[:3]]
        assert [[row["kind"] for row in rows] for rows in told] == [["result", "said"]] * 3  # the question stays


@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
@pytest.mark.parametrize("new", [1, 2])
def test_what_the_read_left_open_before_the_end_is_not_said_after_it(read_and_page, target, new):
    """Under "Not decided", or a card's "horizon passed", stood "unresolved ... the test runs to the close": the read
    wrote it at eight. Of the third watch we have no line; its hour had passed when the read spoke, and that stays."""
    markdown, page, watches = read_and_page(CLOSE, new, ("met", "open", None), target)
    for text in (markdown, page):
        assert faults(text, watches) == []
        assert [said in text for said in READ_SAID] == [False, False, True]
        assert [len(statements(text, watches)[ident]) for ident in list(watches)[:3]] == [2, 2, 1]  # none is lost
    # Before the end the read's words are the last that is known, and stay.
    early = read_and_page(AFTERNOON, new, (None,) * 3, target)
    assert all(said in early[0] and said in early[1] for said in READ_SAID)


@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
def test_a_verdict_from_before_the_end_is_not_denied_the_next_morning(read_and_page, target):
    """"Weakened", said the page at eight, and the next morning's drawer: "no later read judged it"."""
    _, page, _ = read_and_page(CLOSE, 2, ("met", "open", "open"), target)
    before = [dict(origin=dict(target_time="2026-09-08T15:02:00Z"), narrative=dict(watch_updates=[
        dict(carried_id=ident, assessment=word)]))
        for ident, word in (("watch-sample-premarket-124500-tue-2", "weakened"), ("x", "strengthened"))]
    markdown, page, watches = read_and_page(CLOSE, 2, ("met", "open", "open"), target, reads=before)
    assert [bool(watch["judged"]) for watch in watches.values()] == [False, True, False, False, False]
    for text in (markdown, page):
        assert UNREAD[1] in text and faults(text, watches) == []


@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
def test_a_verdict_of_the_read_is_never_dropped(read_and_page, target):
    words = ("weakened", "strengthened", "reversed")
    markdown, page, _ = read_and_page(CLOSE, 2, ("met",) * 3, target, words)
    assert all(said in markdown and said in page for said in READ_SAID)
    assert [f"**{word.capitalize()}**" in markdown for word in words] == [True] * 3
    judged = [dict(id="a", assessment="weakened", reason="R", check="C")]  # nor by the rule itself, whoever calls it
    assert outcomes.without_read(judged, dict(continuity=dict(watch_outcomes=dict(today=[dict(id="a")])))) == judged


PENDING = "The first is on its way, but its end remains open."
NAMED = "our 12:10 PM read, before the watch ended: "


@pytest.mark.parametrize("target", ["legacy", "amon_hen", "composed"])
@pytest.mark.parametrize("line", ["met", "open", "held"])
def test_a_verdict_from_before_the_end_is_named_as_the_reads(read_and_page, monkeypatch, target, line):
    """"Strengthened", said a read, "but its end remains open", and so said the page of the close beside our own line
    on that watch."""
    monkeypatch.setitem(globals(), "READ_SAID", (PENDING, *READ_SAID[1:]))
    if target == "composed":
        real, target = experiments.enabled, "amon_hen"
        monkeypatch.setattr(experiments, "enabled", lambda name: name == "brief_composition" or real(name))
    words = ("strengthened", "weakened", "reversed")
    markdown, page, watches = read_and_page(CLOSE, 2, (line,) * 3, target, words)
    assert [watch["verdict"] for watch in watches.values()][:3] == [True, True, False]
    assert f"- **Strengthened** — {NAMED}{PENDING} Watch: Does the first hold?" in markdown
    assert f"<b>Strengthened</b> — {NAMED}{PENDING}" in page
    for text in (markdown, page):
        assert faults(text, watches) == []
        assert text.count(NAMED) == 2 and f"{NAMED}{READ_SAID[1]}" in text  # the third read spoke after its hour
        found = faults(text.replace(NAMED, ""), watches)
        assert [row[:2] for row in found] == [("not running" if line == "open" else "two endings", next(iter(watches)))]


@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
def test_a_verdict_is_named_only_beside_a_line_of_ours(read_and_page, target):
    words = ("strengthened", "weakened", "reversed")
    for clock, told, on in ((AFTERNOON, (None,) * 3, True), (CLOSE, (None,) * 3, True), (CLOSE, (None,) * 3, False)):
        markdown, page, _ = read_and_page(clock, 2, told, target, words, on)
        assert "before the watch ended" not in markdown + page and f"— {READ_SAID[0]}" in markdown


@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
def test_a_watch_still_running_is_not_called_ended(read_and_page, target):
    """At eleven o'clock the page counted as ended a watch whose test was the close; at the close it was met."""
    markdown, page, watches = read_and_page(AFTERNOON, 2, (None,) * 3, target)
    for text in (markdown, page):
        assert faults(text, watches) == []
        assert all(len(statements(text, watches)[ident]) == 1 for ident in list(watches)[:3])
    assert summaries(page) == [f"Earlier watches · 1 {UNREAD[0]}",
                               "Earlier watches · 1 set aside before the horizon"]
    _, page, watches = read_and_page(CLOSE, 2, ("met", "open", "open"), target)
    assert summaries(page) == [f"Earlier watches · 2 {UNREAD[1]}"]  # its horizon has passed by now


@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
def test_with_the_switch_off_the_page_keeps_its_words(read_and_page, target):
    markdown, page, _ = read_and_page(CLOSE, 2, (None,) * 3, target, on=False)
    assert all(said in markdown and said in page for said in READ_SAID)
    assert lines(markdown) == [f"- Earlier watches · 2 {OLD}"] and summaries(page) == [f"Earlier watches · 2 {OLD}"]


def test_the_reader_finds_what_these_pages_used_to_say(read_and_page):
    """A page without a fault proves something only if the reader can see one."""
    _, _, watches = read_and_page(CLOSE, 2, ("met", "met", None))
    first, second, third = list(watches)[:3]
    block = ("## How this session’s watches ended\n\n- **Confirmation met** — “SPY closes higher”.\n\n"
             "## What matters next\n")
    card = "- **FROM AN EARLIER READ · {}Into the close · horizon passed** — Does the first hold? {}"
    assert faults(block + card.format("", ""), watches) == []
    for words in (("unresolved · ", ""), ("", READ_SAID[0]), ("", "Not comparable yet.")):
        for label in ("Confirmation met", "“Changes it” met"):
            page = block.replace("Confirmation met", label) + card.format(*words)
            assert [row[:2] for row in faults(page, watches)] == [("two endings", first)]
    drawer = "- Earlier watches · 1 ended; its result stands above: Do miners follow?"
    assert [row[:2] for row in faults(block + drawer, watches)] == [("two endings", second)]  # no result of it above
    running = {ident: dict(watch, over=False) for ident, watch in watches.items()}
    page = (f"<html><details class='drawer retired'><summary>Earlier watches <span>· 1 {OLD}</span></summary>"
            "<div class='watch'>")
    for text in (drawer, page + "<div>Do miners follow?</div></div></details></html>"):
        assert [row[1] for row in faults(text, running)] == [second], text
    assert statements(page + "<div>Does the third widen?</div></div></details></html>", watches)[third] == [
        dict(kind="said", text=f"Earlier watches · 1 {OLD} |")]


@pytest.mark.parametrize("label", ["True at every price held", "True at the close", "Not true at the close"])
def test_the_reader_finds_a_result_that_is_not_called_met(read_and_page, label):
    """The first reader took these lines for no result, so the drawer under them that denied one was not seen."""
    _, _, watches = read_and_page(CLOSE, 2, ("held", "met", None))
    first = next(iter(watches))
    block = f"## How this session’s watches ended\n\n- **{label}** — “SPY closes higher”: true at the end.\n\n"
    for words in (f"{UNREAD[0]}: Does the first hold?", f"{OLD}: Does the first hold? {READ_SAID[0]}"):
        page = f"{block}## What matters next\n- Earlier watches · 1 {words}"
        assert [row[:2] for row in faults(page, watches)] == [("two endings", first)]


def test_the_reader_finds_an_ended_watch_called_running(read_and_page):
    _, _, watches = read_and_page(CLOSE, 1, ("open", "open", "open"))
    first, second, third = list(watches)[:3]
    assert [watches[ident]["early"] for ident in (first, second, third)] == [True, True, False]
    block = "## How this session’s watches ended\n\n- **Not decided** — “SPY closes higher”: too close.\n\n"
    card = "## What matters next\n- **FROM AN EARLIER READ · {}Into the close · horizon passed** — Does the {} {}"
    for words, end in (("unresolved · ", ""), ("", READ_SAID[0]), ("", "The test runs to the close."),
                       ("", "Its close is still ahead.")):
        page = block + card.format(words, "first hold?", end)
        assert [row[:2] for row in faults(page, watches)] == [("not running", first)]
        assert faults(page, {ident: dict(watch, over=False) for ident, watch in watches.items()})  # a line too early
    assert faults(block + card.format("unresolved · ", "third widen?", READ_SAID[2]), watches) == []
    assert faults(block + card.format("", "first hold?", ""), watches) == []


def test_the_reader_finds_a_read_that_is_denied(read_and_page):
    _, _, watches = read_and_page(CLOSE, 2, ("open", "open", None))
    second = list(watches)[1]
    ends = watches[second]["ends"]
    page = "## What matters next\n- Earlier watches · 1 {}: Do miners follow?"
    for at, old, new in ((None, [], []), ("2026-09-08T15:02:00Z", ["judged"], []), (ends, ["judged"], ["judged"])):
        judged = watches | {second: dict(watches[second], judged=[at] if at else [])}
        for words, want in (("ended; no later read judged it", old), (OLD, old), (UNREAD[0], new)):
            assert [row[0] for row in faults(page.format(words), judged)] == want, (at, words)


def test_the_reader_says_what_it_does_not_read(read_and_page):
    markdown, page, watches = read_and_page(CLOSE, 1, ("met", "open", "open"))
    first = next(iter(watches))
    assert unread(markdown, watches) == unread(page, watches) == {}
    assert unread(page.replace("</body>", "<table><tr><td>Does the first hold?</td></tr></table></body>"),
                  watches) == {first: 1}
