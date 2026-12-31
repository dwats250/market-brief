"""One yardstick: a move against the standard deviation of its own last twenty, or "unknown"."""
import pytest
from shared_base import LATER, back, before, history, official, packet, tables

from market_brief import beneath, own_prints, yardstick
from market_brief.payout_guard import Guard

WAVE = [0.5, -0.4, 0.9, -1.1, 0.2] * 4


@pytest.fixture(autouse=True)
def invented(tmp_path, monkeypatch):
    def write(**kw):
        tables(tmp_path, monkeypatch, **kw)
    write()
    return write


def past(values=WAVE):
    return [dict(session=f"s{n}", change_pct=v) for n, v in enumerate(values)]


def closes(moves, last=100.0):
    """Closes whose completed daily moves are `moves`."""
    out = [last]
    for move in moves:
        out.append(out[-1] * (1 + move / 100))
    return out


def test_the_size_is_the_accepted_one():
    found = yardstick.against(-1.5, past())
    typical = beneath.deviation(WAVE)
    assert found["size"] == round(-1.5 / typical, 2) and found["typical_pct"] == round(typical, 2)
    assert (found["larger_than"], found["of"], found["sessions"]) == (20, 20, ["s0", "s19"])


def test_a_day_gives_exactly_what_beneath_gives_for_the_same_closes():
    day, own = "2026-12-09", closes(WAVE)
    guard = Guard("2026-12-09T21:01:00+00:00", history(day, dict(SPY=own)), as_of=LATER)
    dates = back(before(day), 21)
    theirs = beneath.instrument("SPY", 1.234, "x", beneath.moves("SPY", dates, own, beneath.load()), day,
                                beneath.load())
    ours = yardstick.for_day("SPY", day, 1.234, guard)
    assert {k: ours[k] for k in ("change_pct", "typical_pct", "size", "larger_than", "of")} == {
        k: theirs[k] for k in ("change_pct", "typical_pct", "size", "larger_than", "of")}


@pytest.mark.parametrize("change, earlier, why", [
    (1.0, past(WAVE[:19]), "19 earlier"), (1.0, [], "0 earlier"), (None, past(), "no move"),
    (float("nan"), past(), "no move"), (1.0, past([0.3] * 20), "do not differ"),
    (1.0, past(WAVE[:10]) + [dict(session="gap", unknown="no edition of this clock is kept")] + past(WAVE[:9]), "gap"),
    (1.0, past(WAVE[:19] + [None]), "s19")])
def test_a_short_window_or_a_missing_day_is_unknown_and_never_a_number(change, earlier, why):
    found = yardstick.against(change, earlier)
    assert why in found["unknown"] and not {"size", "typical_pct", "larger_than"} & set(found)


def test_a_gap_older_than_the_window_does_not_matter():
    assert "size" in yardstick.against(1.0, [dict(session="old", unknown="x"), *past()])


def test_a_day_without_a_close_in_the_window_is_unknown():
    day = "2026-12-09"
    rows = history(day, dict(SPY=closes(WAVE)))
    at = rows[0]["dates"].index("2026-12-04")
    rows[0] = dict(rows[0], dates=rows[0]["dates"][:at] + rows[0]["dates"][at + 1:],
                   closes=rows[0]["closes"][:at] + rows[0]["closes"][at + 1:])
    assert "2026-12-04" in yardstick.for_day("SPY", day, 1.0, Guard(LATER, rows))["unknown"]
    short = history(day, count=15)
    assert "unknown" in yardstick.for_day("SPY", day, 1.0, Guard(LATER, short))
    vendor = [dict(row, adjustment="all") for row in history(day, dict(SPY=closes(WAVE)))]
    assert "unknown" in yardstick.for_day("SPY", day, 1.0, Guard(LATER, vendor))


def test_a_payout_on_the_day_is_corrected_or_the_answer_is_unknown(invented):
    run = "2026-12-21T21:01:00+00:00"
    rows = history("2026-12-21", dict(XLP=closes(WAVE)))
    rows = [dict(r, closes=[c * 100 / r["closes"][-1] for c in r["closes"]]) for r in rows]
    found = yardstick.for_day("XLP", "2026-12-21", -1.2, Guard(run, rows, as_of=LATER))
    assert found["change_pct"] == -0.2 and found["payout_pct"] == 1.0 and found["hindsight"] == LATER
    assert "size" not in yardstick.for_day("XLP", "2026-12-21", -1.2, Guard(run, rows))
    invented(amounts={}, dates={("XLP", "2026-12-21"): "scheduled"})
    blind = yardstick.for_day("XLP", "2026-12-21", -1.2, Guard(run, rows, as_of=LATER))
    assert "payout" in blind["unknown"] and "size" not in blind


def test_a_payout_inside_the_window_that_cannot_be_counted_is_unknown_unless_its_day_is_asked_to_be_left_out(invented):
    invented(amounts={}, dates={("XLP", "2026-12-01"): "scheduled"})
    day = "2026-12-09"
    own = closes([0.1, *WAVE])
    guard = Guard(LATER, history(day, dict(XLP=own)))
    assert "2026-12-01" in yardstick.for_day("XLP", day, 1.0, guard)["unknown"]
    found = yardstick.for_day("XLP", day, 1.0, guard, leave_out=True)
    assert found["left_out"] == ["2026-12-01"] and found["of"] == 20 and found["sessions"][0] == back(day, 22)[0]


