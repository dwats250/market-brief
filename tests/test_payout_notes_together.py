"""What the analyst reads of payouts agrees with itself (MI-CHRISTMAS-04), whichever of the three records are sent.

Dec 21 and 22, 2026, with both new switches on: the sector funds had left `distributions` because `payouts` counted
them, `payout_dates` called them covered "until then only where `distributions` lists it", so none was due; and
`payouts` gave their ex-date. The prints are invented."""

import copy
import itertools
import json

import pytest
from payout_tables_2026 import freeze
from test_payouts import ALL, FALL, MONDAY, SECTORS, edition, table  # noqa: F401 - the invented payout table

from market_brief import context, ex_dates, experiments, payout_coverage, payouts
from market_brief.evidence import ROOT

DATES = [*((symbol, MONDAY, "scheduled") for symbol in SECTORS), ("SPY", "2026-12-18", "scheduled")]
TUESDAY = "2026-12-22"  # its daily returns are Monday's, when the sector funds and GDX were due
ALONE = "The list is not complete: a fund absent from it is not known to be free of a payout."
CASES = list(itertools.product((False, True), repeat=3))


@pytest.fixture
def request_of(table, monkeypatch, tmp_path, tmp_path_factory):  # noqa: F811
    """`read(distributions, coverage, companion)`: the analyst's context, the day after an ex-date."""
    for module, name in ((ex_dates, "ex_dates"), (payouts, "payouts")):
        monkeypatch.setattr(module, "CONFIG", ROOT / f"config/{name}.json")
    freeze(monkeypatch, tmp_path_factory.mktemp("tables"))
    committed = ex_dates.CONFIG

    def read(listed, held, counted, records=ALL, day=TUESDAY, prints=dict(FALL, QQQ=-0.3)):
        table(records=records, dates=DATES)
        monkeypatch.setattr(ex_dates, "CONFIG", committed)
        path = tmp_path / "switches.json"
        path.write_text(json.dumps(dict(analysis=dict(
            distribution_context=listed, payout_coverage=held, payout_companion=counted))))
        monkeypatch.setattr(experiments, "CONFIG", path)
        pack = payouts.attach(copy.deepcopy(edition(day, prints)))
        return context.analyst_context(pack, context.edition_profile("PREMARKET"))
    return read


def paid(read):
    """`{(fund, day)}` for every payout date a record of the request gives."""
    given = {(symbol, row["ex_date"]) for row in (read.get("distributions") or {}).get("funds", [])
             for symbol in row["symbols"]}
    for key in ("ex_dates", "unconfirmed"):
        given |= {(symbol, day) for day, funds in (read.get("payouts") or {}).get(key, {}).items() for symbol in funds}
    return given


def notes(read):
    return {key: read[key]["note"] for key in ("distributions", "payout_dates", "payouts") if key in read}


@pytest.mark.parametrize("records", [ALL, [row for row in ALL if row["symbol"] != "XLP"]], ids=["counted", "withheld"])
@pytest.mark.parametrize("listed, held, counted", CASES)
def test_no_note_denies_what_another_record_of_the_request_says(request_of, listed, held, counted, records):
    read = request_of(listed, held, counted, records)
    said = notes(read)
    assert ("payout_dates" in read) is held and ("payouts" in read) is counted
    assert ("distributions" in read) is listed
    if held:
        record = read["payout_dates"]
        due = {(symbol, row["ex_date"]) for row in record["due"] for symbol in row["symbols"]}
        covered = {symbol for symbols in record["covered"].values() for symbol in symbols}
        assert {(s, MONDAY) for s in SECTORS} <= due and set(SECTORS) <= covered
        assert "QQQ" in record["unknown"]  # vendors alone name its date
        assert {(s, d) for s, d in paid(read) if s in covered and d >= MONDAY} <= due  # none the note rules out
        assert not {symbol for symbol, _ in due} & set(record["unknown"])
        assert "only where `distributions`" not in said["payout_dates"]
        assert ("`payouts` counts" in said["payout_dates"]) is counted  # it can settle what `unknown` leaves open
    if "distributions" in read:
        text = said["distributions"]
        assert (ALONE in text) is not (held or counted)
        assert ("`payout_dates`" in text) is held and ("`payouts.ex_dates`" in text) is counted
    for name in ("distributions", "payout_dates", "payouts"):  # no note names a record that was not sent
        if name not in read:
            assert not [text for text in said.values() if f"`{name}" in text], name


def test_with_the_new_switches_off_the_record_is_the_old_one_byte_for_byte(request_of):
    read = request_of(True, False, False)
    assert read["distributions"]["note"] == ex_dates.ANALYST_NOTE and ex_dates.ANALYST_NOTE.endswith(ALONE)
    assert set(read["distributions"]) == {"funds", "note"} and "payout_dates" not in read and "payouts" not in read
    assert "distributions" not in request_of(False, False, False)


def test_the_companion_alone_keeps_its_own_note(request_of):
    note = request_of(False, False, True)["payouts"]["note"]
    assert note.startswith(payouts.ANALYST_NOTE)


def test_a_session_without_a_payout_says_that_none_was_due(request_of):
    read = request_of(True, True, True, day="2026-12-24")
    assert read["payout_dates"]["due"] == [] and "distributions" not in read
    assert "if it is empty, none of theirs did" in read["payout_dates"]["note"]


def test_the_record_names_the_sessions_it_answers_for(request_of, monkeypatch):
    """At the close the session before is the session itself: "none in this session or the one before" was false on
    Dec 22, 2026, the day after the sector funds' date."""
    read = request_of(True, True, False)
    assert read["payout_dates"]["sessions"] == [MONDAY, TUESDAY]
    close = dict(run=dict(target_time="2026-12-22T21:02:00+00:00", session=dict(
        date=TUESDAY, previous_session=TUESDAY, trading_day=True)))
    record = payout_coverage.analyst(close, {"XLK"})
    assert record["sessions"] == [TUESDAY] and record["due"] == [] and "the one before" not in record["note"]


def test_the_dates_of_the_other_table_are_due_too(monkeypatch, tmp_path):
    """A country fund's dates are kept in `config/beneath.json`, which `distributions` never lists."""
    freeze(monkeypatch, tmp_path)
    (symbol, day), = [(s, d) for s, fund in payout_coverage.beneath.load()["payouts"].items() if s == "EWJ"
                      for d in fund["dates"] if d.startswith("2026-12")][:1]
    path = tmp_path / "switches.json"
    path.write_text(json.dumps(dict(analysis=dict(payout_coverage=True))))
    monkeypatch.setattr(experiments, "CONFIG", path)
    run = dict(run=dict(target_time="2026-12-30T15:00:00+00:00", session=dict(date=day, trading_day=True)))
    record = payout_coverage.analyst(run, {symbol})
    assert [(row["symbols"], row["ex_date"]) for row in record["due"]] == [([symbol], day)]


def test_the_notes_together_stay_short_and_hold_no_number(request_of):
    read = request_of(True, True, True, [row for row in ALL if row["symbol"] != "XLP"])
    text = " ".join(notes(read).values())
    assert not any(ch.isdigit() for ch in text) and len(text.encode()) < 4200
