"""The Brief's own prints by clock, rebuilt from kept packets: percentages only, and only what was known then."""
import copy
import json

import pytest
from shared_base import LATER, back, before, clock_of, official, packet

from market_brief import own_prints
from market_brief.evidence import ROOT

DAY = "2026-11-19"


def record(*packets):
    kept, refused = own_prints.build(packets)
    assert not refused
    return kept


def test_an_edition_keeps_percentages_and_clocks_and_no_price():
    pack = packet(DAY, dict(SPY=0.81234567, XLF=-0.3), closes=dict(SPY=[612.34]))
    edition = own_prints.edition(pack)
    assert edition["prints"]["SPY"] == [0.8123, "2026-11-19T15:02:00+00:00"]
    assert (edition["session"], edition["previous_session"], edition["clock"]) == (DAY, "2026-11-18", "OPEN_30M")
    assert edition["scheduled_at"] == "2026-11-19T15:00:00+00:00" and edition["known_at"] == "2026-11-19T15:02:05+00:00"
    assert "612.34" not in json.dumps(edition) and "closes" not in json.dumps(edition)


def test_an_edition_says_from_whose_close_its_prints_are_measured():
    """Two closes of one day differ by up to 0.4 percent (`collect.OFFICIAL_CLOSE_TOLERANCE`): the record says which."""
    pack = packet(DAY, dict(SPY=0.8, XLF=-0.3))
    assert own_prints.edition(pack)["close_feed"] == "iex" and own_prints.edition(official(pack))["close_feed"] == "sip"
    assert own_prints.at_clock(record(official(pack)), "SPY", "OPEN_30M", DAY, as_of=LATER)["close_feed"] == "sip"
    mixed = official(pack)
    mixed["observations"][0] = pack["observations"][0]
    with pytest.raises(ValueError, match="two closes"):
        own_prints.edition(mixed)


@pytest.mark.parametrize("change, why", [
    (dict(status="STALE", value=None, reason="intraday observation older than twenty minutes"), "older than twenty"),
    (dict(value=None), "no usable number"), (dict(unit="bp"), "no usable number"),
    (dict(adjustment=dict(amount=1)), "payout is already removed"),
    (dict(reason="latest trade; prior close 2026-11-17 regular session"), "another close"),
    (dict(observed_at="2026-11-18T20:59:00+00:00"), "another day"),
    (dict(observed_at="2026-11-19T15:30:00+00:00"), "after the edition")])
def test_a_print_that_is_not_this_sessions_move_since_the_last_close_is_named_and_left_out(change, why):
    pack = packet(DAY, dict(SPY=1.0, QQQ=1.0))
    pack["observations"][0].update(change)
    edition = own_prints.edition(pack)
    assert "SPY" not in edition["prints"] and why in edition["absent"]["SPY"] and "QQQ" in edition["prints"]


def test_the_prior_close_a_note_cites_must_be_the_previous_session_even_across_a_holiday():
    edition = own_prints.edition(packet("2026-11-27", dict(SPY=1.0)))
    assert edition["previous_session"] == "2026-11-25" and "SPY" in edition["prints"]


@pytest.mark.parametrize("change", [dict(mode="SAMPLE"), dict(checkpoint="NOON"), dict(run_id=None),
                                    dict(session=dict(date=DAY, trading_day=False)),
                                    dict(target_time="2026-12-20T15:00:00+00:00")])
def test_a_packet_that_is_no_live_edition_of_its_own_day_is_refused_by_name(change):
    kept, refused = own_prints.build([packet(DAY, dict(SPY=1.0), **change), packet("2026-11-20", dict(SPY=2.0))])
    assert len(kept["editions"]) == 1 and len(refused) == 1 and refused[0][1]


def test_the_same_run_twice_counts_once_and_two_versions_of_it_are_an_error():
    pack = packet(DAY, dict(SPY=1.0))
    assert len(record(pack, copy.deepcopy(pack))["editions"]) == 1
    with pytest.raises(ValueError, match="two versions"):
        own_prints.build([pack, packet(DAY, dict(SPY=1.1))])


def test_a_later_rerun_fills_a_gap_and_never_changes_an_earlier_answer():
    first = packet(DAY, dict(QQQ=1.0))
    rerun = packet(DAY, dict(QQQ=5.0, SPY=0.5), late=80, aged=79)
    kept = record(rerun, first)
    assert own_prints.at_clock(kept, "QQQ", "OPEN_30M", DAY, as_of=LATER)["change_pct"] == 1.0
    assert own_prints.at_clock(kept, "SPY", "OPEN_30M", DAY, as_of=LATER)["change_pct"] == 0.5
    early = own_prints.at_clock(kept, "SPY", "OPEN_30M", DAY, as_of="2026-11-19T15:10:00+00:00")
    assert "change_pct" not in early and early["unknown"]


def test_a_print_far_from_its_clock_is_not_that_clocks_print():
    kept = record(packet(DAY, dict(SPY=1.0), late=20), packet("2026-11-20", dict(SPY=1.0), late=10))
    assert "20 minutes from the clock" in own_prints.at_clock(kept, "SPY", "OPEN_30M", DAY, as_of=LATER)["unknown"]
    assert own_prints.at_clock(kept, "SPY", "OPEN_30M", "2026-11-20", as_of=LATER)["change_pct"] == 1.0


