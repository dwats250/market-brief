#!/usr/bin/env python3
"""Restore drill: can the pages be rebuilt from the private archive alone? Anyone with read access can run it.

    drill.py --archive URL_OR_FOLDER --code BRIEF_CLONE --work EMPTY_FOLDER
             [--source-repository OWNER/NAME] [--run GITHUB_RUN_ID ...] [--runs N] [--saved FOLDER]

It clones the archive fresh, checks every object and the clone's own history, restores every file into an empty folder,
and then takes N runs (the newest archived, or the ones named). For each it compares the restored files with GitHub's
own artifact, byte for byte against GitHub's digest; builds the page again from the restored files with the code of the
commit that made it; and looks the page up in the published history. Reads only; nothing is pushed.

`--source-repository` also compares GitHub's whole list with the archive. `--saved` takes the artifacts from a folder of
`<artifact id>.zip` files and `runs/<run id>.json` listings instead of from GitHub. The clone uses the person's own git
login; no token is read, asked for or printed. Exit 0 only when every step held; a step that could not be done is
`NOT DONE`, and counts as a failure.
"""

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tarfile
import zipfile
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import archive_store as store_tool  # noqa: E402

# Run with the code of the run's own commit, in a process of its own: it must not meet this checkout's code.
REBUILD = r"""
import inspect, json, sys
from pathlib import Path
from market_brief.render import render
folder = Path(sys.argv[1])
def read(name):
    path = folder / name
    return json.loads(path.read_text()) if path.is_file() else None
meta, glance = read("metadata.json"), read("glance.json") or {}
packet = read("evidence.json")
if meta.get("publication") == "DATA_ONLY":
    page = render(packet, glance=glance.get("view"), data_only=meta["data_only"])[1]
else:
    degraded = meta.get("degraded_from")
    more = dict(interpretation=read("interpretation_record.json"), glance=glance.get("view"), degraded=degraded,
                repairs=None if degraded else (meta.get("model") or {}).get("repairs"))
    known = inspect.signature(render).parameters
    page = render(packet, None if degraded else read("narrative.json"),
                  None if degraded else read("analyst_context.json"),
                  **{k: v for k, v in more.items() if k in known})[1]
sys.stdout.buffer.write(page.encode())
"""


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Drill:
    def __init__(self, work):
        self.work, self.bad = Path(work).resolve(), 0
        if self.work.exists() and any(self.work.iterdir()):
            raise SystemExit(f"{self.work} is not empty")
        self.work.mkdir(parents=True, exist_ok=True)

    def say(self, ok, what):
        """One line per step: OK, FAILED, or NOT DONE (which is no pass either)."""
        self.bad += ok is not True
        print(f"{'OK      ' if ok else 'NOT DONE' if ok is None else 'FAILED  '} {what}", flush=True)
        return ok


def fresh_clone(archive, target):
    """A full clone with the person's own git login. git's own words are not repeated: they can name the remote."""
    where = str(Path(archive).resolve()) if Path(archive).exists() else archive
    done = subprocess.run(["git", "clone", "--quiet", "--no-hardlinks", "--no-tags", where, str(target)],
                          capture_output=True, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))
    if done.returncode:
        raise SystemExit("the archive could not be cloned: check the address and your git login")


def newest_runs(rows, count):
    """The newest archived workflow runs that hold a page's files, newest first."""
    runs = {str(row["run_id"]).split(".")[0] for row in rows
            if row.get("kind") in ("run", "run-file") and str(row.get("run_id") or "").split(".")[0].isdigit()}
    return sorted(runs, key=int, reverse=True)[:count]


def run_files(rows, restored, run):
    """`{path under runs/: bytes}` of one run, from the restored files, whichever way it was archived."""
    out = {}
    for row in rows:
        if str(row.get("run_id")) != run:
            continue
        path = restored / row["path"]
        if row["kind"] == "run":
            with zipfile.ZipFile(path) as archive:
                out.update({name: archive.read(name) for name in archive.namelist() if not name.endswith("/")})
        elif row["kind"] in ("run-file", "attempt-record"):  # the archive names the paid attempt apart
            out[row["path"].split("/runs/", 1)[1]] = path.read_bytes()
    return out


def artifacts_of(run, repository, saved):
    """`[(entry, bytes)]` of a run's own artifact on GitHub, or None when it cannot be asked."""
    if saved:
        listing = Path(saved) / "runs" / f"{run}.json"
        if not listing.is_file():
            return None
        entries = json.loads(listing.read_text())
    elif repository:
        entries = store_tool.gh_api([f"repos/{repository}/actions/runs/{run}/artifacts?per_page=100"])["artifacts"]
    else:
        return None
    out = []
    for entry in entries:
        if store_tool.artifact_kind(entry["name"]) == "run" and not entry.get("expired"):
            data = (Path(saved) / f"{entry['id']}.zip").read_bytes() if saved else store_tool.gh_api(
                [f"repos/{repository}/actions/artifacts/{entry['id']}/zip"], binary=True)
            out.append((entry, data))
    return out


def against_github(drill, run, files, found):
    if not found:
        return drill.say(None, f"run {run}: GitHub's own artifact was not there to compare with")
    for entry, data in found:
        told = str(entry.get("digest") or "").removeprefix("sha256:")
        if told and told != sha(data):
            return drill.say(False, f"run {run}: the download does not have the digest GitHub names")
        notice, members = store_tool.public_members(data)
        named = (notice or {}).get("files", {})  # a public copy names the files it leaves out by their sha256
        if all(files.get(name) == body for name, body in members.items()) and \
                all(name in files and sha(files[name]) == digest for name, digest in named.items()):
            left_out = len(named) - len(members) if notice else 0
            return drill.say(True, f"run {run}: {len(members)} files equal GitHub's artifact {entry['id']}"
                             + (f", and {left_out} it leaves out by the sha256 it names" if left_out else "")
                             + (", whose digest was checked" if told else " (GitHub names no digest)"))
    return drill.say(False, f"run {run}: the restored files are not those of GitHub's artifact")


