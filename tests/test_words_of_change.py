"""A word of change needs the other state before it, a word of staying the same one (MI-CHRISTMAS-04, F-41).

"XLK stays ahead of GLD" was met at the close although XLK stood behind when the watch was written, and "GLD falls below
its prior close" although it stood there already. Here every verb the grammar reads stands in one of three classes and
is tried in every form it is read in, from every state before. The numbers are invented."""

import re

import pytest
from test_verdict_check import DAY, period, use_table

from market_brief import ex_dates, outcomes, verdict_check
from market_brief.evidence import SECTOR_ETFS
from market_brief.verdict_check import read_test, weigh

NOW = verdict_check.timestamp("2026-12-16T14:00:00+00:00")
COVERED = [period(sorted(SECTOR_ETFS) + ["SPY", "GDX"], "2026-01-01", "2027-12-31")]
PLAIN = ("closes", "finishes", "ends", "closes the day", "trades", "opens", "is", "")
STAYS = ("stays", "remains", "holds", "is still", "trades still", "still", "stays still")
CHANGES = ("turns", "falls", "moves", "closes back", "trades back", "turns back", "is back")
SLIDES = ("slips", "fades", "recovers", "slips to", "fades back", "recovers to")  # only before "above" and "below"

LINES = (  # the words after the verb, whether they mean above, and what is compared
    ("above its prior close", True, "sign"), ("below its prior close", False, "sign"),
    ("above its 50DMA", True, "average"), ("below its 50DMA", False, "average"),
    ("ahead of SLV", True, "relative"), ("behind SLV", False, "relative"), ("above SLV", True, "relative"),
    ("stronger than SLV", True, "relative"), ("weaker than SLV", False, "relative"),
    ("positive", True, "sign"), ("negative", False, "sign"), ("higher", True, "sign"), ("lower", False, "sign"),
    ("the top sector", True, "rank"), ("the weakest sector", False, "rank"))
FORMS = [(verb, *line) for verb in PLAIN + STAYS + CHANGES + SLIDES for line in LINES]
OWN = {  # verbs that bring their own words
    "plain": (("GLD beats SLV", True), ("GLD leads SLV", True), ("GLD outperforms SLV", True),
              ("GLD outpaces SLV", True), ("GLD trails SLV", False), ("GLD lags SLV", False)),
    "same": (("GLD keeps beating SLV", True), ("GLD keeps leading SLV", True), ("GLD keeps trailing SLV", False),
             ("GLD keeps lagging SLV", False), ("GLD keeps its lead over SLV", True),
             ("GLD holds a lead over SLV", True),
             ("GLD maintains its lead over SLV", True), ("GLD is still up", True), ("GLD remains down", False),
             ("GLD stays up", True), ("GLD stays flat or higher", True), ("GLD holds unchanged or better", True),
             ("GLD stays flat or lower", False), ("GLD keeps rising", True), ("GLD keeps falling", False),
             ("GLD falls further", False), ("GLD rises further", True)),
    "other": (("GLD overtakes SLV", True), ("GLD gives up its lead over SLV", False),
              ("GLD loses its lead over SLV", False), ("GLD gives back its lead over SLV", False),
              ("GLD reclaims its prior close", True), ("GLD recovers its prior close", True),
              ("GLD reclaims its 50DMA", True), ("GLD recovers to positive", True),
              ("GLD recovers to flat or better", True), ("GLD fades to flat or lower", False),
              ("GLD slips to unchanged or lower", False))}


def class_of(verb):
    return "plain" if verb in PLAIN else "same" if verb in STAYS else "other"


def answer(text, up, before, after=1.0):
    """The answer of the judge at the horizon, where the words are true, from a state `before` in percent (None: no
    price of then) on the words' own side (more than zero) or on the other one."""
    way = 1 if up else -1
    clauses = read_test(text)
    names = verdict_check.named(clauses) | {"SLV"}
    shown = {name: 0.0 for name in names} | dict(GLD=way * after)
    if clauses[0]["kind"] == "rank":
        shown = {name: 0.0 for name in SECTOR_ETFS} | dict(XLK=way * after)
    who = clauses[0]["who"][0]
    written = {} if before is None else {name: 0.0 for name in shown} | {who: way * before}
    shown = [(shown, {who: way * after})]
    parts = weigh(clauses, shown, DAY, NOW, written, opened=shown)
    return {part["answer"] for part in parts}, {part["why"] for part in parts}


