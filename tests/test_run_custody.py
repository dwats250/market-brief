"""The public artifact of a run leaves out the price vendor's daily bars (MB_RUN_CUSTODY, docs/run-archive-v2.md).

The full run goes to the private archive only. What is public names every file of the full run by its sha256, so the two
can always be matched. When a push to the archive fails, the next one puts the run together again: every run of a
session carries the same bars, and the sha256 decides. Nothing leaves the machine; all prices here are made up."""

import hashlib
import io
import json
import os
import random
import re
import subprocess
import sys
import zipfile
from datetime import date, timedelta
from pathlib import Path

import pytest
from test_archive_push import SOURCE, Actions, brief_steps, full_clone, seeded, tool

from market_brief.evidence import ROOT

CHECKPOINTS = ["PREMARKET", "OPEN_1M", "OPEN_30M", "HOURLY_1100", "HOURLY_1200", "HOURLY_1300", "HOURLY_1400",
               "HOURLY_1500", "CLOSE_1M"]
SESSION, NEXT = "2031-03-04", "2031-03-05"
FIELDS = ("closes", "opens", "highs", "lows")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def price(symbol, day, field):
    return round(100 + random.Random(f"{symbol}{day}{field}").random() * 400, 4)


def history(session, days=65):
    """The bars a run of `session` carries: the same for all its runs, and one day further along the next session."""
    last = date.fromisoformat(session)
    dates = [(last - timedelta(n)).isoformat() for n in range(days, 0, -1)]
    rows = []
    for symbol in ("AAA", "BBB", "CCC"):
        row = dict(id=f"{symbol}-history", symbol=symbol, dates=dates, closes=None, adjustment="split")
        row.update({field: [price(symbol, day, field) for day in dates] for field in FIELDS})
        rows.append(row)
    return rows


def make_run(root, checkpoint, session=SESSION, bars=True, **metadata):
    """A run folder as the pipeline leaves it, with the restored continuity bundle beside it."""
    runs, name = root / "runs", f"live-{checkpoint.lower()}-130000-{sha(checkpoint.encode())[:8]}"
    folder = runs / session / name
    folder.mkdir(parents=True)
    packet = dict(run=dict(run_id=name, session=dict(date=session), checkpoint=checkpoint),
                  observations=[dict(id="AAA-intraday", value=412.5, note="één – prijs")],
                  history=history(session) if bars else [], derived=[dict(id="AAA-close", value=411.25)])
    (folder / "evidence.json").write_bytes(tool.dump_run_file(packet))
    meta = dict(mode="LIVE", checkpoint=checkpoint, run_id=name, published=True, validation="PASS",
                continuity=dict(advanced=True), evidence_hash=sha(json.dumps(packet).encode()))
    (folder / "metadata.json").write_bytes(tool.dump_run_file({**meta, **metadata}))
    (folder / "brief.html").write_text(f"<h1>{checkpoint}</h1>")
    (runs / "checkpoints").mkdir()
    (runs / f"checkpoints/{session}-{checkpoint}.json").write_text(json.dumps(dict(run_id=name)))
    (runs / "continuity").mkdir()
    (runs / "continuity/bundle.json").write_text(json.dumps(dict(after=checkpoint)))
    return runs


def files(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in Path(root).rglob("*") if p.is_file()}


def whole(runs):
    return {name: data for name, data in files(runs).items() if not name.startswith("continuity/")}


def zipped(folder):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files(folder).items()):
            archive.writestr(name, data)
    return buffer.getvalue()


def holds_a_bar(data, session=SESSION):
    """Whether any day's price of the made-up history is in these bytes, zipped or not."""
    if zipfile.is_zipfile(io.BytesIO(data)):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            return any(holds_a_bar(archive.read(name), session) for name in archive.namelist())
    return any(str(value).encode() in data for row in history(session) for field in FIELDS for value in row[field])


# --- the public copy ----------------------------------------------------------------------------------------------

def test_the_public_copy_holds_no_bar_and_names_every_file_of_the_run(tmp_path):
    runs = make_run(tmp_path, "OPEN_30M")
    before = files(runs)
    result = tool.public_copy(runs, tmp_path / "public")
    assert files(runs) == before  # the pipeline's own files, the bundle among them, are only read
    public, full = files(tmp_path / "public"), whole(runs)
    evidence, = [name for name in full if name.endswith("/evidence.json")]
    assert holds_a_bar(full[evidence]) and not any(holds_a_bar(data) for data in public.values())
    notice = json.loads(public.pop("WITHHELD.json"))
    assert notice["files"] == {name: sha(data) for name, data in full.items()}
    assert notice["withheld"] == [dict(file=evidence, sha256=sha(full[evidence]), size=len(full[evidence]),
                                       prices=3 * 4 * 65, public=evidence.replace(".json", ".public.json"))]
    assert result == dict(files=len(full), withheld=[evidence], prices=780)
    # Everything else is the run's own, and what is left of the evidence says how many prices stood where.
    left = json.loads(public.pop(evidence.replace(".json", ".public.json")))
    assert public == {name: data for name, data in full.items() if name != evidence}
    packet = json.loads(full[evidence])
    assert left["history"][0]["closes"] == {"withheld": 65} and left["history"][0]["dates"] == \
        packet["history"][0]["dates"]
    assert {k: v for k, v in left.items() if k != "history"} == {k: v for k, v in packet.items() if k != "history"}


