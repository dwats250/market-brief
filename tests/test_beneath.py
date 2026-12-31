"""Beneath and beside the index (`market_brief.beneath`). Every price is invented; no vendor figure is committed."""
import importlib.util
import json
import re
import time
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import exchange_calendars as xcals
import pytest
from test_cadence import TUE, Day
from test_run_archive_v2 import deterministic

from market_brief import beneath, collect, experiments, glance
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

    def __init__(self, now, moves=None, fail=(), broken=(), edit=None, count=70, trades=None):
        self.now, self.moves, self.asked = now, moves or {}, []
        self.fail, self.broken, self.edit, self.trades = fail, broken, edit, trades
        self.days, self.looked = sessions(collect.prior_session_date(now), count), []

    def __call__(self, path, params, deadline, key_id, secret_key):
        if path.endswith("/trades"):  # the close's own lookup of a last regular-session trade
            symbol = path.split("/")[3]
            self.looked.append((symbol, deadline))
            if self.trades is None:
                raise collect.SourceError("Alpaca HTTP 404")
            return dict(symbol=symbol, trades=[dict(t=self.trades, p=series(symbol, len(self.days))[-1] * 1.01)])
        answer = self.answer(path, params)
        if self.edit and "RSP" in params["symbols"]:
            self.edit(path.rsplit("/", 1)[-1], answer)
        return answer

    def answer(self, path, params):
        asked = params["symbols"].split(",")
        self.asked.append((path.rsplit("/", 1)[-1], dict(params)))
        kind, wide = self.asked[-1][0], "RSP" in asked
        if wide and kind in self.fail:
            raise collect.SourceError("Alpaca HTTP 400")
        if wide and kind in self.broken:
            return self.broken[kind]
        closes = {s: series(s, len(self.days)) for s in sorted(asked)}
        if kind == "bars":
            return dict(bars={s: [dict(t=f"{d}T05:00:00Z", c=c, o=c, h=c, l=c) for d, c in zip(self.days, row)
                                  if d >= params["start"]]
                              for s, row in closes.items()}, next_page_token=None)
        at = (self.now - timedelta(seconds=5)).isoformat().replace("+00:00", "Z")
        return {s: dict(latestTrade=dict(t=at, p=round(row[-1] * (1 + self.moves.get(s, 0.4) / 100), 4)),
                        prevDailyBar=dict(t=f"{self.days[-1]}T05:00:00Z", c=row[-1])) for s, row in closes.items()}


class Frozen(datetime):
    moment = datetime(2026, 11, 17, 15, 0, tzinfo=timezone.utc)

    @classmethod
    def now(cls, tz=None):
        return cls.moment.astimezone(tz) if tz else cls.moment


def collected(monkeypatch, on, switches=("beneath_prices",), **kwargs):
    monkeypatch.setattr(collect, "datetime", Frozen)
    provider = Provider(Frozen.moment, **kwargs)
    monkeypatch.setattr(collect, "_alpaca_request", provider)
    with monkeypatch.context() as inner:
        switch(inner, *(switches if on else ()))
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
    assert set(held["bars"]) == set(held["snapshots"]) == set(ALL) and held["extra"] == beneath.EXTRAS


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


@pytest.mark.parametrize("kind,edit", [
    ("snapshots", lambda rows: rows.clear()), ("bars", lambda rows: rows.clear()),
    ("snapshots", lambda rows: rows.pop("SPY")), ("snapshots", lambda rows: rows.update(GLD=None)),
    ("bars", lambda rows: rows.pop("XLK")), ("bars", lambda rows: rows.update(NVDA=[]))])
