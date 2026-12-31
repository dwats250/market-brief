"""MI-CHRISTMAS-04: what GitHub still holds and the private archive does not, found before GitHub deletes it.

The sweep takes a missed run on the next push. This is the check that it did: at the close, and by hand, every kept
artifact of this repository's own `main` runs is looked up in the archive's rows. One older than a day that is not there
is overdue, whatever the reason. Off in the workflow until MB_ARCHIVE_WATCH is "on". Nothing leaves the machine."""

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from test_archive_push import ACCEPTED, SOURCE, artifact_zip, content_rows, full_clone, run_folder, seeded, tool
from test_data_only_recovery import Payloads, day_with_payloads
from test_receipt_audit import EVENING, MON, REPO, FakeGitHub

from market_brief import audit, cli
from market_brief.receipts import archive_push

NOW = datetime(2026, 12, 22, 21, 5, tzinfo=timezone.utc)
ROOT = Path(__file__).resolve().parents[1]


def item(ident, name, hours, run=None, **fields):
    created = NOW - timedelta(hours=hours)
    return dict(dict(id=ident, name=name, created_at=created.strftime("%Y-%m-%dT%H:%M:%SZ"), expired=False,
                     expires_at=(created + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"), size_in_bytes=9,
                     workflow_run=dict(id=run or ident, head_branch="main", repository_id=1, head_repository_id=1)),
                **fields)


RUN, RECEIPT = "market-brief-run-PREMARKET-70", "market-brief-receipt-2026-12-21-PREMARKET-70"


def test_everything_held_in_either_form_is_not_owed():
    rows = [dict(kind="run-file", run_id="70", path="runs/x/y/70/a"), dict(kind="continuity-bundle", run_id="70"),
            dict(kind="receipt", artifact_id="3", run_id="70"), dict(kind="run", artifact_id="4", run_id="60")]
    listing = [item(1, RUN, 30, 70), item(2, "market-brief-continuity", 30, 70), item(3, RECEIPT, 30, 70),
               item(4, "market-brief-run-PREMARKET-60", 700, 60)]
    found = tool.custody(rows, listing, NOW)
    assert found == dict(listed=4, held=4, waiting=0, overdue=0, first_expiry=None, names=[])


def test_a_missed_run_waits_a_day_and_is_then_overdue_with_the_day_it_is_lost():
    listing = [item(1, RUN, 30, 70), item(2, RECEIPT, 3, 70), item(3, "market-brief-run-CLOSE_1M-9", 700, 9)]
    found = tool.custody([], listing, NOW)
    assert (found["held"], found["waiting"], found["overdue"]) == (0, 1, 2)
    assert found["first_expiry"] == "2026-12-23" and "CLOSE_1M-9" in found["names"][0], "first to be lost, first"


def test_what_is_not_this_repositorys_own_record_is_not_counted():
    fork = dict(id=8, head_branch="main", repository_id=1, head_repository_id=2)
    branch = dict(id=8, head_branch="topic", repository_id=1, head_repository_id=1)
    listing = [item(1, "github-pages", 40), item(2, RUN, 40, expired=True), item(3, RUN, 40, workflow_run=fork),
               item(4, RUN, 40, workflow_run=branch), item(5, "market-brief-continuity-check", 40), "x", {}]
    assert tool.custody([], listing, NOW)["listed"] == 0


def test_an_artifact_given_up_by_the_sweep_is_still_overdue_while_github_has_it():
    rows = [dict(kind=tool.QUARANTINE_KIND, swept_artifact="1")]
    assert tool.custody(rows, [item(1, RECEIPT, 100, 70)], NOW)["overdue"] == 1


class Listing:
    """GitHub's artifact list, by pages."""

    def __init__(self, entries, moving=False):
        self.entries, self.moving, self.asked = entries, moving, 0

    def __call__(self, request):
        self.asked += 1
        page = int(request[0].rsplit("page=", 1)[1])
        return dict(total_count=len(self.entries) + (self.asked if self.moving else 0),
                    artifacts=self.entries[(page - 1) * 100:page * 100])


def test_the_whole_list_is_read_and_a_part_of_it_is_never_called_complete():
    entries = [item(n, f"market-brief-receipt-2026-12-01-PREMARKET-{n}", 100) for n in range(1, 251)]
    assert len(tool.artifact_listing(SOURCE, Listing(entries))) == 250
    with pytest.raises(SystemExit, match="changed while it was read"):
        tool.artifact_listing(SOURCE, Listing(entries, moving=True))
    with pytest.raises(SystemExit, match="longer than"):
        tool.artifact_listing(SOURCE, Listing(entries), pages=2)
    ticks = iter(range(0, 1000, 25))  # the push step has three minutes in all: a slow GitHub may not use them up
    with pytest.raises(SystemExit, match="took too long"):
        tool.artifact_listing(SOURCE, Listing(entries), seconds=40, clock=lambda: next(ticks))


# --- the push at the close --------------------------------------------------------------------------------------------

def close(tmp_path, download, listing, switch="on", checkpoint="CLOSE_1M"):
    remote = seeded(tmp_path / "archive.git")
    runs = tmp_path / "runs"
    run_folder(runs, checkpoint="CLOSE_1M", **ACCEPTED)
    environment = dict(GITHUB_RUN_ID="99", GITHUB_RUN_ATTEMPT="1", CHECKPOINT=checkpoint, MB_ARCHIVE_WATCH=switch)
    result = tool.archive_run(runs, tmp_path / "scratch", None, f"file://{remote}", SOURCE, environment,
                              gh_json=listing, gh_bytes=download, now=NOW)
    tool.write_result_record(runs, result, environment)
    receipt = archive_push(dict(RECEIPT_ARCHIVE_PUSH="success", RECEIPT_ARCHIVE_PUSH_RESULT=result["state"],
                                GITHUB_RUN_ID="99", GITHUB_RUN_ATTEMPT="1"), tmp_path)
    return result, receipt, remote


def served(entries, broken=()):
    """The two GitHub calls: the list, and each artifact's bytes with their digest."""
    import hashlib
    blobs = {}
    for entry in entries:
        data = artifact_zip("x.json", dict(n=entry["id"]))
        blobs[str(entry["id"])] = data
        entry["digest"] = "sha256:" + hashlib.sha256(data).hexdigest()

    def download(request):
        ident = request[0].split("/artifacts/")[1].split("/")[0]
        if ident in broken:
            raise SystemExit("GitHub API request failed")
        return blobs[ident]
    return Listing(entries), download


def test_a_push_missed_yesterday_is_caught_up_today_and_nothing_is_owed(tmp_path):
    listing, download = served([item(2, RECEIPT, 26, 70), item(1, RUN, 26, 70)])
    result, receipt, remote = close(tmp_path, download, listing)
    assert result["state"] == "archived" and result["custody"]["overdue"] == 0 and result["custody"]["held"] == 2
    assert receipt["custody"] == dict(overdue=0, first_expiry=None, names=[])
    held = {row.get("artifact_id") for row in content_rows(full_clone(remote, tmp_path / "clone"))}
    assert {"1", "2"} <= held


def test_what_the_sweep_could_not_take_is_named_at_the_close(tmp_path):
    listing, download = served([item(2, RECEIPT, 26, 70), item(1, RUN, 26, 70)], broken={"1"})
    result, receipt, _ = close(tmp_path, download, listing)
    assert result["custody"]["overdue"] == 1 and receipt["custody"]["names"] == [f"{RUN} (artifact 1)"]


@pytest.mark.parametrize(("switch", "checkpoint"), [("", "CLOSE_1M"), ("on", "HOURLY_1200")])
def test_it_is_asked_only_when_switched_on_and_only_at_the_close(tmp_path, switch, checkpoint):
    listing, download = served([item(1, RUN, 26, 70)], broken={"1"})
    result, receipt, _ = close(tmp_path, download, listing, switch, checkpoint)
    assert "custody" not in result and "custody" not in receipt


def test_a_list_that_cannot_be_read_costs_the_push_nothing_and_says_so(tmp_path):
    listing, download = served([item(1, RUN, 26, 70)])

    def once(request):  # the sweep's own look is answered, the comparison's is not
        if listing.asked:
            raise SystemExit("GitHub API request failed")
        return listing(request)
    result, receipt, _ = close(tmp_path, download, once)
    assert result["state"] == "archived" and "error" in result["custody"] and receipt["custody"] == dict(error=True)


# --- the evening audit -----------------------------------------------------------------------------------------------

def judged(custody):
    record = dict(step="success", result="archived", state="archived", custody=custody)
    artifacts, archives = day_with_payloads(CLOSE_1M=dict(archive_push=record))
    return audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))