def test_a_run_without_bars_is_public_whole(tmp_path):
    runs = make_run(tmp_path, "PREMARKET", bars=False)
    assert tool.public_copy(runs, tmp_path / "public")["withheld"] == []
    assert files(tmp_path / "public") == whole(runs)


def test_bars_in_a_file_nobody_expects_them_in_are_withheld_too_and_an_unreadable_file_whole(tmp_path):
    runs = make_run(tmp_path, "PREMARKET")
    folder = next(runs.glob("*/live-*"))
    (folder / "later_idea.json").write_text(json.dumps(dict(a=[dict(b=history(SESSION)[0])])))
    (folder / "cut.json").write_text((folder / "evidence.json").read_text()[:-50])
    tool.public_copy(runs, tmp_path / "public")
    public = files(tmp_path / "public")
    assert not any(holds_a_bar(data) for data in public.values())
    assert any(name.endswith("later_idea.public.json") for name in public)
    assert not any("cut" in name for name in public)
    notice = json.loads(public["WITHHELD.json"])
    assert [row["public"] for row in notice["withheld"] if row["file"].endswith("cut.json")] == [None]


def test_a_copy_that_fails_half_way_leaves_nothing_to_upload(tmp_path, monkeypatch):
    runs = make_run(tmp_path, "PREMARKET")
    tool.public_copy(runs, tmp_path / "public")  # an earlier one is taken away first
    monkeypatch.setattr(tool, "withhold", lambda value: 1 / 0)
    with pytest.raises(ZeroDivisionError):
        tool.public_copy(runs, tmp_path / "public")
    assert not (tmp_path / "public").exists()


# --- a session, from the runs to the archive ----------------------------------------------------------------------

class Session:
    """The runs of `main` through the workflow's two steps: the public copy to a stand-in for the Brief repository's
    artifacts, the push to a local archive. `down` makes a push fail, as an expired token or an outage does."""

    def __init__(self, tmp_path):
        self.root, self.actions, self.originals, self.results = tmp_path, Actions(), {}, {}
        self.archive = seeded(tmp_path / "archive.git")

    def run(self, checkpoint, session=SESSION, down=False, custody="on", **metadata):
        number = 700 + len(self.originals)
        root = self.root / str(number)
        runs = make_run(root, checkpoint, session, **metadata)
        self.originals[number] = whole(runs)
        tool.public_copy(runs, root / "public")
        self.publish(number, checkpoint, zipped(root / "public"), session)
        environment = dict(GITHUB_RUN_ID=str(number), GITHUB_RUN_ATTEMPT="1", CHECKPOINT=checkpoint,
                           MB_RUN_CUSTODY=custody)
        remote = self.root / "nowhere.git" if down else self.archive
        self.results[number] = tool.archive_run(runs, root / "scratch", runs / "continuity/bundle.json", str(remote),
                                                SOURCE, environment, gh_json=self.actions.json,
                                                gh_bytes=self.actions.bytes)
        return self.results[number]

    def publish(self, number, checkpoint, data, session):
        self.actions.add(number + 9000, f"market-brief-run-{checkpoint}-{number}", run=number,
                         digest="sha256:" + sha(data), created=f"{session}T15:00:00Z")
        self.actions.blobs[number + 9000] = data
        self.actions.entries[-1]["size_in_bytes"] = len(data)

    def archived(self):
        """{run: {name: bytes}} as a fresh clone of the archive restores them."""
        clone = full_clone(self.archive, self.root / f"clone-{len(list(self.root.glob('clone-*')))}")
        assert tool.verify(clone)["ok"] and not tool.history_problems(clone)
        found = {}
        for _, _, row in tool.rows(clone):
            if row["kind"] in ("run-file", "attempt-record") and row.get("run_id"):  # not the seed's
                found.setdefault(int(row["run_id"]), {})[row["path"].split("/runs/", 1)[1]] = \
                    tool.object_path(clone, row["sha256"]).read_bytes()
        return found