def test_a_wider_answer_without_a_page_symbol_is_asked_again_without_the_extras(monkeypatch, kind, edit):
    """The provider answers normally and leaves out what the page needs: the page must not lose its prices."""
    plain, _, _ = collected(monkeypatch, on=False)
    result, asked, held = collected(monkeypatch, on=True, edit=lambda which, answer: which == kind and edit(
        answer["bars"] if kind == "bars" else answer))
    assert len(plain["observations"]) == len(collect.ALPACA_UNIVERSE) and result == plain and held == {}
    assert [params["symbols"] for which, params in asked if which == kind][-1] == ",".join(collect.ALPACA_UNIVERSE)


@pytest.mark.parametrize("kind,symbol,row", [
    ("snapshots", "UUP", None), ("snapshots", "TLT", dict(latestTrade="x")), ("snapshots", "UUP", []),
    ("snapshots", "IWM", dict(latestTrade=dict(t="soon", p=1.0))), ("bars", "UUP", None), ("bars", "USO", "x"),
    ("bars", "HYG", [dict(t="x", c=1.0)])])
def test_one_damaged_extra_row_silences_that_symbol_and_no_other(monkeypatch, kind, symbol, row):
    plain, _, _ = collected(monkeypatch, on=False, moves=dict(SPY=-0.6, RSP=0.6))
    result, _, _ = collected(monkeypatch, on=True, moves=dict(SPY=-0.6, RSP=0.6), edit=lambda which, answer: (
        which == kind and (answer["bars"] if kind == "bars" else answer).update({symbol: row})))
    assert result == plain
    switch(monkeypatch, *MEASURES)
    stored = beneath.resolve(packet(result), "OPEN_30M")
    assert stored["status"] == "measured" and stored["judged"]["fired"] == ["P1"]
    assert {s for s in beneath.EXTRAS if stored["measures"]["rows"][s].get("silent")} == {symbol}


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
            named = meta.pop("experiments", [])  # the switches a run had are named in its metadata
            assert any(flag in MEASURES for flag in named) == ("beneath" in meta)
            meta.pop("beneath", None)
            meta["experiments"] = [flag for flag in named if flag not in MEASURES]  # the rest stays compared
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


