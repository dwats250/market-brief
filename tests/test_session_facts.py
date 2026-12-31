"""The facts each page was drawn with (`session_facts`), for the session record alone. Every figure is invented."""
import hashlib
import io
import json
import re
import sys

import pytest
import shared_base
from test_mi_conv_03_wp2_ledger import CONTEXT, write_archive
from test_pipeline import fixture_packet, narrative

from market_brief import amon_day, amon_replay, beneath, experiments, session_facts, session_record
from market_brief.continuity import interpretation_record
from market_brief.evidence import digest
from market_brief.render import formatted, presentation

DAY = "2027-02-10"  # a Wednesday in winter: 9:00 in Vancouver is 16:00 UTC


def whole(day, prints, clock="OPEN_30M", **kw):
    full, new = fixture_packet(), shared_base.packet(day, prints, clock, **kw)
    pattern = full["observations"][0]                      # gives our rows the fields the page asks for
    return full | dict(history=new["history"],
                       observations=full["observations"] + [pattern | row for row in new["observations"]],
                       run=full["run"] | new["run"] | dict(session=full["run"]["session"] | new["run"]["session"]))


def said(**changes):
    """The sample analysis, citing our own prints."""
    words = narrative()
    words["banner"] = dict(words["banner"], title="Banks slip while the index holds",
                           evidence_ids=["XLF-intraday", "SPY-intraday", "treasury-2y", "SPY-intraday"])
    return words | changes


def drawn(packet, meta=None, desk=None, words=None, interpretation=None, **kwargs):
    """`(edition, view, desk)` as `amon_replay` has them."""
    if "data_only" not in kwargs:
        kwargs = dict(kwargs, interpretation=interpretation or interpretation_record(packet, words or said()))
    return dict(packet=packet, meta=meta or {}, kwargs=kwargs), presentation(packet, native=True, **kwargs), desk


def made(packet, **kw):
    edition, view, desk = drawn(packet, **kw)
    return session_facts.facts(edition["packet"], edition["meta"], edition["kwargs"], view, desk)


# --- one edition ------------------------------------------------------------------------------------------------------

def test_facts_hold_no_price_and_nothing_later_than_the_edition():
    got = made(whole(DAY, dict(SPY=0.8, XLF=-0.3), closes=dict(SPY=[612.34])))
    assert got["schema"] == "session-facts/1" and got["prints"]["SPY"][0] == 0.8 and "612.34" not in json.dumps(got)
    assert all(clock <= got["known_at"] for _, clock in got["prints"].values())


def test_a_trade_from_after_the_edition_s_hour_is_not_in_its_facts():
    packet = whole(DAY, dict(SPY=0.8, XLF=-0.3))           # our packets are complete five seconds after their hour
    packet["observations"][-1]["observed_at"] = f"{DAY}T15:02:03+00:00"
    assert list(made(packet)["prints"]) == ["SPY"]


@pytest.mark.parametrize("moved", [3.2049532, -3.2049532, 0.4950217, -0.4950217, 0.0049999, -0.0049999, 0.8, 0.8000449])
def test_a_figure_reads_on_the_day_as_on_its_edition(moved):
    """A page prints two places. Four are kept, and rounded once more a figure could be another one."""
    packet = whole(DAY, dict(SPY=moved, XLF=-0.3))
    printed = formatted(next(row for row in packet["observations"] if row["id"] == "SPY-intraday"))
    got = made(packet)
    kept = got["prints"]["SPY"][0]
    assert amon_day.signed(kept) == printed and abs(kept - moved) < 0.00015 and kept == round(kept, 4)
    record = [line | dict(out_at=got["known_at"]) for _, line in session_record.lines(got, {})]
    assert abs(moved) < 0.1 or f"{printed[1:]} at" in amon_day.state(record)


