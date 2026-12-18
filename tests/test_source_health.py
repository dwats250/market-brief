"""MI-BRIEF-RELIABILITY-01: a green workflow can no longer hide a required data source that stays down.

Each run records the status of the required sources in its receipt (`receipts.source_health`, from the run's own
packet). The receipt audit, which already reads every checkpoint's receipt, reports a required source that was
unavailable or degraded at the latest consecutive checkpoints of the session and exits non-zero (code 3), so
GitHub's existing failure email reports it. No new workflow, store or service.
"""

import subprocess
from types import SimpleNamespace

from test_cadence import day  # noqa: F401  (fixture)
from test_data_only_recovery import Payloads, day_with_payloads, line
from test_receipt_audit import EVENING, MON, REPO, FakeGitHub

from market_brief import audit, cli
from market_brief.receipts import REQUIRED_SOURCES, source_health

DOWN = dict(status="UNAVAILABLE", reason="HTTP 404", observed_through="2026-12-01")
UP = dict(status="AVAILABLE", reason="", observed_through="2026-12-02")


def health(**sources):
    return dict(sources=sources)


def audited(per_checkpoint, **kwargs):
    """Audit a full day whose receipts carry `per_checkpoint[checkpoint]` as their `sources` (default: no field)."""
    changes = {checkpoint: health(**value) if value is not None else {} for checkpoint, value in per_checkpoint.items()}
    artifacts, archives = day_with_payloads(**changes)
    return audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives), **kwargs)


def day_of(statuses):
    """Every checkpoint carries `treasury` with the given status sequence (one entry per checkpoint, in order)."""
    return {checkpoint: dict(treasury=status) for checkpoint, status in zip(audit.CHECKPOINTS, statuses)}


# --- the receipt records the required sources ------------------------------------------------------------------

def packet(sources, observations=()):
    return dict(sources=sources, observations=list(observations))


def record(ident, status="AVAILABLE", reason=""):
    return dict(id=ident, status=status, reason=reason)


def test_required_sources_are_the_data_the_page_depends_on():
    assert set(REQUIRED_SOURCES) == {"treasury", "treasury-real", "nyfed-sofr", "nyfed-effr", "bls", "bea", "fed",
                                     "alpaca-daily", "alpaca-iex"}


def test_source_health_records_status_reason_and_the_date_the_data_runs_through():
    value = source_health(packet(
        [record("treasury", "UNAVAILABLE", "HTTP 404"), record("treasury-real"), record("nvidia-ir", "UNAVAILABLE"),
         record("fed-calendar", "UNAVAILABLE", "not automated in this slice")],
        [dict(source_id="treasury-real", observed_at="2026-12-01", frequency="daily"),
         dict(source_id="treasury-real", observed_at="2026-12-02", frequency="daily"),
         dict(source_id="nyfed-sofr", observed_at="2026-12-02", frequency="daily")]))
    assert value == {"treasury": dict(status="UNAVAILABLE", reason="HTTP 404", observed_through=None),
                     "treasury-real": dict(status="AVAILABLE", reason="", observed_through="2026-12-02")}


def test_a_source_switched_off_in_config_is_not_a_failure():
    value = source_health(packet([record("treasury-real", "UNAVAILABLE", "switched off in config/sources.json")]))
    assert value == {}


def test_source_health_bounds_the_reason_and_never_raises_on_odd_records():
    long = record("treasury", "UNAVAILABLE", "x" * 500)
    assert len(source_health(packet([long]))["treasury"]["reason"]) <= 160
    assert source_health(packet([dict(id="treasury", status="AVAILABLE", reason=None)]))["treasury"]["reason"] == ""


def test_a_day_run_records_source_health_in_its_metadata_and_receipt(day):  # noqa: F811
    from test_cadence import TUE
    from test_receipts import at, env

    from market_brief.receipts import build_receipt
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    receipt = build_receipt(env("PREMARKET"), day.root, at(f"{TUE}T13:03:10+00:00"))
    assert isinstance(receipt["sources"], dict) and set(receipt["sources"]) <= set(REQUIRED_SOURCES)
    assert receipt["sources"], "the fixture packet has required sources"
    assert all(entry["status"] in ("AVAILABLE", "DEGRADED", "UNAVAILABLE") for entry in receipt["sources"].values())
    skipped = build_receipt(env("PREMARKET", pipeline="failure"), day.root / "nowhere", at(f"{TUE}T13:03:10+00:00"))
    assert skipped["sources"] is None


# --- the audit ----------------------------------------------------------------------------------------------------