def found(moves, day=DAY, curve=None, release=None, weights=None, at=None):
    prints = {s: (moves.get(s, 0.1), f"{day}T15:00:00+00:00") for s in beneath.NAMES}
    closes = {s: series(s, 70)[-1] for s in beneath.NAMES}
    prints.update(at or {})
    held = {s: ("2026-09-30", close) for s, close in closes.items()}  # nothing has moved since the filing
    return dict(beneath.measure(prints, {s: history(s, day) for s in beneath.NAMES}, day, closes=closes, dated=curve,
                                came_out=release, weights=weights or plain_weights(closes), filed=held),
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
                               ("RSP", "2027-03-22", True), ("RSP", "2027-02-10", False), ("UUP", "2026-12-21", True),
                               ("UUP", "2026-12-23", False), ("UUP", "2026-12-31", True), ("RSP", "2026-12-30", False),
                               ("RSP", "2026-12-31", True), ("GDX", "2027-12-20", True), ("GDX", "2027-12-21", False),
                               ("GDX", "2027-12-28", True), ("SPY", "2027-03-18", False),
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


def test_contribution_refuses_old_weights(on):
    closes = {s: series(s, 70)[-1] for s in beneath.NAMES}
    for as_of in ("2026-05-01", "2026-12-01"):  # 200 days old; dated after the session
        pulls = found({}, weights=plain_weights(closes, as_of))["contribution"]
        assert "days old" in pulls["silent"] and "companies" not in pulls
    assert found({s: None for s in ("NVDA", "AAPL", "MSFT", "AMZN", "GOOG", "META")})["contribution"]["silent"]
    assert beneath.contribution({}, {}, DAY, None)["silent"]


def since_the_filing(monkeypatch, grown=1.0, split=1.0, symbol="NVDA", **kwargs):
    """A whole run in which `symbol` has risen to `grown` times its price since the filing and then split
    `split`-for-1. The provider divides every earlier close by the split, as its split-adjusted bars do; the filing's
    shares are the old ones."""
    days = sessions(collect.prior_session_date(Frozen.moment), kwargs.get("count", 70))
    real = {s: dict(zip(days, series(s, len(days)))) for s in beneath.NAMES}
    day = "2026-09-30"
    weights = plain_weights({s: row[day] for s, row in real.items()})
    monkeypatch.setattr(beneath, "load_weights", lambda path=None: weights)

    def edit(kind, answer):
        if kind == "bars":
            for bar in answer["bars"][symbol]:
                bar["c"] *= (grown if bar["t"][:10] > day else 1) / split
        else:
            for field, price in (("latestTrade", "p"), ("prevDailyBar", "c")):
                answer[symbol][field][price] *= grown / split
    result, asked, _ = collected(monkeypatch, on=True, switches=MEASURES, moves=dict(SPY=-0.8, RSP=0.6, NVDA=-5.0),
                                 edit=edit, **kwargs)
    switch(monkeypatch, *MEASURES)
    pulls = beneath.resolve(packet(result, Frozen.moment.date().isoformat()), "OPEN_30M")["measures"]["contribution"]
    return pulls, {c["symbol"]: c for c in pulls["companies"]}, asked, result


@pytest.mark.parametrize("split", [1.25, 1.5, 2, 3, 10, 0.1])
@pytest.mark.parametrize("grown", [0.95, 1.0, 1.05, 1.3, 1.6, 2.4])
def test_no_rise_since_the_filing_can_hide_a_share_split(monkeypatch, grown, split):
    pulls, used, _, _ = since_the_filing(monkeypatch, grown, split)
    assert "NVDA" not in used and "split" in pulls["absent"]["NVDA"] and len(used) == 9


@pytest.mark.parametrize("grown", [0.4, 1.0, 1.3, 2.4])
def test_a_company_that_only_rose_or_fell_keeps_its_points(monkeypatch, grown):
    _, used, _, _ = since_the_filing(monkeypatch, grown)
    _, still, _, _ = since_the_filing(monkeypatch)
    assert used["NVDA"]["weight_pct"] == pytest.approx(still["NVDA"]["weight_pct"] * grown, abs=0.02)


def test_months_later_the_bars_still_reach_the_filing_and_the_page_gets_its_own_days(monkeypatch):
    monkeypatch.setattr(Frozen, "moment", datetime(2027, 2, 10, 15, 0, tzinfo=timezone.utc))
    plain, bare, _ = collected(monkeypatch, on=False, count=140)
    pulls, used, asked, _ = since_the_filing(monkeypatch, split=2, count=140)
    assert "split" in pulls["absent"]["NVDA"] and len(used) == 9
    assert asked[0][1]["start"] == "2026-09-23" and bare[0][1]["start"] == "2026-10-13"
    assert asked[0][1]["limit"] > len(ALL) * 200
    result, _, _ = collected(monkeypatch, on=True, switches=MEASURES, count=140)
    assert result == plain
    assert collected(monkeypatch, on=True, count=140)[1][0][1]["start"] == "2026-10-13"  # not without the estimate


def test_without_the_filing_s_day_there_is_no_estimate(on):
    rows = found({})["rows"]
    closes = {s: series(s, 70)[-1] for s in beneath.NAMES}
    for held in (None, {}, {s: ("2026-09-30" if s == "SPY" else "2026-09-29", c) for s, c in closes.items()}):
        assert beneath.contribution(rows, closes, DAY, plain_weights(closes), held)["silent"]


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
    (dict(TLT=0.60), UP5, []),                            # B2 is measured, never drawn
    (dict(SPY=-0.60, RSP=0.60, TLT=0.60), UP5, ["P1"]),   # nor joined to another
    (dict(TLT=-0.60), UP5, []),                           # it goes on, it does not undo
    (dict(TLT=0.60), dict(UP5, change_bp=2), []),
    (dict(TLT=0.60), dict(UP5, date="2026-11-13"), []),   # a session has passed since that curve
    (dict(TLT=0.60), dict(UP5, date="2026-11-10"), []),
    (dict(USO=-6.0), None, ["O"]),
    (dict(HYG=-5.0, LQD=-5.0, IEF=-5.0, UUP=5.0, GLD=9.0, IWM=-9.0), None, [])])  # measured, never a reason
