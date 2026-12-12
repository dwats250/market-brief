"""The market session timeline (flag `session_timeline`): pure calendar behaviour, the single trade-date function,
the three separate statements, the page's own script against the Python it mirrors, and the flag-off page."""

import json
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from test_pipeline import fixture_packet, narrative

from market_brief import schedule
from market_brief import session_timeline as st
from market_brief.render import render

ROOT = Path(__file__).resolve().parents[1]
PARTIAL = (ROOT / "templates/_session_timeline.html.j2").read_text()
UTC = timezone.utc


def at(text):
    return datetime.fromisoformat(text).astimezone(UTC)


def cfg(**changes):
    config = st.load_config(ROOT / "does-not-exist.json")
    config.update(changes)
    return config


def on(monkeypatch, instant="2026-12-03T18:20:00+00:00"):
    config = cfg(enabled=True)
    monkeypatch.setattr(st, "load_config", lambda path=None: json.loads(json.dumps(config)))
    monkeypatch.setattr(st, "generated_at", lambda packet: at(instant))


def page(monkeypatch=None, instant=None):
    if monkeypatch is not None:
        on(monkeypatch, instant) if instant else on(monkeypatch)
    return render(fixture_packet(), narrative())[1]


def section(html):
    return re.search(r"<style>\n\.st\{.*?</section>", html, re.S).group(0)


# --- the flag ------------------------------------------------------------------------------------------------

def test_the_committed_flag_is_off_and_a_flagged_off_page_has_no_timeline():
    assert json.loads((ROOT / "config/experiments.json").read_text())["flags"]["session_timeline"] is False
    assert st.for_packet(fixture_packet()) is None
    assert "session-timeline" not in render(fixture_packet(), narrative())[1]


def test_the_flag_on_adds_one_block_and_changes_nothing_else(monkeypatch):
    off = render(fixture_packet(), narrative())[1]
    on_page = page(monkeypatch)
    assert on_page.count('id="session-timeline"') == 1
    assert on_page.replace(section(on_page), "") == off


def test_the_page_is_inline_only_and_never_names_a_viewer_zone(monkeypatch):
    html = section(page(monkeypatch))
    assert not re.search(r"(src|href)=|@import|url\((?!#)", html)
    assert "<img" not in html and "http" not in html
    for word in ("Nanaimo", "Vancouver", "Etc/GMT", "America/Vancouver"):
        assert word not in html and word not in (ROOT / "src/market_brief/session_timeline.py").read_text()


# --- trade date: one function, applied once --------------------------------------------------------------------

@pytest.mark.parametrize("when, venue, expected", [
    ("2026-12-07T01:00:00+00:00", "ats", "2026-12-07"),        # Sun 20:00 ET: BOATS opens, Monday's trade date
    ("2026-12-07T02:00:00+00:00", "exchange", "2026-12-07"),   # Sun 21:00 ET: Nasdaq night session, Monday
    ("2026-12-05T00:59:00+00:00", "ats", "2026-12-04"),        # Fri 19:59 ET: still Friday
    ("2026-12-05T00:59:00+00:00", "exchange", "2026-12-04"),
    ("2026-12-05T01:00:00+00:00", "ats", "2026-12-07"),        # Fri 20:00 ET: next trading day is Monday
    ("2026-12-07T08:59:00+00:00", "ats", "2026-12-07"),        # Mon 03:59 ET: the same day
    ("2026-12-07T09:00:00+00:00", "exchange", "2026-12-07"),   # Mon 04:00 ET pre-market
    ("2026-11-26T02:00:00+00:00", "exchange", "2026-11-27"),   # Wed 21:00 ET before Thanksgiving: Thu is a holiday
    ("2026-11-26T01:00:00+00:00", "ats", "2026-11-27"),        # Wed 20:00 ET
    ("2026-11-27T02:00:00+00:00", "exchange", "2026-11-27"),   # Thu 21:00 ET (Thanksgiving evening): Friday
    ("2026-12-25T02:00:00+00:00", "exchange", "2026-12-28"),   # Thu 21:00 ET before Christmas: skips the holiday
    ("2027-03-15T01:00:00+00:00", "exchange", "2027-03-15"),   # Sun 21:00 EDT, the night after the clocks change
    ("2027-03-15T00:00:00+00:00", "ats", "2027-03-15"),        # Sun 20:00 EDT
    ("2026-11-02T02:00:00+00:00", "exchange", "2026-11-02"),   # Sun 21:00 EST, the night after clocks fall back
])
def test_trade_date_rule(when, venue, expected):
    assert st.trade_date(at(when), venue) == expected


