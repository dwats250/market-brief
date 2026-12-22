"""Beneath and beside the index (`market_brief.beneath`). Every price is invented; no vendor figure is committed."""
import importlib.util
import json
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import exchange_calendars as xcals
import pytest
from test_cadence import TUE, Day
from test_run_archive_v2 import deterministic

from market_brief import beneath, collect, experiments
from market_brief.evidence import digest

ROOT = Path(__file__).resolve().parents[1]
MEASURES = ("beneath_prices", "beneath_participation", "beneath_contribution", "beneath_markets", "beneath_records")
ALL = (*collect.ALPACA_UNIVERSE, *beneath.EXTRAS)
DAY = "2026-11-17"  # a Tuesday on which no fund here has a payout
AT = f"{DAY}T15:00:00+00:00"
REAL_LOAD = experiments.load
WIDE = {"RSP": 0.3, "IWM": 0.5, "TLT": 0.6, "IEF": 0.3, "HYG": 0.2, "LQD": 0.3, "USO": 2.0, "UUP": 0.3}


def switch(monkeypatch, *on):
    """The flag file with these switches on: `enabled` and `active` (recorded in a run's metadata) both read it."""
    real = REAL_LOAD()
    monkeypatch.setattr(experiments, "load", lambda path=None: {k: k in on or v for k, v in real.items()})


def sessions(through, count=70):
    days = xcals.get_calendar("XNYS").sessions_in_range("2026-01-01", through)
    return [d.date().isoformat() for d in days[-count:]]


def series(symbol, count):
    """Closes that swing by a fixed pattern of the symbol's own, so sizes are known and nothing is random."""
    close, out, step = 100.0 + 3 * len(symbol) + ord(symbol[0]), [], WIDE.get(symbol, 1.0) / 100
    for index in range(count):
        out.append(round(close, 4))
        close *= 1 + step * (1, -1, 0.5, -0.5)[(index + ord(symbol[-1])) % 4]
    return out


# --- 1. The request --------------------------------------------------------------------------------------------------

class Provider:
    """The price host as the collector sees it: answers for whatever symbols are asked, and remembers each request."""

    def __init__(self, now, moves=None, fail=(), broken=()):
        self.now, self.moves, self.asked = now, moves or {}, []
        self.fail, self.broken = fail, broken
        self.days = sessions(collect.prior_session_date(now))

    def __call__(self, path, params, deadline, key_id, secret_key):
        if path.endswith("/trades"):  # the close's own lookup of a last regular-session trade
            raise collect.SourceError("Alpaca HTTP 404")
        asked = params["symbols"].split(",")
        self.asked.append((path.rsplit("/", 1)[-1], dict(params)))
        kind, wide = self.asked[-1][0], "RSP" in asked
        if wide and kind in self.fail:
            raise collect.SourceError("Alpaca HTTP 400")
        if wide and kind in self.broken:
            return self.broken[kind]
        closes = {s: series(s, len(self.days)) for s in sorted(asked)}
        if kind == "bars":
            return dict(bars={s: [dict(t=f"{d}T05:00:00Z", c=c, o=c, h=c, l=c) for d, c in zip(self.days, row)]
                              for s, row in closes.items()}, next_page_token=None)
        at = (self.now - timedelta(seconds=5)).isoformat().replace("+00:00", "Z")
        return {s: dict(latestTrade=dict(t=at, p=round(row[-1] * (1 + self.moves.get(s, 0.4) / 100), 4)),
                        prevDailyBar=dict(t=f"{self.days[-1]}T05:00:00Z", c=row[-1])) for s, row in closes.items()}