def test_what_fires(on, moves, curve, fires):
    assert beneath.judge(found(moves, curve=curve))["fired"] == fires


def test_long_treasuries_against_yesterdays_curve_are_measured_and_never_drawn(on, monkeypatch):
    """A decision of Dec 22 2026: one case in the replay does not earn the space. The run's file still says it held."""
    result = found(dict(TLT=0.6), curve=UP5)
    assert result["markets"]["curve"]["change_bp"] == 5 and not result["rows"]["TLT"].get("silent")
    judged = beneath.judge(result)
    assert judged["records"] == [] and judged["withheld"] == {"B2": beneath.LEFT_OUT["B2"]}
    for curve in (dict(UP5, change_bp=2), dict(UP5, date="2026-11-13")):  # its condition is unchanged
        assert beneath.judge(found(dict(TLT=0.6), curve=curve))["withheld"] == {}
    unusual = beneath.judge(found(dict(TLT=1.5), curve=UP5))
    assert unusual["fired"] == ["B1"] and unusual["withheld"] == {}
    monkeypatch.setattr(beneath, "LEFT_OUT", {})
    assert beneath.judge(result)["fired"] == ["B2"]


def test_an_older_curve_is_not_named_beside_an_unusual_fund(on):
    for day, told in (("2026-11-16", True), ("2026-11-13", False)):
        record, = beneath.judge(found(dict(TLT=1.5), curve=dict(UP5, date=day)))["records"]
        assert ("official 30-year" in record["sentence"]) is told and ("typical" in record["sentence"]) is not told


@pytest.mark.parametrize("clock,fires", [("14:55:00", ["P1", "M"]), ("15:05:00", ["P1", "M"]),
                                         ("14:54:59", ["P1"]), ("14:41:00", ["P1"])])
def test_a_company_is_read_beside_the_index_only_within_five_minutes(on, clock, fires):
    result = found(dict(SPY=-0.8, RSP=0.6), at=dict(TSLA=(-9.0, f"{DAY}T{clock}+00:00")))
    judged = beneath.judge(result)
    assert judged["fired"] == fires
    assert ("TSLA" in result["contribution"]["absent"]) is (fires == ["P1"])
    drawn, = judged["records"]
    prints = [row["at"] for row in (*drawn["figure"]["rows"], *drawn["estimate"]["rows"])]
    assert max(prints) <= f"{DAY}T15:05:00+00:00" and min(prints) >= f"{DAY}T14:55:00+00:00"


def test_two_developments_minutes_apart_are_two_records(on):
    moves = dict(SPY=-0.6, RSP=0.6)
    for clock, count in (("14:56:00", 1), ("14:45:00", 2)):
        late = dict(TLT=(1.5, f"{DAY}T{clock}+00:00"))
        assert len(beneath.judge(found(moves, at=late))["records"]) == count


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
              dict(SPY=-0.6, RSP=0.6, TLT=1.5, USO=-7.0, TSLA=12.34, AMD=-12.34), dict(TLT=1.5), dict(TLT=-1.5),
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
        # A count from a replay, called one; never how often it "held", which would read as a hit rate.
        assert r["history_line"].startswith("In a test on past mornings, Oct 7 to Dec 22, this was seen on ")
        assert r["history_line"].endswith(" of 49.") and "held" not in json.dumps(r["history"])
        assert not {"held", "turned", "faded", "reversed"} & {key for row in r["history"] for key in row}


