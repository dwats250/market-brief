"""The participation rule on a fund's ex-date (`participation-rule/3`): a reading the payout could change is not judged
and says so; one it could not change stands; nothing listed, nothing changed. Figures shaped like Dec 18 and 21."""
import copy
import json

import pytest

from market_brief import ex_dates
from market_brief import participation as P
from market_brief.evidence import ROOT

VECTORS = json.loads((ROOT / "conformance/mi-participation-digest-2/vectors.json").read_text(encoding="utf-8"))
GOOD = json.loads(VECTORS["produce"][0]["expect"]["digest"])
PACKET = dict(run=dict(checkpoint="OPEN_30M", target_time="2026-12-08T15:01:00+00:00",
                       session=dict(date="2026-12-08")), observations=[], derived=[])


@pytest.fixture
def listed(tmp_path, monkeypatch):
    def write(*symbols, status="scheduled", admitted="2026-12-07T00:00:00+00:00"):
        rows = [dict(symbols=list(symbols), ex_date="2026-12-08", status=status, admitted_at=admitted,
                     source="vendor" if status == "unconfirmed" else "issuer")] if symbols else []
        path = tmp_path / "ex_dates.json"
        path.write_text(json.dumps(dict(schema=ex_dates.SCHEMA, records=rows, sources=dict(
            issuer=dict(kind="issuer_schedule"), vendor=dict(kind="vendor")))))
        monkeypatch.setattr(ex_dates, "CONFIG", path)
    write()
    return write


def section(spy=-0.13, rsp=0.37, adv=77.7, mean=0.4, qqq=0.5, qew=0.6, ndx=70.0):
    d = copy.deepcopy(GOOD)
    d["breadth"]["SPX"].update(adv_pct=adv, eqw_mean_pct=mean)
    d["breadth"]["NDX"].update(adv_pct=ndx)
    d["index_moves"]["SPX"].update(pct=spy, equal_weight=dict(symbol="RSP", pct=rsp))
    d["index_moves"]["NDX"].update(pct=qqq, equal_weight=dict(symbol="QEW", pct=qew))
    d["spreads"]["RSP/SPY"]["pp"], d["spreads"]["QEW/QQQ"]["pp"] = round(rsp - spy, 2), round(qew - qqq, 2)
    view = P.section(d, PACKET)
    assert view["status"] == "measured"
    return view, {i["key"]: i for i in view["indexes"]}


def test_the_shape_of_dec_18_is_not_called_a_narrow_decline(listed):
    view, index = section()
    assert index["SPX"]["verdict"]["label"] == "Narrow decline" and view["payout_note"] == ""   # what /1 said
    listed("SPY")
    view, index = section()
    assert index["SPX"]["verdict"]["label"] == "Direction not judged"
    assert index["SPX"]["concentration"]["key"] == "not_judged"
    assert view["payout_note"] == (
        "SPY was listed to begin trading without a payout this session, which lowers the price whatever the "
        "market does. "
        "Not judged here for that reason: whether the index itself rose or fell (SPY); the gap between RSP and SPY.")
    assert "77.7% of members rising with an index move that may hold a payout" in view["sentence"]
    assert "decline" not in view["sentence"] and "SPY" not in view["concentration_sentence"]
    assert index["SPX"]["adv_display"] == "77.7%"   # the members' own figures stand


def test_a_move_no_payout_could_turn_is_still_judged(listed):
    listed("SPY")
    view, index = section(spy=1.2, rsp=1.3, mean=1.3)
    assert index["SPX"]["verdict"]["label"] == "Broad advance"
    view, index = section(spy=-2.4, rsp=-1.2, adv=10.0, mean=-1.2)
    assert index["SPX"]["verdict"]["label"] == "Broad decline"
    assert index["SPX"]["concentration"]["key"] == "equal_weight_led" and view["payout_note"] == ""


@pytest.mark.parametrize("status", ["possible", "unconfirmed"])
def test_a_weaker_listing_also_leaves_it_open_and_names_only_its_own_index(listed, status):
    listed("QQQ", status=status)
    view, index = section(spy=0.5, qqq=-0.37, qew=-1.5)
    assert index["NDX"]["concentration"]["key"] == "not_judged" and "QQQ" not in view["concentration_sentence"]
    assert index["NDX"]["verdict"]["key"] == "not_determined" and index["SPX"]["verdict"]["label"] == "Broad advance"
    assert view["payout_note"].startswith("QQQ was listed")


def test_a_record_added_after_the_page_changes_nothing(listed):
    before = section()[0]
    listed("SPY", admitted="2026-12-09T00:00:00+00:00")
    assert section()[0] == before