def test_trade_date_edges():
    assert st.trade_date(at("2026-12-04T01:30:00+00:00"), "exchange") is None  # Thu 20:30 ET: exchange pause
    with pytest.raises(ValueError):
        st.trade_date(datetime(2026, 12, 4, 12, 0), "exchange")
    with pytest.raises(ValueError):
        st.trade_date(at("2026-12-04T12:00:00+00:00"), "otc")


def test_every_lane_takes_its_trade_dates_from_the_one_function(monkeypatch):
    monkeypatch.setattr(st, "trade_date", lambda when, venue: f"SENTINEL-{venue}")
    out = st.windows(date(2026, 12, 7), date(2026, 12, 9), cfg())
    assert {w["trade_date"] for w in out} == {"SENTINEL-exchange", "SENTINEL-ats"}


def test_a_window_carries_one_trade_date_start_to_end():
    for w in st.windows(date(2026, 12, 6), date(2026, 12, 17), cfg()):
        assert w["trade_date"] == st.trade_date(w["start"], w["venue"])
        if w["code"] in ("NIGHT", "ATS"):
            assert w["trade_date"] == st.trade_date(w["end"] - timedelta(seconds=1), w["venue"])


def test_overnight_windows_do_not_run_before_a_holiday_but_run_before_an_early_close():
    assert not st.overnight_runs(date(2026, 12, 24)) and not st.overnight_runs(date(2027, 1, 1) - timedelta(days=1))
    assert not st.overnight_runs(date(2026, 12, 4))  # Friday evening: Saturday is not a session
    assert st.overnight_runs(date(2026, 12, 23)) and st.overnight_runs(date(2026, 11, 26))
    starts = {w["start"].astimezone(st.ET).date() for w in st.windows(date(2026, 12, 20), date(2026, 12, 31), cfg())
              if w["code"] == "ATS"}
    assert date(2026, 12, 24) not in starts and date(2026, 12, 23) in starts and date(2026, 12, 27) in starts


# --- calendars, DST, holidays, early closes -------------------------------------------------------------------

def test_dst_changes_move_the_utc_boundaries():
    spring = st.windows(date(2027, 3, 12), date(2027, 3, 15), cfg())
    pre = [w for w in spring if w["code"] == "PRE"]
    assert [w["start"].isoformat() for w in pre] == ["2027-03-12T09:00:00+00:00", "2027-03-15T08:00:00+00:00"]
    fall = st.windows(date(2026, 10, 30), date(2026, 11, 2), cfg())
    pre = [w for w in fall if w["code"] == "PRE"]
    assert [w["start"].isoformat() for w in pre] == ["2026-10-30T08:00:00+00:00", "2026-11-02T09:00:00+00:00"]
    assert st.build(at("2027-03-14T17:00:00+00:00"), cfg())["axis_hours"] == 23
    assert st.build(at("2026-11-01T17:00:00+00:00"), cfg())["axis_hours"] == 25
    assert st.build(at("2026-12-03T17:00:00+00:00"), cfg())["axis_hours"] == 24
    # The night after the spring change: Sunday 21:00 EDT is 01:00 UTC.
    night = [w for w in spring if w["code"] == "NIGHT"]
    assert night[0]["start"].isoformat() == "2027-03-15T01:00:00+00:00" and night[0]["trade_date"] == "2027-03-15"


@pytest.mark.parametrize("holiday, before, expected_next", [("2026-12-25", "2026-12-24", "2026-12-28"),
                                                            ("2027-01-01", "2026-12-31", "2027-01-04")])