class Frozen(datetime):
    moment = datetime(2026, 11, 17, 15, 0, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.moment.astimezone(tz) if tz else cls.moment


def collected(monkeypatch, on, **kwargs):
    monkeypatch.setattr(collect, "datetime", Frozen)
    provider = Provider(Frozen.moment, **kwargs)
    monkeypatch.setattr(collect, "_alpaca_request", provider)
    with monkeypatch.context() as inner:
        switch(inner, *(("beneath_prices",) if on else ()))
        result = collect.alpaca_collect(Frozen.moment, key_id="id", secret_key="secret")
    return result, provider.asked, dict(beneath.HELD)


def test_off_the_requests_are_the_ones_sent_today_and_nothing_is_held(monkeypatch):
    result, asked, held = collected(monkeypatch, on=False)
    assert [kind for kind, _ in asked] == ["bars", "snapshots"] and held == {}
    assert list(asked[0][1].items()) == [
        ("symbols", ",".join(collect.ALPACA_UNIVERSE)), ("timeframe", "1Day"), ("start", "2026-07-20"),
        ("end", DAY), ("limit", 10000), ("adjustment", "split"), ("feed", "iex"), ("sort", "asc")]
    assert list(asked[1][1].items()) == [("symbols", ",".join(collect.ALPACA_UNIVERSE)), ("feed", "iex")]
    assert len(result["observations"]) == len(collect.ALPACA_UNIVERSE)


def test_on_the_same_two_requests_carry_the_extras_and_the_page_gets_the_same_answer(monkeypatch):
    plain, _, _ = collected(monkeypatch, on=False)
    result, asked, held = collected(monkeypatch, on=True)
    assert [params["symbols"] for _, params in asked] == [",".join(ALL)] * 2
    assert result == plain and json.dumps(result) == json.dumps(plain)  # the same rows in the same order
    assert set(held["bars"]) == set(held["snapshots"]) == set(beneath.EXTRAS)


@pytest.mark.parametrize("fault", [
    dict(fail=("bars",)), dict(fail=("snapshots",)), dict(fail=("bars", "snapshots")),
    dict(broken={"bars": []}), dict(broken={"bars": {"bars": None}}), dict(broken={"snapshots": None}),
    dict(broken={"bars": {"bars": {"SPY": []}, "next_page_token": "more"}})])
def test_a_wider_request_that_fails_costs_the_page_nothing(monkeypatch, fault):
    plain, _, _ = collected(monkeypatch, on=False)
    result, asked, held = collected(monkeypatch, on=True, **fault)
    assert result == plain and held == {}
    last = {kind: params["symbols"] for kind, params in asked}
    for kind in (*fault.get("fail", ()), *fault.get("broken", ()), "snapshots"):
        assert last[kind] == ",".join(collect.ALPACA_UNIVERSE)
    # A refused history is not followed by a second wide request.
    assert len(asked) == 3


def test_an_odd_extra_row_never_reaches_the_page(monkeypatch):
    real = Provider.__call__

    def odd(self, path, params, *rest):
        answer = real(self, path, params, *rest)
        if path.endswith("snapshots") and "RSP" in answer:
            answer["RSP"], answer["TLT"] = None, dict(latestTrade="x")
        return answer
    plain, _, _ = collected(monkeypatch, on=False)
    monkeypatch.setattr(Provider, "__call__", odd)
    result, _, _ = collected(monkeypatch, on=True)
    assert result == plain
    switch(monkeypatch, *MEASURES)
    found = beneath.resolve(packet(result), "OPEN_30M")
    assert found["status"] == "unavailable"  # a quiet state, not an exception


def test_a_held_answer_never_outlives_its_run(monkeypatch):
    collected(monkeypatch, on=True)
    assert beneath.HELD
    collected(monkeypatch, on=False)
    assert not beneath.HELD


# --- 2. Through the real run: the analyst, the page and every record -------------------------------------------------

def tree(root):
    out = {}
    for path in sorted(p for p in Path(root).rglob("*") if p.is_file()):
        data = path.read_bytes()
        if path.name == "metadata.json":
            meta = json.loads(data)
            assert ("experiments" in meta) == ("beneath" in meta)  # the switches a run had are named in its metadata
            for key in ("beneath", "experiments"):
                meta.pop(key, None)
            data = json.dumps(meta).encode()
        out[path.relative_to(root).as_posix()] = data
    return out


def run_day(root, monkeypatch, on, moves=None):
    deterministic(monkeypatch)
    monkeypatch.setenv("APCA_API_KEY_ID", "id")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "secret")
    monkeypatch.setattr("market_brief.glance.alpaca_snapshots", lambda codes: None)
    monkeypatch.setattr("market_brief.glance.resolve", lambda *args, **kwargs: None)
    if on:
        switch(monkeypatch, *MEASURES)
    day = Day(monkeypatch, root)

    monkeypatch.setattr(collect, "datetime", Frozen)

    def prices(raw, now):
        monkeypatch.setattr(Frozen, "moment", now)
        monkeypatch.setattr(collect, "_alpaca_request", Provider(now, moves))
        answer = collect.alpaca_collect(now)
        raw["observations"] = [r for r in raw["observations"] if r.get("frequency") != "intraday"]
        raw["observations"] += answer["observations"]
        raw["sources"] += answer["sources"]
        fixture = {row["symbol"] for row in raw["history"]}  # the stand-in analyst cites the fixture's own series
        raw["history"] += [row for row in answer["history"] if row["symbol"] not in fixture]
    for now, checkpoint in (("13:01:00", "PREMARKET"), ("14:01:00", "OPEN_30M"), ("15:01:00", "HOURLY_1100")):
        assert day.run(f"{TUE}T{now}+00:00", checkpoint, collect=prices) == 0
    return day


