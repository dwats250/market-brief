"""`subject_blocks` (flag, off): the chosen subject on an edition of the reading desk, the page behind it, and what the
session record is told of both (MI-CHRISTMAS-04). The replay is the real one, on two invented archives of one day."""
import json

import pytest
from test_amon_subject_pages import part, section
from test_amon_subjects import made, row
from test_session_facts import DAY, desk  # noqa: F401 (a fixture)

from market_brief import (
    amon_composition,
    amon_replay,
    amon_subject_detail,
    amon_subjects,
    beneath,
    experiments,
    session_facts,
)

AT = f"{DAY}T15:01:30+00:00"
SLUG = f"beneath-{DAY}"
OPEN, LATER = f"editions/{DAY}-open-30m/", f"editions/{DAY}-hourly-1100/"
LINK = f'Look closer <a href="{SLUG}/index.html">Beneath the index</a>'


def record(spy=0.8, rights="cleared", detail=None, **more):
    """One record of `beneath` as its desk hands it over; `detail` is the record of the page behind it."""
    rows = [row("S&P 500 fund", spy, at=AT), row("Equal-weight fund", -0.3, at=AT)]
    told = [dict(symbol="SPY", label=rows[0]["label"], value=spy, unit="%", at=AT),
            dict(symbol="RSP", label=rows[1]["label"], value=-0.3, unit="%", at=AT)]
    return made("beneath", rows=rows, as_of=AT, baseline="2027-02-09 close", instrument="RSP",
                source=dict(id="alpaca-iex", rights=rights), rule="beneath.v2", title="Beneath the index",
                sentence="The index rose, but its average company fell.", limit="The average company is a fund.",
                parts=[dict(rule="P1", key="other", rows=told)],
                detail=dict(slug=SLUG, exists=False, **(dict(page=detail) if detail else {}))) | more


def page(**changes):
    """An invented page behind that record."""
    return dict(
        schema=amon_subject_detail.SCHEMA, slug=SLUG, kind="intraday", session=DAY, as_of=AT,
        baseline="2027-02-09 close", edition=dict(clock=f"{DAY}T15:02:00+00:00"),
        source=dict(id="invented", rights="cleared"), title="The index rose, its average company fell",
        dek="An invented page.", observed_note="500 of 503 stocks", sources="Invented figures.",
        sections=[section("width", figures=[dict(type="shares", alt="Energy 5 percent", rows=[
            row("Energy", 5.0, at=AT)])]), section("limits", basis=None, fine=["One reading."])]) | changes


def became():
    return dict(state="turned", sentence="The index has turned: it was up 0.80% and is up 0.90%.", rows=[dict(
        label="S&P 500 fund", symbol="SPY", then=0.8, now=0.9, then_at=AT, now_at=f"{DAY}T16:01:30+00:00", unit="%",
        horizon="since_read", basis="measured")])


@pytest.fixture
def wired(desk, tmp_path, monkeypatch):  # noqa: F811
    """`build(record, ...)`: the pages and the facts of the day with the switch on, or as `on` and `start` have it."""
    committed = json.loads(experiments.CONFIG.read_text())
    numbers = iter(range(9))

    def build(found, on=True, start=DAY, composed=False):
        path = tmp_path / "flags.json"
        path.write_text(json.dumps(dict(
            committed, flags=dict(committed["flags"], subject_blocks=on, beneath_records=True,
                                  brief_composition=composed),
            subject_blocks=dict(from_session=start), beneath=dict(from_session=DAY, rights="cleared"))))
        monkeypatch.setattr(experiments, "CONFIG", path)
        monkeypatch.setattr(beneath, "read", lambda archive: dict(
            session=DAY, checkpoint="OPEN_30M" if archive.name == "a.zip" else "HOURLY_1100"))
        monkeypatch.setattr(beneath, "desk", lambda stored, *a: found and (
            dict(records=[found], followed=[]) if stored["checkpoint"] == "OPEN_30M"
            else dict(records=[], followed=[dict(record=found, now=became())])))
        real = amon_replay.inputs

        def measured(*a):
            edition = real(*a)
            edition["meta"]["beneath"] = dict(status="measured")
            return edition
        monkeypatch.setattr(amon_replay, "inputs", measured)
        monkeypatch.setattr("market_brief.amon_ledger.inputs", measured, raising=False)
        facts = tmp_path / f"facts-{next(numbers)}"
        _, pages = desk(facts)
        monkeypatch.setattr(amon_replay, "inputs", real)
        return ({name: data.decode() for name, data in pages.items()},
                {p.stem[11:]: json.loads(p.read_text()) for p in facts.iterdir()})
    return build


def test_the_committed_flag_is_off_and_has_no_date():
    listed = json.loads(experiments.CONFIG.read_text())
    assert listed["flags"]["subject_blocks"] is False and listed["subject_blocks"] == dict(from_session=None)


@pytest.mark.parametrize("on, start", [(False, DAY), (True, None), (True, "2027-02-11"), (True, "soon")])
def test_blocks_off_change_no_byte(wired, on, start):
    plain, _ = wired(None, on=on, start=start)
    pages, facts = wired(record(detail=page()), on=on, start=start)
    assert pages == plain
    assert facts["OPEN_30M"]["subjects"][0]["key"] == "beneath"  # the silent record goes on without the page