def test_a_holiday_is_skipped(holiday, before, expected_next):
    after_close = at(f"{before}T00:00:00+00:00") + timedelta(hours=26)  # 21:00 ET on the last session evening
    assert schedule.next_session_date(after_close) == expected_next
    view = st.build(after_close, cfg())
    assert view["state"]["exchange"]["code"] == "CLOSED"
    assert view["state"]["exchange"]["next"]["to"] == "PRE"
    assert view["state"]["exchange"]["next"]["at"]["iso"].startswith(f"{expected_next}T09:00")
    assert view["publication"]["session_date"] == expected_next and view["publication"]["title"] == "Premarket"
    on_day = st.build(at(f"{holiday}T15:00:00+00:00"), cfg())
    assert on_day["coverage"]["live"] == 0 and "holiday" in on_day["day_kind"]
    assert on_day["lanes"][0]["segments"] == [] and not any(c["applicable"] for c in on_day["checkpoints"])


@pytest.mark.parametrize("day", ["2026-11-27", "2026-12-24"])
def test_an_early_close_truncates_the_day_and_the_hourlies(day):
    view = st.build(at(f"{day}T17:30:00+00:00"), cfg())
    regular = next(s for s in view["lanes"][0]["segments"] if s["code"] == "REGULAR")
    after = next(s for s in view["lanes"][0]["segments"] if s["code"] == "AFTER")
    assert regular["end"]["et_short"] == "13:00 EST" and after["end"]["et_short"] == "17:00 EST"
    assert "early close" in view["day_kind"]
    assert view["coverage"]["skipped"] == ["1:00 PM ET refresh", "2:00 PM ET refresh", "3:00 PM ET refresh"]
    assert view["coverage"]["live"] == 6 and view["coverage"]["last"]["et_short"] == "13:01 EST"
    assert view["state"]["exchange"]["code"] == "REGULAR"
    assert view["state"]["exchange"]["next"]["to"] == "AFTER"


def test_friday_to_monday_gap():
    friday_evening = st.build(at("2026-12-05T02:00:00+00:00"), cfg())  # Fri 21:00 ET
    assert friday_evening["state"]["exchange"]["code"] == "CLOSED"
    assert friday_evening["state"]["exchange"]["next"]["at"]["iso"] == "2026-12-07T09:00:00+00:00"
    assert friday_evening["publication"]["at"]["iso"] == "2026-12-07T14:00:00+00:00"
    assert friday_evening["state"]["night"]["code"] == "CLOSED"
    assert friday_evening["state"]["night"]["next"]["at"]["iso"] == "2026-12-07T02:00:00+00:00"
    saturday = st.build(at("2026-12-05T17:00:00+00:00"), cfg())
    assert "weekend" in saturday["day_kind"] and saturday["coverage"]["live"] == 0
    assert saturday["state"]["ats"]["next"]["at"]["et"] == "Sun Dec 6 20:00 EST"


def test_sunday_2100_et_opens_the_night_window_and_never_claims_it_has_begun(monkeypatch):
    before = st.build(at("2026-12-07T01:59:59+00:00"), cfg())
    start = st.build(at("2026-12-07T02:00:00+00:00"), cfg())
    assert before["state"]["night"]["code"] == "CLOSED" and start["state"]["night"]["code"] == "NIGHT"
    assert start["state"]["night"]["trade_date"] == "2026-12-07"  # Monday's trade date
    # 20:00-21:00 ET: an ATS window but no exchange window (two overnight openings, never merged)
    assert before["state"]["ats"]["code"] == "ATS" and before["state"]["ats"]["trade_date"] == "2026-12-07"
    assert start["state"]["ats"]["code"] == "ATS" and start["state"]["exchange"]["code"] == "CLOSED"
    assert start["night_status"] == "expected, pending SIP readiness"
    html = section(page(monkeypatch, "2026-12-07T02:30:00+00:00"))
    assert "expected, pending SIP readiness" in html and "indicative; not collected by the Brief" in html
    visible = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.S)
    for claim in ("has begun", "have begun", "began", "is live", "now open", "NMS-only", "NMS only",
                  "more of the market"):
        assert claim not in visible


def test_the_night_session_does_not_precede_its_expected_start():
    assert not [w for w in st.windows(date(2026, 11, 29), date(2026, 12, 5), cfg()) if w["code"] == "NIGHT"]
    assert [w for w in st.windows(date(2026, 11, 29), date(2026, 12, 5), cfg()) if w["code"] == "ATS"]
    # status is a field: a changed config changes the page text, not the code
    config = cfg()
    config["night_session"]["status"] = "confirmed by Nasdaq notice (test)"
    assert st.build(at("2026-12-07T02:30:00+00:00"), config)["night_status"] == "confirmed by Nasdaq notice (test)"