def test_which_edition_it_is():
    got = made(whole(DAY, dict(SPY=0.8)), meta=dict(code_revision="abc123"))
    assert {key: got[key] for key in ("session", "previous", "opens", "closes", "edition", "checkpoint", "run",
                                      "known_at", "code", "carries")} == dict(
        session=DAY, previous="2027-02-09", opens=f"{DAY}T14:30:00+00:00", closes=f"{DAY}T21:00:00+00:00",
        edition=f"{DAY}-OPEN_30M", checkpoint="OPEN_30M", run=f"{DAY}-OPEN_30M-2", known_at=f"{DAY}T15:02:00+00:00",
        code="abc123", carries=None)


def test_expected_hours_come_from_the_exchange_calendar():
    got = made(whole("2026-11-27", dict(SPY=1.0)))
    assert got["expected"] == ["PREMARKET", "OPEN_1M", "OPEN_30M", "HOURLY_1100", "HOURLY_1200", "CLOSE_1M"]
    assert got["closes"] == "2026-11-27T18:00:00+00:00"


def test_the_read_in_the_words_of_its_page():
    read = made(whole(DAY, dict(SPY=0.8, XLF=-0.3)))["read"]
    assert (read["headline"], read["cites"]) == ("Banks slip while the index holds", ["XLF", "SPY"])
    assert read["take"].startswith("The tension is in the curve") and "{{" not in read["take"]


def test_a_watch_keeps_its_words_and_its_real_end():
    first, second = made(whole(DAY, dict(SPY=0.8)))["read"]["tests"]
    assert set(first) == {"id", "condition", "confirm", "changes", "horizon", "ends", "phrase"}
    assert (first["id"], first["horizon"], first["ends"]) == (
        f"watch-{DAY}-OPEN_30M-2-1", "OPENING_HOUR", f"{DAY}T15:30:00+00:00")
    assert (second["id"][-2:], second["ends"], second["phrase"]) == ("-2", f"{DAY}T21:00:00+00:00", "Into the close")
    assert second["confirm"] == "Miners join the metal fund's strength."


def test_a_price_level_in_the_words_of_an_analysis_is_withheld():
    """An analysis may cite an average, and its page prints it; a day page with one would be refused as a whole."""
    level, usd = "the average, {{SPY-sma50}},", re.compile(r"\d USD\b")
    words = said(watch_updates=[dict(carried_id="watch-x-1", assessment="weakened", evidence_ids=["SPY-sma50"],
                                     reason=f"Below {level} by the close.")])
    words["banner"] = dict(words["banner"], title=f"Banks slip to {level} at last")
    words["take"] = dict(words["take"], text=f"The index holds {level} and it is wrong below 1,234.50 USD.")
    words["watches"] = [dict(watch, **{key: f"Is {level} held?" for key in (
        "condition", "confirmation", "contradiction")}) for watch in words["watches"]]
    packet = whole(DAY, dict(SPY=0.8))
    text = f"“SPY holds {612.34:.2f} USD”. SPY +0.80%."
    packet["continuity"] = dict(watch_outcomes=dict(previous=None, groups=[], today=[dict(
        id="watch-x-2", level="not_decided", basis="closing_prints",
        **dict.fromkeys(("confirmation", "contradiction"), dict(state="too_close", why="close", parts=[], evidence=[])),
        reader=dict(label="Not decided", text=text))]))
    got = made(packet, words=words)
    held = "the average, level not shown,"
    assert not usd.search(json.dumps(got))
    assert got["read"]["headline"] == f"Banks slip to {held} at last"
    assert got["read"]["take"] == f"The index holds {held} and it is wrong below level not shown."
    assert all(test[key] == f"Is {held} held?" for test in got["read"]["tests"] for key in (
        "condition", "confirm", "changes"))
    assert got["verdicts"][0]["text"] == f"Below {held} by the close."
    assert got["results"][0]["text"] == "“SPY holds level not shown”. SPY +0.80%."
    # So the day page has the read, and nothing that its scan refuses.
    record = [line | dict(out_at=got["known_at"]) for _, line in session_record.lines(got, {})]
    page = json.dumps(amon_day.draft(DAY, record, [], lambda _: True), ensure_ascii=False)
    assert f"“Banks slip to {held} at last”" in page and f"Is {held} held?" in page and not usd.search(page)