def test_every_file_of_a_day_is_byte_identical_but_for_the_new_one(tmp_path):
    """Evidence, the analyst's context, its answer, the page, continuity and the receipts' inputs."""
    trees = {}
    for on in (False, True):
        with pytest.MonkeyPatch.context() as mp:
            day = run_day(tmp_path / str(on), mp, on, dict(SPY=-0.8, RSP=0.6, TLT=0.2))
            trees[on] = tree(tmp_path / str(on))
            folder = day.folder("OPEN_30M")
            if on:
                stored = json.loads((folder / beneath.FILE).read_text())
                assert day.metadata("OPEN_30M")["beneath"]["sha256"] == digest(stored)
                assert stored["judged"]["fired"][0] == "P1"
                later = json.loads((day.folder("HOURLY_1100") / beneath.FILE).read_text())
                assert "judged" not in later and later["status"] == "measured"
                before = json.loads((day.folder("PREMARKET") / beneath.FILE).read_text())
                assert before["status"] == "not_measured"
            else:
                assert "beneath" not in day.metadata("OPEN_30M") and not (folder / beneath.FILE).exists()
    added = set(trees[True]) - set(trees[False])
    assert added and all(name.endswith("/" + beneath.FILE) for name in added)
    assert {k: v for k, v in trees[True].items() if k not in added} == trees[False]
    text = next(v for k, v in trees[True].items() if "open_30m" in k and k.endswith("analyst_context.json")).decode()
    for word in ("RSP", "TLT", "AVGO", "TSLA", "beneath"):
        assert word not in text


@pytest.mark.parametrize("broken", ["measure", "judge", "_held_rows", "load"])
def test_a_defect_in_the_measures_costs_no_edition(tmp_path, monkeypatch, broken):
    def boom(*args, **kwargs):
        raise RuntimeError("defect")
    monkeypatch.setattr(beneath, broken, boom)
    day = run_day(tmp_path, monkeypatch, True)
    assert day.metadata("OPEN_30M")["validation"] == "PASS"
    assert day.metadata("OPEN_30M")["beneath"]["status"] == "unavailable"


def test_a_file_that_cannot_be_written_costs_no_edition(tmp_path):
    metadata = {}
    beneath.write(tmp_path / "absent", metadata, dict(status="measured"))
    assert metadata["beneath"]["status"] == "unavailable"
    beneath.write(tmp_path, metadata, dict(status="measured", value=float("nan")))
    assert metadata["beneath"] == dict(status="unavailable", reason="ValueError")


# --- 3. The measures -------------------------------------------------------------------------------------------------

def history(symbol, day=DAY, table=None):
    days = [d for d in sessions(day, 71) if d < day]
    return beneath.moves(symbol, days, series(symbol, len(days)), table or beneath.load())


def packet(result=None, day=DAY, events=()):
    before = collect.prior_session_date(datetime.fromisoformat(f"{day}T15:00:00+00:00"))
    return dict(run=dict(target_time=f"{day}T15:00:00+00:00",
                         session=dict(date=day, trading_day=True, previous_session=before,
                                      close=f"{day}T21:00:00+00:00")),
                observations=(result or {}).get("observations", []), history=(result or {}).get("history", []),
                events=list(events), context_items=[])


