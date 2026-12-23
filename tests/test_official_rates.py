"""MI-CHRISTMAS-03, direction 2: the four page-only additions on official rates. Off by default, dated, and never in a
request, the evidence or a stored record. The official answers in `fixtures/official-*` were read once on 2026-12-22
(README of their sources and hashes: docs/official-rates.md); the stress index is cut to its header and last rows."""

import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from zipfile import ZipFile

import pytest
from test_cadence import TUE, Day
from test_pipeline import narrative
from test_rates_intelligence import packet_for
from test_synopsis import set_opening

from market_brief import collect, experiments, official_background, official_rates, render
from market_brief.collect import SourceError
from market_brief.evidence import ROOT

FIXTURES = ROOT / "tests/fixtures"
IORB, REPO, FSI = ((FIXTURES / name).read_text() for name in (
    "official-iorb.2026-12-22.json", "official-ofr-repo.2026-12-22.json", "official-ofr-fsi.2026-12-22.csv"))
NEW = ("target_range_line", "nyfed_notice", "absent_credit_liquidity", "official_background")
TODAY = date(2026, 12, 22)


@pytest.fixture
def dated(tmp_path, monkeypatch):
    """Turn the named flags on from a session: `dated("2026-12-22", "nyfed_notice")`."""
    def choose(start, *names, others=(), **more):
        path = tmp_path / "dated.json"
        path.write_text(json.dumps(dict(flags=dict.fromkeys((*names, *others), True),
                                        **{name: dict(from_session=start, **more) for name in names})))
        monkeypatch.setattr(experiments, "CONFIG", path)
    return choose


# -- the switch ---------------------------------------------------------------------------------------------------

def test_the_committed_file_has_all_four_off_and_undated():
    committed = json.loads((ROOT / "config/experiments.json").read_text())
    for name in NEW:
        assert committed["flags"][name] is False and committed[name] == dict(from_session=None)
        assert not experiments.dated(name, "2026-12-22")


@pytest.mark.parametrize("start, more, expected", [
    ("2026-12-22", {}, [False, True, True]), ("2026-12-22", dict(through_session="2026-12-22"), [False, True, False]),
    (None, {}, [False] * 3), ("Dec 22", {}, [False] * 3), ("20261222", {}, [False] * 3), (20261222, {}, [False] * 3),
    ("2026-12-22", dict(through_session="soon"), [False] * 3)])
def test_a_flag_applies_from_its_first_session_to_its_last(dated, start, more, expected):
    dated(start, "nyfed_notice", **more)
    assert [experiments.dated("nyfed_notice", day) for day in ("2026-12-21", "2026-12-22", "2026-12-23")] == expected


def test_a_date_without_the_flag_does_nothing_and_an_unknown_name_is_an_error(tmp_path, monkeypatch):
    path = tmp_path / "x.json"
    path.write_text(json.dumps(dict(flags=dict(nyfed_notice="true"), nyfed_notice=dict(from_session="2026-12-01"))))
    monkeypatch.setattr(experiments, "CONFIG", path)
    assert not experiments.dated("nyfed_notice", "2026-12-22")
    with pytest.raises(KeyError):
        experiments.dated("nyfed_notices", "2026-12-22")


# -- the change of the target range -------------------------------------------------------------------------------

def effr(*entries, change=0):
    series = [dict(date=day, rate=rate, target=target) for day, rate, target in entries]
    return dict(run=dict(session=dict(date="2026-12-22")), rates=dict(funding=dict(effr=dict(change_bp=change))),
                rates_history={"nyfed-effr": dict(series=series)})


OLD, HIKED = [3.75, 4.0], [4.0, 4.25]
HIKE = (("2026-12-08", 3.88, OLD), ("2026-12-09", 3.89, OLD), ("2026-12-10", 4.14, HIKED), ("2026-12-11", 4.14, HIKED))