def test_a_render_after_the_close_and_at_exact_boundaries():
    after = st.build(at("2026-12-03T21:30:00+00:00"), cfg())
    assert after["state"]["exchange"]["code"] == "AFTER" and after["coverage"]["brief_phase"] == "Close +1M"
    assert after["publication"]["title"] == "Premarket" and after["publication"]["session_date"] == "2026-12-04"
    for instant, code, following in (("2026-12-03T14:29:59+00:00", "PRE", "REGULAR"),
                                     ("2026-12-03T14:30:00+00:00", "REGULAR", "AFTER"),
                                     ("2026-12-03T20:59:59+00:00", "REGULAR", "AFTER"),
                                     ("2026-12-03T21:00:00+00:00", "AFTER", "CLOSED"),
                                     ("2026-12-04T01:00:00+00:00", "CLOSED", "ATS")):
        state = st.build(at(instant), cfg())["state"]
        lane = state["ats"] if code == "CLOSED" else state["exchange"]
        assert lane["code"] == ("ATS" if code == "CLOSED" else code), instant
        assert lane["next"]["to"] == (("CLOSED") if code == "CLOSED" else following), instant
    # at exactly 16:00 the next boundary is strictly later, never "now"
    boundary = st.build(at("2026-12-03T21:00:00+00:00"), cfg())["state"]["exchange"]["next"]["at"]["iso"]
    assert boundary == "2026-12-04T01:00:00+00:00"


def test_exchange_phase_agrees_with_the_schedule_module():
    now = at("2026-11-23T05:00:00+00:00")
    for _ in range(14 * 16):  # two weeks (Thanksgiving week and its early close), every 90 minutes
        state = st.build(now, cfg(horizon_days=2))["state"]["exchange"]["code"]
        info = schedule.checkpoint_session(now, "PREMARKET")
        opening, closing = datetime.fromisoformat(info["exchange_open"]), datetime.fromisoformat(info["exchange_close"])
        assert (state == "REGULAR") == (bool(info["trading_day"]) and opening <= now < closing), now
        if schedule.current_phase(now) == "CLOSE_1M":
            assert state in ("AFTER", "CLOSED")
        now += timedelta(minutes=90)


def test_the_viewer_local_example_is_a_test_input_only():
    nanaimo = timezone(timedelta(hours=-7))
    assert at("2026-12-07T02:00:00+00:00").astimezone(nanaimo).strftime("%a %H:%M") == "Sun 19:00"


# --- three separate statements --------------------------------------------------------------------------------

def test_the_three_statements_are_separate_and_never_guessed(monkeypatch):
    html = page(monkeypatch)
    claims = dict(re.findall(r'<div class="st-claim" data-claim="(\w+)">(.*?)</div>', section(html), re.S))
    assert set(claims) == {"coverage", "observation", "publication"}
    assert "Scheduled collection checkpoints" in claims["coverage"]
    assert "Next scheduled checkpoint" in claims["publication"]
    assert "observation" not in claims["coverage"].lower()
    assert "Latest successful source retrieval" in claims["observation"]
    # (b) with no timestamp passed in: unknown, never a guess
    assert st.build(at("2026-12-03T18:20:00+00:00"), cfg())["observation"] is None
    assert st.build(at("2026-12-03T18:20:00+00:00"), cfg())["publication"]["title"] == "2:00 PM ET refresh"
    assert "unknown</p>" not in html  # the fixture packet carries source retrievals
    down = {"sources": [{"status": "UNAVAILABLE", "retrieved_at": "2026-12-03T10:00:00+00:00"}]}
    assert st.last_observation_from_packet(down) is None
    packet = fixture_packet()
    packet["sources"] = []
    unknown = "Latest successful source retrieval</h3><p class=\"st-big\">unknown</p>"
    assert unknown in section(render(packet, narrative())[1])
    seen = st.last_observation_from_packet({"sources": [
        {"status": "AVAILABLE", "retrieved_at": "2026-12-03T10:00:00+00:00"},
        {"status": "AVAILABLE", "retrieved_at": "2026-12-03T10:05:00+00:00"},
        {"status": "UNAVAILABLE", "retrieved_at": "2026-12-03T12:00:00+00:00"}]})
    assert seen["at"] == "2026-12-03T10:05:00+00:00"
    shown = st.build(at("2026-12-03T18:20:00+00:00"), cfg(), last_observation=seen)["observation"]
    assert shown["at"]["et_short"] == "05:05 EST"