def test_the_words_for_a_watchs_end_hold_no_price_level_either():
    edition, view, desk = drawn(whole(DAY, dict(SPY=0.8)))
    view["next"]["watches"][0]["phrase"] = f"While it holds {612.34:.2f} USD"
    first = session_facts.facts(edition["packet"], {}, edition["kwargs"], view, desk)["read"]["tests"][0]
    assert first["phrase"] == "While it holds level not shown"


def test_figures_that_are_no_price_level_stay():
    words = "+0.50%, a yield of 4.12%, 25 bp, $39.5bn, USD/JPY 156.80, 156.80 USD/JPY and 3 USD."
    got = made(whole(DAY, dict(SPY=0.8)), words=said(take=dict(said()["take"], text=words)))
    assert got["read"]["take"] == words


def test_a_carried_read_is_no_read_of_this_edition():
    first = whole(DAY, dict(SPY=0.8))
    got = made(whole(DAY, dict(SPY=0.9), "HOURLY_1100"), interpretation=interpretation_record(first, said()))
    assert got["read"] is None and got["carries"] == f"{DAY}-OPEN_30M-2" and got["verdicts"] == []


def test_verdicts_are_those_of_an_own_read_and_never_of_a_carried_one():
    update = dict(carried_id="watch-x-1", assessment="weakened", evidence_ids=["SPY-intraday"], reason="Lower.")
    first = whole(DAY, dict(SPY=0.8))
    record = interpretation_record(first, said(watch_updates=[update]))
    assert len(made(first, interpretation=record)["verdicts"]) == 1
    assert made(whole(DAY, dict(SPY=0.9), "HOURLY_1100"), interpretation=record)["verdicts"] == []


def test_a_price_has_the_hour_of_its_trade():
    packet = whole(DAY, dict(SPY=0.8))
    packet["observations"][-1]["observed_at"] = f"{DAY}T14:58:07+00:00"
    got = made(packet)
    assert got["prints"] == dict(SPY=[0.8, f"{DAY}T14:58:07+00:00"]) and got["known_at"] == f"{DAY}T15:02:00+00:00"


@pytest.mark.parametrize("basis", ["synthesis_rejected", "synthesis_unavailable", "price_sources_unavailable",
                                   "no_accepted_analysis", None])
def test_why_a_page_has_no_analysis_is_the_page_s_own_basis(basis):
    details = dict(scheduled_at=f"{DAY}T15:00:00+00:00", evidence_hash="x", **(dict(basis=basis) if basis else {}))
    assert made(whole(DAY, dict(SPY=0.8)), data_only=details)["no_read"] == basis
    assert made(whole(DAY, dict(SPY=0.8)))["no_read"] is None


@pytest.mark.parametrize("reason, meta, basis", [
    ("malformed narrative: x at summary[0]", {}, "synthesis_rejected"),
    ("OpenRouter transport failure; no automatic paid retry; cause=x", {}, "synthesis_unavailable"),
    ("paid synthesis skipped: both", dict(synthesis=dict(skipped="paid synthesis skipped: both")),
     "price_sources_unavailable"),
    ("something new", {}, "synthesis_not_accepted")])
def test_why_a_page_that_carries_the_morning_s_analysis_has_none_of_its_own(reason, meta, basis):
    """Such a page is told that the analysis was not accepted; its run says more."""
    first = whole(DAY, dict(SPY=0.8), "PREMARKET")
    degraded = dict(checkpoint="OPEN_30M", scheduled_at=f"{DAY}T15:00:00+00:00", reason=reason)
    got = made(whole(DAY, dict(SPY=0.9)), meta=meta, interpretation=interpretation_record(first, said()),
               degraded=degraded)
    assert (got["read"], got["no_read"]) == (None, basis)
    refresh = made(whole(DAY, dict(SPY=0.9), "HOURLY_1100"), interpretation=interpretation_record(first, said()))
    assert refresh["no_read"] is None