def test_the_block_stands_after_the_lead_and_before_the_rest(wired):
    pages, _ = wired(record())
    text = pages[OPEN + "index.html"]
    assert text.count('<aside class="subject" id="subject-beneath"') == 1 and ".subject" in text
    assert text.index("The take</span>") < text.index('id="subject-beneath"') < text.index('<div class="read')
    assert "Look closer" not in text and SLUG + "/index.html" not in text  # no page behind it was written


def test_a_refresh_shows_the_line_and_no_block(wired):
    pages, _ = wired(record())
    for name in (LATER + "index.html", "index.html"):
        assert pages[name].count('<div class="followed"') == 1 and "<aside class=\"subject\"" not in pages[name]
        assert "The index has turned" in pages[name]


def test_a_print_that_differs_names_both_clocks(wired):
    pages, _ = wired(record(spy=1.4))
    assert "Read at 8:01 AM. This page’s other figure for the S&amp;P 500 fund, +0.80%, was read at 8:02 AM." in pages[
        OPEN + "index.html"]


def test_opened_comes_from_the_sessions_opening_edition(wired):
    """The later page repeats the opening figure; where the opening edition printed another, it says so. The replay is
    handed no session record for it."""
    now = became()
    pages, _ = wired(record(spy=1.4))
    assert "own figure for the S&amp;P 500 fund was" not in pages[LATER + "index.html"]
    now["rows"][0]["then"] = 1.4
    now["sentence"] = "The index has turned: it was up 1.40% and is up 0.90%."
    chosen = amon_replay.subject_choice(*asked(dict(record(spy=1.4), followed=now)))
    line, = amon_subjects.compose(chosen["choice"], clock=f"{DAY}T16:02:00+00:00")["followed"]
    assert "The opening edition’s own figure for the S&P 500 fund was +0.80%, read at 8:02 AM" in line["clocks"]


def test_a_later_page_is_handed_what_its_sessions_opening_edition_printed(wired, monkeypatch):
    turned = became()
    turned["rows"][0]["then"], turned["sentence"] = 1.4, "The index has turned: it was up 1.40% and is up 0.90%."
    monkeypatch.setitem(globals(), "became", lambda: turned)
    pages, _ = wired(record(spy=1.4))
    assert "own figure for the S&amp;P 500 fund was +0.80%, read at 8:02 AM" in pages[LATER + "index.html"]


def asked(found):
    """What `subject_choice` is asked of a later edition: its packet, its headline, the records, the opening packet."""
    from test_session_facts import whole
    return whole(DAY, dict(SPY=0.9), "HOURLY_1100"), "A headline", [found], whole(DAY, dict(SPY=0.8))


@pytest.mark.parametrize("given", ["private rights", "none"])
def test_a_record_that_may_not_be_printed_changes_nothing(wired, given):
    plain, _ = wired(None)
    pages, facts = wired(record(rights="private", detail=page()) if given != "none" else None)
    assert pages == plain
    if given != "none":  # but the day page may not say that nothing was marked
        assert [(s["key"], s["rights"], s["drawn"]) for s in facts["OPEN_30M"]["subjects"]] == [
            ("beneath", "private", False)]
        assert "rights are not cleared" in facts["OPEN_30M"]["subject_why"]


def test_root_and_edition_each_link_to_the_page_that_was_written(desk, wired, monkeypatch):  # noqa: F811
    pages, _ = wired(record(detail=page()))
    assert LINK in pages[OPEN + "index.html"] and OPEN + SLUG + "/index.html" in pages
    # The root is the newest edition drawn again: here the opening one, with the later one not yet there.
    entries = amon_replay_entries_first(monkeypatch)
    pages, _ = wired(record(detail=page()))
    assert entries and f'<a href="{OPEN}{SLUG}/index.html">Beneath the index</a>' in pages["index.html"]
    assert LINK in pages[OPEN + "index.html"] and OPEN + SLUG + "/index.html" in pages


def amon_replay_entries_first(monkeypatch):
    """The list of editions, cut to the first one."""
    from market_brief import amon_ledger
    real, seen = amon_ledger.manifest_entries, []

    def first(manifest):
        seen.append(manifest)
        return real(manifest)[:1]
    monkeypatch.setattr(amon_ledger, "manifest_entries", first)
    return [seen]


def test_the_page_behind_leads_back_to_its_edition_or_to_its_day(wired, monkeypatch):
    pages, _ = wired(record(detail=page()))
    assert '<a href="../index.html">← Back to the 8:02 AM edition</a>' in pages[OPEN + SLUG + "/index.html"]
    real = experiments.dated
    monkeypatch.setattr(experiments, "dated", lambda name, *a: name == "edition_close" or real(name, *a))
    monkeypatch.setattr(experiments, "enabled", lambda name, inner=experiments.enabled: (
        name == "edition_close" or inner(name)))
    pages, _ = wired(record(detail=page()))
    assert f'<a href="../../../sessions/{DAY}/index.html">← The whole of Wednesday</a>' in pages[
        OPEN + SLUG + "/index.html"]


