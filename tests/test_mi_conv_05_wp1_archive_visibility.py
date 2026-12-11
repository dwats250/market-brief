"""MI-CONVERGENCE-05 WP1: a failed v2 run-archive write is visible where operators look, and the receipt records stay
compatible.

Visible without changing anything a reader sees or the run's own result: a log line and warning annotation, a
versioned `archive_write` record in the receipt (present only on failure), a report-only line in the daily audit
(never an exit code). B-13: an unavailable glance gives each observation the record's own reason.

Receipt compatibility: every reader of receipts in this repository tolerates receipts with and without the
`archive_push` and `archive_write` keys.
"""

import json
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
from test_cadence import TUE, Day
from test_data_only_recovery import Payloads, at, day_with_payloads, env
from test_receipt_audit import EVENING, MON, REPO, FakeGitHub
from test_run_archive_v2 import deterministic, proxies, tree

from market_brief import audit, glance, receipts, run_archive, usage
from market_brief.receipts import RECEIPT_SCHEMA, archive_push, archive_write, build_receipt

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def day(monkeypatch, tmp_path):
    return Day(monkeypatch, tmp_path)


# --- B-13: the reason of an unavailable glance ---------------------------------------------------------------------

def test_an_unavailable_glance_gives_each_observation_the_records_own_reason():
    record = dict(status="unavailable", markets={}, reason="URLError")
    snapshot = run_archive.glance_snapshot(record, glance.view(record), False)
    assert snapshot["status"] == "unavailable" and snapshot["observations"]
    assert {row["reason"] for row in snapshot["observations"]} == {"URLError"}
    assert all(row["change_pct"] is None and row["observed_at"] is None for row in snapshot["observations"])


def test_a_record_with_no_reason_and_no_rows_still_reads_not_collected_and_stored_reasons_are_kept():
    bare = dict(status="unavailable", markets={})
    assert {r["reason"] for r in run_archive.glance_snapshot(bare, None, False)["observations"]} == {"not collected"}
    markets = dict(EWY=dict(change_pct=None, reason="no current print"),
                   EWJ=dict(change_pct=1.2, observed_at="2026-12-08T14:00:00Z", reason=""))
    record = dict(status="ok", markets=markets, reason="ignored: the funds carry their own")
    rows = {r["code"]: r["reason"] for r in run_archive.glance_snapshot(record, None, True)["observations"]}
    assert rows["EWY"] == "no current print" and rows["EWJ"] == ""
    assert rows["EWT"] == rows["EWH"] == rows["EWG"] == "ignored: the funds carry their own"  # no row of its own


def test_no_record_at_all_is_unchanged():
    snapshot = run_archive.glance_snapshot(None, None, False)
    assert snapshot["status"] == "not_collected" and snapshot["observations"] == []


# --- the log line -------------------------------------------------------------------------------------------------

def failing_writer(monkeypatch, error="disk full"):
    def broken(*args, **kwargs):
        raise OSError(error)
    monkeypatch.setattr(run_archive, "_write", broken)