def test_measurement_coverage_is_derived_from_the_schedule_kinds():
    view = st.build(at("2026-12-03T18:20:00+00:00"), cfg())
    assert [c["checkpoint"] for c in view["checkpoints"]] == list(schedule.CHECKPOINTS)
    assert {c["checkpoint"]: c["kind"] for c in view["checkpoints"]} == schedule.CHECKPOINT_KINDS
    rows = {r["code"]: r for r in view["coverage"]["rows"]}
    assert rows["ATS"]["count"] == 0 and rows["PRE"]["count"] == 1 and rows["REGULAR"]["count"] == 7
    # the CLOSE_1M retrieval is a close-cut retrieval (after-hours trades excluded): never after-hours coverage
    assert rows["AFTER"]["count"] == 0 and view["coverage"]["close_cut"] == ["16:01 EST"]
    assert [c["title"] for c in view["checkpoints"] if c["kind"] == "close"] and view["coverage"]["live"] == 9
    assert view["publication"]["after"] == "40 m"


# --- the page script against the Python it mirrors --------------------------------------------------------------

NODE = shutil.which("node")


def run_node(script, payload):
    code = ("const vm=require('vm');const ctx={};vm.createContext(ctx);vm.runInContext(process.argv[1],ctx);"
            "const api=ctx.__ST;const input=JSON.parse(process.argv[2]);"
            "const out=eval('('+process.argv[3]+')')(api,input);console.log(JSON.stringify(out));")
    return subprocess.run([NODE, "-e", code, script, json.dumps(payload["input"]), payload["fn"]],
                          capture_output=True, text=True, check=True).stdout


def script_of(html):
    return re.search(r"<script>\n\(function \(g\).*?</script>", html, re.S).group(0)[len("<script>"):-len("</script>")]


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_page_script_recomputes_what_python_computed(monkeypatch):
    html = page(monkeypatch)
    data = json.loads(re.search(r'id="st-data">(.*?)</script>', html, re.S).group(1))
    now = at(data["generated"])
    instants = []
    while now < at(data["generated"]) + timedelta(days=7):
        instants.append(now)
        now += timedelta(minutes=97)
    instants += [at(x) for x in ("2026-12-03T14:30:00+00:00", "2026-12-03T21:00:00+00:00", "2026-12-07T02:00:00+00:00",
                                 "2026-12-07T01:00:00+00:00", "2026-12-05T01:00:00+00:00")]
    fn = ("(api, input) => { api.load(input.data); return input.times.map(t => { const s = api.snapshot(t);"
          " const pairs = Object.entries(s.lanes).map(([k, v]) => [k, [v.code, v.at, v.to, v.trade]]);"
          " return {lanes: Object.fromEntries(pairs),"
          " pub: s.publication ? [s.publication.t, s.publication.title] : null}; }); }")
    got = json.loads(run_node(script_of(html), dict(fn=fn, input=dict(
        data=data, times=[int(i.timestamp() * 1000) for i in instants]))))
    config = cfg()
    for instant, theirs in zip(instants, got):
        ours = st.build(instant, config)
        for lane, state in theirs["lanes"].items():
            python = ours["state"][lane]
            code, nxt, to, trade = state
            assert code == (python["code"] if python["code"] != "CLOSED" else "CLOSED"), (instant, lane)
            assert (nxt is None) == (python["next"] is None), (instant, lane)
            if nxt is not None:
                assert datetime.fromtimestamp(nxt / 1000, UTC).isoformat() == python["next"]["at"]["iso"]
                assert to == python["next"]["to"] and trade == python["trade_date"] or python["code"] == "CLOSED"
        publication = schedule.next_checkpoint(instant)
        assert theirs["pub"][1] == publication["title"]
        assert theirs["pub"][0] == int(datetime.fromisoformat(publication["scheduled_at"]).timestamp() * 1000)


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_the_page_script_prints_three_clocks_and_a_viewer_zone_only_from_the_reader(monkeypatch):
    html = page(monkeypatch)
    instant = int(at("2026-12-07T02:00:00+00:00").timestamp() * 1000)
    fn = ("(api, input) => [api.et(input.t), api.utc(input.t), api.local(input.t, 'Etc/GMT+7'), api.span(5400000)]")
    out = json.loads(run_node(script_of(html), dict(fn=fn, input=dict(t=instant))))
    assert out == ["Sun Dec 6 21:00 EST", "Dec 7 02:00 UTC", "Sun 19:00 (UTC\u22127)", "1 h 30 m"]
    clock = st.clock_text(at("2026-12-07T02:00:00+00:00"))
    assert (clock["et"], clock["utc"]) == (out[0], out[1])