def found(moves, day=DAY, curve=None, release=None, weights=None, monkeypatch=None):
    prints = {s: (moves.get(s, 0.1), f"{day}T15:00:00+00:00") for s in beneath.NAMES}
    closes = {s: series(s, 70)[-1] for s in beneath.NAMES}
    return dict(beneath.measure(prints, {s: history(s, day) for s in beneath.NAMES}, day, closes=closes, dated=curve,
                                came_out=release, weights=weights or plain_weights(closes)),
                previous_session=[d for d in sessions(day) if d < day][-1])


def plain_weights(closes, as_of="2026-09-30", weight=4.0):
    return dict(schema=beneath.WEIGHTS_SCHEMA, as_of=as_of, max_age_days=190, source=dict(document="a filing"),
                companies={s: dict(weight_pct=weight, per_1000_units=weight / 100 * closes["SPY"] / closes[s] * 1000)
                           for s in ("NVDA", "AAPL", "MSFT", "AMZN", "GOOG", "META", "AVGO", "TSLA", "MU", "AMD")})


@pytest.fixture
def on(monkeypatch):
    switch(monkeypatch, *MEASURES)


def test_a_move_is_sized_against_its_own_last_twenty(on):
    row = found(dict(TLT=1.2))["rows"]["TLT"]
    last = [history("TLT")[d] for d in sorted(history("TLT"))][-20:]
    assert row["size"] == round(1.2 / beneath.deviation(last), 2) and row["larger_than"] == 20 and row["of"] == 20


def test_the_payout_guard():
    table = beneath.load()
    for symbol, day, quiet in (("TLT", "2026-12-01", True), ("TLT", "2026-12-30", True), ("TLT", "2027-01-04", False),
                               ("TLT", "2028-07-03", True), ("RSP", "2026-12-21", True), ("RSP", "2026-12-22", False),
                               ("RSP", "2027-03-22", True), ("RSP", "2027-02-10", False), ("UUP", "2026-12-23", True),
                               ("USO", "2026-12-23", False), ("SPY", "2026-12-18", True), ("SPY", "2027-03-19", True),
                               ("NVDA", "2026-12-02", False)):
        assert bool(beneath.payout(symbol, day, table)) is quiet, (symbol, day)
    assert beneath.payout("TLT", DAY, dict(payouts={}))  # no table, no reading


def test_on_a_payout_day_a_fund_says_nothing_and_that_day_leaves_its_history(on):
    day = "2026-12-01"
    result = found(dict(SPY=-0.8, RSP=0.6, TLT=-3.0), day)
    assert result["rows"]["TLT"]["change_pct"] is None and "payout" in result["rows"]["TLT"]["silent"]
    assert beneath.judge(result)["fired"] == ["P1"]
    assert "2026-11-02" not in history("TLT", day) and "2026-11-03" in history("TLT", day)
    assert "2026-09-21" not in history("RSP", "2026-10-07")


@pytest.mark.parametrize("change", [None, float("nan"), True, "1"])
def test_no_current_print_is_silence(on, change):
    result = found(dict(RSP=change))
    assert result["rows"]["RSP"]["silent"] and result["participation"]["silent"]
    assert beneath.judge(result)["records"] == []


def test_a_short_history_is_silence(on):
    row = beneath.instrument("TLT", 3.0, AT, dict(list(history("TLT").items())[:19]), DAY, beneath.load())
    assert row["silent"] == "only 19 completed moves held, 20 needed"


def test_prints_minutes_apart_are_not_compared(on):
    rows = found({})["rows"]
    rows["RSP"]["at"] = f"{DAY}T14:54:59+00:00"
    histories = {s: history(s) for s in ("SPY", "RSP")}
    assert "five minutes" in beneath.participation(rows, histories, DAY)["silent"]


def test_contribution_is_weight_times_move_and_marked(on):
    pulls = found(dict(SPY=-0.5, NVDA=-3.0, TSLA=-5.0, AAPL=2.0))["contribution"]
    points = {c["symbol"]: c["points"] for c in pulls["companies"]}
    assert (points["NVDA"], points["TSLA"], points["AAPL"]) == (-0.12, -0.2, 0.08)
    assert pulls["basis"] == "estimated" and pulls["weights_as_of"] == "2026-09-30" and pulls["coverage_pct"] == 40.0
    assert pulls["together"] == -0.21 and pulls["everything_else"] == -0.29
    assert pulls["leading"] == dict(symbols=["TSLA", "NVDA"], points=-0.32)