def test_the_line_states_the_step_and_what_it_did_to_the_gap(dated):
    packet, two = effr(*HIKE), {"2026-12-09": 4.78, "2026-12-10": 4.78}
    assert official_rates.target_line(packet, "2026-12-08", "2026-12-11", two) == ""
    dated("2026-12-22", "target_range_line")
    assert official_rates.target_line(packet, "2026-12-08", "2026-12-11", two) == (
        "The Fed raised its target range by 25 bp within these dates: 3.75–4.00% applied on Wed, Dec 9, 4.00–4.25% on "
        "Thu, Dec 10. From the one day to the other EFFR rose 25 bp and the 2-year was unchanged, so the gap fell "
        "25 bp.")
    # without the 2-year on both days: the step and EFFR alone
    assert official_rates.target_line(packet, "2026-12-08", "2026-12-11", {"2026-12-09": 4.78}).endswith(
        "From the one day to the other EFFR rose 25 bp.")


def test_a_cut_a_widened_range_and_two_changes(dated):
    dated("2026-12-22", "target_range_line")
    cut = effr(("2026-12-09", 4.14, HIKED), ("2026-12-10", 3.89, OLD))
    line = official_rates.target_line(cut, "2026-12-09", "2026-12-10", {"2026-12-09": 4.0, "2026-12-10": 3.85})
    assert "lowered its target range by 25 bp" in line and line.endswith(
        "EFFR fell 25 bp and the 2-year fell 15 bp, so the gap rose 10 bp.")
    wider = effr(("2026-12-09", 3.89, OLD), ("2026-12-10", 3.95, [3.75, 4.25]))
    assert "The Fed changed its target range within" in official_rates.target_line(wider, "2026-12-09", "2026-12-10")
    twice = effr(*HIKE, ("2026-12-14", 3.89, OLD))
    assert official_rates.target_line(twice, "2026-12-08", "2026-12-14").count("The Fed ") == 2


@pytest.mark.parametrize("first, last", [("2026-12-10", "2026-12-11"), ("2026-12-08", "2026-12-09")])
def test_a_step_that_is_not_wholly_inside_the_window_is_not_mentioned(dated, first, last):
    dated("2026-12-22", "target_range_line")
    assert official_rates.target_line(effr(*HIKE), first, last) == ""


def test_nothing_is_said_from_a_history_the_page_withheld_or_a_range_that_is_missing(dated):
    dated("2026-12-22", "target_range_line")
    window = ("2026-12-08", "2026-12-11")
    assert official_rates.target_line(effr(*HIKE, change=None), *window) == ""
    assert official_rates.target_line(dict(effr(*HIKE), rates=None), *window) == ""
    assert official_rates.target_line(effr(HIKE[1], ("2026-12-10", 4.14, None), HIKE[3]), *window) == ""


# -- the notice and the list ----------------------------------------------------------------------------------------

def test_the_notice_is_the_terms_own_form_filled_in(dated):
    packet = dict(run=dict(session=dict(date="2026-12-22")))
    rows = [dict(source_id="nyfed-effr"), dict(source_id="treasury"), dict(source_id="nyfed-sofr")]
    assert official_rates.notice(packet, rows, "Amon Hen") is None
    dated("2026-12-22", "nyfed_notice")
    text = official_rates.notice(packet, rows, "Amon Hen")
    assert f"{text['before']} {text['link']} {text['after']}" == (
        "The SOFR and EFFR data is subject to the Terms of Use posted at newyorkfed.org. The New York Fed is not "
        "responsible for publication of the SOFR and EFFR data by Amon Hen, does not sanction or endorse any "
        "particular republication, and has no liability for your use.")
    assert official_rates.notice(packet, rows[:1], "Amon Hen")["before"] == "The EFFR data is subject to the"
    assert official_rates.notice(packet, rows[1:2], "Amon Hen") is None


def test_the_two_absent_measures_join_the_one_list(dated):
    packet, before = dict(run=dict(session=dict(date="2026-12-22"))), ["BLS: late", "Not collected: VIX, DXY"]
    assert official_rates.name_absent(before, packet) is before
    dated("2026-12-22", "absent_credit_liquidity")
    after = ["BLS: late", "Not collected: VIX, DXY, issuer credit spreads, market liquidity"]
    assert official_rates.name_absent(before, packet) == after == official_rates.name_absent(after, packet)
    assert official_rates.name_absent(["BLS: late"], packet) == ["BLS: late"]