def test_a_required_source_down_for_the_last_checkpoints_fails_the_audit_with_its_own_code():
    code, lines = audited(day_of([UP, UP, UP] + [DOWN] * 6))
    assert code == 3
    assert lines[0].startswith(f"SOURCE FAILURE / {MON} / 1 required source failing: treasury")
    # These receipts predate the benchmark record (MI-FOUNDATION-02-R1): a LEGACY SESSION line follows the failure.
    assert lines[1].startswith(f"LEGACY SESSION / {MON} /")
    assert "all 9 checkpoints left a receipt" in lines[2]  # the wake verdict is unchanged and still reported
    sources = next(text for text in lines if text.startswith("SOURCES /"))
    assert ("FAILING: treasury (UNAVAILABLE at 6 consecutive reporting checkpoints, HOURLY_1100 to CLOSE_1M: "
            "HTTP 404") in sources
    assert "daily data through 2026-12-01" in sources


def test_every_checkpoint_down_names_all_nine():
    code, lines = audited(day_of([DOWN] * 9))
    sources = next(t for t in lines if t.startswith("SOURCES /"))
    assert code == 3 and "9 consecutive reporting checkpoints, PREMARKET to CLOSE_1M" in sources


def test_a_degraded_source_counts_the_same_as_an_unavailable_one():
    degraded = dict(status="DEGRADED", reason="latest observation 2026-11-20 is stale (13 days old)",
                    observed_through="2026-11-20")
    code, lines = audited(day_of([UP] * 4 + [degraded] * 5))
    sources = next(t for t in lines if t.startswith("SOURCES /"))
    assert code == 3 and "DEGRADED at 5 consecutive reporting checkpoints" in sources


def test_two_bad_checkpoints_in_a_row_are_not_yet_persistent():
    code, lines = audited(day_of([UP] * 7 + [DOWN] * 2))
    assert code == 0 and lines[0].startswith("LEGACY SESSION /") and lines[1].startswith("AUDIT /")
    sources = next(t for t in lines if t.startswith("SOURCES /"))
    assert ("watch: treasury (UNAVAILABLE at the last 2 reporting checkpoints, below the 3 that count as failing)"
            in sources)
    assert "all 1 required" not in sources  # a source down at the latest checkpoint is never called available


def test_a_source_that_recovered_by_the_latest_checkpoint_is_reported_not_failed():
    code, lines = audited(day_of([DOWN] * 5 + [UP] * 4))
    sources = next(t for t in lines if t.startswith("SOURCES /"))
    assert code == 0 and "recovered: treasury" in sources and "FAILING" not in sources


def test_an_intermittent_source_is_not_persistent():
    code, _ = audited(day_of([DOWN, UP, DOWN, UP, DOWN, UP, DOWN, UP, DOWN]))
    assert code == 0


def test_each_source_is_judged_alone():
    per = {cp: dict(treasury=DOWN if i >= 3 else UP, **{"nyfed-sofr": UP}) for i, cp in enumerate(audit.CHECKPOINTS)}
    code, lines = audited(per)
    sources = next(t for t in lines if t.startswith("SOURCES /"))
    assert code == 3 and "treasury (" in sources and "nyfed-sofr" not in sources.split("FAILING:")[1]


def test_receipts_without_source_health_say_so_and_do_not_fail():
    code, lines = audited({})
    sources = next(t for t in lines if t.startswith("SOURCES /"))
    assert code == 0 and sources == f"SOURCES / {MON} / not reported by these receipts"


def test_unread_payloads_leave_source_health_unverified():
    artifacts, _ = day_with_payloads()
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO)
    assert code == 0 and f"SOURCES / {MON} / UNVERIFIED: receipt payloads not read" in lines


def test_malformed_source_entries_are_ignored_never_fatal():
    odd = {"treasury": "down", "bls": dict(status=7), "fed": None, "nyfed-sofr": dict(status="SURPRISE")}
    code, lines = audited({cp: odd for cp in audit.CHECKPOINTS})
    assert code == 0 and next(t for t in lines if t.startswith("SOURCES /"))


def test_a_missed_wake_keeps_its_own_code_and_still_reports_sources():
    artifacts, archives = day_with_payloads(**{cp: health(treasury=DOWN) for cp in audit.CHECKPOINTS})
    artifacts = [a for a in artifacts if "HOURLY_1300" not in a["name"]]
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == 1 and lines[0].startswith(f"MISSED / {MON} / 1 of 9")
    assert any(t.startswith("SOURCES /") and "FAILING: treasury" in t for t in lines)


def test_the_per_checkpoint_line_is_unchanged_by_source_health():
    code, lines = audited(day_of([UP] * 9))
    assert "collection completed" in line(lines, "PREMARKET") and "treasury" not in line(lines, "PREMARKET")


def test_publication_verdict_is_unchanged_and_second():
    code, lines = audited(day_of([UP] * 9))
    assert code == 0 and lines[1].startswith("AUDIT /") and lines[2].startswith(f"PUBLICATION / {MON} / all 9 of 9")


# --- the command exits with the source code ---------------------------------------------------------------------------