def test_contribution_refuses_old_weights_and_a_split(on):
    closes = {s: series(s, 70)[-1] for s in beneath.NAMES}
    for as_of in ("2026-05-01", "2026-12-01"):  # 200 days old; dated after the session
        pulls = found({}, weights=plain_weights(closes, as_of))["contribution"]
        assert "days old" in pulls["silent"] and "companies" not in pulls
    split = plain_weights(closes)
    split["companies"]["NVDA"]["per_1000_units"] /= 10
    pulls = found({}, weights=split)["contribution"]
    assert "split" in pulls["absent"]["NVDA"] and pulls["coverage_pct"] == 36.0
    assert found({s: None for s in ("NVDA", "AAPL", "MSFT", "AMZN", "GOOG", "META")})["contribution"]["silent"]
    assert beneath.contribution({}, {}, DAY, None)["silent"]


def test_each_measure_has_its_own_switch(monkeypatch):
    names = dict(beneath_participation="participation", beneath_contribution="contribution", beneath_markets="markets")
    for name, key in names.items():
        with monkeypatch.context() as inner:
            switch(inner, "beneath_prices", name)
            assert set(names.values()) & set(found({})) == {key}
    for name in MEASURES:
        assert name in experiments.FLAGS and not experiments.enabled(name)
    assert beneath.resolve(packet(), "OPEN_30M") is None


# --- 4. The rules ----------------------------------------------------------------------------------------------------

UP5 = dict(tenor="30-year", date="2026-11-16", change_bp=5, level_pct=5.0)


@pytest.mark.parametrize("moves,curve,fires", [
    (dict(SPY=-0.60, RSP=0.60), None, ["P1"]),
    (dict(SPY=0.60, RSP=-0.60), None, ["P1"]),
    (dict(SPY=-0.60, RSP=-0.05), None, []),               # the same side, however small
    (dict(SPY=-0.24, RSP=0.45), None, []),                # the index did not move enough
    (dict(SPY=0.10, RSP=1.50), None, []),                 # P2 was left out after its replay
    (dict(TSLA=-9.0), None, ["M"]),
    (dict(NVDA=-9.0), None, []),                          # the page prints Nvidia already
    (dict(TLT=1.30), None, ["B1"]),
    (dict(TLT=0.60), UP5, ["B2"]),
    (dict(TLT=-0.60), UP5, []),                           # it goes on, it does not undo
    (dict(TLT=0.60), dict(UP5, change_bp=2), []),
    (dict(USO=-6.0), None, ["O"]),
    (dict(HYG=-5.0, LQD=-5.0, IEF=-5.0, UUP=5.0, GLD=9.0, IWM=-9.0), None, [])])  # measured, never a reason
def test_what_fires(on, moves, curve, fires):
    assert beneath.judge(found(moves, curve=curve))["fired"] == fires


def test_a_small_pull_or_no_estimate_withholds_a_company(on, monkeypatch):
    closes = {s: series(s, 70)[-1] for s in beneath.NAMES}
    assert beneath.judge(found(dict(TSLA=-9.0), weights=plain_weights(closes, weight=1.0)))["fired"] == []
    switch(monkeypatch, "beneath_prices", "beneath_markets")
    assert beneath.judge(found(dict(TSLA=-9.0)))["fired"] == []


def kept(median, **more):
    return dict(dict(status="measured", session=DAY, previous_session="2026-11-16", adv_pct=60.0, median_pct=median,
                     n=498, of=503, captured_at=AT), **more)


def test_the_count_of_stocks_can_only_hold_a_record_back(on):
    result = found(dict(SPY=-0.6, RSP=0.6))
    agreed = beneath.judge(result, kept(0.3))
    assert agreed["records"][0]["count"]["up_pct"] == 60.0
    assert beneath.judge(result, kept(-0.3))["withheld"] == {"P1": "the count of about 500 stocks says otherwise"}
    for other in (None, {}, kept(-0.3, session="2026-11-16"), kept(-0.3, previous_session="2026-11-13"),
                  kept(-0.3, status="absent")):
        assert beneath.judge(result, other)["fired"] == ["P1"]
        assert beneath.judge(result, other)["records"][0]["count"] is None