def test_the_estimate_says_when_a_few_companies_outran_the_index(on):
    record, = beneath.judge(found(dict(SPY=-0.3, RSP=0.6, NVDA=-5.0, AMD=-4.0, MU=-3.0)))["records"]
    assert record["estimate"]["sentence"].startswith("Three large companies account for more than the whole fall")
    assert [row["label"] for row in record["estimate"]["rows"]] == ["Nvidia", "AMD", "Micron"]


def test_the_average_company_is_named_as_a_fund(on):
    """As the oil and Treasury sentences do: RSP is a fund that holds each company equally, not a count of companies."""
    for moves in (dict(SPY=-0.6, RSP=0.6), dict(SPY=-0.6, RSP=0.6, TLT=1.5)):
        record, = beneath.judge(found(moves))["records"]
        assert "average company" in record["sentence"] and "is an equal-weight fund" in record["limit"]
        assert "Equal-weight fund" in [row["label"] for row in record["figure"]["rows"]]
        assert "Equal-weight fund up 0.60 percent" in record["figure"]["alt"]


def test_a_later_edition_follows_and_never_rewrites(on):
    record, = beneath.judge(found(dict(SPY=-0.6, RSP=0.6)))["records"]
    before = json.dumps(record)
    for moves, state, says in (
            (dict(SPY=-0.9, RSP=0.4), "holds", "The difference still stands."),
            (dict(SPY=-1.6, RSP=-0.05), "holds", "one is about unchanged."),
            (dict(SPY=-0.2, RSP=0.02), "holds", "The difference still stands."),
            (dict(SPY=0.08, RSP=0.9), "faded", "The two now point the same way."),
            (dict(SPY=-1.2, RSP=-0.7), "reversed", "The average company has since turned.")):
        now = beneath.follow(record, found(moves))
        assert now["state"] == state and [r["now"] for r in now["rows"]] == [moves["SPY"], moves["RSP"]]
        assert now["sentence"].endswith(says)
    assert beneath.follow(record, found(dict(RSP=None))) is None and json.dumps(record) == before


def test_when_the_index_itself_turns_the_follow_up_says_so(on):
    """The figures of Nov 19: the index up 0.79% at 10:00 and down 2.06% at the close."""
    record, = beneath.judge(found(dict(SPY=0.79, RSP=-0.6)))["records"]
    says = "The index has since turned: up 0.79% at the opening reading, now down 2.06%."
    now = beneath.follow(record, found(dict(SPY=-2.06, RSP=-1.74)))
    assert (now["state"], now["sentence"]) == ("turned", says) and len(now["rows"]) == 2
    # It is told without the other print too, and with one too far from the index's to be compared.
    apart = dict(RSP=(-1.7, f"{DAY}T14:50:00+00:00"))
    for later in (found(dict(SPY=-2.06, RSP=None)), found(dict(SPY=-2.06), at=apart)):
        now = beneath.follow(record, later)
        assert (now["state"], now["sentence"]) == ("turned", says)
        assert [(r["symbol"], r["then"], r["now"]) for r in now["rows"]] == [("SPY", 0.79, -2.06)]


def test_a_company_or_a_second_part_never_hides_a_turned_index(on):
    record, = beneath.judge(found(dict(SPY=-0.6, TSLA=-9.0)))["records"]
    now = beneath.follow(record, found(dict(SPY=0.5, TSLA=-9.5)))
    assert now["state"] == "holds" and now["sentence"] == (
        "Tesla’s move still stands. The index has since turned: down 0.60% at the opening reading, now up 0.50%.")
    record, = beneath.judge(found(dict(SPY=-0.6, RSP=0.6, TLT=1.5)))["records"]
    now = beneath.follow(record, found(dict(SPY=0.5, RSP=0.9, TLT=1.4)))
    assert now["state"] == "turned" and now["sentence"].startswith("The index has since turned: ")
    assert [p["sentence"] for p in now["parts"]][1:] == ["The long-Treasury fund’s move still stands."]
    assert all(len(p["sentence"]) <= 150 for p in now["parts"])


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
    turned = beneath.desk(dict(later, measures=found(dict(SPY=0.9, RSP=None))), first)["followed"][0]
    assert turned["now"]["state"] == "turned" and turned["record"]["sentence"].startswith("The index fell 0.60%")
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