def test_a_failed_write_prints_one_alarm_line_and_a_warning_never_an_error(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    failing_writer(monkeypatch, "disk full\n::error::injected\nsecond line")
    metadata = dict(validation="PASS")
    result = run_archive.complete(tmp_path, metadata, dict(content_hash="x"), None, None)
    assert result is metadata and "archive_schema" not in metadata and metadata["archive_error"].startswith("OSError")
    out = capsys.readouterr().out.splitlines()
    assert [line for line in out if line.startswith("ALARM / archive-write / ")] and len(out) == 2
    assert out[1].startswith("::warning title=Market Brief run archive stayed v1::")
    assert not any(line.startswith("::error") for line in out)  # newlines in the reason never start a command


def test_a_failed_write_off_actions_prints_only_the_alarm_line(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    failing_writer(monkeypatch)
    run_archive.complete(tmp_path, dict(validation="PASS"), dict(content_hash="x"), None, None)
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1 and out[0].startswith("ALARM / archive-write / the run's v2 archive members")


def test_a_successful_write_prints_nothing(tmp_path, capsys):
    metadata = run_archive.complete(tmp_path, dict(validation="PASS"), dict(content_hash="x"), None, None)
    assert metadata["archive_schema"] == run_archive.ARCHIVE_SCHEMA and "archive_error" not in metadata
    assert capsys.readouterr().out == ""


def test_the_log_line_can_never_raise(tmp_path, monkeypatch):
    failing_writer(monkeypatch)
    monkeypatch.setattr("builtins.print", lambda *a, **k: (_ for _ in ()).throw(BrokenPipeError("closed")))
    metadata = run_archive.complete(tmp_path, dict(validation="PASS"), dict(content_hash="x"), None, None)
    assert metadata["archive_error"].startswith("OSError")


# --- the receipt record --------------------------------------------------------------------------------------------

def test_the_receipt_record_is_present_only_on_failure_and_versioned():
    assert archive_write(None) is None and archive_write({}) is None and archive_write(dict(archive_error="")) is None
    assert archive_write(dict(archive_error=7)) is None and archive_write(dict(archive_error="  ")) is None
    record = archive_write(dict(archive_error="OSError: disk full\n" + "x" * 400))
    assert record["version"] == receipts.ARCHIVE_RECORD_VERSION == 1 and record["state"] == "failed"
    assert "\n" not in record["error"] and len(record["error"]) <= receipts.REASON_LIMIT


def test_a_real_run_that_fails_to_write_its_archive_is_green_and_its_receipt_says_so(day, monkeypatch, capsys):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    failing_writer(monkeypatch)
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    assert "ALARM / archive-write / " in capsys.readouterr().out
    now = at(f"{TUE}T13:03:10+00:00")
    receipt = build_receipt(env("PREMARKET"), day.root, now)
    assert receipt["archive_write"] == dict(version=1, state="failed", error="OSError: disk full")
    assert receipt["outcome"] == "published" and receipt["published"] is True and receipt["validation"] == "PASS"
    assert "archive_push" not in receipt and receipt["schema_version"] == RECEIPT_SCHEMA == "market-brief.receipt.v2"


def test_a_receipt_without_an_archive_failure_is_byte_identical_to_one_without_the_field(day, monkeypatch):
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    now = at(f"{TUE}T13:03:10+00:00")
    receipt = build_receipt(env("PREMARKET"), day.root, now)
    assert "archive_write" not in receipt and "archive_push" not in receipt
    # The same run with the archive code removed altogether writes the same receipt, byte for byte.
    path = day.folder("PREMARKET") / "metadata.json"
    stored = json.loads(path.read_text())
    assert "archive_schema" in stored and "archive_error" not in stored
    monkeypatch.setattr(receipts, "archive_write", lambda metadata: None)
    monkeypatch.setattr(receipts, "archive_push", lambda environment, root=None: None)
    assert json.dumps(build_receipt(env("PREMARKET"), day.root, now), sort_keys=True) == \
        json.dumps(receipt, sort_keys=True)


def test_page_publication_and_attempts_do_not_change_when_the_write_fails(tmp_path):
    results = {}
    for label in ("healthy", "failing"):
        with pytest.MonkeyPatch.context() as mp:
            mp.delenv("GITHUB_REPOSITORY", raising=False)
            deterministic(mp)
            if label == "failing":
                failing_writer(mp)
            proxies(mp, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
            one = Day(mp, tmp_path / label)
            assert one.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", intraday=False) == 0
            assert one.run(f"{TUE}T13:31:00+00:00", "OPEN_1M", command="schedule") == 0
            results[label] = tree(tmp_path / label, ["PREMARKET", "OPEN_1M"])
    (healthy, added, healthy_receipts), (failing, none, failing_receipts) = results["healthy"], results["failing"]
    assert added and not none
    pages = [rel for rel in healthy if rel.endswith(("brief.html", "index.html"))]
    assert pages and all(failing[rel] == healthy[rel] for rel in healthy), "every reader-facing file is identical"
    # Only the receipts differ, by the one new key.
    for checkpoint, text in failing_receipts.items():
        value = json.loads(text)
        assert value.pop("archive_write")["state"] == "failed"
        assert json.dumps(value, sort_keys=True) == healthy_receipts[checkpoint]


# --- the audit line: report only -----------------------------------------------------------------------------------

FAILED_WRITE = dict(archive_write=dict(version=1, state="failed", error="OSError: disk full"))


def test_the_audit_reports_a_failed_write_and_never_changes_its_exit_code_or_headlines():
    artifacts, archives = day_with_payloads()
    plain = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    artifacts, archives = day_with_payloads(HOURLY_1100=FAILED_WRITE, CLOSE_1M=FAILED_WRITE)
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == plain[0] == 0
    extra = [line for line in lines if line.startswith("ARCHIVE WRITE / ")]
    assert extra == [f"ARCHIVE WRITE / {MON} / 2 checkpoints wrote no v2 run archive and stayed v1 (report only; the "
                     "page and the 30-day artifact are unaffected): HOURLY_1100 (OSError: disk full); "
                     "CLOSE_1M (OSError: disk full)"]
    assert [line for line in lines if line not in extra] == plain[1]


def test_a_failed_write_changes_no_other_verdict_when_the_audit_is_red():
    down = dict(status="UNAVAILABLE", reason="HTTP 404", observed_through="2026-12-01")
    changes = {cp: dict(sources=dict(treasury=down)) for cp in audit.CHECKPOINTS}
    artifacts, archives = day_with_payloads(**changes)
    red = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    changes["HOURLY_1100"] = dict(changes["HOURLY_1100"], **FAILED_WRITE)
    artifacts, archives = day_with_payloads(**changes)
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == red[0] == audit.SOURCE_FAILURE
    assert [line for line in lines if not line.startswith("ARCHIVE WRITE / ")] == red[1]


@pytest.mark.parametrize("garbage", [None, "failed", 3, [], dict(), dict(state="ok"), dict(state=None)])
def test_a_malformed_or_non_failing_write_record_adds_no_line(garbage):
    artifacts, archives = day_with_payloads(HOURLY_1100=dict(archive_write=garbage))
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == 0 and not any(line.startswith("ARCHIVE WRITE") for line in lines)


def test_the_write_line_is_present_on_a_missed_wake_report_too():
    artifacts, archives = day_with_payloads(HOURLY_1100=FAILED_WRITE)
    artifacts = [a for a in artifacts if "-HOURLY_1500-" not in a["name"]]
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == 1 and lines[0].startswith("MISSED / ") and any(t.startswith("ARCHIVE WRITE / ") for t in lines)


# --- every reader of receipts tolerates the archive keys -----------------------------------------------------------
# Inventory (grep over src, scripts, tools and experiments for receipt readers):
#   src/market_brief/audit.py                       receipt_payload, receipt_health, source_verdict, opportunity_state,
#                                                   archive_verdict, archive_write_verdict
#   src/market_brief/usage.py                       receipt_record / read_receipts
#   src/market_brief/cli.py                         raise_alarm reads build_receipt(...).get("alarm") only
#   scripts/archive_store/archive_store.py          status() reads outcome, published, continuity, session, checkpoint
#   experiments/amon-hen/shadow_compare.py          receipts() / committed()
#   src/market_brief/receipts.py                    the writer
# No other code reads a receipt's keys.

ARCHIVE_KEYS = dict(
    archive_push=dict(step="success", result="archived", state="archived",
                      sweep=dict(version=1, quarantined=1, unverified=2, quarantined_artifacts=["a.zip"])),
    archive_write=dict(version=1, state="failed", error="OSError: disk full"))


def receipt_value(checkpoint="PREMARKET", **extra):
    base = dict(schema_version=RECEIPT_SCHEMA, session_date=MON, checkpoint=checkpoint, run_id="1001", kind="synthesis",
                outcome="published", page="published", deployed=True, collection="completed", evidence="preserved",
                continuity="advanced", published=True, publish_sha="abc1234", metadata_run="live-premarket-1",
                scheduled_at=f"{MON}T13:00:00+00:00", analysis_accepted=True,
                synthesis=dict(status="accepted", calls=1, cost=0.01, prompt_tokens=10, completion_tokens=5,
                               model="m", response_id="r"), alarm=None)
    return dict(base, **extra)


def zip_receipt(directory, value, name):
    path = directory / name
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr("receipt.json", json.dumps(value))
    return path


@pytest.mark.parametrize("extra", [{}, ARCHIVE_KEYS, dict(archive_push=ARCHIVE_KEYS["archive_push"]),
                                   dict(archive_write=ARCHIVE_KEYS["archive_write"]),
                                   dict(archive_push="not a record", archive_write=["not", "a", "record"])])
def test_the_audit_reads_receipts_with_and_without_the_archive_keys(extra):
    artifacts, archives = day_with_payloads(HOURLY_1100=extra)
    code, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert code == 0 and any("HOURLY_1100" in line and "page published" in line for line in lines)


def test_usage_reads_receipts_with_and_without_the_archive_keys(tmp_path):
    for index, extra in enumerate(({}, ARCHIVE_KEYS)):
        zip_receipt(tmp_path, receipt_value(run_id=str(1000 + index), session_date=f"2026-12-0{index + 1}", **extra),
                    f"2026-12-0{index + 1}_market-brief-receipt-2026-12-0{index + 1}-PREMARKET-{1000 + index}.zip")
    records = usage.read_receipts(tmp_path)
    assert len(records) == 2
    assert {r["session_date"] for r in records} == {"2026-12-01", "2026-12-02"}


@pytest.mark.private_tree
def test_shadow_compare_reads_receipts_with_and_without_the_archive_keys(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("shadow_compare_wp1", ROOT / "experiments/amon-hen/shadow_compare.py")
    shadow = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(shadow)
    for index, extra in enumerate(({}, ARCHIVE_KEYS)):
        zip_receipt(tmp_path, receipt_value(run_id=str(2000 + index), checkpoint=("PREMARKET", "OPEN_1M")[index],
                                            **extra),
                    f"x_market-brief-receipt-{MON}-{('PREMARKET', 'OPEN_1M')[index]}-{2000 + index}.zip")
    found, unreadable = shadow.receipts(tmp_path)
    assert not unreadable and len(found) == 2
    assert [shadow.committed(r) for r in found] == [True, True]


def test_the_archive_store_status_reads_receipts_with_and_without_the_archive_keys(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("archive_store_wp1", ROOT / "scripts/archive_store/archive_store.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    store = tmp_path / "zips"
    store.mkdir()
    for index, extra in enumerate(({}, ARCHIVE_KEYS)):
        zip_receipt(store, receipt_value(run_id=str(3000 + index), **extra),
                    f"2026-12-08_market-brief-receipt-{MON}-PREMARKET-{3000 + index}_{index + 90}.zip")
    tool.ingest_artifacts(tmp_path / "store", "b", "test", [store])
    report = tool.status(tmp_path / "store")
    assert report["receipts_unreadable"] == 0 and report["receipts_checked"] == 2


def test_the_alarm_step_reads_a_receipt_built_with_the_archive_keys(day, monkeypatch, capsys):
    from market_brief import cli
    proxies(monkeypatch, datetime.fromisoformat(f"{TUE}T13:00:10+00:00"))
    failing_writer(monkeypatch)
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    capsys.readouterr()
    for key, value in env("PREMARKET").items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("RECEIPT_ARCHIVE_PUSH", "failure")
    assert cli.raise_alarm(at(f"{TUE}T13:03:10+00:00")) == 0
    assert "ALARM / none / " in capsys.readouterr().out


def test_the_receipt_schema_stays_v2_because_the_audit_demands_an_exact_match():
    """Bumping RECEIPT_SCHEMA would make `receipt_payload` return None for every older receipt. Additive keys are the
    only compatible change: this pins that choice."""
    assert RECEIPT_SCHEMA == "market-brief.receipt.v2"
    old = json.dumps(dict(receipt_value(), schema_version="market-brief.receipt.v1")).encode()
    import io
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as bundle:
        bundle.writestr("r.json", old)
    assert audit.receipt_payload(stream.getvalue(), MON, "PREMARKET", "1001") is None


def test_the_archive_push_record_is_unchanged_without_a_result_file():
    environment = dict(RECEIPT_ARCHIVE_PUSH="success", RECEIPT_ARCHIVE_PUSH_RESULT="archived")
    assert archive_push(environment) == dict(step="success", result="archived", state="archived")
    assert archive_push(environment, None) == archive_push(environment)