@pytest.fixture(autouse=True)
def no_payouts(monkeypatch, tmp_path):
    use_table(monkeypatch, tmp_path, covered=COVERED,
              records=[dict(row, ex_date="2025-01-02") for row in ex_dates.load()[0][:1]])


def cases():
    for verb, words, up, kind in FORMS:
        text = " ".join(filter(None, ("XLK" if kind == "rank" else "GLD", verb, words)))
        if read_test(text):  # not every verb is read before every line
            yield text, up, class_of(verb)
    for kind, rows in OWN.items():
        for text, up in rows:
            yield text, up, kind


CASES = list(cases())


def test_every_verb_the_grammar_reads_is_tried_here():
    """A verb added to the grammar without a class would be counted as met too easily again."""
    tried = {text for text, *_ in CASES}
    assert len(tried) > 180 and {class_of(verb) for verb, *_ in FORMS} == {"plain", "same", "other"}
    verbs = set(re.findall(r"[a-z]+", re.sub(r"\(\?[!:=<P]*(?:<\w+>)?|\?\w?", " ", verdict_check._PLAIN)))
    for stem in ("close", "finish", "end", "stay", "remain", "trade", "turn", "hold", "fall", "move", "open", "is"):
        assert stem in " ".join(verbs) and any(re.search(rf"\b{stem}", text) for text in tried), stem
    assert all(read_test(text) for rows in OWN.values() for text, _ in rows)


@pytest.mark.parametrize("text, up, kind", CASES)
def test_met_only_from_the_state_the_words_ask_for(text, up, kind):
    clause, open_ = read_test(text)[0], {None}
    already, unknown = ({"direction"}, {"direction"}) if clause["turn"] else ({"stood"}, {"start"})
    assert answer(text, up, 0.5) == ((open_, already) if kind == "other" else ({True}, {None}))
    if kind == "plain":
        assert answer(text, up, -0.5)[0] == answer(text, up, None)[0] == {True}
        return
    found, why = answer(text, up, -0.5)
    assert found == ({True} if kind == "other" else open_), (found, why)
    assert kind == "other" or why == {"stood"}
    assert answer(text, up, None) == (open_, unknown)  # no price of then: undecided, never met
    if clause["kind"] != "average":  # where that line was at the time is not a round number here
        assert answer(text, up, 0.0)[0] == open_  # it stood exactly on the line: neither above nor below


@pytest.mark.parametrize("text, up, kind", CASES)
def test_that_it_did_not_happen_is_known_without_the_state_before(text, up, kind):
    for before in (0.5, -0.5, None):
        if not read_test(text)[0]["only"]:  # a move also needs the price it began from
            assert answer(text, up, before, -1.0)[0] == {False}, before


@pytest.mark.parametrize("text", ["GLD holds back above its prior close", "GLD stays back below SLV"])
def test_words_that_say_both_are_never_met(text):
    clause, = read_test(text)
    for before in (0.5, -0.5, None):
        assert answer(text, clause["up"], before)[0] == {None}


@pytest.mark.parametrize("before, found", [(0.1, True), (-0.2, True), (0.6, None), (None, None)])
def test_near_flat_must_have_been_near_flat(before, found):
    for text in ("GLD stays near flat", "GLD holds close to its prior close", "GLD is still up"):
        up = 1.0 if text.endswith("up") else 0.1
        part, = weigh(read_test(text), [(dict(GLD=up), {})], DAY, NOW, {} if before is None else dict(GLD=before))
        assert part["answer"] is (found if not text.endswith("up") else None if before is None else before > 0 or None)
    part, = weigh(read_test("GLD trades near flat"), [(dict(GLD=0.1), {})], DAY, NOW, {})
    assert part["answer"] is True


def test_a_companion_of_a_word_of_staying_must_have_been_there_too():
    read = read_test("GLD stays higher alongside SLV")
    for silver, found in ((0.5, {True}), (-0.5, {True, None}), (None, {True, None})):
        written = dict(GLD=0.5) | ({} if silver is None else dict(SLV=silver))
        assert {part["answer"] for part in weigh(read, [(dict(GLD=1.0, SLV=1.0), {})], DAY, NOW, written)} == found