def test_a_page_without_an_analysis_has_neither():
    details = dict(basis="synthesis_rejected", scheduled_at=f"{DAY}T16:00:00+00:00", evidence_hash="x")
    got = made(whole(DAY, dict(SPY=0.9), "HOURLY_1100"), data_only=details)
    assert (got["read"], got["carries"], got["verdicts"]) == (None, None, []) and got["prints"]["SPY"][0] == 0.9


def test_verdicts_on_earlier_watches_with_their_figures():
    words = said(watch_updates=[dict(carried_id="watch-x-1", assessment="weakened", evidence_ids=["SPY-intraday"],
                                     reason="SPY is at {{SPY-intraday}}, not {{gone}}.")])
    assert made(whole(DAY, dict(SPY=0.8)), words=words)["verdicts"] == [
        dict(test="watch-x-1", verdict="weakened", text="SPY is at +0.80%, not —.")]


def test_rates_are_official_values_with_their_day():
    assert made(whole(DAY, dict(SPY=0.8)))["rates"] == {"treasury-2y": dict(value=3.86, day="2026-09-04"),
                                                       "treasury-10y": dict(value=4.12, day="2026-09-04")}


def test_a_rate_the_page_could_not_use_is_not_stated():
    packet = whole(DAY, dict(SPY=0.8))
    next(row for row in packet["observations"] if row["id"] == "treasury-2y")["status"] = "STALE"
    assert list(made(packet)["rates"]) == ["treasury-10y"]


# --- releases, results, subjects, standouts ---------------------------------------------------------------------------

def released(ident, metric, value, unit="percent change", source="bls-cpi", topic="Consumer Price Index", **more):
    return dict(fixture_packet()["observations"][0], **dict(
        dict(id=ident, topic=topic, metric=metric, value=value, unit=unit, frequency="release", source_id=source,
             observed_at=f"{DAY}T13:30:00+00:00", retrieved_at=f"{DAY}T15:00:00+00:00", status="AVAILABLE",
             reference_period="2027-01", baseline="official release"), **more))


def test_official_releases_and_statements():
    packet = whole(DAY, dict(SPY=0.8))
    packet["observations"] += [released("cpi-1", "CPI-U all items, monthly change", 0.9),
                               released("cpi-2", "CPI-U all items, 12-month change", 7.7)]
    packet["context_items"] = [
        dict(id="c1", title="Minutes of the Federal Open Market Committee, January 26-27, 2027", source_id="fed",
             published_at="2027-02-09T19:00:00+00:00", url="https://example.com"),
        dict(id="c2", title="A speech", source_id="fed", published_at="2027-02-09T19:00:00+00:00",
             url="https://example.com")]
    cpi, minutes = made(packet)["official"]
    assert cpi == dict(key=f"bls-cpi/{DAY}T13:30:00+00:00", name="Consumer Price Index", source="bls-cpi",
                       published=f"{DAY}T13:30:00+00:00", period="January 2027", rows=[
        dict(measure="CPI-U all items, monthly change", value=0.9, unit="percent change"),
        dict(measure="CPI-U all items, 12-month change", value=7.7, unit="percent change")])
    assert (minutes["name"][:7], minutes["source"], minutes["rows"], minutes["period"]) == ("Minutes", "fed", [], None)


def test_what_came_out_after_the_edition_s_hour_waits_for_the_next_one():
    packet = whole(DAY, dict(SPY=0.8))                     # its evidence time is 15:02
    packet["observations"].append(released("cpi-1", "CPI-U all items, monthly change", 0.9,
                                           observed_at=f"{DAY}T15:02:01+00:00"))
    packet["context_items"] = [dict(id="c1", title="Federal Reserve issues FOMC statement", source_id="fed",
                                    published_at=f"{DAY}T15:02:01+00:00", url="https://example.com")]
    assert made(packet)["official"] == []


def test_two_months_published_at_once_are_two_releases():
    packet = whole(DAY, dict(SPY=0.8))
    packet["observations"] += [released(f"cpi-{month}", "CPI-U all items, monthly change", 0.9,
                                        reference_period=f"2027-0{month}") for month in (1, 2)]
    one, two = made(packet)["official"]
    assert one["key"] != two["key"] and (one["period"], two["period"]) == ("January 2027", "February 2027")


