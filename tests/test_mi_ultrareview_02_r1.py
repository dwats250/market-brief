"""MI-ULTRAREVIEW-02-R1: the five findings of the second Ultrareview on the production execution path (983340e).

1. A documented provider outage the exchange did not list (Cloudflare's 520-524 between the edge and OpenRouter's
   origin, Anthropic's 529 overload) was unclassified, so an opening analysis that met one failed red although the
   session held an accepted interpretation. They are now transient: the deterministic refresh publishes, with no retry
   and no second paid call, and the page and receipt name the status. Every other unlisted status still fails closed.
2. `usage.read_receipts` keyed receipts by checkpoint, so a duplicate wake that skipped, or an owner's repay, stopped
   the usage command. A record is now one execution (workflow run and attempt); the same receipt read twice is one
   record, and two different receipts naming one execution are still refused.
3. The archive sweep read only the newest 300 artifacts, so an artifact it was still retrying aged out of
   reconciliation and the push went green. Discovery now reaches back to the archive's own coverage watermark, which
   never passes an unresolved artifact; a listing that cannot reach it is a reported coverage gap; an artifact that
   expired before it was archived is quarantined and named.
4. `amon_macro.enabled` reads the flag through `experiments.enabled`.
5. `experiments` parses the flag file once per read, in one place, with no cache.

Offline: the HTTP layer, the GitHub artifact listing and the archive remote are local fakes.
"""

import json
import zipfile
from datetime import datetime

import pytest
from test_archive_push import REAL_GIT, SOURCE, TUE, Actions, content_rows, full_clone, git, seeded, sweep, tool
from test_cadence import TUE as CADENCE_TUE
from test_cadence import Day
from test_failure_classification import evidence_only, http_error
from test_mi_conv_05_wp1_sweep import archive

from market_brief import amon_macro, experiments, usage
from market_brief import synthesize as module
from market_brief.receipts import build_receipt

# --- 1. provider failure classification ------------------------------------------------------------------------------

@pytest.fixture
def day(monkeypatch, tmp_path):
    """A production day with only the HTTP layer faked (as in test_failure_classification)."""
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key-not-real")
    return Day(monkeypatch, tmp_path)


OUTAGES = (520, 521, 522, 523, 524, 529)
STILL_CLOSED = (501, 505, 525, 526, 530, 599)


def post(monkeypatch, status, message="provider said no"):
    monkeypatch.setattr(module, "urlopen", http_error(status, message))
    with pytest.raises(module.ProviderFailure) as raised:
        module._openrouter_post({"model": "m"}, "test-key-not-real")
    return raised.value


@pytest.mark.parametrize("status", OUTAGES)
def test_a_documented_provider_outage_is_classified_transient_where_it_arises(monkeypatch, status):
    failure = post(monkeypatch, status)
    assert module.failure_kind(failure) == "transient"
    assert f"HTTP {status}" in str(failure), "the status stays in the failure's own message"


@pytest.mark.parametrize("status", (408, 429, 500, 502, 503, 504))
def test_the_statuses_already_transient_stay_transient(monkeypatch, status):
    assert module.failure_kind(post(monkeypatch, status)) == "transient"


@pytest.mark.parametrize("status", STILL_CLOSED)
def test_every_other_unlisted_status_is_still_unclassified(monkeypatch, status):
    assert module.failure_kind(post(monkeypatch, status)) is None


@pytest.mark.parametrize(("status", "kind"), [(400, "configuration"), (401, "authentication"),
                                              (403, "authentication"), (402, "credit"), (422, "configuration")])
def test_configuration_authorization_and_credit_are_unchanged(monkeypatch, status, kind):
    assert module.failure_kind(post(monkeypatch, status)) == kind