def rebuilt_page(drill, run, files, code):
    """Build the page again with the code that made it, and compare it with the page that was kept."""
    pages = [name for name in files if name.endswith("/brief.html")]
    if not pages:
        return drill.say(True, f"run {run}: it made no page (nothing to rebuild)")
    folder = drill.work / "pages" / run
    for name, body in files.items():
        target = (folder / name).resolve()
        if folder.resolve() not in target.parents:
            return drill.say(False, f"run {run}: a file name leaves the folder")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(body)
    home = folder / Path(pages[0]).parent
    meta, page = json.loads((home / "metadata.json").read_text()), files[pages[0]]
    if meta.get("html_hash") and sha(hashed_form(page)) != meta["html_hash"]:
        drill.say(False, f"run {run}: the kept page is not the one its own record names")
    if meta.get("archive_schema") != "mb-run-archive/2":
        return drill.say(None, f"run {run}: archived in the older form (before December 14, 2026), which keeps the "
                         "page but not all it was built from")
    revision = str(meta.get("code_revision") or "")
    tree = drill.work / "code" / revision
    if not tree.exists():
        packed = subprocess.run(["git", "-C", str(code), "archive", "--format=tar", revision], capture_output=True)
        if not revision.isalnum() or packed.returncode:
            return drill.say(None, f"run {run}: its code {revision[:12]} is not in the clone given with --code")
        tree.mkdir(parents=True)
        with tarfile.open(fileobj=BytesIO(packed.stdout)) as archive:
            archive.extractall(tree, filter="data")
    built = subprocess.run([sys.executable, "-B", "-c", REBUILD, str(home)], capture_output=True, cwd=tree,
                           env=dict(store_tool.child_env(), PYTHONPATH=str(tree / "src")))
    if built.returncode:
        reason = built.stderr.decode(errors="replace").strip().splitlines()[-1:]
        return drill.say(False, f"run {run}: the page could not be built again ({''.join(reason)[:160]})")
    drill.say(built.stdout == page, f"run {run}: the page built again with code {revision[:12]} "
              + ("is the kept page, byte for byte" if built.stdout == page else "differs from the kept page"))
    published(drill, run, page, code)


def hashed_form(page):
    """The page as the run hashed it: its `digest` is of the JSON form of the text."""
    return json.dumps(page.decode(), sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def published(drill, run, page, code):
    """Whether this very page stands in the published history of the clone given with --code."""
    blob = subprocess.run(["git", "hash-object", "--stdin"], input=page, capture_output=True).stdout.decode().strip()
    log = subprocess.run(["git", "-C", str(code), "log", "--all", "--format=%h %cI", f"--find-object={blob}", "--",
                          "publish/index.html"], capture_output=True, text=True).stdout.splitlines()
    if log:
        return drill.say(True, f"run {run}: the same page was published in commit {log[-1]}")
    return drill.say(None, f"run {run}: this page is not in the clone's published history (fetch it, or the page was "
                     "replaced before it was published)")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--archive", required=True)
    parser.add_argument("--code", required=True, help="a full clone of the Brief")
    parser.add_argument("--work", required=True)
    parser.add_argument("--source-repository")
    parser.add_argument("--run", action="append", default=[])
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--saved")
    args = parser.parse_args(argv)
    drill = Drill(args.work)
    clone, restored = drill.work / "archive", drill.work / "restored"
    fresh_clone(args.archive, clone)
    head = store_tool.git("log", "-1", "--format=%h %cI %s", cwd=clone).stdout.strip()
    print(f"archive at {head}")
    checked = store_tool.verify(clone)
    problems = checked["problems"] + store_tool.history_problems(clone)
    drill.say(not problems, f"{checked['objects']} objects and {checked['paths']} files verified, "
                            "history only ever added"
              + (": " + "; ".join(problems[:3]) if problems else ""))
    result = store_tool.restore(clone, restored)
    drill.say(result["ok"] and result["restored"] == checked["paths"], f"{result['restored']} files restored")
    rows = [row for _, _, row in store_tool.rows(clone)]
    if args.source_repository:
        listing = store_tool.artifact_listing(args.source_repository)
        found = store_tool.custody(rows, listing, datetime.now(timezone.utc))
        drill.say(found["listed"] > 0 and not found["overdue"],
                  f"GitHub lists {found['listed']}: {found['held']} held, {found['waiting']} younger than a day, "
                  f"{found['overdue']} overdue" + (f", the first deleted on {found['first_expiry']}: "
                                                   + ", ".join(found["names"]) if found["overdue"] else ""))
    chosen = args.run or newest_runs(rows, args.runs)
    if not chosen:
        drill.say(None, "no archived run to rebuild")
    for run in chosen:
        files = run_files(rows, restored, run)
        if not files:
            drill.say(False, f"run {run}: not in the archive")
            continue
        try:
            found = artifacts_of(run, args.source_repository, args.saved)
        except SystemExit as error:
            print(f"         run {run}: {error}")
            found = None
        against_github(drill, run, files, found)
        rebuilt_page(drill, run, files, args.code)
    print("DRILL PASSED" if not drill.bad else f"DRILL NOT PASSED: {drill.bad} step(s)")
    return 1 if drill.bad else 0


if __name__ == "__main__":
    sys.exit(main())