def test_a_statement_whose_decision_was_read_is_named_once():
    at = "2027-02-09T19:00:00+00:00"
    packet = whole(DAY, dict(SPY=0.8))
    packet["observations"] += [
        released(f"fed-target-{name}", name, value, unit, "fed-statement", "Federal Reserve issues FOMC statement",
                 observed_at=at, prior_value=value)
        for name, value, unit in (("lower", 1.0, "%"), ("upper", 1.25, "%"), ("change", 0, "bp"))]
    packet["context_items"] = [dict(id="c1", title="Federal Reserve issues FOMC statement", source_id="fed",
                                    published_at=at, url="https://example.com")]
    only, = made(packet)["official"]
    assert only["source"] == "fed-statement" and len(only["rows"]) == 3


def test_our_results_of_earlier_watches_as_the_page_prints_them():
    def side(state, *evidence, why=None):
        return dict(words="w", state=state, why=why, parts=[], evidence=[
            dict(symbol=symbol, measure=measure, value=value, observed_at="2027-02-09", status="BACKGROUND")
            for symbol, measure, value in evidence])
    items = [dict(id="watch-a-1", level="confirmation_met", basis="completed_bars",
                  confirmation=side("met", ("GLD", "return", -3.104)),
                  contradiction=side("not_met", ("GLD", "return", -3.104), ("SPY", "return", 0.4)),
                  reader=dict(label="Confirmation met", text="“GLD stays lower”. GLD −3.10%.")),
             dict(id="watch-a-2", level="not_decided", basis="closing_prints", contradiction=side("not_met"),
                  confirmation=side("payout", ("SPY", "average", 1.0), why="payout"),
                  reader=dict(label="Not decided", text="…"))]
    tail = "This is about each stated test, not the idea behind it."
    packet = whole(DAY, dict(SPY=0.8))
    packet["continuity"] = dict(watch_outcomes=dict(
        previous=dict(session="2027-02-09", items=items[:1]), today=items[1:], pending=[], groups=[
            dict(heading="h", lines=[], note=f"On completed closing prices of Feb 9. {tail}"),
            dict(heading="h", lines=[], note=f"Close: the last trades before it. {tail}")]))
    got = made(packet)
    assert got["results"] == [
        dict(test="watch-a-1", label="Confirmation met", text="“GLD stays lower”. GLD −3.10%.", state=dict(
            level="confirmation_met", basis="completed_bars", confirmation=dict(state="met"),
            contradiction=dict(state="not_met")), rows=[
            dict(symbol="GLD", value=-3.1, unit="%", at="2027-02-09"),
            dict(symbol="SPY", value=0.4, unit="%", at="2027-02-09")]),
        dict(test="watch-a-2", label="Not decided", text="…", state=dict(
            level="not_decided", basis="closing_prints", confirmation=dict(state="payout", why="payout"),
            contradiction=dict(state="not_met")), rows=[])]
    assert got["results_note"] == f"On completed closing prices of Feb 9. Close: the last trades before it. {tail}"


def test_without_results_there_is_no_note():
    got = made(whole(DAY, dict(SPY=0.8)))
    assert (got["results"], got["results_note"], got["official"], got["standouts"]) == ([], None, [], [])


RECORD = dict(key="beneath", rule="beneath.v2", sentence="The index rose, its average company fell.", limit="A fund.",
              bar="ordinary", baseline="2027-02-09 close", source=dict(id="alpaca-iex", rights="private"), parts=[
                  dict(rule="P1", rows=[dict(symbol=s, label=s, value=v, unit="%", at=f"{DAY}T15:01:36+00:00")
                                        for s, v in (("SPY", 0.8), ("RSP", -0.3))]),
                  dict(rule="B1", rows=[dict(symbol="SPY", label="SPY", value=0.8, unit="%", at="x"),
                                        dict(symbol="TLT", label="TLT", value=1.2, unit="%", at="x")])])
MEASURED = dict(beneath=dict(status="measured"))


@pytest.fixture
def rules_on(monkeypatch):
    monkeypatch.setattr(beneath, "starts", lambda: DAY)