def pages(packet):
    markdown, page = render.render(packet, narrative())
    return dict(brief=page, markdown=markdown, amon=render.render(packet, narrative(), target="amon_hen")[1])


def hiked_packet():
    """The synthetic edition with a step of the target range between its last two EFFR entries but one."""
    packet = packet_for()
    series = packet["rates_history"]["nyfed-effr"]["series"]
    for entry in series[:-3]:
        entry["target"] = [entry["target"][0] - 0.25, entry["target"][1] - 0.25]
    packet["coverage"]["limitations"].append("Not automated: VIX, general news search")
    return packet


def test_the_real_pages_carry_all_three_only_from_the_first_session(dated, monkeypatch):
    monkeypatch.setattr(experiments, "active", lambda: [])  # a review replay lists its flags; a published page does not
    packet = hiked_packet()
    session = packet["run"]["session"]["date"]
    names = NEW[:3]
    off = pages(packet)
    dated("2027-01-01", *names)
    assert pages(packet) == off, "an earlier session's page does not change"
    dated(session, *names)
    on = pages(packet)
    for kind, publisher in (("brief", "Market Brief"), ("amon", "Amon Hen")):
        assert "within these dates" not in off[kind] and "posted at newyorkfed.org" not in off[kind]
        assert on[kind].count("The Fed raised its target range by 25 bp within these dates") == 1
        assert on[kind].count(f"data by {publisher}, does not sanction") == 1
        assert "general news search, issuer credit spreads, market liquidity" in on[kind]
    assert "data is subject to the [Terms of Use](<https://www.newyorkfed.org/privacy/termsofuse>) posted at" in (
        on["markdown"]) and "issuer credit spreads" in on["markdown"]
    assert on["brief"].index("posted at newyorkfed.org") > on["brief"].index('id="sources-coverage"')


@pytest.mark.parametrize("name, inner, plain", [
    ("target_range_line", "target_changes", "within these dates"), ("nyfed_notice", "NYFED_NAMES", "does not sanction"),
    ("absent_credit_liquidity", "ABSENT", "issuer credit spreads")])
def test_a_statement_that_fails_is_left_out_and_never_costs_the_page(dated, monkeypatch, capsys, name, inner, plain):
    """With one planted error in any of the three no page came out, a page without an analysis included."""
    packet = hiked_packet()
    monkeypatch.setattr(experiments, "active", lambda: [])
    off = pages(packet)
    dated(packet["run"]["session"]["date"], *NEW[:3])
    on = pages(packet)
    monkeypatch.setattr(official_rates, inner, None)  # not callable, not a list: a fault inside that statement alone
    broken = pages(packet)
    assert "left out (TypeError)" in capsys.readouterr().out
    others = [text for text in ("within these dates", "does not sanction", "issuer credit spreads") if text != plain]
    for kind in ("brief", "amon"):  # the Markdown never had the first of the three
        assert plain in on[kind] and plain not in broken[kind] and all(text in broken[kind] for text in others)
    dated(packet["run"]["session"]["date"], name)
    assert pages(packet) == off
    data_only = dict(reason="r", basis="no_accepted_analysis", checkpoint="PREMARKET",
                     scheduled_at=packet["run"]["target_time"])
    assert plain not in render.render(packet, data_only=data_only)[1]


# -- the readers ------------------------------------------------------------------------------------------------------

def answers(url, deadline):
    return {collect.IORB: IORB, collect.OFR_FSI: FSI}.get(url) or (REPO if collect.OFR_REPO in url else None)


def test_the_official_answers_as_published():
    assert official_background.read_reserve_rate(IORB, TODAY) == dict(
        rate=4.15, for_date="2026-12-22", effective="2026-12-10", updated="2026-12-21")
    repo = official_background.read_repo(REPO, TODAY)
    assert (repo["cleared"]["date"], repo["cleared"]["rate"]) == ("2026-12-21", 4.18)
    assert (repo["triparty"]["date"], repo["triparty"]["rate"]) == ("2026-12-18", 4.15)
    assert round(repo["cleared"]["volume"] / 1e12, 2) == 3.04 and round(repo["triparty"]["volume"] / 1e12, 2) == 1.96
    stress = official_background.read_stress(FSI, TODAY)
    assert (stress["date"], stress["index"], stress["parts"]["Credit"], stress["parts"]["Funding"]) == (
        "2026-12-18", -2.015, -0.752, -0.173)