def test_a_session_reaches_the_archive_whole_and_the_public_without_bars(tmp_path):
    day = Session(tmp_path)
    for checkpoint in CHECKPOINTS:
        assert day.run(checkpoint)["state"] == "archived"
    assert day.archived() == day.originals and len(day.originals) == 9
    assert len(day.actions.blobs) == 9 and not any(holds_a_bar(data) for data in day.actions.blobs.values())
    # Nothing had to be put together, and no public copy was downloaded: the archive has each run's own files.
    assert not any("rebuilt" in result["sweep"] for result in day.results.values())
    assert not any(request.endswith("/zip") for request in day.actions.requests)


def test_failed_pushes_are_made_good_by_the_next_one_bit_for_bit(tmp_path):
    day = Session(tmp_path)
    for checkpoint in CHECKPOINTS:
        result = day.run(checkpoint, down=checkpoint in ("OPEN_1M", "HOURLY_1400", "CLOSE_1M"))
        assert result["state"] == ("failed" if checkpoint in ("OPEN_1M", "HOURLY_1400", "CLOSE_1M") else "archived")
    assert set(day.originals) - set(day.archived()) == {708}  # the close has no later push that day
    result = day.run("PREMARKET", NEXT)  # its own bars lack the close's first day: an archived sibling has it
    assert result["state"] == "archived" and result["sweep"]["rebuilt"] == [
        f"{SESSION}_market-brief-run-CLOSE_1M-708_9708.zip"]
    assert day.archived() == day.originals
    rows = [row for _, _, row in tool.rows(full_clone(day.archive, tmp_path / "last")) if row.get("rebuilt_from")]
    assert {row["run_id"] for row in rows} == {"701", "706", "708"}
    # Where they were put is where their own push would have put them, and nothing is fetched again.
    assert all(row["path"].startswith(f"runs/{SESSION}/{row['checkpoint']}/{row['run_id']}/runs/") for row in rows)
    before = len(day.actions.requests)
    day.run("OPEN_1M", NEXT)
    assert not any(request.endswith("/zip") for request in day.actions.requests[before:])


def test_several_sessions_without_a_push_are_made_good_from_both_sides(tmp_path):
    days = [(date(2031, 3, 4) + timedelta(n)).isoformat() for n in range(5)]
    day = Session(tmp_path)
    day.run("CLOSE_1M", days[0])
    for session in days[1:4]:
        day.run("PREMARKET", session, down=True)
    assert len(day.run("PREMARKET", days[4])["sweep"]["rebuilt"]) == 3
    assert day.archived() == day.originals


def test_a_run_whose_bars_nobody_has_yet_is_named_kept_waiting_and_taken_later(tmp_path):
    day = Session(tmp_path)
    far = "2032-01-05"
    day.run("PREMARKET", down=True)
    for _ in range(4):  # more often than the sweep forgives a bad file: a run is never given up for this
        result = day.run("PREMARKET", far)
        assert result["state"] == "sweep_incomplete" and "without the vendor's bars" in result["error"]
        assert result["sweep"]["unrestored"] == [f"{SESSION}_market-brief-run-PREMARKET-700_9700.zip"]
        assert result["sweep"]["quarantined"] == [] and result["sweep"]["pending"] == 1
        far = (date.fromisoformat(far) + timedelta(1)).isoformat()
    assert day.run("OPEN_1M")["state"] == "archived"
    assert day.archived() == day.originals


@pytest.mark.parametrize("harm", ["page", "notice", "extra", "garbled"])
def test_an_altered_public_copy_is_never_archived_as_the_run(tmp_path, harm):
    day = Session(tmp_path)
    day.run("PREMARKET", down=True)
    copy = tmp_path / "700/public"
    if harm == "page":
        next(copy.glob("*/*/brief.html")).write_text("<h1>other</h1>")
    elif harm == "extra":
        (copy / "added.json").write_text("{}")
    elif harm == "garbled":
        (copy / "WITHHELD.json").write_text('{"schema": "mb-public-run/1"}')
    else:
        notice = json.loads((copy / "WITHHELD.json").read_text())
        notice["withheld"][0]["sha256"] = "0" * 64
        (copy / "WITHHELD.json").write_text(json.dumps(notice))
    day.actions.entries.clear()
    day.publish(700, "PREMARKET", zipped(copy), SESSION)
    result = day.run("OPEN_1M")
    assert result["state"] == "sweep_incomplete" and len(result["sweep"]["unrestored"]) == 1
    assert set(day.archived()) == {701}


def test_a_rejected_run_is_archived_whole_without_its_bundle(tmp_path):
    day = Session(tmp_path)
    rejected = dict(validation="FAILED", published=False, continuity=dict(advanced=False))
    assert day.run("PREMARKET", **rejected)["state"] == "not_eligible"
    assert day.archived() == day.originals
    held = tool.rows(full_clone(day.archive, tmp_path / "c"))
    kinds = [row["kind"] for _, _, row in held if row.get("run_id") == "700"]
    assert "continuity-bundle" not in kinds
    # With the switch off it stays as it was: only the sweep of a whole artifact keeps such a run.
    assert day.run("OPEN_1M", custody="", **rejected)["run"]["files"] == 0