def subjects(got):
    return [row["key"] for row in got["subjects"]], got["subject_rules"], got["subject_why"]


def test_a_chosen_subject(rules_on):
    got = made(whole(DAY, dict(SPY=0.8)), meta=MEASURED, desk=dict(beneath=dict(records=[RECORD], followed=[])))
    assert subjects(got) == (["beneath"], "ran", None)
    row, = got["subjects"]
    assert (row["rule"], row["rights"], row["held"], row["bar"]) == ("beneath.v2/P1+B1", "private", True, "ordinary")
    assert [r["symbol"] for r in row["rows"]] == ["SPY", "RSP", "TLT"] and row["rows"][0] == dict(
        symbol="SPY", value=0.8, unit="%", baseline="2027-02-09 close", source="alpaca-iex",
        at=f"{DAY}T15:01:36+00:00")


@pytest.mark.parametrize("clock, meta, desk, state, why", [
    ("OPEN_30M", MEASURED, None, "ran", "no rule was met"),
    ("HOURLY_1100", MEASURED, None, "ran", None),
    ("PREMARKET", dict(beneath=dict(status="not_measured")), None, "ran", "nothing was measured at this hour"),
    ("OPEN_30M", dict(beneath=dict(status="unavailable", reason="KeyError")), None, "failed", "KeyError"),
    ("OPEN_30M", {}, None, "failed", "no measures were kept with the run"),
    ("OPEN_30M", MEASURED, dict(beneath_failed="KeyError"), "failed", "KeyError")])
def test_whether_the_rules_ran(rules_on, clock, meta, desk, state, why):
    assert subjects(made(whole(DAY, dict(SPY=0.8), clock), meta=meta, desk=desk)) == ([], state, why)


def test_an_opening_page_without_an_analysis_was_never_asked_and_claims_nothing(rules_on):
    refused = dict(basis="synthesis_rejected", scheduled_at=f"{DAY}T15:00:00+00:00", evidence_hash="x")
    assert subjects(made(whole(DAY, dict(SPY=0.8)), meta=MEASURED, data_only=refused)) == (
        [], "failed", "the rules are not asked on a page without an analysis")
    later = made(whole(DAY, dict(SPY=0.8), "HOURLY_1100"), meta=MEASURED, data_only=refused)
    assert subjects(later) == ([], "ran", None)


def test_rules_are_off_before_their_first_session(rules_on):
    assert subjects(made(whole("2027-02-09", dict(SPY=0.8)), meta=MEASURED)) == ([], "off", None)


def test_rules_are_off_with_their_switch():
    assert subjects(made(whole(DAY, dict(SPY=0.8)), meta=MEASURED)) == ([], "off", None)


@pytest.mark.parametrize("fault", ["the judge fails", "the kept file is damaged"])
def test_the_desk_names_a_fault_of_the_rules_and_draws_nothing(rules_on, tmp_path, monkeypatch, fault):
    stored = dict(session=DAY, checkpoint="OPEN_30M", measures={})
    monkeypatch.setattr(beneath, "read", lambda path: None if "file" in fault else stored)
    monkeypatch.setattr(beneath, "judge", lambda *a, **k: {}["records"])
    monkeypatch.setattr(experiments, "enabled", lambda name, *a: name == "beneath_records")
    view, = amon_replay.desk_views([dict(entry=dict(file="a.zip"), kwargs={}, packet={}, meta=MEASURED)], tmp_path)
    assert view == dict(beneath_failed="the measures kept with the run could not be read" if "file" in fault
                        else "KeyError")


def test_standouts_are_those_of_a_composed_page(experiment_flags, monkeypatch):
    seen = [dict(group="Rates", key="curve", text="2s10s +99 bp", detail="highest of 9 entries", when="x")]
    monkeypatch.setattr(session_facts, "standouts", lambda view: seen)
    assert made(whole(DAY, dict(SPY=0.8)))["standouts"] == []
    experiment_flags(brief_composition=True)
    assert made(whole(DAY, dict(SPY=0.8)))["standouts"] == [
        dict(key="Rates/curve", text="2s10s +99 bp", detail="highest of 9 entries")]