def test_connected_developments_are_one_record_and_independent_ones_two(on):
    both = beneath.judge(found(dict(SPY=-0.6, RSP=0.6, TLT=1.5)))["records"]
    assert [r["links"]["contains"] for r in both] == [["beneath", "bonds"]]
    assert both[0]["sentence"] == "The index fell while its average company and a long-Treasury fund both rose."
    apart = beneath.judge(found(dict(SPY=-0.6, RSP=0.6, TLT=-1.5)))["records"]
    assert [r["key"] for r in apart] == ["beneath", "bonds"]
    result = found(dict(SPY=-0.6, RSP=0.6, USO=-7.0))
    result["links"] = {"RSP+USO": -0.6}
    assert len(beneath.judge(result)["records"]) == 1
    result["links"] = {"RSP+USO": 0.6}  # they usually go together and today they did not
    assert len(beneath.judge(result)["records"]) == 2
    came = dict(title="Consumer Price Index", name="consumer price report", at=f"{DAY}T13:30:00+00:00")
    one, = beneath.judge(found(dict(SPY=-0.6, RSP=0.6, TLT=-1.5), release=came))["records"]
    assert one["links"]["why"] == ["the same morning as the consumer price report"] and one["links"]["release_id"]


def test_a_release_counts_only_since_the_last_close():
    row = dict(title="Consumer Price Index", published_at=f"{DAY}T13:30:00+00:00")
    assert beneath.release(packet(events=[row]))["name"] == "consumer price report"
    for at in ("2026-11-16T20:59:00+00:00", f"{DAY}T15:00:01+00:00", None):
        assert beneath.release(packet(events=[dict(row, published_at=at)])) is None
    assert beneath.release(packet(events=[dict(row, title="Real Earnings")])) is None


# --- 5. The records --------------------------------------------------------------------------------------------------

EVERYTHING = [dict(SPY=-0.6, RSP=0.6), dict(SPY=0.6, RSP=-0.5), dict(TSLA=-9.0, NVDA=-5.0, AMD=-3.0, MU=-2, SPY=-0.4),
              dict(SPY=-0.6, RSP=0.6, TLT=1.5, USO=-7.0, TSLA=12.34, AMD=-12.34), dict(TLT=0.6), dict(TLT=-1.5),
              dict(USO=6.0), dict(TLT=-1.5, USO=6.0)]
WORDS = re.compile(r"spreading|contagion|risk.o(ff|n)|rotat|because|due to|crowd|squeeze|attribut|breadth", re.I)


@pytest.mark.parametrize("moves", EVERYTHING)
def test_the_words_fit_the_page_and_claim_nothing_unmeasured(on, moves):
    records = beneath.judge(found(moves, curve=dict(UP5, change_bp=30)))["records"]
    assert records
    for r in records:
        assert len(r["title"]) <= 45 and len(r["sentence"]) <= 150 and len(r["limit"]) <= 120 and r["figure"]["alt"]
        for text in (r["title"], r["sentence"], r["limit"], *(p["sentence"] + p["limit"] for p in r["parts"])):
            assert not WORDS.search(text)
        for part in r["parts"]:
            assert len(part["sentence"]) <= 150 and len(part["limit"]) <= 120
            if part["key"] == "bonds":
                assert "fund" in part["sentence"] and "not a yield" in part["limit"]
        # An estimate and a measurement never stand in one figure.
        assert {row["basis"] for row in r["figure"]["rows"]} == {"measured"}
        assert {row["horizon"] for row in r["figure"]["rows"]} == {"today"} and r["as_of"]
        if r["estimate"]:
            assert {row["basis"] for row in r["estimate"]["rows"]} == {"estimated"}
            assert r["estimate"]["label"] == "Our estimate" and "Sep 30" in r["estimate"]["note"]
            assert "40% of the index" in r["estimate"]["note"]
        assert r["history_line"].startswith("Seen on ") and " of 49 mornings, Oct 7 to Dec 22; " in r["history_line"]