def test_without_scripts_the_page_shows_et_and_utc_and_says_so(monkeypatch):
    html = section(page(monkeypatch))
    assert "needs JavaScript" in html and "Eastern time (ET, with its offset) and UTC only" in html
    visible = re.sub(r"<script.*?</script>|<style.*?</style>", "", html, flags=re.S)
    assert "your time" not in visible and "GMT" not in visible
    assert "Page generated <b>Thu Dec 3 13:20 EST</b>" in visible


# --- contrast and structure ---------------------------------------------------------------------------------------

def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ratio(a, b):
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def tokens(block):
    return dict(re.findall(r"--([a-z-]+):(#[0-9a-f]{6})", block))


def test_timeline_colours_keep_the_tested_contrast_in_both_themes():
    brief = (ROOT / "templates/brief.html.j2").read_text()
    dark_page = tokens(re.search(r":root\{(.*?)\}", brief).group(1))
    light_page = tokens(re.search(r'html\[data-theme="light"\]\{(.*?)\}', brief).group(1))
    dark = {**dark_page, **tokens(re.search(r"\n\.st\{(.*?)\}", PARTIAL).group(1))}
    light = {**light_page, **tokens(re.search(r'html\[data-theme="light"\] \.st\{(.*?)\}', PARTIAL).group(1))}
    for name, t in (("dark", dark), ("light", light)):
        assert ratio(t["ink"], t["st-reg"]) >= 7, name          # label on the regular-session bar
        assert ratio(t["ink"], t["st-ext"]) >= 7, name          # label on the pre-market/after-hours bars
        assert ratio(t["st-night"], t["paper"]) >= 4.5, name    # night-session label and outline on the page
        assert ratio(t["muted"], t["paper"]) >= 4.5, name       # ATS label
        assert ratio(t["paper"], t["st-now"]) >= 4.5, name      # NOW tag text
        for line in ("st-reg-line", "st-ext-line", "st-night", "st-ats", "st-now", "teal"):
            assert ratio(t[line], t["paper"]) >= 3, (name, line)  # non-text graphics
        assert ratio(t["ink"], t["surface"]) >= 7 and ratio(t["muted"], t["surface"]) >= 4.5, name


def test_the_markup_has_text_alternatives_and_does_not_rely_on_colour(monkeypatch):
    html = section(page(monkeypatch))
    assert html.count("<title id=\"st-t-") == 4 and 'role="img"' in html
    assert "<table" in html and "Session table (text alternative)" in html
    for pattern in ("st-p-ext", "st-p-night", "st-p-ats"):
        assert f'id="{pattern}"' in html
    assert "ATS overnight (Alpaca BOATS)" in html and "ATS, not an exchange" in html
    assert "not a close" in html and "regular-session close (16:00 ET on" in html


# --- the page script's DOM behaviour: expiry, and a covered weekend after the last embedded checkpoint ----------