# --- the files --------------------------------------------------------------------------------------------------------

def test_the_facts_that_could_not_be_taken():
    row = dict(session="2026-11-27", checkpoint="CLOSE_1M", run_id="r", observed="2026-11-27T18:01:10+00:00")
    assert session_facts.untaken(row, "no facts were written") == dict(
        schema="session-facts/1", session="2026-11-27", previous="2026-11-25", opens="2026-11-27T14:30:00+00:00",
        closes="2026-11-27T18:00:00+00:00", edition="2026-11-27-CLOSE_1M", checkpoint="CLOSE_1M", run="r",
        known_at="2026-11-27T18:01:10+00:00", error="no facts were written",
        expected=["PREMARKET", "OPEN_1M", "OPEN_30M", "HOURLY_1100", "HOURLY_1200", "CLOSE_1M"])


def two():
    """Two editions of one day as three lists, newest first, as `amon_replay` holds them."""
    return zip(*(drawn(whole(DAY, dict(SPY=value), clock)) for clock, value in (("OPEN_30M", 0.8), ("OPEN_1M", 0.5))))


def test_one_bad_edition_costs_only_its_own_facts(tmp_path, monkeypatch):
    real = session_facts.facts

    def facts(packet, *rest):
        if packet["run"]["checkpoint"] == "OPEN_1M":
            raise ValueError("a bad row")
        return real(packet, *rest)
    monkeypatch.setattr(session_facts, "facts", facts)
    session_facts.write(*two(), tmp_path)
    bad = json.loads((tmp_path / f"{DAY}-OPEN_1M.json").read_text())
    assert bad["error"] == "ValueError: a bad row" and bad["run"] == f"{DAY}-OPEN_1M-2"
    assert "error" not in json.loads((tmp_path / f"{DAY}-OPEN_30M.json").read_text())


def test_an_edition_of_a_holiday_belongs_to_no_session_and_is_no_fault(tmp_path, capsys):
    editions, views, desks = two()
    editions[1]["packet"]["run"]["session"].update(date="2027-02-15", trading_day=False)  # Presidents' Day
    session_facts.write(editions, views, desks, tmp_path)
    assert [path.name for path in tmp_path.iterdir()] == [f"{DAY}-OPEN_30M.json"] and capsys.readouterr().out == ""