def test_the_close_looks_up_only_what_a_rule_can_name_and_says_what_it_cost(on, monkeypatch):
    monkeypatch.setattr(Frozen, "moment", datetime(2026, 11, 17, 21, 1, tzinfo=timezone.utc))
    monkeypatch.setenv("APCA_API_KEY_ID", "id")
    monkeypatch.setenv("APCA_API_SECRET_KEY", "secret")
    result, _, _ = collected(monkeypatch, on=True, trades=f"{DAY}T20:59:50Z")
    provider, began = collect._alpaca_request, time.monotonic()
    provider.looked.clear()  # the page's own lookups
    late = packet(result)
    late["run"]["target_time"] = f"{DAY}T21:01:05+00:00"
    stored = beneath.resolve(late, "CLOSE_1M")
    assert {s for s, _ in provider.looked} == {"RSP", "TLT", "USO", "AVGO", "AMD", "MU", "TSLA"}
    assert len(provider.looked) == 7 and max(d for _, d in provider.looked) <= began + 9
    assert {k: v for k, v in stored["close_lookups"].items() if k != "seconds"} == dict(asked=7, answered=7)
    rows = stored["measures"]["rows"]
    assert rows["RSP"]["change_pct"] == 1.0 and rows["HYG"]["silent"] == "no current print"
    provider.looked.clear()
    assert beneath.resolve(late, "OPEN_30M")["close_lookups"] is None and provider.looked == []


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
    assert "on 8 of 49." in first["beneath"]["records"][0]["history_line"]
    assert late["beneath"]["followed"][0]["now"]["state"] == "reversed" and other is None
    (tmp_path / f"{DAY}.json").write_text(json.dumps(kept(-0.3)))
    assert desk_views(editions, tmp_path, None, tmp_path) == [None] * 3  # the count contradicts it
    with monkeypatch.context() as inner:
        switch(inner)
        assert desk_views(editions, tmp_path) == [None] * 3


# --- 7. The files and the tool ---------------------------------------------------------------------------------------

def test_the_committed_files():
    table, weights = beneath.load(), beneath.load_weights()
    assert set(table["payouts"]) == set(beneath.FUNDS) | set(glance.CODES)  # the country funds: `payout_coverage`
    assert set(table["history"]["rules"]) == {"P1", "P2", "M", "B1", "B2", "O"}
    assert table["history"]["rule"] == beneath.RULE
    for row in table["history"]["rules"].values():
        assert row["fired"] == row["held"] + row.get("turned", 0) + row["faded"] + row["reversed"]
    for fund in table["payouts"].values():
        assert all(date.fromisoformat(d) for d in fund.get("dates", {}))
        assert fund.get("source") is None or fund["source"] in table["sources"]
    assert set(weights["companies"]) | set(beneath.EXTRAS) | set(collect.ALPACA_UNIVERSE) >= set(beneath.NAMES)
    assert 35 < sum(row["weight_pct"] for row in weights["companies"].values()) < 45
    assert json.loads(experiments.CONFIG.read_text())["beneath"] == dict(from_session=None, rights="private")


def test_a_template_that_draws_the_record_draws_what_followed():
    """No template draws either yet. The first that draws the opening record must also draw its follow-up: on Oct 15
    and Nov 19 the index turned, and a later page without it would leave the morning's sentence standing."""
    text = "\n".join(p.read_text() for p in sorted((ROOT / "templates").rglob("*.j2")))
    assert "beneath.records" not in text or ("beneath.followed" in text and "now.sentence" in text)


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