DOM_STUB = """
const mk = () => ({textContent: '', innerHTML: '', hidden: false, className: '', style: {}, dataset: {}, _c: {},
  querySelector(s) { return /obs-local|data-iso/.test(s) ? null : this._c[s] || (this._c[s] = mk()); },
  querySelectorAll() { return []; }});
const row = (root, lane) => root.querySelector('.st-row[data-lane=' + lane + ']');
const field = (root, lane, name) => row(root, lane).querySelector('[data-st=' + name + ']');
const read = (root) => ({
  phases: ['exchange', 'night', 'ats'].map(l => field(root, l, 'phase').textContent),
  nexts: ['exchange', 'night', 'ats'].map(l => field(root, l, 'next').innerHTML),
  trades: ['exchange', 'night', 'ats'].map(l => field(root, l, 'trade').textContent),
  day: field(root, 'exchange', 'day').textContent,
  chip: root.querySelector('[data-st=sum-phase]').textContent, sumEx: root.querySelector('[data-st=sum-ex]').innerHTML,
  pubTitle: root.querySelector('[data-st=pub-title]').textContent,
  pubTime: root.querySelector('[data-st=pub-time]').innerHTML,
  stale: root.querySelector('[data-st=stale]').hidden, staleText: root.querySelector('[data-st=stale]').textContent,
  nowline: root.querySelector('[data-st=nowline]').hidden});
"""


def dom_run(html, steps):
    """Paint one stub root at each instant (ms) in order; the readings after every paint."""
    data = json.loads(re.search(r'id="st-data">(.*?)</script>', html, re.S).group(1))
    # the stub helpers must be in scope of the eval'd function, so they are prepended as a block expression
    fn = "(() => { " + DOM_STUB + " return (api, input) => { api.load(input.data); const root = mk();" \
         " return input.times.map(t => { api.paint(root, t, 'UTC'); return read(root); }); }; })()"
    return data, json.loads(run_node(script_of(html), dict(fn=fn, input=dict(data=data, times=steps))))


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_at_horizon_expiry_every_dynamic_field_is_cleared_not_left_at_its_last_value(monkeypatch):
    html = page(monkeypatch)
    data = json.loads(re.search(r'id="st-data">(.*?)</script>', html, re.S).group(1))
    ok = int(at(data["generated"]).timestamp() * 1000) + 60_000
    late = int(at(data["horizon_end"]).timestamp() * 1000) + 3_600_000
    data, (live, gone) = dom_run(html, [ok, late])
    assert live["stale"] is True and live["pubTitle"] != "unknown" and live["phases"][0] != "Unknown"
    assert gone["stale"] is False and "older than the schedule" in gone["staleText"]
    assert gone["phases"] == ["Unknown", "Unknown", "Unknown"] and gone["trades"] == ["", "", ""] and gone["day"] == ""
    assert all("Not shown" in text for text in gone["nexts"])
    assert gone["chip"] == "Unknown (exchange)" and "older than the schedule" in gone["sumEx"]
    assert gone["pubTitle"] == "unknown" and "Not shown" in gone["pubTime"]
    assert gone["nowline"] is True
    for stale_value in (live["pubTitle"], live["sumEx"], live["nexts"][0]):
        assert stale_value not in (gone["pubTitle"], gone["sumEx"], gone["nexts"][0], gone["pubTime"])


@pytest.mark.skipif(NODE is None, reason="node is not installed")
def test_a_covered_weekend_after_the_last_embedded_checkpoint_says_unknown_with_a_reason(monkeypatch):
    html = page(monkeypatch)
    data = json.loads(re.search(r'id="st-data">(.*?)</script>', html, re.S).group(1))
    last = max(int(at(c[0]).timestamp() * 1000) for c in data["checkpoints"])
    end = int(at(data["horizon_end"]).timestamp() * 1000)
    now = last + 3_600_000
    assert now < end, "the embedded schedule must keep running past its last checkpoint for this case"
    _, (state,) = dom_run(html, [now])
    assert state["stale"] is True  # `hidden`: the stale banner stays hidden, this page is still covered
    assert state["pubTitle"] == "unknown" and "No later checkpoint" in state["pubTime"]
    assert state["phases"][0] != "Unknown" and state["chip"].endswith("(exchange)")


# --- Codex C-03, C-06 and the visual review ---------------------------------------------------------------------

@pytest.mark.parametrize("instant, text", [
    ("2026-11-27T15:00:00+00:00", "13:00 ET on Fri Nov 27"),   # day after Thanksgiving: early close
    ("2026-12-24T15:00:00+00:00", "13:00 ET on Thu Dec 24"),   # Christmas Eve: early close
    ("2026-12-03T18:20:00+00:00", "16:00 ET on Thu Dec 3"),
    ("2026-12-05T18:20:00+00:00", "there is no regular session on this Eastern day"),
])
def test_the_official_close_sentence_follows_the_exchange_calendar(monkeypatch, instant, text):
    html = section(page(monkeypatch, instant))
    assert text in html
    assert "16:00 ET regular-session close" not in html or "16:00 ET on" in text