def test_the_command_exits_3_for_a_failing_source_and_prints_the_headline(capsys, monkeypatch):
    artifacts, archives = day_with_payloads(**{cp: health(treasury=DOWN) for cp in audit.CHECKPOINTS})
    github, real_audit = FakeGitHub(artifacts), audit.audit

    def fake_audit(now, gh_json, repository, session, branch, gh_bytes=None):
        return real_audit(EVENING, github, repository, session, branch, gh_bytes=Payloads(archives))
    monkeypatch.setattr(cli.receipt_audit, "audit", fake_audit)
    args = SimpleNamespace(repository=REPO, date=None, branch="main")
    assert cli.audit_receipts(args, runner=subprocess.run) == 3
    assert capsys.readouterr().out.startswith("SOURCE FAILURE /")


# --- review conditions (independent review of the candidate) ---------------------------------------------------------

def test_an_early_close_session_has_six_checkpoints_and_the_same_rule():
    from market_brief.audit import source_verdict
    expected = [i["checkpoint"] for i in audit.expected_checkpoints("2026-11-27")[0]]
    assert len(expected) == 6
    receipts = {cp: dict(sources=dict(treasury=DOWN if i >= 3 else UP)) for i, cp in enumerate(expected)}
    failing, line = source_verdict("2026-11-27", expected, receipts)
    assert list(failing) == ["treasury"] and "HOURLY_1200 to CLOSE_1M" not in line and "3 consecutive" in line
    receipts = {cp: dict(sources=dict(treasury=DOWN if i >= 4 else UP)) for i, cp in enumerate(expected)}
    failing, line = source_verdict("2026-11-27", expected, receipts)
    assert not failing and "watch: treasury (UNAVAILABLE at the last 2 reporting checkpoints" in line


def test_a_checkpoint_that_reported_nothing_neither_breaks_nor_extends_a_run():
    from market_brief.audit import source_verdict
    expected = list(audit.CHECKPOINTS)
    downs = {expected[0], expected[1], expected[2]}
    receipts = {cp: dict(sources=dict(treasury=DOWN)) for cp in downs}
    receipts[expected[3]] = None  # an unreadable payload
    receipts[expected[4]] = {}  # a receipt without sources
    failing, line = source_verdict(MON, expected, receipts)
    # The run is the three morning reports; the later silence is not counted as available or as down.
    assert list(failing) == ["treasury"] and "3 consecutive reporting checkpoints, PREMARKET to OPEN_30M" in line


def test_a_missed_wake_prints_no_source_headline():
    artifacts, archives = day_with_payloads(**{cp: health(treasury=DOWN) for cp in audit.CHECKPOINTS})
    artifacts = [a for a in artifacts if "HOURLY_1300" not in a["name"]]
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == 1 and not any(text.startswith("SOURCE FAILURE") for text in lines)


# --- INC-MB-01: the two Alpaca price feeds are required ----------------------------------------------------------

REFUSED = dict(status="UNAVAILABLE", reason="Alpaca HTTP 401", observed_through=None)
NO_TRADE_YET = dict(status="DEGRADED", observed_through=None,
                    reason="no current print for 10 of 22 symbols \u2014 XLK, XLF (no IEX trade yet this session)")


def test_a_refused_price_credential_for_three_checkpoints_fails_the_audit_naming_the_feed():
    """The 2026-12-04 shape: both feeds read `Alpaca HTTP 401` at every checkpoint of the session."""
    refused = dict(**{"alpaca-daily": REFUSED, "alpaca-iex": REFUSED})
    code, lines = audited({checkpoint: refused for checkpoint in audit.CHECKPOINTS[3:]})
    assert code == 3 and lines[0].startswith(f"SOURCE FAILURE / {MON} / 2 required sources failing")
    sources = next(t for t in lines if t.startswith("SOURCES /"))
    assert "alpaca-iex (UNAVAILABLE at 6 consecutive reporting checkpoints" in sources
    assert "alpaca-daily (UNAVAILABLE at 6 consecutive reporting checkpoints" in sources
    assert "Alpaca HTTP 401" in sources


def test_the_routine_premarket_reading_of_the_iex_feed_never_fails_the_audit():
    """In the published history since 2026-11-01 `alpaca-iex` reads DEGRADED at PREMARKET on about one session in ten
    ("no IEX trade yet this session") and AVAILABLE at every later checkpoint: one reading, never three in a row."""
    quiet = {"alpaca-iex": NO_TRADE_YET}
    up = {"alpaca-iex": dict(status="AVAILABLE", reason="", observed_through=None)}
    code, lines = audited({c: (quiet if c == "PREMARKET" else up) for c in audit.CHECKPOINTS})
    assert code == 0 and lines[0].startswith("LEGACY SESSION /") and lines[1].startswith("AUDIT /")

