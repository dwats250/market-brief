"""Less of the same number on a phone (MI-FOUNDATION-03, `compact_reading`)."""
import re

import pytest

from market_brief import amon_compact


def test_the_gap_states_its_range_or_what_makes_it_extreme():
    h = dict(low=dict(text="31 bp"), high=dict(text="62 bp"), count=44, first_date="Oct 26", extreme="")
    assert amon_compact.gap_range(h) == "over the last 44 Treasury entries, since Oct 26, it ranged from 31 bp to 62 bp"
    assert amon_compact.gap_range(dict(h, extreme="lowest")) == (
        "lowest of 44 Treasury entries since Oct 26; the high was 62 bp")


def view(support=("MSFT", "QQQ"), since=("MSFT", "QQQ"), latest=("QQQ",), **extra):
    return dict(dict(carried=True, take=dict(refs=[dict(id=f"{s}-intraday", display="x") for s in support]),
                     since_analysis=dict(rows=[dict(id=f"{s}-intraday", before=dict(display="x")) for s in since],
                                         gaps=[]),
                     composition=dict(latest=dict(rows=[dict(anchor_id=f"evidence-{s}-intraday") for s in latest]))),
                **extra)


def test_each_then_and_now_pair_stands_once():
    shown, since = amon_compact.once(view())
    assert shown and [r["id"] for r in since["rows"]] == ["MSFT-intraday"]
    assert since["rows"][0]["before"]["anchor_id"] == "interpretation-evidence-MSFT-intraday"


@pytest.mark.parametrize("page", [view(support=("MSFT", "GLD")), view(support_rates=True), view(support=())])
def test_a_supporting_value_the_page_shows_nowhere_else_keeps_its_box(page):
    assert amon_compact.once(page)[0] is False


def test_a_page_with_its_own_read_is_left_alone():
    page = view(carried=False)
    assert amon_compact.once(page) == (False, page["since_analysis"])
    assert amon_compact.once(view(since=("QQQ",)))[1] is None  # Latest prints already shows it all


def test_the_backdrop_box_goes_only_when_the_same_figure_stands_below():
    cell, below = dict(display="+14 bp"), dict(history=dict(change="+14 bp"))
    assert amon_compact.repeated_backdrop(dict(backdrop=dict(cells=[cell]), previews=below))
    for cells in ([dict(cell, display="+9 bp")], [cell, dict(cell, rank=60)], [dict(cell, rank=60)], []):
        assert not amon_compact.repeated_backdrop(dict(backdrop=dict(cells=cells), previews=below))


def test_little_changed_has_one_meaning():
    from market_brief.rates import leadership
    assert leadership([("1 day", (1, -2))], 3.0)[0]["text"] == amon_compact.BOTH_QUIET
    assert "little changed" not in amon_compact.BOTH_QUIET_TEXT and re.search(r"\b3 bp", amon_compact.BOTH_QUIET_TEXT)


def test_the_flag_off_or_a_defect_returns_the_view(capsys):
    page = view()
    assert amon_compact.extend(page, dict(run=dict(session=dict(date="2026-12-30")))) is page
    assert amon_compact.extend(page, {}) is page
    assert "left out (KeyError)" in capsys.readouterr().out
