"""A price time inside a table wraps on a phone (DB-15, flag `wrap_table_times`, off).

A price older than its table's clock carries its own time under the figure. The figure must stay on one line; the time
took that rule with it, so one such row pushed the whole page past the edge of a small phone: 10 of 290 retained
production pages at 320 px, by 19 to 49 px, and two of them at 360 px by 8. It is not a matter of pages without an
analysis, as first recorded: seven of the ten have one."""

import copy

from test_cadence import phone_layout_width
from test_pipeline import fixture_packet, narrative

from market_brief.render import render

RULE = "table td.number>small{white-space:normal}"


def page_with_an_older_price():
    """A price table as published on 2026-12-21 (13:00 New York): three funds, one with its own, earlier time."""
    _, page = render(fixture_packet(), narrative())
    row = ('<tr><td><b>{0}</b><span class="ticker">{1}</span></td><td class="number">\u22122.55 pp</td>'
           '<td class="number primary direction-negative">\u22121.40%{2}</td></tr>')
    rows = "".join(row.format(*r) for r in (
        ("Gold fund", "GLD", "<small>10:56 AM Vancouver time</small>"), ("Silver ETF proxy", "SLV", ""),
        ("Gold miners", "GDX", "")))
    head = '<tr><th>Instrument</th><th class="number">Spread</th><th class="number">Change</th></tr>'
    return page.replace("</main>", f"<table><thead>{head}</thead><tbody>{rows}</tbody></table></main>", 1)


def test_the_time_of_an_older_price_wraps_on_a_small_phone(experiment_flags, tmp_path):
    assert phone_layout_width(page_with_an_older_price(), tmp_path, 320) > 320  # the fault, still there while off
    experiment_flags(wrap_table_times=True)
    page = page_with_an_older_price()
    for width in (320, 360, 390):
        assert phone_layout_width(page, tmp_path, width) <= width


def test_off_leaves_the_page_alone_and_on_adds_the_one_rule(experiment_flags):
    packet = fixture_packet()
    markdown, off = render(copy.deepcopy(packet), narrative())
    assert RULE not in off
    experiment_flags(wrap_table_times=True)
    markdown_on, on = render(copy.deepcopy(packet), narrative())
    assert markdown_on == markdown and on.count(RULE) == 1 and on.replace(RULE, "") == off
