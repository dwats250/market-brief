"""MI-CONVERGENCE-05 WP2: per-component times and the future-leakage gate (B-1), source identity and edition binding
(B-2), the producer record (B-5), the OPEN_30M participation view and its rule, and the partial that renders it."""

import copy
import hashlib
import json
import re
from datetime import datetime

import pytest
from jinja2 import Environment, FileSystemLoader, select_autoescape

from market_brief import participation as P
from market_brief.evidence import ROOT

FILE = ROOT / "conformance/mi-participation-digest-2/vectors.json"
VECTORS = json.loads(FILE.read_text(encoding="utf-8"))
SHA = "3da4103ebce9f9dc05fa0898b61afc33d058557ac6f2c2cc34fab606dcc133c3"   # byte-identical in market-lab
GOOD = json.loads(VECTORS["produce"][0]["expect"]["digest"])
AT = datetime.fromisoformat("2026-12-08T10:01:00-05:00")


def packet(checkpoint="OPEN_30M", target="2026-12-08T15:01:00+00:00", date="2026-12-08"):
    return dict(run=dict(checkpoint=checkpoint, target_time=target, session=dict(date=date)), observations=[],
                derived=[])


def v1_digest():
    path = ROOT / "conformance/mi-participation-digest-1/vectors.json"
    return json.loads(json.loads(path.read_text(encoding="utf-8"))["read"][0]["digest"])


def mutate(fn):
    d = copy.deepcopy(GOOD)
    fn(d)
    return d


# --- shared vectors -----------------------------------------------------------------------------------------------

def test_the_shared_file_has_the_pinned_bytes():
    assert hashlib.sha256(FILE.read_bytes()).hexdigest() == SHA
    assert VECTORS["schema"] == "mi-participation-digest/2"


@pytest.mark.parametrize("case", VECTORS["read"], ids=lambda c: c["name"])
def test_the_reader_agrees_with_every_shared_read_vector(case):
    try:
        digest = json.loads(case["digest"])
    except ValueError:
        digest = None
    at = datetime.fromisoformat(case["checkpoint_at"])
    result = P.block(digest, case["session_date"], at, reason="digest is not valid JSON",
                     brief_checkpoint=case.get("brief_checkpoint"))
    assert (result["status"] == "measured") is (case["expect"]["accept"] and not _all_missing(case)), result["reasons"]
    if digest is not None and digest.get("schema") == P.SCHEMA2:
        refused, missing = P.assess(digest, case["session_date"], at, case.get("brief_checkpoint"))
        assert (not refused) is case["expect"]["accept"]
        assert sorted(missing) == case["expect"]["not_measured"]


def _all_missing(case):
    return len(case["expect"]["not_measured"]) == 9   # a digest whose every component fails is not measured


@pytest.mark.parametrize("case", [c for c in VECTORS["produce"] if "digest" in c["expect"]], ids=lambda c: c["name"])
def test_a_produced_digest_is_canonical_and_read_at_its_own_checkpoint(case):
    digest = json.loads(case["expect"]["digest"])
    assert P.canonical(digest) == case["expect"]["digest"].encode("utf-8")
    read_at = max(datetime.fromisoformat(digest["as_of_newest"]),
                  datetime.fromisoformat(digest["source"]["captured_at"]))
    assert P.assess(digest, digest["session_date"], read_at)[0] == []


# --- B-1: oldest for freshness, newest for not-after, per component ---------------------------------------------

def test_a_later_tape_print_is_refused_even_though_the_oldest_component_is_fresh():
    def later(d):
        for item in d["spreads"].values():
            item["as_of"] = "2026-12-08T10:05:00-05:00"
        d["as_of_newest"] = "2026-12-08T10:05:00-05:00"
    digest = mutate(later)
    refused, missing = P.assess(digest, "2026-12-08", AT, "OPEN_30M")
    assert refused == ["E_AS_OF_AFTER_CHECKPOINT"] and missing == {}
    assert P.block(digest, "2026-12-08", AT)["status"] == "not_measured"
    # the same flaw in a /1 digest: its single as_of is the oldest time, so the gate cannot see the later print
    keys = ("adv_pct", "median_pct", "up_1pct", "down_1pct", "n", "of")
    v1 = {"schema": P.SCHEMA, "session_date": "2026-12-08", "checkpoint": "OPEN30",
          "as_of": "2026-12-08T10:00:00-05:00", "source": GOOD["source"], "basis": GOOD["basis"],
          "breadth": {i: {k: GOOD["breadth"][i][k] for k in keys} for i in P.INDEXES},
          "spreads_pp": {k: v["pp"] for k, v in GOOD["spreads"].items()}}
    assert P.problems(v1, "2026-12-08", AT) == []