@pytest.mark.parametrize("text, before, said", [
    ("GLD stays ahead of SLV", dict(GLD=-0.5, SLV=0.0), "GLD had no lead over SLV when this was written"),
    ("SLV stays behind GLD", dict(GLD=-0.5, SLV=0.0), "SLV was not behind GLD when this was written"),
    ("SLV falls behind GLD", dict(GLD=0.5, SLV=0.0), "SLV was already behind GLD when this was written"),
    ("GLD remains above its prior close", dict(GLD=-0.5), "GLD was not above its prior close when this was written"),
    ("GLD turns positive", dict(GLD=0.5), "GLD already stood above its prior close when this was written"),
    ("GLD remains above its prior close", {}, "we hold no GLD price of that session from when this was written"),
])
def test_the_line_says_why_it_is_open(text, before, said):
    watch = dict(confirmation=text, contradiction="", written=before, first_observed_at=f"{DAY}T15:02:00+00:00",
                 horizon=dict(declared="SESSION", expires_session=DAY))
    found = outcomes.side(watch, "confirmation", [(dict(GLD=1.0, SLV=0.0), {})], DAY, NOW)
    assert found["state"] != "met"
    assert outcomes._reason(found, dict(watch, basis="closing_prints")) == said


@pytest.mark.parametrize("text, up, said", [
    ("XLK stays the top sector", True, "XLK was not the strongest sector fund when this was written"),
    ("XLK falls the weakest sector", False, "XLK was already the weakest sector fund when this was written"),
    ("XLK stays the weakest sector", False, "XLK was not the weakest sector fund when this was written")])
def test_a_rank_is_asked_of_the_other_sector_funds_of_then(text, up, said):
    way = 1 if up else -1
    now, at_line = {s: 0.0 for s in SECTOR_ETFS} | dict(XLK=way * 1.0), {s: 0.0 for s in SECTOR_ETFS}
    watch = dict(confirmation=text, contradiction="", first_observed_at=f"{DAY}T15:02:00+00:00",
                 horizon=dict(declared="SESSION", expires_session=DAY))

    def told(written):
        found = outcomes.side(dict(watch, written=written), "confirmation", [(now, {})], DAY, NOW)
        return found["state"] == "met" or outcomes._reason(found, dict(watch, written=written, basis="closing_prints"))
    assert told(at_line | dict(XLK=(-way if "stays" in text else way) * 0.5)) == said
    assert told(at_line | dict(XLK=(way if "stays" in text else -way) * 0.5)) is True
    partial = {s: 0.0 for s in sorted(SECTOR_ETFS)[:4]} | dict(XLK=way * 0.5)
    assert told(partial) == "we hold no price of every sector fund of that session from when this was written"


def test_a_part_whose_state_before_is_unknown_did_not_happen():
    """"XLP and XLV stay positive": the page said "XLP did" of a fund whose start is not held. Nor may it of one that
    had to stay so "through the session": of the hours before it a close says nothing."""
    watch = dict(confirmation="GLD and SLV stay positive", contradiction="", written={},
                 first_observed_at=f"{DAY}T15:02:00+00:00", horizon=dict(declared="SESSION", expires_session=DAY))
    prices = [(dict(GLD=1.0, SLV=-1.0), {})]
    assert outcomes.side(watch, "confirmation", prices, DAY, NOW)["state"] == "not_fully_met"
    held = dict(watch, written=dict(GLD=0.5, SLV=0.5))
    assert outcomes.side(held, "confirmation", prices, DAY, NOW)["state"] == "partly_met"
    through = dict(held, confirmation="GLD and SLV stay positive through the session")
    assert outcomes.side(through, "confirmation", prices, DAY, NOW)["state"] == "not_fully_met"


def test_a_missing_start_is_said_before_a_possible_payout(monkeypatch, tmp_path):
    """No payout dates of QQQ are held: without one the test would be open all the same, and for this reason."""
    watch = dict(confirmation="QQQ stays below SPY", contradiction="", written={}, basis="closing_prints",
                 first_observed_at=f"{DAY}T15:02:00+00:00", horizon=dict(declared="SESSION", expires_session=DAY))
    found = outcomes.side(watch, "confirmation", [(dict(QQQ=-1.0, SPY=0.0), {})], DAY, NOW)
    assert outcomes._reason(found, watch).startswith(
        "we hold no QQQ or SPY price of that session from when this was written, and we hold no confirmed payout dates")


# --- a payout of the day, or inside the average's sessions, may alone be why it stood the other way ------------------

def paid(monkeypatch, tmp_path, day, payer="GDX"):
    use_table(monkeypatch, tmp_path, covered=COVERED,
              records=[dict(
        ex_dates.load()[0][0], ex_date=day, symbols=[payer], admitted_at="2026-01-01T00:00:00+00:00")])