@pytest.mark.parametrize("status", OUTAGES)
def test_an_outage_at_the_opening_publishes_the_refresh_under_the_accepted_premarket(day, monkeypatch, status):
    assert day.run(f"{CADENCE_TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    fake = http_error(status, "Overloaded")
    monkeypatch.setattr(module, "urlopen", fake)
    monkeypatch.setattr(module, "sleep", lambda seconds: pytest.fail("no retry may be waited for"))
    assert day.run(f"{CADENCE_TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    metadata = day.metadata("OPEN_30M")
    assert metadata["validation"] == "DEGRADED" and metadata.get("alarm") is None
    assert len(fake.requests) == 1 and metadata["synthesis"]["calls"] == 1, "one request, one paid call, no retry"
    # Attribution: the page's degraded record and the run's error name the provider status.
    assert f"transient HTTP {status}" in metadata["degraded_from"]["reason"]
    assert f"transient HTTP {status}" in metadata["error"]
    assert metadata["interpretation"]["checkpoint"] == "PREMARKET", "the accepted interpretation stands"


@pytest.mark.parametrize("status", (529, 522))
def test_an_outage_at_premarket_takes_the_same_path_as_any_other_transient_failure(day, monkeypatch, status):
    """No accepted interpretation: the class's existing evidence-only page, gated exactly as a 503 is."""
    fake = http_error(status)
    monkeypatch.setattr(module, "urlopen", fake)
    metadata = evidence_only(day)
    assert len(fake.requests) == 1 and "alarm" not in metadata


@pytest.mark.parametrize("status", STILL_CLOSED)
def test_an_unclassified_failure_still_fails_closed_with_an_accepted_premarket(day, monkeypatch, status):
    assert day.run(f"{CADENCE_TUE}T13:01:00+00:00", "PREMARKET", command="schedule") == 0
    fake = http_error(status)
    monkeypatch.setattr(module, "urlopen", fake)
    assert day.run(f"{CADENCE_TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 2
    assert day.published == ["PREMARKET"] and day.metadata("OPEN_30M").get("validation") != "DEGRADED"
    assert len(fake.requests) == 1


# --- 2. usage receipt identity ---------------------------------------------------------------------------------------

PAID = dict(status="accepted", calls=1, model="anthropic/claude-opus-5.5", prompt_tokens=30000,
            completion_tokens=2000, cost=0.16, response_id="gen-1", repairs=0)
SKIPPED = dict(status="not_run", calls=0, model=None, prompt_tokens=None, completion_tokens=None, cost=None,
               response_id=None, repairs=0)


def receipt(run_id, synthesis, session="2026-12-01", checkpoint="PREMARKET", attempt="1", outcome="published",
            metadata_run="live-premarket-130000-abcd1234"):
    """A receipt as `receipts.build_receipt` writes it, reduced to the fields the usage reader takes."""
    return dict(schema_version=2, session_date=session, checkpoint=checkpoint, kind="synthesis", run_id=run_id,
                run_attempt=attempt, outcome=outcome, synthesis=synthesis, metadata_run=metadata_run)


def zipped(folder, value, artifact_id, name=None):
    run = value.get("run_id") or "local"
    name = name or f"market-brief-receipt-{value['session_date']}-{value['checkpoint']}-{run}"
    path = folder / f"{value['session_date']}_{name}_{artifact_id}.zip"
    with zipfile.ZipFile(path, "w") as archive_:
        archive_.writestr(f"{value['session_date']}-{value['checkpoint']}-{run}.json", json.dumps(value))
    return path


def test_a_duplicate_wake_that_skipped_is_its_own_record_beside_the_paid_run(tmp_path):
    zipped(tmp_path, receipt("4242", PAID), 11)
    zipped(tmp_path, receipt("4250", SKIPPED, outcome="not_finished", metadata_run=None), 12)
    records = usage.read_receipts(tmp_path)
    assert [(r["receipt_run_id"], r["status"], r["calls"]) for r in records] == [("4242", "accepted", 1),
                                                                                ("4250", "not_run", 0)]
    total = usage.aggregate(records)
    assert total["records"] == 2 and total["billed_calls"] == 1 and total["cost_usd"] == 0.16
    assert total["by_checkpoint"]["PREMARKET"]["checkpoints"] == 1, "one editorial checkpoint, two executions"
    assert total["by_checkpoint"]["PREMARKET"]["calls_with_usage"] == 1 and total["sessions"] == 1


def test_a_skipped_wake_built_by_the_real_receipt_step_reads_cleanly(tmp_path):
    """The SKIP run's receipt as production builds it: no run folder, so no metadata and no call."""
    environment = dict(RECEIPT_CHECKPOINT="PREMARKET", RECEIPT_RESTORE="success", RECEIPT_PIPELINE="success",
                       GITHUB_RUN_ID="4250", GITHUB_RUN_ATTEMPT="1")
    skip = build_receipt(environment, tmp_path / "empty", datetime.fromisoformat("2026-12-01T13:05:00+00:00"))
    assert skip["synthesis"]["status"] == "not_run" and skip["synthesis"]["calls"] == 0
    archives = tmp_path / "archives"
    archives.mkdir()
    zipped(archives, receipt("4242", PAID), 11)
    zipped(archives, skip, 12)
    records = usage.read_receipts(archives)
    assert len(records) == 2 and all(usage.validate_record(r) == [] for r in records)
    assert usage.aggregate(records)["billed_calls"] == 1


def test_a_repay_is_a_second_paid_call_counted_once_each(tmp_path):
    first = dict(PAID, status="rejected", cost=0.15, response_id="gen-1")
    second = dict(PAID, cost=0.17, response_id="gen-2")
    zipped(tmp_path, receipt("4242", first, outcome="synthesis_rejected"), 11)
    zipped(tmp_path, receipt("4300", second), 12)
    total = usage.aggregate(usage.read_receipts(tmp_path))
    assert total["billed_calls"] == 2 and total["cost_usd"] == 0.32
    assert total["paid_but_rejected"] == dict(calls=1, cost_usd=0.15)
    assert total["by_checkpoint"]["PREMARKET"]["checkpoints"] == 1


def test_a_rerun_attempt_of_one_workflow_run_is_its_own_execution(tmp_path):
    zipped(tmp_path, receipt("4242", dict(PAID, status="rejected"), outcome="synthesis_rejected"), 11)
    zipped(tmp_path, receipt("4242", SKIPPED, attempt="2", outcome="not_finished"), 12,
           name="market-brief-receipt-2026-12-01-PREMARKET-4242-attempt2")
    assert [r["receipt_run_attempt"] for r in usage.read_receipts(tmp_path)] == ["1", "2"]


def test_the_same_receipt_read_twice_is_one_record(tmp_path):
    value = receipt("4242", PAID)
    zipped(tmp_path, value, 11)
    zipped(tmp_path, value, 99)          # the same artifact captured again (a laptop copy beside a swept one)
    records = usage.read_receipts(tmp_path)
    assert len(records) == 1 and usage.aggregate(records)["cost_usd"] == 0.16


def test_two_different_receipts_naming_one_execution_are_refused(tmp_path):
    zipped(tmp_path, receipt("4242", PAID), 11)
    zipped(tmp_path, receipt("4242", dict(PAID, cost=0.99)), 12)
    with pytest.raises(ValueError, match="two different receipts for 2026-12-01 PREMARKET run 4242 attempt 1"):
        usage.read_receipts(tmp_path)


def test_receipts_that_name_no_run_keep_the_earlier_rule(tmp_path):
    """Historical shape (no run id): identical copies are one record; different ones are still refused."""
    value = receipt(None, PAID)
    zipped(tmp_path, value, 11, name="market-brief-receipt-2026-12-01-PREMARKET-1")
    zipped(tmp_path, value, 12, name="market-brief-receipt-2026-12-01-PREMARKET-2")
    records = usage.read_receipts(tmp_path)
    assert len(records) == 1 and records[0]["receipt_run_id"] is None
    zipped(tmp_path, receipt(None, SKIPPED), 13, name="market-brief-receipt-2026-12-01-PREMARKET-3")
    with pytest.raises(ValueError, match="two different receipts for 2026-12-01 PREMARKET$"):
        usage.read_receipts(tmp_path)


def test_the_command_sums_a_day_with_a_duplicate_wake_and_names_records_by_run(tmp_path, capsys):
    zipped(tmp_path, receipt("4242", PAID), 11)
    zipped(tmp_path, receipt("4250", SKIPPED, outcome="not_finished", metadata_run=None), 12)
    zipped(tmp_path, receipt("4251", dict(PAID, cost=-1)), 13)            # a record with a problem
    assert usage.main([str(tmp_path)]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["records"] == 3 and summary["by_checkpoint"]["PREMARKET"]["checkpoints"] == 1
    assert list(summary["record_problems"]) == ["2026-12-01 PREMARKET run 4251"]


def test_records_without_a_session_date_are_never_merged_into_one_checkpoint():
    undated = [dict(usage.receipt_record(receipt(run, PAID)), session_date=None) for run in ("1", "2")]
    assert usage.aggregate(undated)["by_checkpoint"]["PREMARKET"]["checkpoints"] == 2


def test_a_receipt_record_with_its_execution_still_validates():
    record = usage.receipt_record(receipt("4242", PAID))
    assert usage.validate_record(record) == [] and (record["receipt_run_id"], record["receipt_run_attempt"]) == (
        "4242", "1")
    assert usage.receipt_record(receipt(4242, PAID, attempt=2))["receipt_run_attempt"] == "2"
    assert usage.receipt_record(receipt("", PAID, attempt=None))["receipt_run_id"] is None


# --- 3. archive sweep completeness -----------------------------------------------------------------------------------

def filler(actions, start, count):
    """Newer artifacts of kinds the sweep never takes: they only push older ones down the listing."""
    for number in range(count):
        actions.add(start + number, "github-pages", run=9000 + start + number)


def receipt_entry(actions, identity):
    return actions.add(identity, f"market-brief-receipt-{TUE}-HOURLY_1100-{700 + identity}")


def receipt_file(identity):
    return f"2026-12-09_market-brief-receipt-{TUE}-HOURLY_1100-{700 + identity}_{identity}.zip"


def bookkeeping(store, kind):
    return [row for _, _, row in tool.rows(store) if row["kind"] == kind]


def test_an_artifact_still_failing_never_ages_out_of_the_sweep(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    receipt_entry(actions, 5)
    saved = actions.blobs.pop(5)                                   # its download keeps failing
    first = sweep(store, actions)
    assert first["unresolved"] == 1 and first["pending"] == 1
    assert [row["swept_artifact"] for row in bookkeeping(store, tool.PENDING_KIND)] == ["5"]
    filler(actions, 100, 350)                                      # a week of newer artifacts
    for _ in range(3):
        later = sweep(store, actions)
        assert later["unresolved"] == 1 and later["candidates"] == 1, "still retried, however far it has aged"
    assert len(bookkeeping(store, tool.PENDING_KIND)) == 1, "recorded pending once"
    actions.blobs[5] = saved
    recovered = sweep(store, actions)
    assert recovered["ingested"] == 1 and recovered["unresolved"] == 0 and recovered["pending"] == 0
    assert sweep(store, actions)["candidates"] == 0 and tool.verify(store)["ok"]


def test_a_pending_artifact_the_listing_no_longer_reaches_is_fetched_by_its_id(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    receipt_entry(actions, 5)
    saved = actions.blobs.pop(5)
    filler(actions, 6, 5)
    assert sweep(store, actions)["pending"] == 1                   # watermark 10, receipt 5 pending
    filler(actions, 100, 500)
    actions.blobs[5] = saved
    result = sweep(store, actions, max_listing_pages=4)            # the listing stops long before receipt 5
    assert any(request.endswith("/artifacts/5") for request in actions.requests)
    assert result["ingested"] == 1 and result["pending"] == 0
    assert result["coverage_gap"] is True and result["unresolved"] == 1, "the cut listing is still reported"
    assert {r["artifact_id"] for r in content_rows(store)} == {"5"}


def test_a_listing_that_moves_while_it_is_read_never_lets_an_owed_artifact_go(tmp_path):
    """The reviewer's case: receipt 5 is owed, and a newer artifact is deleted after page 3 is read, so every later
    entry moves up one place and receipt 5 is never on a page that is read."""
    actions, store = Actions(), tmp_path / "store"
    receipt_entry(actions, 5)
    actions.blobs.pop(5)
    assert sweep(store, actions)["pending"] == 1
    filler(actions, 100, 400)                                      # receipt 5 is now the first entry of page 5

    def delete_one(page):
        if page == 4:
            actions.entries[:] = [entry for entry in actions.entries if entry["id"] != 499]
    actions.after_page = delete_one
    moved = sweep(store, actions)
    actions.after_page = None
    assert moved["listing_whole"] is False, "the listing's total changed while it was read"
    assert moved["unresolved"] == 1 and moved["pending"] == 1, "fetched by its id, still failing, still owed"
    assert any(request.endswith("/artifacts/5") for request in actions.requests)
    assert moved["covered_through"] == 5, "a listing that moved records no new watermark"


def test_a_new_artifact_a_moving_listing_skipped_is_found_by_the_next_push(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    filler(actions, 1, 10)
    assert sweep(store, actions)["covered_through"] == 10
    receipt_entry(actions, 20)                                     # never seen by any push yet
    filler(actions, 100, 300)                                      # receipt 20 is the first entry of page 4

    def delete_one(page):                                          # after page 3, it moves up onto page 3
        if page == 3:
            actions.entries[:] = [entry for entry in actions.entries if entry["id"] != 399]
    actions.after_page = delete_one
    moved = sweep(store, actions)
    actions.after_page = None
    assert moved["ingested"] == 0, "the moving listing never showed it"
    assert moved["listing_whole"] is False and moved["covered_through"] == 10, "so no watermark passes it"
    found = sweep(store, actions)
    assert found["ingested"] == 1 and found["listing_whole"] is True and found["covered_through"] == 398


def test_an_old_id_out_of_order_does_not_end_the_listing_early(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    filler(actions, 1, 10)
    sweep(store, actions)                                          # watermark 10
    receipt_entry(actions, 20)
    filler(actions, 100, 450)
    plain = actions.json

    def disordered(request):
        listing = plain(request)
        if request[0].endswith("page=1"):                         # an old id listed among the newest
            listing["artifacts"][50] = dict(listing["artifacts"][50], id=3)
        return listing
    actions.json = disordered
    result = sweep(store, actions)
    assert result["ingested"] == 1 and {r["artifact_id"] for r in content_rows(store)} == {"20"}


def test_deferred_artifacts_are_still_taken_after_they_leave_the_window(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    for identity in range(1, 6):
        receipt_entry(actions, identity)
    first = sweep(store, actions, limit=2)
    assert first["deferred"] == 3 and first["pending"] == 3 and first["unresolved"] == 0
    filler(actions, 100, 400)
    assert sweep(store, actions, limit=2)["ingested"] == 2
    final = sweep(store, actions, limit=2)
    assert final["ingested"] == 1 and final["deferred"] == 0 and final["pending"] == 0
    assert sorted(int(r["artifact_id"]) for r in content_rows(store)) == [1, 2, 3, 4, 5]


def test_artifacts_made_while_no_push_ran_are_swept_on_recovery(tmp_path):
    """The push outage (an expired archive token): no sweep for a week, then one push lists back to the watermark."""
    actions, store = Actions(), tmp_path / "store"
    filler(actions, 1, 10)
    assert sweep(store, actions)["covered_through"] == 10
    for identity in (20, 21, 22):                                  # receipts the outage left behind
        receipt_entry(actions, identity)
    filler(actions, 100, 400)
    result = sweep(store, actions)
    assert result["ingested"] == 3 and result["unresolved"] == 0 and result["pages"] == 5
    assert {r["artifact_id"] for r in content_rows(store)} == {"20", "21", "22"}


def test_a_listing_that_cannot_reach_the_watermark_is_a_coverage_gap_not_a_success(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    filler(actions, 1, 10)
    sweep(store, actions)
    receipt_entry(actions, 20)
    filler(actions, 100, 500)
    gap = sweep(store, actions, max_listing_pages=4)
    assert gap["coverage_gap"] is True and gap["unresolved"] == 1 and gap["covered_through"] == 10
    assert gap["ingested"] == 0, "the receipt beyond the cap was never seen, and is not claimed"
    assert tool.sweep_watermark([row for _, _, row in tool.rows(store)], SOURCE)[0] == 10, "no coverage is recorded"
    healed = sweep(store, actions)                                 # the default cap reaches it
    assert healed["coverage_gap"] is False and healed["ingested"] == 1 and healed["unresolved"] == 0


def test_a_listing_out_of_time_is_a_coverage_gap_and_leaves_the_run_its_budget(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    filler(actions, 1, 10)
    sweep(store, actions)
    filler(actions, 100, 600)
    ticks = iter(range(0, 10_000, 30))
    slow = sweep(store, actions, budget=75.0, clock=lambda: next(ticks))
    assert slow["coverage_gap"] is True and slow["unresolved"] == 1 and slow["pages"] == 3
    assert slow["covered_through"] == 10


def test_the_first_push_records_a_bounded_baseline_however_long_the_listing(tmp_path):
    """No watermark yet: the newest three pages, as before, and the oldest id seen marks where the archive begins."""
    actions, store = Actions(), tmp_path / "store"
    for identity in range(1, 41):                                  # forty attempts that expired before any archive
        actions.add(identity, f"market-brief-attempt-2026-09-{8 + identity % 20:02d}-PREMARKET", expired=True)
    filler(actions, 100, 450)
    first = sweep(store, actions)
    assert first["pages"] == 3 and first["coverage_gap"] is False and first["covered_through"] == 549
    assert first["quarantined"] == [] and first["expired"] == [], "history older than the archive is not reported"
    coverage = bookkeeping(store, tool.COVERAGE_KIND)
    assert [(row["covered_through"], row["baseline_from"], row["source"]) for row in coverage] == [(549, 250, SOURCE)]
    filler(actions, 1000, 2)
    assert sweep(store, actions)["pages"] == 3, "from then on, the old window"


def test_an_owed_artifact_that_expires_is_quarantined_and_named_not_dropped(tmp_path, capsys):
    actions, store = Actions(), tmp_path / "store"
    receipt_entry(actions, 5)
    actions.blobs.pop(5)
    assert sweep(store, actions)["unresolved"] == 1
    actions.entries[0]["expired"] = True                           # 90 days later: GitHub expired it
    filler(actions, 100, 350)
    lost = sweep(store, actions)
    assert lost["expired"] == lost["newly_quarantined"] == lost["quarantined"] == [receipt_file(5)]
    assert lost["unresolved"] == 0 and lost["pending"] == 0
    rows = bookkeeping(store, tool.QUARANTINE_KIND)
    assert [(row["path"], row["reason"]) for row in rows] == [("sweep/5/EXPIRED.json", tool.EXPIRED_REASON)]
    assert json.loads(tool.object_path(store, rows[0]["sha256"]).read_text())["file"] == receipt_file(5)
    tool.announce_sweep(lost)
    out = capsys.readouterr().out
    assert "expired on GitHub before the archive held it" in out and "30-day artifacts" not in out
    assert sweep(store, actions)["newly_quarantined"] == [], "recorded once"


def test_an_expired_artifact_the_archive_should_hold_but_does_not_is_reported(tmp_path):
    """Inside the archive's own range, not held and not pending: the invariant broke, so it is named, not dropped."""
    actions, store = Actions(), tmp_path / "store"
    filler(actions, 1, 10)
    sweep(store, actions)                                          # baseline from 1, watermark 10
    receipt_entry(actions, 11)
    actions.entries[-1]["expired"] = True
    assert sweep(store, actions)["expired"] == [receipt_file(11)]


def test_an_archived_artifact_that_expires_later_is_not_reported(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    receipt_entry(actions, 5)
    filler(actions, 100, 3)
    assert sweep(store, actions)["ingested"] == 1
    actions.entries[0]["expired"] = True
    again = sweep(store, actions)
    assert again["quarantined"] == [] and again["expired"] == [] and again["candidates"] == 0


def test_a_quarantined_artifact_is_never_downloaded_again_however_far_the_listing_reaches(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    actions.add(5, f"market-brief-receipt-{TUE}-PREMARKET-705", digest="sha256:" + "0" * 64)
    for _ in range(tool.QUARANTINE_AFTER):
        sweep(store, actions)
    filler(actions, 100, 400)
    sweep(store, actions)
    assert len([r for r in actions.requests if r.endswith("/5/zip")]) == tool.QUARANTINE_AFTER
    assert not any(r.endswith("/artifacts/5") for r in actions.requests), "a quarantined artifact is not owed"


def test_the_steady_state_listing_is_the_old_window(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    filler(actions, 1, 450)
    assert sweep(store, actions)["pages"] == 3
    filler(actions, 1000, 2)
    result = sweep(store, actions)
    assert result["pages"] == 3 and result["listed"] == 300 and result["covered_through"] == 1001


def test_the_watermark_reads_only_this_source_and_ignores_malformed_rows():
    row = lambda value, source=SOURCE, **more: dict(kind=tool.COVERAGE_KIND, covered_through=value,  # noqa: E731
                                                    source=source, **more)
    assert tool.sweep_watermark([], SOURCE) == (None, None)
    assert tool.sweep_watermark([row(10, baseline_from=3), row(40), row(25)], SOURCE) == (40, 3)
    assert tool.sweep_watermark([row(10), row(10_000, source="someone/else")], SOURCE) == (10, None), \
        "a drill against another source never moves this archive's watermark"
    assert tool.sweep_watermark([row("99"), row(-1), row(True), row(None),
                                 dict(kind="receipt", covered_through=7, source=SOURCE)], SOURCE) == (None, None)
    pending = [dict(kind=tool.PENDING_KIND, swept_artifact="5", file=receipt_file(5), source=SOURCE),
               dict(kind=tool.PENDING_KIND, swept_artifact="6", file=receipt_file(6), source="someone/else"),
               dict(kind=tool.PENDING_KIND, swept_artifact="x", file="nonsense", source=SOURCE)]
    assert tool.sweep_pending(pending, SOURCE) == {"5": receipt_file(5)}


def test_two_sweeps_under_one_batch_never_record_one_path_with_two_contents(tmp_path):
    actions, store = Actions(), tmp_path / "store"
    filler(actions, 1, 3)
    sweep(store, actions)
    filler(actions, 10, 3)
    sweep(store, actions)
    paths = [row["path"] for _, _, row in tool.rows(store)]
    assert paths == ["sweep/coverage/owner--brief/3-sweep.json", "sweep/coverage/owner--brief/12-sweep.json"]
    assert tool.verify(store)["ok"]


@pytest.mark.skipif(REAL_GIT is None, reason="git is required")
def test_through_the_step_an_aged_out_failure_keeps_the_push_incomplete_until_it_is_archived(tmp_path):
    remote, actions = seeded(tmp_path / "archive.git"), Actions()
    receipt_entry(actions, 5)
    saved = actions.blobs.pop(5)
    assert archive(tmp_path, actions, remote, "600")[2]["state"] == "sweep_incomplete"
    before = git("ls-tree", "-r", "HEAD", "--", "manifests", cwd=remote)
    filler(actions, 100, 350)
    _, _, result = archive(tmp_path, actions, remote, "601")
    assert result["state"] == "sweep_incomplete" and result["sweep"]["unresolved"] == 1
    actions.blobs[5] = saved
    _, _, result = archive(tmp_path, actions, remote, "602")
    assert result["state"] == "archived" and result["sweep"]["ingested"] == 1
    after = git("ls-tree", "-r", "HEAD", "--", "manifests", cwd=remote)
    assert set(before.splitlines()) <= set(after.splitlines()), "earlier manifests are never rewritten"
    clone = full_clone(remote, tmp_path / "clone")
    assert tool.verify(clone)["ok"]
    rows_ = [row for _, _, row in tool.rows(clone)]
    assert tool.sweep_watermark(rows_, SOURCE)[0] == 449 and len(tool.sweep_pending(rows_, SOURCE)) == 1


@pytest.mark.skipif(REAL_GIT is None, reason="git is required")
def test_through_the_step_a_coverage_gap_is_named_and_red(tmp_path, monkeypatch):
    remote, actions = seeded(tmp_path / "archive.git"), Actions()
    filler(actions, 1, 3)
    assert archive(tmp_path, actions, remote, "600")[2]["state"] == "archived"
    filler(actions, 100, 420)
    monkeypatch.setattr(tool, "MAX_LISTING_PAGES", 4)               # read when the sweep runs
    _, _, result = archive(tmp_path, actions, remote, "601")
    assert result["state"] == "sweep_incomplete" and result["sweep"]["coverage_gap"] is True
    assert "did not reach the archive's coverage watermark" in result["error"]


# --- 4 and 5. one flag reader, read fresh ----------------------------------------------------------------------------

def reference_section(text, name):
    """983340e's parsing rule, kept here as the reference the consolidated reader must match."""
    try:
        listed = json.loads(text).get(name, {})
    except (ValueError, AttributeError):
        listed = {}
    return listed if isinstance(listed, dict) else {}


DOCUMENTS = {
    "on": json.dumps({"flags": {"macro_relationships": True}, "analysis": {"session_basis_labels": True}}),
    "off": json.dumps({"flags": {"macro_relationships": False}, "analysis": {"session_basis_labels": False}}),
    "string-true": json.dumps({"flags": {"macro_relationships": "true"}, "analysis": {"session_basis_labels": "true"}}),
    "one": json.dumps({"flags": {"macro_relationships": 1}, "analysis": {"session_basis_labels": 1}}),
    "sections-missing": json.dumps({"version": "v1"}),
    "sections-null": json.dumps({"flags": None, "analysis": None}),
    "sections-lists": json.dumps({"flags": ["macro_relationships"], "analysis": ["session_basis_labels"]}),
    "root-list": "[]",
    "root-string": '"flags"',
    "not-json": "{flags: true",
    "empty": "",
}


@pytest.mark.parametrize("name", list(DOCUMENTS) + ["missing-file"])
def test_the_one_reader_gives_every_flag_the_value_the_earlier_parsers_gave(tmp_path, monkeypatch, name):
    path = tmp_path / "experiments.json"
    if name != "missing-file":
        path.write_text(DOCUMENTS[name])
    monkeypatch.setattr(experiments, "CONFIG", path)
    text = DOCUMENTS.get(name)
    flags = reference_section(text, "flags") if text is not None else {}
    analysis = reference_section(text, "analysis") if text is not None else {}
    assert experiments.load() == {flag: flags.get(flag) is True for flag in experiments.FLAGS}
    assert amon_macro.enabled() is (flags.get("macro_relationships") is True) is experiments.enabled(amon_macro.FLAG)
    for flag in experiments.ANALYSIS_FLAGS:
        assert experiments.analysis_enabled(flag) is (analysis.get(flag) is True)
    assert experiments.analysis_enabled("session_basis_labels", path) is (analysis.get("session_basis_labels") is True)


def test_a_flag_edit_is_seen_by_the_next_read(tmp_path, monkeypatch):
    path = tmp_path / "experiments.json"
    monkeypatch.setattr(experiments, "CONFIG", path)
    path.write_text(DOCUMENTS["off"])
    assert amon_macro.enabled() is False and experiments.active() == []
    path.write_text(DOCUMENTS["on"])
    assert amon_macro.enabled() is True and experiments.active() == ["macro_relationships"]
    assert experiments.analysis_enabled("session_basis_labels") is True
    path.unlink()
    assert amon_macro.enabled() is False and experiments.analysis_enabled("session_basis_labels") is False


def test_the_macro_flag_follows_the_registry_and_unknown_names_still_raise():
    assert amon_macro.FLAG in experiments.FLAGS
    with pytest.raises(KeyError):
        experiments.enabled("not_a_flag")
    with pytest.raises(KeyError):
        experiments.analysis_enabled("not_a_flag")


def test_the_production_flag_file_turns_on_nothing_but_the_payout_context_and_the_raised_limit():
    assert experiments.CONFIG.name == "experiments.json" and experiments.active() == []
    assert amon_macro.enabled() is False
    assert [flag for flag in experiments.ANALYSIS_FLAGS if experiments.analysis_enabled(flag)] == [
        "distribution_context", "raised_input_limit"]  # DB-01, MI-CHRISTMAS-02