def test_a_future_component_refuses_the_whole_digest_and_a_stale_one_only_itself():
    future = mutate(lambda d: (d["breadth"]["NDX"].update(as_of="2026-12-08T10:02:00-05:00"),
                               d.update(as_of_newest="2026-12-08T10:02:00-05:00")))
    refused, missing = P.assess(future, "2026-12-08", AT)
    assert refused == ["E_AS_OF_AFTER_CHECKPOINT"] and missing == {}
    stale = mutate(lambda d: (d["breadth"]["NDX"].update(as_of="2026-12-08T09:40:59-05:00"),
                              d.update(as_of_oldest="2026-12-08T09:40:59-05:00")))
    refused, missing = P.assess(stale, "2026-12-08", AT)
    assert refused == [] and missing == {"breadth:NDX": ["E_AS_OF_STALE"]}
    result = P.block(stale, "2026-12-08", AT)
    assert result["status"] == "measured" and result["not_measured_components"] == {"breadth:NDX": ["E_AS_OF_STALE"]}
    ids = {r["id"] for r in result["rows"]}
    assert "participation-spx-advancers" in ids and "participation-ndx-advancers" not in ids
    assert all(r["observed_at"] != "2026-12-08T09:40:59-05:00" for r in result["rows"])


def test_each_row_carries_its_own_component_time():
    rows = P.block(GOOD, "2026-12-08", AT)["rows"]
    assert len(rows) == 8
    spreads = [r for r in rows if r["unit"] == "pp"]
    assert {r["observed_at"] for r in spreads} == {GOOD["spreads"]["RSP/SPY"]["as_of"]}


def test_the_stated_range_must_match_the_components():
    skewed = mutate(lambda d: d.update(as_of_oldest="2026-12-08T09:50:00-05:00"))
    assert P.assess(skewed, "2026-12-08", AT)[0] == ["E_AS_OF_RANGE"]
    assert "E_AS_OF" in P.assess(mutate(lambda d: d["spreads"]["IWM-SPY"].pop("as_of")), "2026-12-08", AT)[0]


def test_every_component_not_measured_means_not_measured():
    def staleall(d):
        old = "2026-12-08T09:30:00-05:00"
        for group in ("breadth", "spreads", "index_moves"):
            for item in d[group].values():
                item["as_of"] = old
        d["as_of_oldest"] = d["as_of_newest"] = old
    result = P.block(mutate(staleall), "2026-12-08", AT)
    assert result["status"] == "not_measured" and result["reasons"] == ["E_AS_OF_STALE"] and result["rows"] == []


def test_a_record_that_flags_its_own_tape_or_breadth_lane_is_refused_but_an_options_error_is_not():
    for lane in ("breadth", "tape"):
        d = mutate(lambda x: x["source"].update(record_errors=[lane]))
        assert P.assess(d, "2026-12-08", AT, "OPEN_30M")[0] == ["E_RECORD_ERROR"]
        assert "flags an error" in P.section(d, packet())["reason"]
    assert P.assess(mutate(lambda x: x["source"].update(record_errors=["options"])), "2026-12-08", AT)[0] == []
    not_a_list = mutate(lambda x: x["source"].update(record_errors="options"))
    assert P.assess(not_a_list, "2026-12-08", AT)[0] == ["E_IDENTITY"]


def test_unknown_schema_is_still_refused():
    assert P.problems(mutate(lambda d: d.update(schema="mi-participation-digest/9")), "2026-12-08", AT) == ["E_SCHEMA"]


# --- B-2: identity and binding ---------------------------------------------------------------------------------------

@pytest.mark.parametrize("field,value", [("record_sha256", "ABC"), ("record_sha256", "A" * 64), ("record_sha256", None),
                                         ("record_schema", "unversioned"), ("record_schema", "x/1"),
                                         ("record_schema", None)])