@pytest.mark.parametrize("detail", [page(title="x" * 61), page(slug="other"), dict(schema="x"), 3])
def test_a_refused_detail_leaves_a_block_without_its_link(wired, detail):
    pages, facts = wired(record(detail=detail))
    text = pages[OPEN + "index.html"]
    assert 'id="subject-beneath"' in text and "Look closer" not in text
    assert not [name for name in pages if SLUG in name] and "its page:" in facts["OPEN_30M"]["subject_why"]


@pytest.mark.parametrize("where", ["select", "compose", "the page behind it"])
def test_a_failure_costs_the_subject_and_never_the_edition(wired, monkeypatch, where):
    plain, _ = wired(None)
    owner, name = dict(select=(amon_subjects, "select"), compose=(amon_subjects, "compose")).get(
        where, (amon_subject_detail, "render"))
    monkeypatch.setattr(owner, name, lambda *a, **k: {}["x"])
    pages, facts = wired(record(detail=page()))
    if where == "the page behind it":
        assert 'id="subject-beneath"' in pages[OPEN + "index.html"] and "Look closer" not in pages[OPEN + "index.html"]
    else:
        assert pages == plain
        assert (facts["OPEN_30M"]["subjects"], facts["OPEN_30M"]["subject_rules"]) == ([], "failed")


def test_the_chosen_subject_and_the_reason_go_to_the_facts(wired):
    _, facts = wired(record())
    found = facts["OPEN_30M"]
    assert found["subjects"][0]["key"] == "beneath" and found["subjects"][0]["drawn"] and found["subject_why"]
    assert found["subjects"][0]["said"] == "The index rose, but its average company fell."
    assert [r["symbol"] for r in found["subjects"][0]["rows"]] == ["SPY", "RSP"]
    assert facts["HOURLY_1100"]["subjects"] == []


def test_the_record_holds_the_figure_that_the_page_prints(wired):
    """A close print of the page takes the record's place in block and sentence alike; so it does in the facts."""
    pages, facts = wired(record(spy=0.84))
    text = pages[OPEN + "index.html"]
    block = text[text.index('id="subject-beneath"'):text.index("</aside>", text.index('id="subject-beneath"'))]
    assert "+0.80%" in block and "0.84" not in block
    assert facts["OPEN_30M"]["subjects"][0]["rows"][0] == dict(
        symbol="SPY", value=0.8, unit="%", baseline="2027-02-09 close", source="alpaca-iex",
        at=f"{DAY}T15:02:00+00:00")


def test_a_subject_that_is_drawn_is_no_standout_as_well():
    index = dict(key="SPX", name="S&P 500", status="measured", proxy="SPY", adv_display="33%", move={},
                 verdict=dict(key="divergent", label="Index and members apart"))
    view = dict(participation_view=dict(indexes=[index]))
    line = dict(group="Oil", key="subject-oil", text="Oil fell.", detail="A fund.", when="8:01 AM")
    assert [r["key"] for r in amon_composition.standouts(view)] == ["participation-SPX"]
    named = dict(view, subjects=dict(drawn=["beneath"], lines=[line]))
    assert amon_composition.standouts(named) == [line]
    both = dict(view, subjects=dict(drawn=["oil"], lines=[dict(line, key=str(n)) for n in range(3)]))
    assert [r["key"] for r in amon_composition.standouts(both)] == ["0", "1", "2"]  # still three at most


def test_a_subject_in_a_line_is_recorded_and_no_subject_of_the_day(wired):
    """The headline names it already: it stands as a line, is not chosen, and the day page has no finding of it."""
    from session_cases import case, play
    found = made("oil", rows=[row("Oil", -3.0, at=AT)], as_of=AT, baseline="2027-02-09 close", status="line",
                 parts=[dict(rule="O", rows=[dict(symbol="USO", label="Oil", value=-3.0, unit="%", at=AT)])])
    pages, facts = wired(found, composed=True)
    kept, = facts["OPEN_30M"]["subjects"]
    assert kept["drawn"] is False and "Something oil moved." in pages[OPEN + "index.html"]
    line = next(row for row in play(case("OPEN_30M", 0.8, subjects=[kept]))[DAY] if row["kind"] == "subject")
    assert line["page"] is False


def test_the_page_behind_goes_on_the_record_of_no_page_twice(wired):
    """The record of the page behind a subject is handed over inside the subject and never read as part of it."""
    detail = page()
    part(detail, "width")["text"] = ["A safe day."]  # refused on its own page, and only there
    pages, _ = wired(record(detail=detail))
    assert 'id="subject-beneath"' in pages[OPEN + "index.html"] and "Look closer" not in pages[OPEN + "index.html"]


def test_facts_without_the_switch_are_what_they_were(wired):
    _, facts = wired(record(), on=False)
    assert "drawn" not in facts["OPEN_30M"]["subjects"][0] and facts["OPEN_30M"]["subject_why"] is None
    assert session_facts.SCHEMA == "session-facts/1"
