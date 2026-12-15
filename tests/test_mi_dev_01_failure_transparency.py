"""MI-DEV-01: a page without an accepted analysis is calm, readable and unmistakable on both reading surfaces.

Successor to MI-RECOVERY-01, which moved the failure copy into Session details. Every data-only basis keeps one quiet
heading (the edition line, in the existing `dek` style), the unavailable clock beside the data clock, and its
explanation under Session details; no rejection detail reaches the reader. The retained December 15 runs are
production files and never committed: set MB_DEV01_EVIDENCE to a folder of unpacked run artifacts to exercise them.
"""

import html
import json
import os
import re
from pathlib import Path

import pytest
from test_cadence import TUE
from test_data_only_recovery import LEAKS, assert_no_leak, day, prose, rejecting  # noqa: F401

from market_brief import cli
from market_brief.amon_sections import environment
from market_brief.evidence import digest, read_json
from market_brief.render import DATA_ONLY_HEADING, render
from market_brief.synthesize import NarrativeRejected, construct_prompt, enabled_repairs, repair_citations
from market_brief.synthesize import validate_narrative as strict_validator

EVIDENCE = Path(os.environ.get("MB_DEV01_EVIDENCE", "/nonexistent"))
BASES = ("synthesis_rejected", "synthesis_unavailable", "price_sources_unavailable", "no_accepted_analysis")
PRIVATE = ("watch_updates", "horizon prints", "diagnostic", "response_id", "gen-", "synthesis_rejected")
REJECTION = "a verdict on an expired watch must cite only its horizon prints at watch_updates[1]"


def retained(checkpoint):
    found = sorted(EVIDENCE.glob(f"*/2026-12-15/live-{checkpoint.lower()}-*"))
    if not found:
        pytest.skip(f"retained December 15 {checkpoint} run not present (MB_DEV01_EVIDENCE)")
    return {p.name.removesuffix(".json"): read_json(p) for p in found[0].glob("*.json")}, found[0]


def body(page):
    return page[page.index("<body"):]


def assert_calm(page, target):
    text = body(page)
    assert text.count("<h1") == 1 and 'class="notice"' not in text
    assert re.search(r'<h1 class="dek"[^>]*>\w+day, \w+ \d+, \d{4} · [^<]+</h1>', text)
    if target == "amon_hen":
        assert '<dt>Analysis</dt><dd><b>Unavailable</b>' in text and text.count('id="brief"') == 1
        before, details = text.split('<details class="ah-disclosure session-details"', 1)
    else:
        assert re.search(r"<dt>Analysis</dt><dd>unavailable · not (accepted|completed)</dd>", text)
        before, details = text.split("<summary>Session details</summary>", 1)
    heading = html.escape(DATA_ONLY_HEADING)
    assert heading not in before and details.split("</details>", 1)[0].count(heading) == 1
    assert 'data-analysis="unavailable"' in page and "The take:" not in text


@pytest.mark.parametrize("target", ["legacy", "amon_hen"])
@pytest.mark.parametrize("basis", BASES)
def test_every_basis_is_calm_and_distinct(day, basis, target):  # noqa: F811
    rejecting(day)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    metadata = day.metadata("PREMARKET")
    packet = next(read_json(p) for p in sorted(Path(day.root).rglob("evidence.json")))
    packet["run"]["session"]["date"] = "2026-12-15"  # the Amon page keeps earlier frozen editions as accepted
    page = render(packet, data_only=dict(metadata["data_only"], basis=basis), target=target)[1]
    assert_calm(page, target)
    assert_no_leak(page, LEAKS)
    assert not [w for w in PRIVATE if w in body(page)]


def test_the_frozen_amon_editions_keep_their_accepted_opening(day):  # noqa: F811
    rejecting(day)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    packet = next(read_json(p) for p in sorted(Path(day.root).rglob("evidence.json")))
    page = render(packet, data_only=day.metadata("PREMARKET")["data_only"], target="amon_hen")[1]
    assert f'<h1 id="brief" tabindex="-1">{html.escape(DATA_ONLY_HEADING)}</h1>' in page and 'class="notice"' in page


def test_the_archive_list_states_the_gap_once():
    def row(day_, publication):
        return dict(native=f"editions/{day_}-premarket/index.html", publication=publication, headline="HEADLINE",
                    session_label=day_, checkpoint_label="Premarket edition", observed="7:01 AM", carried=False)
    page = environment().get_template("amon-editions.html").render(records=[
        row("2026-12-15", "DATA_ONLY"), row("2026-11-30", "DATA_ONLY"), row("2026-12-15", "PUBLISHED")])
    assert page.count("Market observations</a>") == 1 and page.count("HEADLINE</a>") == 2
    assert page.count("· analysis unavailable") == 2


def test_the_december_15_response_is_still_rejected_and_stays_private():
    run, folder = retained("PREMARKET")
    packet, context, metadata = run["evidence"], run["analyst_context"], run["metadata"]
    system, user = construct_prompt(packet, context=context)
    assert digest(dict(system=system, user=user)) == metadata["model"]["prompt_hash"]
    narrative, _ = repair_citations(run["narrative.rejected"], context, enabled_repairs())
    with pytest.raises(ValueError, match=re.escape(REJECTION)):
        strict_validator(narrative, packet, context)
    exc = NarrativeRejected(metadata["error"], run["narrative.rejected"])
    exc.attempt = dict(metadata["model"])
    fallback, refusal = cli.data_only_fallback(exc, packet, context, metadata, folder, True)
    assert refusal is None and fallback == metadata["data_only"]
    for target in ("legacy", "amon_hen"):
        markdown, page = render(packet, glance=run["glance"]["view"], data_only=fallback, target=target)
        assert_calm(page, target)
        for text in (page, markdown):
            assert_no_leak(text, prose(run["narrative.rejected"], json.dumps(packet, ensure_ascii=False)))
        assert not [w for w in PRIVATE if w in body(page)]


@pytest.mark.parametrize("checkpoint", ["PREMARKET", "OPEN_1M"])
def test_the_december_15_observations_are_unchanged(checkpoint):
    run, folder = retained(checkpoint)
    page = render(run["evidence"], glance=run["glance"]["view"], data_only=run["metadata"]["data_only"])[1]
    served = (folder / "brief.html").read_text()
    mark = '<div class="read">'
    assert page[page.index(mark):] == served[served.index(mark):]
    assert re.findall(r'<dl class="clocks">.*?</dl>', page) == re.findall(r'<dl class="clocks">.*?</dl>', served)


@pytest.mark.parametrize("checkpoint", ["OPEN_30M", "HOURLY_1100"])
def test_the_recovered_and_carried_pages_are_byte_identical(checkpoint):
    run, folder = retained(checkpoint)
    page = render(run["evidence"], run.get("narrative"), run.get("analyst_context"), glance=run["glance"]["view"],
                  interpretation=run["interpretation_record"])[1]
    # MI-INTEGRITY-01 (DB-01) added these two phrases to the fund line; every other byte is as published.
    for added in (" · price change, not adjusted for distributions",
                  ". On the day a fund pays a distribution its price falls by about that amount, and the change shown "
                  "includes that fall"):
        assert page.count(added) == 1
        page = page.replace(added, "")
    assert page == (folder / "brief.html").read_text()