def test_the_estimate_says_when_a_few_companies_outran_the_index(on):
    record, = beneath.judge(found(dict(SPY=-0.3, RSP=0.6, NVDA=-5.0, AMD=-4.0, MU=-3.0)))["records"]
    assert record["estimate"]["sentence"].startswith("Three large companies account for more than the whole fall")
    assert [row["label"] for row in record["estimate"]["rows"]] == ["Nvidia", "AMD", "Micron"]


def test_a_later_edition_follows_and_never_rewrites(on):
    record, = beneath.judge(found(dict(SPY=-0.6, RSP=0.6)))["records"]
    before = json.dumps(record)
    for moves, state in ((dict(SPY=-0.9, RSP=0.4), "holds"), (dict(SPY=0.3, RSP=0.9), "faded"),
                         (dict(SPY=-1.2, RSP=-0.7), "reversed"), (dict(SPY=-0.2, RSP=0.02), "holds")):
        now = beneath.follow(record, found(moves))
        assert now["state"] == state and [r["now"] for r in now["rows"]] == [moves["SPY"], moves["RSP"]]
    assert beneath.follow(record, found(dict(RSP=None))) is None and json.dumps(record) == before


# --- 6. The archive and the desk -------------------------------------------------------------------------------------

def archived(path, stored, sha=None):
    with zipfile.ZipFile(path, "w") as out:
        out.writestr("run-1/metadata.json", json.dumps(dict(beneath=dict(sha256=sha or digest(stored)))))
        out.writestr("run-1/beneath.json", json.dumps(stored))
    return path


def test_the_desk_reads_only_the_run_s_own_file_from_the_start_date(on, monkeypatch, tmp_path):
    head = dict(schema=beneath.SCHEMA, rule=beneath.RULE, status="measured", session=DAY, target_time=AT)
    opening = dict(head, checkpoint="OPEN_30M", measures=found(dict(SPY=-0.6, RSP=0.6)))
    later = dict(head, checkpoint="CLOSE_1M", measures=found(dict(SPY=-0.9, RSP=0.4)))
    first = beneath.read(archived(tmp_path / "a.zip", opening))
    assert first == json.loads(json.dumps(opening))
    assert beneath.read(archived(tmp_path / "b.zip", opening, "0" * 64)) is None
    assert beneath.read(tmp_path / "absent.zip") is None
    assert beneath.desk(first) is None  # no start date
    monkeypatch.setattr(experiments, "section",
                        lambda name, path=None: dict(from_session=DAY) if name == "beneath" else {})
    assert [r["key"] for r in beneath.desk(first)["records"]] == ["beneath"]
    assert beneath.desk(first)["records"][0]["source"]["rights"] == "private"
    assert beneath.desk(later) is None
    assert beneath.desk(later, first)["followed"][0]["now"]["state"] == "holds"
    assert beneath.desk(later, dict(first, session="2026-11-16")) is None
    monkeypatch.setattr(experiments, "section", lambda name: dict(from_session="2026-11-18"))
    assert beneath.desk(first) is None


def test_the_stored_file_holds_no_price(on, monkeypatch):
    result, _, _ = collected(monkeypatch, on=True, moves=dict(SPY=-0.6, RSP=0.6))
    text = json.dumps(beneath.resolve(packet(result), "OPEN_30M"))
    assert "P1" in text and not re.search(r'"(close|closes|price|px|per_1000_units)"', text)
    for symbol in ALL:
        assert f"{series(symbol, 70)[-1]}" not in text


def test_at_the_close_an_after_hours_trade_is_not_the_close(on, monkeypatch):
    monkeypatch.setattr(Frozen, "moment", datetime(2026, 11, 17, 21, 1, tzinfo=timezone.utc))
    result, _, _ = collected(monkeypatch, on=True)
    late = packet(result)
    late["run"]["target_time"] = "2026-11-17T21:01:05+00:00"
    stored = beneath.resolve(late, "CLOSE_1M")
    assert stored["status"] == "measured" and stored["measures"]["rows"]["RSP"]["silent"] == "no current print"