def test_the_last_sessions_are_the_calendars_and_a_gap_stays_a_gap():
    days = back("2026-12-08", 5)
    kept = record(*(packet(d, dict(SPY=float(n))) for n, d in enumerate(days) if d != "2026-12-04"))
    found = own_prints.earlier(kept, "SPY", "OPEN_30M", "2026-12-09", sessions=5)
    assert [row["session"] for row in found] == days
    assert [row.get("change_pct") for row in found] == [0.0, 1.0, None, 3.0, 4.0]
    assert found[2]["unknown"] == "no edition of this clock is kept"
    assert all(row["previous_session"] == before(row["session"]) for row in found)


def test_only_what_was_known_then_is_used_and_nothing_of_the_day_itself():
    days = back(DAY, 3)
    kept = record(*(packet(d, dict(SPY=1.0)) for d in days))
    assert [r["session"] for r in own_prints.earlier(kept, "SPY", "OPEN_30M", DAY, sessions=2)] == days[:2]
    # A packet recovered after the day began, even for an earlier session, was not known when it began.
    kept["editions"][1]["known_at"] = f"{DAY}T15:00:00+00:00"
    assert "unknown" in own_prints.earlier(kept, "SPY", "OPEN_30M", DAY, sessions=2)[1]
    later = own_prints.earlier(kept, "SPY", "OPEN_30M", DAY, sessions=2, as_of=f"{DAY}T15:02:00+00:00")
    assert later[1]["change_pct"] == 1.0


def test_a_clock_at_which_nothing_at_all_was_printed_is_told_from_one_missing_symbol():
    empty = record(packet(DAY, {}))
    assert own_prints.at_clock(empty, "SPY", "OPEN_30M", DAY, as_of=LATER)["no_prices"] is True
    for kept in (record(packet(DAY, dict(QQQ=1.0))), record(packet(DAY, {}), packet(DAY, dict(QQQ=1.0), late=4)),
                 record(), None, record(packet(DAY, dict(SPY=1.0)))):
        assert "no_prices" not in own_prints.at_clock(kept, "SPY", "OPEN_30M", DAY, as_of=LATER)


def test_a_short_session_has_no_afternoon_edition_and_is_passed_over_not_missing():
    found = own_prints.earlier(record(), "SPY", "HOURLY_1400", "2026-11-30", sessions=2)
    assert [row["session"] for row in found] == ["2026-11-24", "2026-11-25"]
    assert [r["session"] for r in own_prints.earlier(record(), "SPY", "CLOSE_1M", "2026-11-30", sessions=2)] == [
        "2026-11-25", "2026-11-27"]
    assert "short session" in own_prints.at_clock(record(), "SPY", "HOURLY_1400", "2026-11-27", as_of=LATER)["unknown"]
    assert clock_of("2026-11-27", "CLOSE_1M").hour == 18


def test_the_record_is_never_written_inside_a_repository(tmp_path):
    kept = record(packet(DAY, dict(SPY=1.0)))
    for place in (ROOT / "output/prints.json", ROOT / "prints.json"):
        with pytest.raises(ValueError, match="outside"):
            own_prints.save(place, kept)
        assert not place.exists()
    (tmp_path / "other/.git").mkdir(parents=True)
    (tmp_path / "other/.git/HEAD").write_text("ref: refs/heads/main")
    (tmp_path / "tree").mkdir()
    (tmp_path / "tree/.git").write_text("gitdir: elsewhere")
    for place in ("other/deep/prints.json", "tree/prints.json"):
        with pytest.raises(ValueError, match="outside"):
            own_prints.save(tmp_path / place, kept)
    (tmp_path / ".git").mkdir()  # an empty directory of that name is no repository
    own_prints.save(tmp_path / "prints.json", kept)
    assert own_prints.load(tmp_path / "prints.json") == kept
    assert (tmp_path / "prints.json").stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("spoil", [
    lambda r: r.update(schema="other"), lambda r: r["editions"][0].update(close=612.3),
    lambda r: r["editions"][0]["prints"].update(SPY=[1.0]),
    lambda r: r["editions"][0]["prints"].update(SPY=[None, "x"]),
    lambda r: r["editions"][0].pop("close_feed"), lambda r: r["editions"][0].update(close_feed="other"),
    lambda r: r["editions"][0].pop("known_at"), lambda r: r["editions"][0].update(known_at="2026-11-19T15:00:00")])
def test_a_malformed_record_is_no_record_and_every_answer_is_then_unknown(tmp_path, spoil):
    kept = record(packet(DAY, dict(SPY=1.0)))
    spoil(kept)
    (tmp_path / "prints.json").write_text(json.dumps(kept))
    assert own_prints.load(tmp_path / "prints.json") is None and own_prints.load(tmp_path / "absent.json") is None
    assert own_prints.at_clock(None, "SPY", "OPEN_30M", DAY, as_of=LATER)["unknown"] == "no record is held"