def test_a_malformed_source_identity_is_refused(field, value):
    d = mutate(lambda x: x["source"].update({field: value}))
    assert "E_IDENTITY" in P.problems(d, "2026-12-08", AT)


def test_the_checkpoint_must_be_a_lab_checkpoint_and_the_one_the_edition_can_read():
    assert "E_IDENTITY" in P.problems(mutate(lambda d: d.update(checkpoint="OPEN_30M")), "2026-12-08", AT)
    assert P.problems(GOOD, "2026-12-08", AT, "OPEN_30M") == []
    for digest_checkpoint in ("CLOSE", "MIDDAY"):
        d = mutate(lambda x: x.update(checkpoint=digest_checkpoint))
        assert P.problems(d, "2026-12-08", AT, "OPEN_30M") == ["E_CHECKPOINT_BINDING"]
    assert P.problems(GOOD, "2026-12-08", AT, "CLOSE_1M") == ["E_CHECKPOINT_BINDING"]
    assert P.problems(GOOD, "2026-12-08", AT, None) == []   # an edition that states no checkpoint is not bound (legacy)


def test_v1_identity_and_binding_use_the_same_rules():
    v1 = v1_digest()
    at = datetime.fromisoformat("2026-12-08T10:01:00-05:00")
    assert P.problems(v1, "2026-12-08", at, "OPEN_30M") == []
    assert P.problems(dict(v1, checkpoint="CLOSE"), "2026-12-08", at, "OPEN_30M") == ["E_CHECKPOINT_BINDING"]
    assert P.problems(mutate_v1(v1, record_sha256="xyz"), "2026-12-08", at) == ["E_IDENTITY"]


def mutate_v1(d, **source):
    d = copy.deepcopy(d)
    d["source"].update(source)
    return d


def test_attach_binds_the_edition_and_records_the_producer(tmp_path):
    path = tmp_path / "d.json"
    path.write_bytes(P.canonical(GOOD))
    p = P.attach(packet(), path=path)
    assert p["participation"]["status"] == "measured"
    assert p["participation"]["producer"]["origin"] == "github-lab" and p["participation"]["producer"]["run"]
    assert p["participation"]["producer"]["digest_schema"] == P.SCHEMA2
    wrong = P.attach(packet("CLOSE_1M", "2026-12-08T21:01:00+00:00"), path=path)
    assert wrong["participation"]["status"] == "not_measured" and wrong["derived"] == []
    laptop = json.loads(VECTORS["produce"][1]["expect"]["digest"])
    path.write_bytes(P.canonical(laptop))
    assert P.attach(packet(), path=path)["participation"]["producer"]["origin"] == "unrecorded"


# --- the rule ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("move,way", [(0.10, "up"), (0.0999, "flat"), (-0.0999, "flat"), (-0.10, "down"), (0.0, "flat"),
                                      (None, None)])
def test_direction_boundaries(move, way):
    assert P.direction(move) == way


@pytest.mark.parametrize("adv,level", [(40.0, "weak"), (40.01, "mixed"), (59.99, "mixed"), (60.0, "strong"),
                                       (0.0, "weak"), (100.0, "strong")])
def test_breadth_boundaries(adv, level):
    assert P.breadth_class(adv) == level


@pytest.mark.parametrize("move,adv,key,label", [
    (0.5, 73.3, "confirmed", "Broad advance"), (0.5, 30.0, "divergent", "Narrow advance"), (0.5, 50.0, "mixed", None),
    (-0.5, 9.8, "confirmed", "Broad decline"), (-0.5, 70.0, "divergent", "Narrow decline"), (-0.5, 50.0, "mixed", None),
    (0.09, 23.0, "divergent", "Flat index, weak breadth underneath"),
    (0.0, 65.0, "divergent", "Flat index, strong breadth underneath"), (0.0, 50.0, "mixed", None),
    (None, 50.0, "not_determined", "Direction not measured")])
def test_the_verdict_table(move, adv, key, label):
    got = P.verdict(move, adv)
    assert got["key"] == key and (label is None or got["label"] == label)


@pytest.mark.parametrize("spread,key", [(-0.25, "large_weights_led"), (-0.2499, "in_line"), (0.2499, "in_line"),
                                        (0.25, "equal_weight_led"), (None, "not_measured")])
def test_concentration_boundaries(spread, key):
    assert P.concentration(spread)["key"] == key