@pytest.mark.parametrize("body", ["[]", "null", "7", '"x"', "{not json", '{"flags": []}', '{"session_timeline": 3}'])
def test_a_malformed_config_root_fails_off(tmp_path, body):
    path = tmp_path / "experiments.json"
    path.write_text(body)
    config = st.load_config(path)
    assert config["enabled"] is False and config["horizon_days"] == st.DEFAULT_CONFIG["horizon_days"]


def test_with_the_flag_off_the_loader_does_not_read_the_file(monkeypatch, tmp_path):
    path = tmp_path / "experiments.json"
    path.write_text("[]")
    monkeypatch.setattr(st, "CONFIG_PATH", path)
    assert st.for_packet(fixture_packet()) is None
    assert render(fixture_packet(), narrative())[1] == render(fixture_packet(), narrative())[1]
    assert st.load_config()["enabled"] is False


def test_the_close_checkpoint_is_a_close_cut_retrieval_and_the_unconfirmed_lanes_have_no_countdown(monkeypatch):
    html = section(page(monkeypatch))
    assert "close-cut retrieval" in html and "not counted as after-hours coverage" in html
    assert "After-hours observation" not in html
    for lane in ("night", "ats"):
        row = re.search(rf'<div class="st-row lane-{lane}".*?</dd></div>', html, re.S).group(0)
        assert "after generation" not in row and "(in " not in row
    assert "Configured window (not confirmed)" in html and "Indicative window (not collected by the Brief)" in html
    assert "Closed from" not in html and "closes at" in html.lower()
    assert re.search(r'<h2 id="st-h" class="st-sr">Market sessions</h2>', html)
    assert 'class="drawer st-more"' in html and "Coverage and detail" in html


@pytest.mark.parametrize("when, venue, day", [
    ("2026-12-08T01:30:00+00:00", "ats", "2026-12-08"),
    ("2026-12-08T01:30:00+00:00", "exchange", None),
    ("2026-12-08T02:30:00+00:00", "exchange", "2026-12-08"),
    ("2026-12-08T01:30:00+00:00", None, None),                # Dec 7 20:30 ET, venue unknown: no next-day claim
    ("2026-12-08T02:00:00+00:00", None, "2026-12-08"),        # 21:00 ET: both venues agree
    ("2026-12-08T00:59:00+00:00", None, "2026-12-07"),        # 19:59 ET
])
def test_editorial_trade_date_shares_the_venue_rule(when, venue, day):
    from market_brief import editorial
    got = editorial.trade_date(at(when), venue)
    assert (got.isoformat() if got else None) == day


def test_a_print_at_20_30_et_places_no_overnight_stage_and_no_next_day():
    from market_brief import editorial, semantic
    when = "2026-12-08T01:30:00+00:00"  # Mon Dec 7 20:30 ET
    assert editorial.phase(at(when)) == (None, "pause") == editorial.phase(at(when), editorial.PRINT_VENUE)
    row = dict(id="SPY-intraday", topic="SPY", metric="premarket return", value=0.4, unit="%", status="AVAILABLE",
               frequency="intraday", observed_at=when, source_id="alpaca-iex")
    packet = dict(run=dict(target_time="2026-12-08T02:00:00+00:00"), observations=[row])
    assert editorial.handoff_line(packet) is None and editorial.return_basis(row) is None
    assert semantic.domain_present("overnight", {row["id"]: row}) is False
    earlier = dict(row, id="QQQ-intraday", topic="QQQ", observed_at="2026-12-07T20:00:00+00:00")  # 15:00 ET
    line = editorial.handoff_line(dict(packet, observations=[row, earlier]))
    assert line["date"] == "2026-12-07" and line["current"] == "regular" and line["refs"] == ["QQQ-intraday"]
    assert [s["state"] for s in line["stages"] if s["key"] == "overnight"] == ["not observed"]


def test_the_wake_wording_never_claims_an_attempt(monkeypatch):
    html = section(page(monkeypatch))
    assert "attempted" not in html
    assert "eligible for the configured 09:01 ET wake" in html
    assert html.count("actual execution is not established") == 2