def test_a_payout_before_a_word_of_change(monkeypatch, tmp_path):
    paid(monkeypatch, tmp_path, DAY)
    for text in ("GDX moves above its prior close", "GDX turns ahead of GLD", "GDX recovers to positive"):
        part, = weigh(read_test(text), [(dict(GDX=1.0, GLD=0.0), {})], DAY, NOW, dict(GDX=-1.0, GLD=0.0))
        assert (part["answer"], part["why"]) == (None, "payout"), text
    part, = weigh(read_test("GLD falls behind GDX"), [(dict(GDX=1.0, GLD=0.0), {})], DAY, NOW, dict(GDX=-1.0, GLD=0.0))
    assert (part["answer"], part["why"]) == (None, "payout")


def test_a_payout_inside_the_fifty_sessions_before_an_average_is_reclaimed(monkeypatch, tmp_path):
    """The average of earlier, higher closes may be the only reason the price stood below it."""
    paid(monkeypatch, tmp_path, "2026-12-01")
    read, shown = read_test("GDX recovers above its 50DMA"), [(dict(GDX=1.0), dict(GDX=0.8))]
    part, = weigh(read, shown, DAY, NOW, dict(GDX=-1.0))
    assert (part["answer"], part["why"]) == (None, "payout")
    # With its amount known the distance of then is counted too: 0.3 points leave it below, 2 points do not.
    for points, found in ((0.3, True), (2.0, None)):
        part, = weigh(read, shown, DAY, NOW, dict(GDX=-1.0), added=({}, dict(GDX=points)))
        assert part["answer"] is found


FUNDS = {symbol: 0.0 for symbol in SECTOR_ETFS}


@pytest.mark.parametrize("text, payer, written, now, stood", [
    # Words of staying: the state before is the one they name.
    ("GLD stays ahead of GDX", "GDX", dict(GLD=0.0, GDX=-0.2), dict(GLD=2.0, GDX=-1.0), "GLD stood ahead"),
    ("GDX stays behind GLD", "GDX", dict(GLD=0.0, GDX=-0.2), dict(GLD=2.0, GDX=-1.0), "GDX stood behind"),
    ("GDX stays below its prior close", "GDX", dict(GDX=-0.2), dict(GDX=-2.0), "GDX stood lower"),
    ("XLK remains the strongest sector", "XLP", FUNDS | dict(XLK=0.1), FUNDS | dict(XLK=5.0, XLP=-1.0),
     "XLK stood higher"),
    ("XLP remains the weakest sector", "XLP", FUNDS | dict(XLP=-0.2), FUNDS | dict(XLP=-5.0), "XLP stood lower"),
    # Words of change: it is the other one.
    ("GDX overtakes GLD", "GDX", dict(GLD=0.0, GDX=-0.2), dict(GLD=0.0, GDX=2.0), "GDX stood behind"),
    ("GLD falls behind GDX", "GDX", dict(GLD=0.0, GDX=-0.2), dict(GLD=0.0, GDX=2.0), "GLD stood ahead"),
    ("GDX moves above its prior close", "GDX", dict(GDX=-0.2), dict(GDX=2.0), "GDX stood lower"),
    ("XLP turns the strongest sector", "XLP", FUNDS | dict(XLP=-0.2), FUNDS | dict(XLP=5.0), "XLP stood lower"),
    ("XLK falls the weakest sector", "XLP", FUNDS | dict(XLK=-0.1, XLP=-0.2), FUNDS | dict(XLK=-5.0),
     "XLK stood higher"),
])
def test_the_line_names_the_state_a_known_payout_may_explain(monkeypatch, tmp_path, text, payer, written, now, stood):
    """"GLD stays ahead of GDX", with GLD ahead when that was written, gave the reason "why GLD stood behind before"."""
    paid(monkeypatch, tmp_path, DAY, payer)
    monkeypatch.setattr(outcomes, "added_by_payouts", lambda *args: ({payer: 0.4}, {}))
    watch = dict(confirmation=text, contradiction="", written=written, basis="closing_prints",
                 first_observed_at=f"{DAY}T15:02:00+00:00", horizon=dict(declared="SESSION", expires_session=DAY))
    found = outcomes.side(watch, "confirmation", [(now, {})], DAY, NOW, packet=dict(any="run"))
    assert (found["state"], found["why"]) == ("payout", "payout")
    assert outcomes._reason(found, watch).endswith(f", and a payout alone may be why {stood} before")