def test_an_overdue_archive_fails_the_audit_with_the_archives_own_code():
    code, lines = judged(dict(overdue=2, first_expiry="2026-12-01", names=["a (artifact 1)", "b (artifact 2)"]))
    assert code == audit.ARCHIVE_FAILURE
    said = next(line for line in lines if line.startswith(f"ARCHIVE FAILURE / {MON} / "))
    assert "2 artifacts older than a day are not in the private archive" in said
    assert "GitHub deletes the first on 2026-12-01" in said and "a (artifact 1)" in said


def test_a_complete_archive_and_an_unread_list_are_lines_only():
    for custody, words in ((dict(overdue=0, first_expiry=None, names=[]), "nothing older than a day is missing"),
                           (dict(error=True), "could not be compared")):
        code, lines = judged(custody)
        assert code == 0 and any(line.startswith("ARCHIVE / ") and words in line for line in lines)


@pytest.mark.parametrize("odd", ["x", [], dict(overdue="2"), dict(overdue=True), dict(overdue=-1)])
def test_a_malformed_record_is_never_an_alarm(odd):
    assert judged(odd)[0] == 0


# --- the switch itself is lost ------------------------------------------------------------------------------------

PUSHED = dict(archive_push=dict(step="success", result="archived", state="archived"))


def evening(watch=True, **changes):
    artifacts, archives = day_with_payloads(**changes)
    return audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives),
                       **(dict(archive_watch=True) if watch else {}))