def iorb(**changes):
    return json.dumps({**json.loads(IORB), **changes})


@pytest.mark.parametrize("text", [
    "[]", iorb(Value=4.15), iorb(Value="4.150"), iorb(Value="n/a"), iorb(EffectiveDate="12/23/2026"),
    iorb(LastUpdated="12/23/2026"), iorb(ForDate="2026-12-22"), iorb(ForDate="1/22/2027"), iorb(Extra=1)])
def test_a_reserve_rate_file_that_is_not_as_published_is_refused(text):
    with pytest.raises(SourceError):
        official_background.read_reserve_rate(text, TODAY)


def repo_with(change):
    raw = json.loads(REPO)
    change(raw)
    return json.dumps(raw)


RATE, VOLUME = collect.OFR_REPO_SERIES[:2]


@pytest.mark.parametrize("change", [
    lambda raw: raw.pop(RATE), lambda raw: raw.update(other=raw[RATE]),
    lambda raw: raw[VOLUME]["metadata"]["unit"].update(magnitude=6),
    lambda raw: raw[RATE]["metadata"]["unit"].update(name="Basis Points"),
    lambda raw: raw[RATE]["metadata"]["description"].update(vintage="Final"),
    lambda raw: raw[RATE]["metadata"].update(mnemonic=VOLUME),
    lambda raw: raw[RATE]["timeseries"]["aggregation"].pop(),
    lambda raw: raw[RATE]["timeseries"]["aggregation"].append(["2026-12-21", "4.18"]),
    lambda raw: raw[RATE]["timeseries"]["aggregation"].append(["2026-12-21", 41.8]),
    lambda raw: [raw[i]["timeseries"].update(aggregation=[], disclosure_edits=[]) for i in (RATE, VOLUME)]])
def test_a_repo_answer_that_is_not_as_published_is_refused(change):
    with pytest.raises(SourceError):
        official_background.read_repo(repo_with(change), TODAY)


def test_a_day_the_publisher_withheld_stays_blank_and_is_not_replaced_by_the_day_before():
    def withhold(raw):
        for ident in (RATE, VOLUME):
            raw[ident]["timeseries"]["aggregation"].pop()
            raw[ident]["timeseries"]["disclosure_edits"].append(["2026-12-21", None])
    assert official_background.read_repo(repo_with(withhold), TODAY)["cleared"] == dict(
        date="2026-12-21", rate=None, volume=None)


@pytest.mark.parametrize("text", [
    "", FSI.splitlines()[0], FSI.replace("Credit", "Credits"), FSI.replace("-2.015", "-2.115"),
    FSI + "2026-12-18,-2.015,-0.752,-0.344,-0.305,-0.173,-0.441,-0.995,-0.583,-0.437\n", FSI + "2026-12-21,1\n"])
def test_a_stress_file_that_is_not_as_published_is_refused(text):
    with pytest.raises(SourceError):
        official_background.read_stress(text, TODAY)


def test_only_the_three_exact_addresses_are_ever_asked_for():
    urls = [url for _, _, url, _ in official_background.requests(TODAY)]
    assert all(map(collect.allowed, urls)) and urls[1].endswith("start_date=2026-12-01")
    for url in ("https://data.financialresearch.gov/v1/series/dataset?dataset=repo", urls[1] + "&end_date=2026-12-02",
                "https://www.financialresearch.gov/", urls[2] + "?x=1", urls[2].replace("https", "http")):
        assert not collect.allowed(url)


# -- the record and the rows --------------------------------------------------------------------------------------

def background_packet(**funding):
    rates = dict(sofr=dict(date="2026-12-21", rate=4.17), effr=dict(date="2026-12-21", rate=4.14, target=HIKED))
    return dict(run=dict(run_id="r1", target_time="2026-12-22T15:02:00+00:00", session=dict(date="2026-12-22")),
                rates=dict(funding={**rates, **funding}))