def test_rsp_behind_its_own_members_is_not_read_as_large_weights_leading(listed):
    view, index = section(spy=0.63, rsp=0.02, adv=51.8, mean=0.38)     # the shape of Dec 21; no date is held for RSP
    assert index["SPX"]["concentration"]["key"] == "not_judged"
    assert view["payout_note"].startswith("RSP fell behind its own members by more than it normally does")
    assert index["SPX"]["verdict"]["direction"] == "up"                # SPY itself is judged
    view, index = section(spy=0.63, rsp=0.10, adv=51.8, mean=0.38)     # within what it normally does
    assert index["SPX"]["concentration"]["key"] == "large_weights_led" and view["payout_note"] == ""


def test_the_later_reference_carries_the_note(listed):
    listed("SPY")
    d = copy.deepcopy(GOOD)
    d["index_moves"]["SPX"]["pct"] = -0.13
    origin = dict(checkpoint="OPEN_30M", session_date="2026-12-08", target_time="2026-12-08T15:01:00+00:00")
    later = copy.deepcopy(PACKET)
    later["run"].update(checkpoint="CLOSE_1M", target_time="2026-12-08T21:01:00+00:00")
    carried = P.carried_reference(d, later, origin)
    assert carried is not None and "SPY was listed" in carried["payout_note"]


def test_a_fund_whose_dates_have_run_out_is_not_read_as_free_of_a_payout(listed, monkeypatch, tmp_path):
    table = json.loads(ex_dates.CONFIG.read_text())
    table["records"] = [dict(symbols=["SPY"], ex_date="2026-09-18", status="scheduled", source="issuer",
                             admitted_at="2026-09-01T00:00:00+00:00")]
    period = {"symbols": ["SPY"], "from": "2026-08-20", "through": "2026-12-08", "sources": ["issuer"],
              "admitted_at": "2026-09-01T00:00:00+00:00"}
    ex_dates.CONFIG.write_text(json.dumps(table | dict(covered=[period])))
    assert section()[1]["SPX"]["verdict"]["label"] == "Narrow decline"  # the last covered day
    ex_dates.CONFIG.write_text(json.dumps(table | dict(covered=[period | {"through": "2026-12-07"}])))
    view, index = section()
    assert index["SPX"]["verdict"]["label"] == "Direction not judged"
    assert view["payout_note"].startswith("the payout dates we hold for SPY have run out")


def on(day):
    packet = copy.deepcopy(PACKET)
    packet["run"].update(target_time=f"{day}T15:01:00+00:00", session=dict(date=day))
    return packet


@pytest.mark.parametrize("day, found", [
    ("2027-03-22", {"QQQ": "unknown"}), ("2027-06-15", {"QQQ": "unknown"}), ("2026-12-31", {"QQQ": "unknown"}),
    ("2027-03-12", {}), ("2027-04-20", {}), ("2027-02-22", {})])
def test_qqq_whose_dates_were_never_held_may_have_paid_late_in_the_months_it_pays_in(day, found):
    """Independent review, Dec 23, 2026: on its usual payout Monday, Mar 22, 2027, it was judged as free of one."""
    packet = on(day)
    assert {k: v for k, v in P.payouts(packet, {}, "NDX").items() if k == "QQQ"} == found
    assert (P.payouts(packet, {}, "SPX").get("SPY") == "ended") == (day > "2027-03-18")  # its own dates end there


def test_a_fall_of_qqq_that_an_unknown_payout_could_be_is_not_judged_and_says_so():
    note = P.payout_note({"QQQ": "unknown"}, ["whether the index itself rose or fell (QQQ)"])
    assert note == ("we hold no payout dates for QQQ from its issuer, and a payout is due late in this month, so one "
                    "this session is possible. Not judged here for that reason: whether the index itself rose or fell "
                    "(QQQ).")
    assert P._over(-0.30, P.direction, "QQQ" in P.payouts(on("2027-03-22"), {}, "NDX")) is None
    assert P._over(-0.30, P.direction, "QQQ" in P.payouts(on("2027-02-22"), {}, "NDX")) == "down"


def test_the_rule_says_which_dates_are_held():
    assert "dates are held for SPY and QQQ" not in P.RULE_TEXT
    assert "For QQQ none are held" in P.RULE_TEXT and "March, June, September and December" in P.RULE_TEXT


def test_a_listed_date_comes_before_what_is_not_known(listed, monkeypatch):
    listed("QQQ", status="unconfirmed")
    assert P.payouts(PACKET, {}, "NDX") == {"QQQ": "listed"}
