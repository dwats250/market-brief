"""One sentence of S&P 500 breadth at the open (`breadth_line`): what is kept of a Lab record, what is refused, and
that nothing at all changes while the switch is off. Every figure here is made up."""
import copy
import json

import pytest

from market_brief import amon_replay, breadth_line, experiments, render

RECORD = {
    "utc": "2026-12-23T15:00:04+00:00", "et": "2026-12-23 10:00:04 EST", "checkpoint": "OPEN30", "errors": {},
    "tape": {"prev_close_date": "2026-12-22"},
    "breadth": {"SPX": {"adv%": 78.3, "median%": 0.644, ">+1%": 160, "<-1%": 20, "successfully_quoted_count": 498,
                        "requested_constituent_count": 503, "asof": "2026-12-23 09:55:00-05:00",
                        "prev_close_date": "2026-12-22", "missing_tickers": [f"M{i}" for i in range(498, 503)],
                        "quote_times": {f"M{i}": "2026-12-23 09:55:00-05:00" for i in range(498)}}}}
RUN = dict(checkpoint="OPEN_30M", target_time="2026-12-23T15:02:20+00:00",
           session=dict(date="2026-12-23", previous_session="2026-12-22", trading_day=True))


@pytest.fixture
def switch(tmp_path, monkeypatch):
    def write(on=True, start="2026-12-23", through=None):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps(dict(flags=dict(breadth_line=on), breadth_line=dict(
            from_session=start, through_session=through))))
        monkeypatch.setattr(experiments, "CONFIG", path)
    write()
    return write


def kept(change=None):
    record = copy.deepcopy(RECORD)
    if change:
        change(record)
    return breadth_line.extract(json.dumps(record).encode(), "2026-12-23")


def page(value=None, **run):
    return breadth_line.view(kept() if value is None else value, dict(run=RUN | run))


def test_the_switch_is_off_as_committed():
    assert experiments.load()["breadth_line"] is False and breadth_line.starts() is None
    assert breadth_line.view(kept(), dict(run=RUN)) is None


def test_the_sentence_has_two_numbers_and_no_verdict(switch):
    shown = page()
    assert shown["text"] == ("At 10:00 AM ET, 78% of S&P 500 stocks were above their previous close, and the median "
                             "stock was up 0.64%.")
    assert "498 of 503 stocks" in shown["basis"] and "10:00 AM ET" in shown["basis"]
    assert shown["basis"].endswith("The read was written without it.")
    assert "read" not in breadth_line.view(kept(), dict(run=RUN), read=False)["basis"]
    down = page(kept(lambda r: r["breadth"]["SPX"].update({"median%": -1.18})))
    assert "the median stock was down 1.18%." in down["text"]
    assert "was unchanged." in page(kept(lambda r: r["breadth"]["SPX"].update({"median%": -0.004})))["text"]


def test_a_forming_bar_may_carry_the_minute_of_the_capture(switch):
    assert kept(lambda r: r["breadth"]["SPX"].update(asof="2026-12-23 10:00:00-05:00"))["status"] == "measured"


def _spx(**change):
    return lambda r: r["breadth"]["SPX"].update({k.replace("_pct", "%"): v for k, v in change.items()})


def _quoted(count, at="2026-12-23 09:55:00-05:00"):
    """`count` members with a price at `at`, the other quoted ones with none."""
    return _spx(quote_times={f"M{i}": at if i < count else None for i in range(498)})


@pytest.mark.parametrize("change,reason", [
    (lambda r: r.update(checkpoint="CLOSE"), "not the 10:00 record"),
    (lambda r: r.update(errors={"breadth": "timeout"}), "names an error"),
    (_spx(asof="2026-12-22 15:55:00-05:00"), "another session"),
    (_spx(asof="2026-12-23 09:25:00-05:00"), "before the regular open"),
    (lambda r: r.update(utc="2026-12-23T15:30:00+00:00"), "too old"),
    (_spx(asof="2026-12-23 10:05:00-05:00"), "after the capture"),
    (_spx(successfully_quoted_count=440), "fewer than 90%"),
    (_spx(adv_pct=None), "a figure is missing"),
    (_spx(adv_pct=float("nan")), "a figure is missing"),
    (_spx(successfully_quoted_count=True), "a figure is missing"),
    (_spx(adv_pct=140.0), "plausible range"),
    (_spx(asof="2026-12-23 09:55:00"), "unreadable"),
    (lambda r: r.pop("breadth"), "unreadable"),
    (_spx(quote_times={f"M{i}": f"2026-12-23 {'09:30' if i else '09:55'}:00-05:00" for i in range(498)}),
     "fewer than 90% of the members have a price"),
    (_quoted(452), "fewer than 90% of the members have a price"),
    (_quoted(498, "2026-12-23 10:05:00-05:00"), "fewer than 90% of the members have a price"),     # after the capture
    (_quoted(498, "2026-12-23 09:55:00"), "fewer than 90% of the members have a price"),           # no zone: no time
    (_quoted(498, None), "fewer than 90% of the members have a price"),
    (lambda r: r["breadth"]["SPX"].pop("quote_times"), "unreadable"),
    # The tape's date is another download's.
    (lambda r: r["breadth"]["SPX"].pop("prev_close_date"), "does not say which close"),
    (_spx(prev_close_date=None), "does not say which close"),
    (_spx(prev_close_date="yesterday"), "unreadable"),
])
def test_a_record_that_fails_a_gate_is_kept_as_absent_with_its_reason(switch, change, reason):
    found = kept(change)
    assert found["status"] == "absent" and reason in found["reason"] and "adv_pct" not in found
    assert page(found) is None


