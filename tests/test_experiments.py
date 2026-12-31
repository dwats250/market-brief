"""WP2-B: every candidate ships dark. The committed config is all false, and with it all false the outputs that a flag
could change are byte-identical to production at 7e95fa8 (digests in fixtures/flag_off_golden.json, generated from a
clean export of that commit by wp2/wp2b/tools/golden.py)."""

import hashlib
import html.parser
import json

import pytest
from test_pipeline import fixture_packet, narrative

from market_brief import experiments, metrics
from market_brief.context import analyst_context, edition_profile
from market_brief.evidence import ROOT
from market_brief.render import render
from market_brief.synthesize import (
    NARRATIVE_SCHEMA,
    construct_prompt,
    factored_transport_schema,
    narrative_schema,
)

GOLDEN = json.loads((ROOT / "tests/fixtures/flag_off_golden.json").read_text())
VISUAL_GOLDEN = json.loads((ROOT / "tests/fixtures/integrated_visual_golden.json").read_text())


class _Text(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.skip, self.parts = 0, []

    def handle_starttag(self, tag, attrs):
        self.skip += tag in ("style", "script")

    def handle_endtag(self, tag):
        self.skip -= tag in ("style", "script") and self.skip > 0

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def visible_text(page):
    """Text nodes outside style and script, whitespace-normalised: what a reader sees, not how it is drawn."""
    parser = _Text()
    parser.feed(page)
    return " ".join(" ".join(parser.parts).split())


def digest(value):
    data = value if isinstance(value, str) else json.dumps(value, sort_keys=True)
    return hashlib.sha256(data.encode()).hexdigest()


def test_the_committed_config_has_every_flag_off():
    committed = json.loads(experiments.CONFIG.read_text())["flags"]
    assert set(committed) == set(experiments.FLAGS) and not any(committed.values())
    assert experiments.active() == []


def test_a_flag_is_on_only_when_exactly_true(experiment_flags, tmp_path):
    experiment_flags(source_health_gate=True, continuity_line="true", synopsis=1)
    assert experiments.enabled("source_health_gate") is True
    assert experiments.enabled("continuity_line") is False and experiments.enabled("synopsis") is False
    assert experiments.active() == ["source_health_gate"]
    with pytest.raises(KeyError):
        experiments.enabled("unknown_flag")


def test_a_malformed_config_reads_as_everything_off(monkeypatch, tmp_path):
    bad = tmp_path / "experiments.json"
    bad.write_text("{not json")
    monkeypatch.setattr(experiments, "CONFIG", bad)
    assert experiments.active() == []
    bad.write_text(json.dumps(dict(flags=["source_health_gate"])))
    assert experiments.active() == []


def test_flags_off_prompts_schemas_and_pages_equal_production(monkeypatch):
    """The packet holds one sector fund. Production of that day ranked it best and weakest at once; since the floor of
    nine funds it is not ranked. That is the one difference on purpose, and the next test says what it takes away."""
    monkeypatch.setattr(metrics, "SECTOR_FLOOR", 1)
    packet = fixture_packet()
    for checkpoint in ("PREMARKET", "OPEN_30M"):
        profile = edition_profile(checkpoint)
        context = analyst_context(packet, profile)
        system, user = construct_prompt(packet, context=context)
        assert digest(system) == GOLDEN[f"prompt.{checkpoint}.system"]
        assert digest(user) == GOLDEN[f"prompt.{checkpoint}.user"]
        assert len(user.encode()) == GOLDEN[f"prompt.{checkpoint}.user_bytes"]
        assert digest(narrative_schema(profile)) == GOLDEN[f"schema.{checkpoint}.local"]
        assert digest(factored_transport_schema(narrative_schema(profile))) == GOLDEN[f"schema.{checkpoint}.wire"]
    assert digest(NARRATIVE_SCHEMA) == GOLDEN["schema.full"]
    context = analyst_context(packet, edition_profile("PREMARKET"))
    markdown, page = render(packet, narrative(), context)
    assert digest(markdown) == GOLDEN["render.markdown"]
    # What WP2-A's restyle does not change: the words and numbers a reader sees are byte-identical to 7e95fa8.
    text = visible_text(page)
    assert digest(text) == GOLDEN["render.visible_text"] and len(text) == GOLDEN["render.visible_text_chars"]
    # The integrated visual page (its own golden: markup and CSS changed on purpose by WP2-A).
    assert digest(markdown) == VISUAL_GOLDEN["render.markdown"] == GOLDEN["render.markdown"]
    assert digest(page) == VISUAL_GOLDEN["render.html"] and len(page.encode()) == VISUAL_GOLDEN["render.html_bytes"]


def test_with_fewer_than_nine_sector_funds_only_the_ranking_leaves_the_request(monkeypatch):
    now = analyst_context(fixture_packet(), edition_profile("PREMARKET"))
    monkeypatch.setattr(metrics, "SECTOR_FLOOR", 1)
    before = analyst_context(fixture_packet(), edition_profile("PREMARKET"))
    assert {key for key in before if before[key] != now[key]} == {"evidence_hash", "sector_leadership"}
    assert before["sector_leadership"]["top"] == before["sector_leadership"]["bottom"] != []
    assert now["sector_leadership"] == {**before["sector_leadership"], "top": [], "bottom": []}