@pytest.mark.parametrize("up,down,key", [(25, 25, "wide"), (24, 25, "moderate"), (10, 10, "tight"),
                                         (11, 10, "moderate")])
def test_dispersion_boundaries(up, down, key):
    assert P.dispersion(dict(n=100, up_1pct=up, down_1pct=down))["key"] == key


def test_the_constants_are_declared_and_the_rule_is_described_in_plain_words():
    assert (P.RULE_VERSION, P.DIRECTION_BAND_PCT, P.WEAK_BREADTH_PCT, P.STRONG_BREADTH_PCT, P.CONCENTRATION_PP) == \
        ("participation-rule/1", 0.10, 40.0, 60.0, 0.25)
    for needle in ("0.10%", "40%", "60%", "0.25 percentage points", "participation-rule/1",
                   "median stock minus the index"):
        assert needle in P.RULE_TEXT


# --- the view ---------------------------------------------------------------------------------------------------------

def test_the_view_for_an_admitted_digest():
    v = P.section(GOOD, packet())
    assert v["status"] == "measured" and v["rule_version"] == P.RULE_VERSION
    spx, ndx = v["indexes"]
    assert (spx["key"], spx["adv_display"], spx["coverage"]["display"], spx["verdict"]["key"]) == \
        ("SPX", "41.2%", "498 of 503", "mixed")
    assert spx["move"]["display"] == "+0.25%" and spx["at"] == 41.2 and spx["clock"].startswith("10:00 AM ET")
    assert spx["concentration"]["key"] == "large_weights_led" and spx["concentration"]["display"] == "−0.35 pp"
    assert ndx["concentration"]["key"] == "in_line"
    assert v["producer"]["origin"] == "github-lab" and "GitHub Lab collection" in v["source_line"]
    assert "Yahoo 5-minute bars" in v["source_line"] and "2026-12-07" in v["source_line"]
    assert any("older than the frame time" in x for x in v["limitations"])
    assert {x["label"] for x in v["values"]} >= {"S&P 500 members rising", "S&P 500 median member", "Lab SPY move"}


def test_the_view_is_none_outside_the_open_30m_scope():
    for checkpoint in ("PREMARKET", "OPEN_1M", "HOURLY_1100", "CLOSE_1M"):
        assert P.section(GOOD, packet(checkpoint)) is None


def test_a_failed_gate_gives_one_plain_line_and_no_figure():
    stale = mutate(lambda d: [d["breadth"][i].update(as_of="2026-12-08T09:35:00-05:00") for i in P.INDEXES] + [
        item.update(as_of="2026-12-08T09:35:00-05:00") for g in ("spreads", "index_moves") for item in d[g].values()]
        + [d.update(as_of_oldest="2026-12-08T09:35:00-05:00", as_of_newest="2026-12-08T09:35:00-05:00")])
    for digest, reason in ((None, "no digest"), (stale, None)):
        v = P.section(digest, packet(), reason=reason)
        assert v["status"] == "not_measured" and v["indexes"] == [] and v["values"] == []
        assert v["text"] == "Constituent participation: not measured." and v["reason"].endswith(".")
    assert "No Market Lab reading" in P.section(None, packet())["reason"]
    assert "20 minutes" in P.section(stale, packet())["reason"]
    future = mutate(lambda d: (d["spreads"]["IWM-SPY"].update(as_of="2026-12-08T10:09:00-05:00"),
                               d.update(as_of_newest="2026-12-08T10:09:00-05:00")))
    assert "after this edition" in P.section(future, packet())["reason"]


def test_one_index_not_measured_leaves_the_other_and_says_why():
    stale = mutate(lambda d: (d["breadth"]["NDX"].update(as_of="2026-12-08T09:30:00-05:00"),
                              d.update(as_of_oldest="2026-12-08T09:30:00-05:00")))
    v = P.section(stale, packet())
    assert v["status"] == "partial" and [i["status"] for i in v["indexes"]] == ["measured", "not_measured"]
    assert "Nasdaq-100" in v["not_measured_note"] and "20 minutes" in v["not_measured_note"]


def test_a_v1_digest_is_not_presented_as_measured_by_the_reading_surface():
    """/1 has one time for the whole block (the oldest part's); the views print a clock per part, so they refuse it."""
    v = P.section(v1_digest(), packet())
    assert v["status"] == "not_measured" and v["codes"] == ["E_NO_COMPONENT_TIMES"] and v["indexes"] == []
    assert "does not carry a time per component" in v["reason"]