# --- the tools beside it ------------------------------------------------------------------------------------------

def test_a_hand_capture_never_takes_a_public_copy_for_the_run(tmp_path):
    tool.public_copy(make_run(tmp_path, "PREMARKET"), tmp_path / "public")
    name = f"{SESSION}_market-brief-run-PREMARKET-700_9700.zip"
    (tmp_path / name).write_bytes(zipped(tmp_path / "public"))
    result = tool.ingest_artifacts(tmp_path / "store", "hand", "laptop", [tmp_path / name])
    assert result["public_copies_left_out"] == [name] and result["rows_added"] == 0
    assert tool.main(["ingest-artifacts", "--store", str(tmp_path / "store"), "--batch", "b", "--origin", "laptop",
                      str(tmp_path / name)]) == 1


def test_the_drill_matches_an_archived_run_with_its_public_copy(tmp_path):
    sys.path.insert(0, str(ROOT / "scripts/archive_store"))
    try:
        import drill
    finally:
        sys.path.pop(0)

    class Said(list):
        def say(self, ok, text):
            self.append((ok, text))
    runs = make_run(tmp_path, "PREMARKET")
    tool.public_copy(runs, tmp_path / "public")
    data, full, said = zipped(tmp_path / "public"), whole(runs), Said()
    entry = dict(id=9700, digest="sha256:" + sha(data))
    drill.against_github(said, "700", full, [(entry, data)])
    evidence, = [name for name in full if name.endswith("/evidence.json")]
    drill.against_github(said, "700", {**full, evidence: b"{}"}, [(entry, data)])
    drill.against_github(said, "700", {k: v for k, v in full.items() if k != evidence}, [(entry, data)])
    assert [ok for ok, _ in said] == [True, False, False]
    assert "and 1 it leaves out by the sha256 it names" in said[0][1]


# --- the workflow -------------------------------------------------------------------------------------------------

COPY = "Make the copy of this run that may be public"
UPLOAD = "Archive this run's evidence, context, narrative, and metadata"


def test_the_workflow_uploads_the_copy_and_nothing_else_when_the_switch_is_on():
    steps = dict(brief_steps())
    names = [name for name, _ in brief_steps()]
    assert names.index(COPY) + 1 == names.index(UPLOAD)
    condition = re.search(r"\n        if: (.*)\n", steps[COPY])[1]
    assert condition == "always() && vars.MB_RUN_CUSTODY == 'on' && steps.checkpoint.outputs.run == 'true'"
    assert "continue-on-error" not in steps[COPY]  # a failed copy ends the run red
    # Off: `runs/` as ever. On: the copy's folder, also when it is not there. There is no third case.
    assert re.search(r"path: \|\n((?: {12}.+\n)+)", steps[UPLOAD])[1].splitlines() == [
        "            ${{ vars.MB_RUN_CUSTODY == 'on' && format('{0}/public-run/', runner.temp) || 'runs/' }}",
        "            !runs/continuity/"]
    text = (ROOT / ".github/workflows/schedule.yml").read_text()
    uploads = re.findall(r"uses: actions/upload-artifact@.*?path: (?:\|\n)?(.*?)\n", text, re.S)
    assert sorted(set(p.strip() for p in uploads) - {"runs/continuity/bundle.json"}) == [
        "${{ vars.MB_RUN_CUSTODY == 'on' && format('{0}/public-run/', runner.temp) || 'runs/' }}",
        "runs/attempts/${{ steps.attempt.outputs.key }}.json", "runs/receipts/${{ steps.receipt.outputs.key }}.json"]


@pytest.mark.parametrize("archive, alarm", [("true", False), ("", True)])
def test_the_step_as_the_runner_starts_it(tmp_path, archive, alarm):
    runs = make_run(tmp_path, "PREMARKET")
    (tmp_path / "scripts").symlink_to(ROOT / "scripts")
    command = re.search(r"\n        run: (.*)", dict(brief_steps())[COPY])[1].replace("python ", f"{sys.executable} ")
    got = subprocess.run(["bash", "-e", "-c", command], cwd=tmp_path, capture_output=True, text=True, env=dict(
        PATH=os.environ["PATH"], RUNNER_TEMP=str(tmp_path / "temp"), ARCHIVE_IS_ON=archive, GITHUB_RUN_ATTEMPT="2",
        GITHUB_ACTIONS="true"))
    assert got.returncode == 0, got.stderr
    assert json.loads((tmp_path / "temp/public-run/WITHHELD.json").read_text())["attempt"] == "2"
    assert ("::warning" in got.stdout and "kept nowhere" in got.stdout) == alarm
    assert not holds_a_bar(got.stdout.encode()) and whole(runs)