def test_a_figure_that_is_no_number_is_a_fault_and_leaves_no_half_file(tmp_path, monkeypatch):
    monkeypatch.setattr(session_facts, "facts", lambda *a: dict(value=float("nan")))
    session_facts.write(*two(), tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{DAY}-OPEN_1M.json", f"{DAY}-OPEN_30M.json"]
    assert json.loads((tmp_path / f"{DAY}-OPEN_1M.json").read_text())["error"].startswith("ValueError")


@pytest.fixture
def desk(tmp_path, monkeypatch):
    """`build(facts)`: every page of two editions, from invented archives; the private tree's own pages are left out."""
    monkeypatch.setattr(amon_replay, "write_sections", lambda output, holds: None)
    first, later = whole(DAY, dict(SPY=0.8, XLF=-0.3)), whole(DAY, dict(SPY=0.9, XLF=-0.4), "HOURLY_1100")
    folder = tmp_path / "inputs"
    folder.mkdir()
    accepted = dict(published=True, validation="PASS")
    record = interpretation_record(first, said(), CONTEXT, "0.1.0", digest(CONTEXT))
    write_archive(folder / "a.zip", first, dict(accepted, narrative_hash=digest(said()), context_hash=digest(CONTEXT)),
                  {"narrative.json": said(), "analyst_context.json": CONTEXT})
    write_archive(folder / "b.zip", later, dict(accepted, interpretation=dict(
        {key: record["origin"][key] for key in ("run_id", "checkpoint", "target_time")},
        content_hash=record["content_hash"])))
    listed = tmp_path / "list.json"
    listed.write_text(json.dumps([dict(file=path.name, source="invented", sha256=hashlib.sha256(
        path.read_bytes()).hexdigest()) for path in sorted(folder.iterdir())]))
    count = iter(range(9))

    def build(facts):
        site = tmp_path / f"site-{next(count)}"
        rows = amon_replay.build(folder, site, listed, facts=facts)
        return rows, {p.relative_to(site).as_posix(): p.read_bytes() for p in site.rglob("*") if p.is_file()}
    return build


def broken(fault, folder, monkeypatch):
    if fault == "a file stands where the folder should":
        (folder / "facts").write_text("in the way")
    elif fault == "the disk is full":
        def full(*a, **k):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(session_facts.os, "replace", full)
    elif fault == "a view cannot be read":
        monkeypatch.setattr(session_facts, "facts", lambda *a: {}["x"])
    else:
        monkeypatch.setattr(session_facts, "facts", lambda *a: {}["x"])
        monkeypatch.setattr(session_facts, "untaken", lambda *a: {}["x"])
    return folder / "facts"


FAULTS = ["a file stands where the folder should", "the disk is full", "a view cannot be read", "untaken raises too"]


@pytest.mark.parametrize("fault", FAULTS)
def test_a_fault_in_write_never_ends_the_replay(desk, tmp_path, monkeypatch, fault):
    plain = desk(None)
    folder = broken(fault, tmp_path, monkeypatch)
    assert session_facts.write(*two(), folder) is None
    assert desk(folder) == plain                             # every page, byte for byte
    assert not folder.is_dir() or not [p for p in folder.iterdir() if p.suffix != ".json"]


def test_the_replay_writes_one_file_an_edition_and_changes_no_page(desk, tmp_path):
    plain, (rows, pages) = desk(None), desk(tmp_path / "facts")
    assert (rows, pages) == plain and f"editions/{DAY}-open-30m/index.html" in pages
    held = {p.name: json.loads(p.read_text()) for p in (tmp_path / "facts").iterdir()}
    assert sorted(held) == [f"{DAY}-HOURLY_1100.json", f"{DAY}-OPEN_30M.json"]
    first, later = held[f"{DAY}-OPEN_30M.json"], held[f"{DAY}-HOURLY_1100.json"]
    assert first["read"]["headline"] == "Banks slip while the index holds" and later["read"] is None
    assert later["carries"] == first["run"] and later["prints"]["SPY"] == [0.9, f"{DAY}T16:02:00+00:00"]
    assert {row["run_id"]: row["observed"] for row in rows} == {f["run"]: f["known_at"] for f in held.values()}


def test_the_facts_are_drawn_from_the_native_view(desk, tmp_path, monkeypatch):
    """What stands out is found in parts of the view that only the native page has."""
    seen = []
    monkeypatch.setattr(session_facts, "write", lambda editions, views, desks, folder: seen.extend(views))
    desk(tmp_path / "facts")
    assert len(seen) == 2 and all(view["macro_view"] and "opening_comparison" in view for view in seen)


@pytest.mark.parametrize("fault", ["full", "closed", "gone"])
@pytest.mark.parametrize("where", ["one edition", "the folder"])
def test_a_standard_output_that_takes_nothing_ends_no_replay(tmp_path, monkeypatch, fault, where):
    """The fault was named through `print`, and that raised in its turn."""
    class Full(io.StringIO):
        def write(self, *a):
            raise OSError(28, "No space left on device")
    out = Full() if fault == "full" else io.StringIO()
    if fault == "closed":
        out.close()
    folder = broken("untaken raises too" if where == "one edition" else "a file stands where the folder should",
                    tmp_path, monkeypatch)
    editions = two()
    monkeypatch.setattr(sys, "stdout", None if fault == "gone" else out)
    assert session_facts.write(*editions, folder) is None


def test_without_the_folder_the_module_is_not_asked(desk, monkeypatch):
    monkeypatch.setattr(session_facts, "write", lambda *a: pytest.fail("asked"))
    desk(None)


def test_the_folder_must_be_outside_the_served_tree(desk, tmp_path):
    with pytest.raises(ValueError, match="outside the served"):
        desk(tmp_path / "site-0" / "facts")