def test_the_view_reads_no_brief_price_and_never_uses_median_minus_the_index():
    source = (ROOT / "src/market_brief/participation.py").read_text()
    assert 'packet["observations"]' not in source and "packet['observations']" not in source
    assert 'packet.get("observations")' not in source


def test_a_real_looking_session_reads_as_the_rule_says():
    """2026-12-10 shaped input: index down, 9.8% rising, cap-weight ahead, Nasdaq flat with weak breadth."""
    def shape(d):
        d["breadth"]["SPX"].update(adv_pct=9.8, median_pct=-1.18, up_1pct=20, down_1pct=293)
        d["breadth"]["NDX"].update(adv_pct=23.0, median_pct=-1.16, up_1pct=14, down_1pct=55)
        d["index_moves"]["SPX"]["pct"], d["index_moves"]["NDX"]["pct"] = -0.47, 0.09
        d["spreads"]["RSP/SPY"]["pp"], d["spreads"]["QEW/QQQ"]["pp"] = -0.73, -0.91
    v = P.section(mutate(shape), packet())
    assert [i["verdict"]["label"] for i in v["indexes"]] == ["Broad decline", "Flat index, weak breadth underneath"]
    assert v["indexes"][0]["dispersion"]["key"] == "wide"
    assert "median stock minus the index" in v["rule"]["text"]


# --- the partial ------------------------------------------------------------------------------------------------------

def render(view):
    env = Environment(loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(default=True))
    return env.from_string('{% include "_amon_participation.html.j2" %}').render(participation_view=view, site_root=".",
                                                                                  library={})


def test_the_partial_draws_one_figure_a_sentence_a_disclosure_and_a_source_line():
    html = render(P.section(GOOD, packet()))
    assert html.count('class="partic-track"') == 2 and html.count('class="partic-half"') == 2
    assert 'style="left:41.20%"' in html and 'style="left:55.00%"' in html
    assert html.count("<details") == 1 and 'class="partic-read"' in html and "Source: Market Lab" in html
    assert "median stock minus the index" in html and "<script" not in html and "http" not in html


def test_the_partial_says_one_plain_line_when_nothing_is_measured():
    html = render(P.section(None, packet()))
    assert "Constituent participation: not measured." in html and "partic-track" not in html and "<details" not in html
    assert html.count("<p") == 1


def test_the_partial_renders_nothing_without_a_view():
    assert render(None).strip() == ""


def test_the_partial_and_its_css_use_no_new_colour_font_or_asset():
    css = (ROOT / "templates/_amon_brief_participation.css").read_text()
    assert not re.search(r"#[0-9a-fA-F]{3,8}\b|rgb\(|hsl\(|url\(|@import|@font-face|font-family", css)
    allowed = {"--s2", "--s3", "--s4", "--hang", "--measure", "--sans", "--surface", "--teal", "--faint", "--ink",
               "--muted", "--line"}
    assert set(re.findall(r"var\((--[a-z0-9-]+)", css)) <= allowed


def test_the_page_includes_the_section_only_when_the_desk_hands_it_a_view():
    """The integration wiring (MI-CONVERGENCE-05): one include and one stylesheet, each behind the view itself.
    MI-BRIEF-COMPOSITION-01: the standard page includes it only when the page is not composed; the composed page
    places the same partial inside its equity section, again behind the view."""
    page = (ROOT / "templates" / "brief.html.j2").read_text()
    assert page.count('{% if participation_view and not composition %}{% include "_amon_participation.html.j2" %}'
                      '{% endif %}') == 1
    composed = (ROOT / "templates" / "_amon_composed.html.j2").read_text()
    assert composed.count('{% include "_amon_participation.html.j2" %}') == 2  # evidence, or a dated reference
    assert composed.count("{% if participation_view and composition.participation_role") == 2
    assert page.count('{% if participation_view %}<style>{% include "_amon_brief_participation.css" %}</style>'
                      '{% endif %}') == 1
    for name in ("_amon_macro.html.j2", "_amon_opening.html.j2"):
        text = (ROOT / "templates" / name).read_text()
        assert "_amon_participation" not in text and "_amon_brief_participation" not in text