def clock():
    return official_background.datetime.fromisoformat("2026-12-22T15:03:00+00:00")


def test_each_item_stands_or_fails_alone_and_says_why():
    def broken(url, deadline):
        if url == collect.OFR_FSI:
            raise SourceError("HTTP 503")
        if url == collect.IORB:
            raise RuntimeError("surprise")
        return answers(url, deadline)
    record = official_background.resolve(background_packet(), broken, clock)
    assert set(record["items"]) == {"repo"}
    assert [(s["id"], s["status"], s["reason"]) for s in record["sources"]] == [
        ("reserve_rate", "UNAVAILABLE", "unreadable answer (RuntimeError)"), ("repo", "AVAILABLE", ""),
        ("stress", "UNAVAILABLE", "HTTP 503")]
    assert len(record["sources"][1]["sha256"]) == 64 and json.dumps(record, allow_nan=False)


def test_a_host_that_never_answers_is_left_behind(monkeypatch):
    monkeypatch.setattr(official_background, "EACH", 0.05)
    started = official_background.time.monotonic()
    record = official_background.resolve(background_packet(), lambda url, deadline: official_background.time.sleep(5))
    assert official_background.time.monotonic() - started < 2 and not record["items"]


def test_keep_writes_nothing_when_off_and_never_raises(tmp_path, dated):
    assert official_background.keep(tmp_path, background_packet(), answers) is None and not list(tmp_path.iterdir())
    dated("2026-12-22", "official_background")
    assert official_background.keep(tmp_path / "gone", background_packet(), answers) is None
    record = official_background.keep(tmp_path, background_packet(), answers)
    assert json.loads((tmp_path / official_background.FILE).read_text()) == record


def test_the_rows_each_carry_their_own_date(dated):
    dated("2026-12-22", "official_background")
    packet = background_packet()
    view = official_background.view(official_background.resolve(packet, answers, clock), packet)
    assert [(r["name"], r["date"], r["value"], r["text"]) for r in view["rows"]] == [
        ("Reserve rate", "Tue, Dec 22", "4.15%",
         "in force since Thu, Dec 10; SOFR 2 bp above on Mon, Dec 21"),
        ("Cleared repo", "Mon, Dec 21", "4.18%", "$3.04 trillion"),
        ("Tri-party", "Fri, Dec 18", "4.15%", "$1.96 trillion"),
        ("Stress index", "Fri, Dec 18", "−2.02", "credit part −0.75, funding part −0.17")]
    assert view["missing"] == ""


def test_what_is_missing_old_or_inconsistent_is_named_not_shown(dated):
    dated("2026-12-22", "official_background")
    packet = background_packet()
    record = official_background.resolve(packet, answers, clock)
    del record["items"]["stress"]
    record["items"]["repo"]["triparty"]["date"] = "2026-12-11"
    record["items"]["repo"]["cleared"].update(rate=None, volume=None)
    record["items"]["reserve_rate"]["rate"] = 4.65
    view = official_background.view(record, packet)
    assert [(r["name"], r["value"]) for r in view["rows"]] == [("Cleared repo", "not published")]
    assert view["missing"] == (
        "Not available for this edition: The rate on reserve balances: it does not lie in the target range on this "
        "page; Tri-party: the latest is for Fri, Dec 11, too old to show; The financial stress index.")


def test_sofr_is_compared_only_with_the_rate_in_force_on_its_own_day(dated):
    dated("2026-12-22", "official_background")
    packet = background_packet(sofr=dict(date="2026-12-09", rate=3.92), effr=None)
    row = official_background.view(official_background.resolve(packet, answers, clock), packet)["rows"][0]
    assert row["text"] == "in force since Thu, Dec 10"


@pytest.mark.parametrize("change", [dict(run_id="other"), dict(target_time="x"), dict(schema="x"), dict(items=None)])
def test_another_runs_or_a_damaged_record_shows_nothing(dated, change):
    dated("2026-12-22", "official_background")
    packet = background_packet()
    record = official_background.resolve(packet, answers, clock)
    assert official_background.view({**record, **change}, packet) is None
    dated("2026-12-23", "official_background")
    assert official_background.view(record, packet) is None