def test_a_session_without_any_archive_record_is_an_archive_failure_while_the_watch_is_on():
    # MB_ARCHIVE_PUSH deleted or misspelt: the step is skipped, its receipt says nothing, and the check of the whole
    # list sits inside the skipped step. GitHub deletes the first files after 30 days.
    code, lines = evening()
    assert code == audit.ARCHIVE_FAILURE and audit.reached_verdict(code, lines)
    said = next(line for line in lines if line.startswith(f"ARCHIVE FAILURE / {MON} / "))
    assert "no run of this session" in said and "MB_ARCHIVE_PUSH" in said and "30 days" in said
    assert any(line.startswith(f"ARCHIVE / {MON} / ") for line in lines), "also beside a worse verdict"


def test_a_switch_lost_during_the_day_is_said_the_same_evening_and_one_set_during_the_day_is_not():
    code, lines = evening(PREMARKET=PUSHED, OPEN_1M=PUSHED)
    assert code == audit.ARCHIVE_FAILURE and any("after OPEN_1M" in line for line in lines)
    code, lines = evening(CLOSE_1M=PUSHED)
    assert code == 0 and not any("ARCHIVE FAILURE" in line for line in lines)


def test_without_the_watch_a_missing_record_is_what_it_was():
    code, lines = evening(watch=False)
    assert code == 0 and not any("ARCHIVE" in line for line in lines)


def test_receipts_nobody_could_read_are_not_a_lost_switch():
    artifacts, _ = day_with_payloads()
    for reader in (Payloads({}), None):
        _, lines = audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=reader, archive_watch=True)
        assert not any("MB_ARCHIVE_PUSH" in line for line in lines)


@pytest.mark.parametrize(("value", "passed"), [("on", True), ("", None), ("off", None), (None, None)])
def test_the_audit_command_asks_for_it_by_the_same_variable(monkeypatch, value, passed):
    seen = {}
    monkeypatch.setattr(cli.receipt_audit, "audit", lambda *a, **k: seen.update(k) or (0, ["AUDIT / x"]))
    monkeypatch.delenv("GITHUB_OUTPUT", raising=False)
    monkeypatch.delenv("MB_ARCHIVE_WATCH", raising=False)
    if value is not None:
        monkeypatch.setenv("MB_ARCHIVE_WATCH", value)
    assert cli.main(["receipt-audit", "--repository", REPO, "--date", MON]) == 0
    assert seen.get("archive_watch") is passed
    step = (ROOT / ".github/workflows/receipt-audit.yml").read_text().split("id: audit\n", 1)[1].split("run: |", 1)[0]
    assert "MB_ARCHIVE_WATCH: ${{ vars.MB_ARCHIVE_WATCH }}" in step


# --- by hand ------------------------------------------------------------------------------------------------------

def test_the_command_compares_a_clone_with_a_saved_list(tmp_path, capsys):
    store = tool.init(tmp_path / "store")
    listing = tmp_path / "list.jsonl"
    old = datetime.now(timezone.utc) - timedelta(days=25)
    entry = item(1, RUN, 0, 70, created_at=old.strftime("%Y-%m-%dT%H:%M:%SZ"),
                 expires_at=(old + timedelta(days=30)).strftime("%Y-%m-%dT%H:%M:%SZ"))
    listing.write_text(json.dumps(entry) + "\n")
    assert tool.main(["custody", "--store", str(store), "--inventory", str(listing)]) == 1
    assert json.loads(capsys.readouterr().out)["overdue"] == 1
    listing.write_text("")
    assert tool.main(["custody", "--store", str(store), "--inventory", str(listing)]) == 1, "an empty list is no proof"
