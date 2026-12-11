"""MI-CONVERGENCE-03 WP3: both flags through a production day. Off, nothing changes; on, evidence gains only additive
fields and page-only Lab rows, the analyst's context is byte-identical, and every figure on the page is unchanged."""

import json
import re

import pytest
from test_cadence import TUE, Day
from test_session_memory import full_day

from market_brief import participation


def run_day(monkeypatch, root, digest=None, flags=None, experiment_flags=None):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    root.mkdir(parents=True, exist_ok=True)
    path = root / "digest.json"
    if digest is not None:
        path.write_bytes(participation.canonical(digest))
    monkeypatch.setattr(participation, "DEFAULT_PATH", path)
    if flags:
        experiment_flags(**flags)
    day = Day(monkeypatch, root)
    assert full_day(day) == 0
    return day


def digest():
    return {"schema": "mi-participation-digest/1", "session_date": TUE, "checkpoint": "OPEN30",
            "as_of": f"{TUE}T10:00:00-04:00",
            "source": {"producer": "market-lab", "record_sha256": "0" * 64,
                       "record_schema": "market-lab-observation/0"},
            "basis": {"price": "yahoo_5m_regular", "baseline": "previous regular-session close 2026-09-04"},
            "breadth": {"SPX": {"adv_pct": 61.2, "median_pct": 0.31, "up_1pct": 80, "down_1pct": 20, "n": 500,
                                "of": 503},
                        "NDX": {"adv_pct": 55.0, "median_pct": 0.12, "up_1pct": 20, "down_1pct": 9, "n": 101,
                                "of": 101}},
            "spreads_pp": {"RSP/SPY": 0.12, "QEW/QQQ": -0.05, "SMH-QQQ": 0.4, "IWM-SPY": 0.22}}


NUMBER = re.compile(r"[−+-]?\d[\d,]*(?:\.\d+)?")
RUN_ID = re.compile(r"live-[a-z0-9_\\]+-\d{6}-[0-9a-f]{8}")
HASH = re.compile(r"[0-9a-f]{64}")
LAB_LINE = ("participation", "constituents", " minus ", "evidence rows")


@pytest.fixture
def pair(monkeypatch, tmp_path, experiment_flags):
    off = run_day(monkeypatch, tmp_path / "off", digest())
    on = run_day(monkeypatch, tmp_path / "on", digest(), dict(observation_contract=True, participation_digest=True),
                 experiment_flags)
    return off, on


def test_flags_on_change_no_figure_and_no_analyst_context(pair):
    off, on = pair
    for checkpoint in ("PREMARKET", "OPEN_30M", "CLOSE_1M"):
        a = json.loads((off.folder(checkpoint) / "evidence.json").read_text())
        b = json.loads((on.folder(checkpoint) / "evidence.json").read_text())
        values = lambda p: {r["id"]: r["value"] for r in [*p["observations"], *p["derived"]]  # noqa: E731
                            if not r["id"].startswith("participation-")}
        assert values(a) == values(b)
        assert "participation" not in a and b["participation"]["status"] in ("measured", "not_measured")
        assert any("contract_unit" in r for r in b["derived"]) and not any("contract_unit" in r for r in a["derived"])
    for checkpoint in ("PREMARKET", "OPEN_30M"):
        # Only the evidence digest (the evidence file gained fields) and the random run id may differ.
        a, b = (json.loads((d.folder(checkpoint) / "analyst_context.json").read_text()) for d in (off, on))
        for context in (a, b):
            context.pop("evidence_hash")
            context["run"].pop("run_id")
        # Prior-state digests cover the earlier run's id, so they differ too; every other byte is identical.
        same = lambda c: HASH.sub("H", RUN_ID.sub("RUN", json.dumps(c)))  # noqa: E731
        assert same(a) == same(b)


def test_the_open_reads_the_digest_and_the_close_does_not(pair):
    _, on = pair
    opened = json.loads((on.folder("OPEN_30M") / "evidence.json").read_text())["participation"]
    close = json.loads((on.folder("CLOSE_1M") / "evidence.json").read_text())["participation"]
    premarket = json.loads((on.folder("PREMARKET") / "evidence.json").read_text())["participation"]
    assert opened["status"] == "measured", opened
    assert close["status"] == "not_measured" and premarket["status"] == "not_measured"


def test_page_figures_are_unchanged_by_the_flags(pair):
    off, on = pair
    for checkpoint in ("PREMARKET", "OPEN_30M", "CLOSE_1M"):
        a = RUN_ID.sub("RUN", (off.folder(checkpoint) / "brief.md").read_text())
        b = RUN_ID.sub("RUN", (on.folder(checkpoint) / "brief.md").read_text())
        # The Lab's own rows are added to the evidence ledger, labelled as the Lab's; nothing else may change.
        strip = lambda t: [line for line in t.splitlines() if not any(w in line for w in LAB_LINE)]  # noqa: E731
        assert NUMBER.findall("\n".join(strip(a))) == NUMBER.findall("\n".join(strip(b))), checkpoint