def test_the_block_reaches_the_native_page_only_and_from_the_runs_own_archive(dated, tmp_path):
    packet = packet_for()
    packet["run"]["run_id"] = "r1"
    dated(packet["run"]["session"]["date"], "official_background")
    record = official_background.resolve(packet, answers, clock)
    path = tmp_path / "run.zip"
    with ZipFile(path, "w") as archive:
        archive.writestr(f"r1/{official_background.FILE}", json.dumps(record))
    assert official_background.from_archive(path) == record
    assert official_background.from_archive(tmp_path / "none.zip") is None
    rows = [dict(name="Cleared repo", date="Mon", value="4.18%", text="$3.04 trillion", detail="d")]
    desk = dict(official_background=dict(rows=rows, note="n", missing="", sources=[dict(name="s", url="https://x")]))
    page = render.render(packet, narrative(), target="amon_hen", desk=desk)[1]
    assert page.index('id="funding"') < page.index('id="official-background"') and "$3.04 trillion" in page
    assert render.render(packet, narrative(), target="amon_hen")[1].count("official-background") == 0
    with pytest.raises(ValueError):
        render.render(packet, narrative(), desk=desk)


# -- a whole run --------------------------------------------------------------------------------------------------

def run_day(monkeypatch, root, choose=None):
    from test_contract import edition_response
    from test_synopsis import edition_profile, paid_wire

    # one run identity: the request carries the evidence hash, and the evidence names its run
    monkeypatch.setattr("market_brief.cli.uuid.uuid4", lambda: SimpleNamespace(hex="0" * 32))
    day, calls = Day(monkeypatch, root), []
    if choose:
        choose()

    def build(packet, context):
        value = edition_response(edition_profile(packet["run"]["checkpoint"]), context)
        value["mode"] = "LIVE"
        set_opening(value)
        return value
    paid_wire(day, build, calls)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    folder, = {p.parent for p in Path(root).rglob("evidence.json")}
    return calls, folder


def test_a_whole_paid_run_sends_the_same_bytes_and_keeps_the_record_after_the_edition(monkeypatch, tmp_path, dated):
    off, plain = run_day(monkeypatch, tmp_path / "off")
    order = []

    def watched(url, deadline):
        order.append(url)
        assert (folder_of(tmp_path / "on") / "metadata.json").is_file(), "asked for only when the run is on record"
        return answers(url, deadline) if url != collect.IORB else (_ for _ in ()).throw(OSError("down"))
    monkeypatch.setattr(official_background.keep, "__defaults__", (watched,))
    on, folder = run_day(monkeypatch, tmp_path / "on", lambda: dated(TUE, *NEW))
    assert json.dumps(on, sort_keys=True) == json.dumps(off, sort_keys=True) and len(on) == 1
    assert len(order) == 3 and (folder / official_background.FILE).is_file()
    assert not (plain / official_background.FILE).exists()
    assert json.loads((folder / "metadata.json").read_text())["validation"] == "PASS"


def test_a_page_without_an_analysis_keeps_the_record_too(monkeypatch, tmp_path, dated):
    """`keep` ran only after an accepted run, so the rows were missing on the page of every rejected morning."""
    from test_data_only_recovery import rejecting

    def published(root):
        day = Day(monkeypatch, root)
        rejecting(day)
        assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
        folder = folder_of(root)
        assert json.loads((folder / "metadata.json").read_text())["publication"] == "DATA_ONLY"
        return folder

    def watched(url, deadline):
        assert (folder_of(tmp_path / "on") / "metadata.json").is_file(), "asked for only when the run is on record"
        return answers(url, deadline)
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.setattr(official_background.keep, "__defaults__", (watched,))
    assert not (published(tmp_path / "off") / official_background.FILE).exists()
    dated(TUE, "official_background")
    folder = published(tmp_path / "on")
    record = json.loads((folder / official_background.FILE).read_text())
    assert record["run_id"] == folder.name and len(record["sources"]) == 3


def folder_of(root):
    folder, = {p.parent for p in Path(root).rglob("evidence.json")}
    return folder