def test_the_desk_hands_each_page_its_own_records(on, monkeypatch, tmp_path):
    from market_brief.amon_replay import desk_views
    monkeypatch.setattr(experiments, "section",
                        lambda name, path=None: dict(from_session=DAY) if name == "beneath" else {})
    head = dict(schema=beneath.SCHEMA, rule=beneath.RULE, status="measured", session=DAY, target_time=AT,
                replay=beneath.load()["history"])
    archived(tmp_path / "open.zip", dict(head, checkpoint="OPEN_30M", measures=found(dict(SPY=-0.6, RSP=0.6))))
    archived(tmp_path / "late.zip", dict(head, checkpoint="CLOSE_1M", measures=found(dict(SPY=-0.9, RSP=-0.7))))
    archived(tmp_path / "other.zip", {})
    editions = [dict(entry=dict(file=f), kwargs={}, packet={}) for f in ("late.zip", "open.zip", "other.zip")]
    (tmp_path / f"{DAY}.json").write_text(json.dumps(kept(0.3)))
    late, first, other = desk_views(editions, tmp_path, None, tmp_path)
    assert first["beneath"]["records"][0]["count"]["median_pct"] == 0.3 and first["beneath"]["followed"] == []
    assert "of 49 mornings" in first["beneath"]["records"][0]["history_line"]
    assert late["beneath"]["followed"][0]["now"]["state"] == "reversed" and other is None
    (tmp_path / f"{DAY}.json").write_text(json.dumps(kept(-0.3)))
    assert desk_views(editions, tmp_path, None, tmp_path) == [None] * 3  # the count contradicts it
    with monkeypatch.context() as inner:
        switch(inner)
        assert desk_views(editions, tmp_path) == [None] * 3


# --- 7. The files and the tool ---------------------------------------------------------------------------------------

def test_the_committed_files():
    table, weights = beneath.load(), beneath.load_weights()
    assert set(table["payouts"]) == set(beneath.FUNDS)
    assert set(table["history"]["rules"]) == {"P1", "P2", "M", "B1", "B2", "O"}
    for row in table["history"]["rules"].values():
        assert row["fired"] == row["held"] + row["faded"] + row["reversed"]
    for fund in table["payouts"].values():
        assert all(date.fromisoformat(d) for d in fund.get("dates", {}))
        assert fund.get("source") is None or fund["source"] in table["sources"]
    assert set(weights["companies"]) | set(beneath.EXTRAS) | set(collect.ALPACA_UNIVERSE) >= set(beneath.NAMES)
    assert 35 < sum(row["weight_pct"] for row in weights["companies"].values()) < 45
    assert json.loads(experiments.CONFIG.read_text())["beneath"] == dict(from_session=None, rights="private")


def test_the_weight_tool(tmp_path):
    spec = importlib.util.spec_from_file_location("index_weights", ROOT / "tools/index_weights.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    isins = [i for group in tool.COMPANIES.values() for i in group]
    rows = "".join(f'<invstOrSec><identifiers><isin value="{i}"/></identifiers><balance>2000</balance><pctVal>1.5'
                   "</pctVal></invstOrSec>" for i in isins)

    def filing(cik="0000884394", rows=rows):
        return (f'<edgarSubmission xmlns="{tool.NS["n"]}"><formData><genInfo><regCik>{cik}</regCik><repPdDate>'
                f"2026-09-30</repPdDate></genInfo><fundInfo><netAssets>1000000</netAssets></fundInfo><invstOrSecs>{rows}"
                "</invstOrSecs></formData></edgarSubmission>").encode()
    table = tool.build(filing(), 100.0, "2026-11-25", "0001-26-1")
    assert table["companies"]["NVDA"] == dict(per_1000_units=200.0, weight_pct=1.5)
    assert table["companies"]["GOOG"] == dict(per_1000_units=400.0, weight_pct=3.0)
    out = tmp_path / "w.json"
    out.write_text(json.dumps(table))
    assert beneath.load_weights(out) == table
    for bad in (filing(cik="0000000001"), filing(rows=rows.replace(isins[0], "US0000000000"))):
        with pytest.raises(ValueError):
            tool.build(bad, 100.0, "2026-11-25", "0001-26-1")
    out.write_text("{}")
    assert beneath.load_weights(out) is None and beneath.load(out) == dict(payouts={}, history={})