def test_ninety_percent_of_the_members_with_a_recent_price_is_enough(switch):
    assert kept(_quoted(453))["status"] == "measured"
    # A name the Lab lists as missing is not a member with a price, whatever time is written beside it.
    assert kept(lambda r: (_quoted(453)(r), r["breadth"]["SPX"].update(missing_tickers=["M0"])))["status"] == "absent"


@pytest.mark.parametrize("raw", [None, b"", b"{", b"[]", b"null", b"\xff\xfe", b"[" * 100_000])
def test_no_record_or_a_broken_one_never_raises(switch, raw):
    found = breadth_line.extract(raw, "2026-12-23")
    assert found["status"] == "absent" and page(found) is None


def test_only_the_opening_page_of_its_own_session_from_the_start_date(switch):
    assert page(checkpoint="CLOSE_1M") is None and page(checkpoint="OPEN_1M") is None
    assert page(target_time="2026-12-23T15:00:03+00:00") is None      # before the capture: never a later reading
    assert page(target_time="2026-12-23T15:20:05+00:00") is None      # and never an old one
    session = RUN["session"]
    assert page(session=session | dict(date="2026-12-24")) is None
    assert page(session=session | dict(previous_session="2026-12-21")) is None   # another day's close was the base
    assert page(session=session | dict(trading_day=False)) is None
    for start in ("2026-12-24", None, "soon", 5):
        switch(start=start)
        assert page() is None
    switch(on=False)
    assert page() is None


def test_a_last_session_stops_later_pages_and_leaves_earlier_ones(switch):
    switch(through="2026-12-23")
    assert page() is not None
    switch(start="2026-12-01", through="2026-12-22")
    assert page() is None


@pytest.mark.parametrize("bad", [[], "x", {}, dict(schema="other"), {**kept(), "adv_pct": "78"},
                                 {**kept(), "captured_at": 5}, {**kept(), "adv_pct": float("inf")},
                                 {**kept(), "adv_pct": 10 ** 400}, {**kept(), "median_pct": float("nan")},
                                 {**kept(), "adv_pct": 178.3}])
def test_a_bad_kept_file_gives_no_sentence(switch, bad):
    assert page(bad) is None


def test_the_desk_reads_only_the_kept_file_of_the_session(switch, tmp_path):
    edition = dict(packet=dict(run=RUN), kwargs=dict(interpretation=dict()))
    assert amon_replay.desk_views([edition], tmp_path) == [None]
    assert amon_replay.desk_views([edition], tmp_path, breadth_dir=tmp_path) == [dict(breadth_line=None)]
    (tmp_path / "2026-12-23.json").write_text(json.dumps(kept()))
    views = amon_replay.desk_views([edition], tmp_path, breadth_dir=tmp_path)
    assert views[0]["breadth_line"]["text"].startswith("At 10:00 AM ET, 78% of")
    assert views[0]["breadth_line"]["basis"].endswith("written without it.")
    switch(on=False)
    assert amon_replay.desk_views([edition], tmp_path, breadth_dir=tmp_path) == [None]


@pytest.mark.parametrize("raw", [b"", b'{"schema": "mb-brea', b"\xff\xfe\x00", b"[]", b"[" * 100_000, None])
def test_a_damaged_kept_file_leaves_the_sentence_out_and_never_stops_the_replay(switch, tmp_path, raw):
    edition = dict(packet=dict(run=RUN), kwargs=dict(interpretation=dict()))
    path = tmp_path / "2026-12-23.json"
    path.mkdir() if raw is None else path.write_bytes(raw)
    assert amon_replay.desk_views([edition], tmp_path, breadth_dir=tmp_path) == [dict(breadth_line=None)]
    path.rmdir() if raw is None else path.unlink()
    path.write_text(json.dumps(kept()))
    path.chmod(0)
    assert amon_replay.desk_views([edition], tmp_path, breadth_dir=tmp_path) == [dict(breadth_line=None)]


def test_the_block_is_escaped_and_absent_without_a_view():
    from market_brief.evidence import ROOT
    text = (ROOT / "templates/_amon_breadth_line.html.j2").read_text()
    assert text.count("\n") == 1 and "safe" not in text and "breadth_line" in render.DESK_VIEWS
    for name in ("brief.html.j2", "_amon_composed.html.j2"):
        assert '{% if breadth_line' in (ROOT / "templates" / name).read_text()