def prints(day, values, clock="OPEN_30M", skip=()):
    days = back(before(day), len(values))
    packs = [packet(d, dict(SPY=v), clock=clock) for d, v in zip(days, values) if d not in skip]
    return own_prints.build(packs)[0]


def test_a_move_at_a_clock_is_measured_against_the_same_clock():
    day = "2026-12-15"
    guard = Guard("2026-12-15T15:02:00+00:00", history(day), as_of=LATER)
    found = yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, prints(day, WAVE), guard)
    assert found["size"] == yardstick.against(1.5, past())["size"] and found["clock"] == "OPEN_30M"
    gap = yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, prints(day, WAVE, skip=("2026-12-04",)), guard)
    assert "2026-12-04" in gap["unknown"] and "size" not in gap
    assert "unknown" in yardstick.for_clock("SPY", day, "HOURLY_1100", 1.5, prints(day, WAVE), guard)
    assert "unknown" in yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, None, guard)


def blank(day, clock="OPEN_30M"):
    """An edition that ran and had no price of anything."""
    return packet(day, {}, clock=clock)


def with_blanks(day, days, count=22, **other):
    """`count` mornings of SPY and QQQ before `day`, with nothing at all on `days` and `other` in place of some."""
    dates = back(before(day), count)
    moves = (WAVE * 2)[-count:]
    packs = [blank(d) if d in days else packet(d, other.get(d.replace("-", "_"), dict(SPY=m, QQQ=m)))
             for d, m in zip(dates, moves)]
    return own_prints.build(packs)[0]


def test_one_session_on_which_the_brief_had_no_prices_at_all_is_passed_over_and_named():
    day = "2026-12-15"
    guard = Guard("2026-12-15T15:02:00+00:00", history(day), as_of=LATER)
    record = with_blanks(day, ["2026-12-04"])
    found = yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, record, guard)
    used = [row["change_pct"] for row in own_prints.earlier(record, "SPY", "OPEN_30M", day, 21) if "unknown" not in row]
    assert len(used) == 20 and found["size"] == yardstick.against(1.5, past(used))["size"]
    assert found["passed_over"] == ["2026-12-04"] and found["of"] == 20
    assert found["sessions"] == [back(before(day), 21)[0], before(day)]
    whole = yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, with_blanks(day, []), guard)
    assert "size" in whole and "passed_over" not in whole
    # a blank session older than the twenty is not reached, and not named
    old = yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, with_blanks(day, [back(before(day), 21)[0]]), guard)
    assert "size" in old and "passed_over" not in old


def test_a_second_such_session_or_a_single_missing_symbol_is_still_unknown():
    day = "2026-12-15"
    guard = Guard("2026-12-15T15:02:00+00:00", history(day), as_of=LATER)

    def ask(record):
        return yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, record, guard)
    for days in (["2026-12-04", "2026-12-07"], ["2026-12-04", back(before(day), 21)[0]]):
        found = ask(with_blanks(day, days))
        assert "no prices at all" in found["unknown"] and not {"size", "passed_over"} & set(found)
    # the others were there and SPY was not: that says something about SPY's print, so it is not passed over
    alone = ask(with_blanks(day, [], **{"2026_12_04": dict(QQQ=1.0)}))
    assert "2026-12-04" in alone["unknown"] and "size" not in alone
    both = ask(with_blanks(day, ["2026-12-07"], **{"2026_12_04": dict(QQQ=1.0)}))
    assert "2026-12-04" in both["unknown"] and "size" not in both


def test_a_session_whose_edition_is_not_kept_is_not_known_to_have_had_no_prices():
    day = "2026-12-15"
    guard = Guard("2026-12-15T15:02:00+00:00", history(day), as_of=LATER)
    record = with_blanks(day, ["2026-12-04"])
    record["editions"] = [entry for entry in record["editions"] if entry["session"] != "2026-12-04"]
    assert "no edition" in yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, record, guard)["unknown"]


def test_a_payout_among_the_earlier_mornings_is_counted_there_too():
    day = "2026-12-22"  # its window holds Dec 18, when the invented SPY paid 0.4%
    values = WAVE[:-2] + [WAVE[-2] - 0.4, WAVE[-1]]  # as printed: the payout is in the price of the last but one
    guard = Guard("2026-12-22T15:02:00+00:00", history(day), as_of=LATER)
    found = yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, prints(day, values), guard)
    assert found["typical_pct"] == yardstick.against(1.5, past())["typical_pct"]


def test_moves_measured_from_another_close_are_no_habit_to_compare_with():
    """`metric_identity` never compares rows of the two closes; the yardstick at a clock follows the same rule. The
    price is said: about a month of silence after the switch, and again after each refused request."""
    day, dates = "2026-12-15", back(before("2026-12-15"), len(WAVE))
    guard = Guard("2026-12-15T15:02:00+00:00", history(day), as_of=LATER)
    packs = [packet(d, dict(SPY=v)) for d, v in zip(dates, WAVE)]
    one = own_prints.build([official(packs[0]), *packs[1:]])[0]
    found = yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, one, guard)
    assert "another close" in found["unknown"] and dates[0] in found["missing"] and "size" not in found
    whole = own_prints.build(map(official, packs))[0]
    assert "another close" in yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, whole, guard)["unknown"]
    found = yardstick.for_clock("SPY", day, "OPEN_30M", 1.5, whole, guard, close_feed="sip")
    assert found["size"] == yardstick.against(1.5, past())["size"] and found["close_feed"] == "sip"
