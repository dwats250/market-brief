#!/usr/bin/env python3
"""Durable private store for Market Brief run archives (MI-CONVERGENCE-03 WP1, decision D3; hardened in
MI-ARCHIVE-PRODUCTION-01). Standard library only.

A store is a directory, and the same directory committed to a private git repository (the Lab's commit-data-to-git
pattern). Layout:

    ARCHIVE-STORE.json              {"format": "mb-archive-store/1"}
    objects/<sha[:2]>/<sha256>      content-addressed bytes; the file name is the sha256 of its content
    manifests/<batch>.jsonl         one row per logical file: path, kind, session, checkpoint, run_id, brief_run,
                                    size, sha256, origin (+ github_digest, artifact_id, created_at when known)

Batches only ever add files, so concurrent pushes never edit the same file and a rebase never conflicts. A logical
path recorded twice must name the same bytes, or `verify` fails.

    archive_store.py ingest-artifacts --store S --batch B --origin O [--source-manifest M.jsonl ...] ZIP_OR_DIR ...
    archive_store.py ingest-run --store S --batch B --runs runs [--bundle runs/continuity/bundle.json]
                                [--github-run-id ID] [--github-run-attempt N] [--require-eligible]
    archive_store.py verify --store S [--history]
    archive_store.py compare --store S --inventory F.jsonl ...
    archive_store.py custody --store S (--source-repository OWNER/NAME | --inventory F.jsonl)
    archive_store.py restore --store S --out DIR [--prefix P]
    archive_store.py status --store S [--recent N]
    archive_store.py push --store S --remote URL --workdir DIR [--message M] [--token-env NAME] [--git-timeout N]
    archive_store.py archive-run --runs runs --scratch DIR [--bundle F] [--source-repository OWNER/NAME]
                                 [--remote URL]            (the workflow step; reads MB_ARCHIVE_REPO/_TOKEN)
    archive_store.py public-copy --runs runs --out DIR     (what the public artifact may hold: no vendor's bars)

`push` makes a shallow, blob-less, sparse clone of the remote (only the manifests are checked out, so its cost does not
grow with the archive; an empty remote is initialised, except by `archive-run`, which refuses it), adds the store's
objects and manifests the remote lacks, verifies, commits and pushes; a rejected push is rebased onto the new tip and
retried, never forced, and a commit that would delete or rewrite an archived file is refused. A token is never placed
in a URL, in argv or in any git config file: it reaches git only as an environment-supplied
`http.<origin>.extraheader`, and the clone is removed afterwards.
"""

import argparse
import base64
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

FORMAT = "mb-archive-store/1"
ARTIFACT = re.compile(r"^(?P<created>\d{4}-\d{2}-\d{2})_(?P<name>market-brief-[A-Za-z0-9_.-]+?)_(?P<id>\d+)\.zip$")
CHECKPOINT = r"(?P<checkpoint>PREMARKET|OPEN_1M|OPEN_30M|HOURLY_\d{4}|CLOSE_1M|CURRENT)"
KINDS = (
    ("run", re.compile(rf"^market-brief-run-{CHECKPOINT}-(?P<run>\d+)$")),
    ("receipt", re.compile(rf"^market-brief-receipt-(?P<session>\d{{4}}-\d{{2}}-\d{{2}})-{CHECKPOINT}-(?P<run>\d+)$")),
    ("attempt", re.compile(rf"^market-brief-attempt-(?P<session>\d{{4}}-\d{{2}}-\d{{2}})-{CHECKPOINT}$")),
    ("continuity", re.compile(r"^market-brief-continuity$")),
)
GIT_ENV = dict(GIT_TERMINAL_PROMPT="0", GIT_AUTHOR_NAME="market-brief-archive",
               GIT_AUTHOR_EMAIL="archive@invalid", GIT_COMMITTER_NAME="market-brief-archive",
               GIT_COMMITTER_EMAIL="archive@invalid")
# The only variables of this process a git or gh child may inherit: never the job's other secrets.
PASS_ENV = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL", "SSL_CERT_FILE", "SSL_CERT_DIR", "GIT_SSL_CAINFO",
            "SSH_AUTH_SOCK", "HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "NO_PROXY", "no_proxy")
GH_ENV = ("GH_TOKEN", "GITHUB_TOKEN", "GH_HOST", "GH_CONFIG_DIR")
REPOSITORY = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
# What the scheduled push sweeps from earlier runs: accounting written after (receipt) or apart from (attempt) the push,
# and (MI-CHRISTMAS-02) the run and continuity artifacts of any run whose own files the archive does not hold: a push
# that failed, or a run that published nothing. What a source showed at the time cannot be collected again.
SWEEP_KINDS = ("receipt", "attempt", "run", "continuity")
# The archive rows that hold a run's own files, by the artifact kind they make redundant.
HELD_AS = {"run": "run-file", "continuity": "continuity-bundle"}
# MI-CONVERGENCE-05 WP1: one artifact whose CONTENT the sweep cannot take (a digest that does not match, bytes that are
# not a zip) is given up after this many failed attempts, across pushes. A failed DOWNLOAD is never an attempt: it says
# nothing about the artifact (an outage of the zip endpoint fails every artifact at once and pushes run at every
# checkpoint), so it writes no row, is retried on every push, and the push reports it unresolved (`sweep_incomplete`)
# for as long as it fails. The attempts and the give-up are
# recorded in the archive itself (append-only manifest rows), so the count survives the scratch store each push
# starts from, and every later push reports the artifact as quarantined instead of failing on it again.
QUARANTINE_AFTER = 3
ATTEMPT_KIND, QUARANTINE_KIND = "sweep-attempt", "sweep-quarantine"
# MI-ULTRAREVIEW-02-R1: no unresolved artifact leaves reconciliation by aging out of the listing. One the sweep leaves
# unresolved is recorded pending in the archive (a `sweep-pending` row) and fetched by its id on every later push until
# it is archived or quarantined. New artifacts are found by listing back to the archive's coverage watermark (a
# `sweep-coverage` row), at most MAX_LISTING_PAGES pages inside the sweep's time budget; only a listing that did not
# move while it was read advances it, and one cut short is a reported coverage gap. A wanted artifact the sweep owed
# that expired before it was archived can never be archived: it is quarantined (recorded and named), not dropped.
COVERAGE_KIND, PENDING_KIND = "sweep-coverage", "sweep-pending"
EXPIRED_REASON = "expired_before_archive"
MAX_LISTING_PAGES = 50
SWEEP_RESULT_SCHEMA = "mb-archive-push-result/1"
SWEEP_RESULT_FILE = "archive-push-result.json"
PAGE_OUTCOMES = {"published", "published_degraded", "published_data_only"}
# GitHub names the end of an expiring token on every answer to it (docs/credentials.md). This step's log and receipt are
# public, so the day itself is noted only when it is this near.
EXPIRY_HEADER = "github-authentication-token-expiration"
CREDENTIAL_NEAR_DAYS = 30
# How long an artifact may be missing from the archive before `custody` calls it overdue.
CUSTODY_GRACE = timedelta(hours=24)
# MB_RUN_CUSTODY "on": the public artifact of a run is a copy without the vendor's daily bars. The notice in it names
# every file of the run by sha256, so the copy and the archive can always be matched.
NOTICE, PUBLIC_SCHEMA = "WITHHELD.json", "mb-public-run/1"
BARS = ("opens", "highs", "lows", "closes")
DONORS = 4
# Seconds one git command may take. The workflow step's own 3-minute timeout is the outer bound; a laptop seed of the
# whole store raises it with `push --git-timeout`.
TIMEOUTS = dict(git=90)


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def dumps(row):
    return json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


# --- store ---------------------------------------------------------------------------------------

def init(store):
    store = Path(store)
    marker = store / "ARCHIVE-STORE.json"
    if marker.exists():
        if json.loads(marker.read_text()).get("format") != FORMAT:
            raise SystemExit(f"{marker}: not an {FORMAT} store")
    else:
        (store / "objects").mkdir(parents=True, exist_ok=True)
        (store / "manifests").mkdir(parents=True, exist_ok=True)
        marker.write_text(dumps({"format": FORMAT}) + "\n")
    return store


def object_path(store, digest):
    return Path(store) / "objects" / digest[:2] / digest


def rows(store):
    out = []
    for shard in sorted((Path(store) / "manifests").glob("*.jsonl")):
        for number, line in enumerate(shard.read_text().splitlines(), 1):
            if line.strip():
                out.append((shard.name, number, json.loads(line)))
    return out


def put(store, data):
    """Write bytes as an object (idempotent); return its sha256."""
    digest = sha256_bytes(data)
    target = object_path(store, digest)
    if target.exists():
        if sha256_file(target) != digest:
            raise SystemExit(f"object {digest} exists with other bytes: store is damaged, run verify")
        return digest
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{digest}.{os.getpid()}.tmp")
    temporary.write_bytes(data)
    temporary.replace(target)
    return digest


def add_rows(store, batch, new):
    """Append rows not already recorded (same path and sha256) to manifests/<batch>.jsonl."""
    known = {(r["path"], r["sha256"]) for _, _, r in rows(store)}
    fresh = [r for r in new if (r["path"], r["sha256"]) not in known]
    if fresh:
        shard = Path(store) / "manifests" / f"{batch}.jsonl"
        with open(shard, "a", encoding="utf-8") as handle:
            for row in fresh:
                handle.write(dumps(row) + "\n")
    return len(fresh)


# --- classification --------------------------------------------------------------------------------

def _zip_json(data, suffix):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        for name in archive.namelist():
            if name.endswith(suffix):
                return name, json.loads(archive.read(name))
    return None, None


def classify(filename, data):
    """Row fields of one GitHub artifact zip from its file name, refined from its own contents."""
    match = ARTIFACT.match(filename)
    if not match:
        return dict(kind="other", session=None, checkpoint=None, run_id=None, brief_run=None,
                    artifact_id=None, created=None)
    name = match["name"]
    row = dict(kind="other", session=None, checkpoint=None, run_id=None, brief_run=None,
               artifact_id=match["id"], created=match["created"], artifact=name)
    for kind, pattern in KINDS:
        m = pattern.match(name)
        if m:
            fields = m.groupdict()
            row.update(kind=kind, session=fields.get("session"), checkpoint=fields.get("checkpoint"),
                       run_id=fields.get("run"))
            break
    try:
        if row["kind"] == "run":
            member, meta = _zip_json(data, "/metadata.json")
            if meta:
                row["brief_run"] = meta.get("run_id")
                row["checkpoint"] = meta.get("checkpoint") or row["checkpoint"]
            _, packet = _zip_json(data, "/evidence.json")
            if packet:
                row["session"] = packet["run"]["session"]["date"]
            elif member:
                row["session"] = member.split("/")[0]
        elif row["kind"] == "continuity":
            _, bundle = _zip_json(data, "bundle.json")
            origin = ((bundle or {}).get("latest") or {}).get("origin") or {}
            row.update(session=origin.get("session_date"), checkpoint=origin.get("checkpoint"),
                       brief_run=(bundle or {}).get("updated_by_run"))
        elif row["kind"] == "attempt":
            _, record = _zip_json(data, ".json")
            row["brief_run"] = (record or {}).get("run_id")
    except (zipfile.BadZipFile, ValueError, KeyError, TypeError):
        row["note"] = "contents unreadable; classified by name only"
    return row


def source_digests(paths):
    """file name -> {github_digest, run_id} from preservation manifests (PRESERVE or fetch.sh MANIFEST.jsonl)."""
    found = {}
    for path in paths or ():
        for line in Path(path).read_text().splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            name = Path(entry.get("file") or entry.get("path") or "").name
            if not name:
                continue
            digest = entry.get("digest") or entry.get("upstream_digest") or ""
            if not digest and entry.get("digest_match") is True and entry.get("sha256"):
                digest = entry["sha256"]
            found[name] = dict(github_digest=digest.removeprefix("sha256:") or None, run_id=entry.get("run_id"))
    return found


def ingest_artifacts(store, batch, origin, sources, manifests=()):
    store = init(store)
    known = source_digests(manifests)
    files = []
    for source in sources:
        source = Path(source)
        files += sorted(source.glob("*.zip")) if source.is_dir() else [source]
    new, mismatches, copies = [], [], []
    for path in files:
        data = path.read_bytes()  # follows symlinks: the bytes, never the link, are preserved
        if zipfile.is_zipfile(io.BytesIO(data)) and is_public_copy(data):
            copies.append(path.name)  # not the run: stored as one, it would hide that the bars are missing
            continue
        digest = put(store, data)
        row = classify(path.name, data)
        hint = known.get(path.name, {})
        if hint.get("run_id") and not row.get("run_id"):
            row["run_id"] = str(hint["run_id"])
        row.update(path=f"artifacts/{path.name}", size=len(data), sha256=digest, origin=origin,
                   github_digest=hint.get("github_digest"))
        if row["github_digest"] and row["github_digest"] != digest:
            mismatches.append(path.name)
        new.append(row)
    added = add_rows(store, batch, new)
    return dict(files=len(files), rows_added=added, digest_checked=sum(1 for r in new if r["github_digest"]),
                digest_mismatches=mismatches, **({"public_copies_left_out": copies} if copies else {}))


def eligible(metadata):
    """The coverage rule: every production run that published a page or was accepted.

    Production: mode LIVE, not an experiment, not a commissioning run. Published: the run wrote the reader page
    (`published` is true), whatever the validator said of its synthesis, so a data-only page after a rejected or
    failed synthesis (validation FAILED, publication DATA_ONLY) counts. Accepted: the run advanced continuity (a
    close that records without a page). A rejected run that published nothing is not eligible; its receipt and
    paid-attempt record are still kept (see `ingest_run` and `sweep_artifacts`)."""
    if not isinstance(metadata, dict) or metadata.get("mode") != "LIVE":
        return False
    if metadata.get("experiment") or metadata.get("commissioning"):
        return False
    continuity = metadata.get("continuity")
    return metadata.get("published") is True or (isinstance(continuity, dict) and continuity.get("advanced") is True)


def ingest_run(store, batch, runs, bundle=None, github_run_id=None, github_run_attempt=None,
               require_eligible=False, keep_all=False, **marks):
    """One CI run's `runs/` folder (what the 30-day artifact uploads, without runs/continuity) plus its bundle.

    With `require_eligible`, a folder with no eligible run (see `eligible`) contributes only its paid-attempt records
    (`runs/attempts/*.json`): money was spent whatever the validator then decided, so those are always kept. With
    `keep_all` its files are kept too (never its bundle): its public artifact is not the whole run any more. `marks`
    go into every row. A re-run
    of the same workflow run (attempt 2+) gets its own prefix, so a path is never recorded with two contents."""
    store = init(store)
    runs = Path(runs)
    folders = sorted({p.parent for p in runs.glob("*/*/metadata.json")})
    metas = []
    for folder in folders:
        try:
            metas.append((folder, json.loads((folder / "metadata.json").read_text())))
        except (OSError, ValueError):
            continue  # an unreadable metadata file proves nothing: that folder is not eligible
    is_eligible = any(eligible(m) for _, m in metas)
    meta = metas[-1][1] if metas else {}
    session = metas[-1][0].parent.name if metas else None
    checkpoint, brief_run = meta.get("checkpoint"), meta.get("run_id")
    run_key = str(github_run_id or brief_run or "unknown")
    if github_run_attempt and str(github_run_attempt) != "1":
        run_key += f".{github_run_attempt}"
    prefix = f"runs/{session or 'unknown'}/{checkpoint or 'unknown'}/{run_key}"
    new = []
    for path in sorted(p for p in runs.rglob("*") if p.is_file()):
        relative = path.relative_to(runs)
        if relative.parts[0] == "continuity" or path.is_symlink():
            continue
        attempt = relative.parts[0] == "attempts"
        if require_eligible and not is_eligible and not attempt and not keep_all:
            continue
        data = path.read_bytes()
        new.append(dict(path=f"{prefix}/runs/{relative.as_posix()}", kind="attempt-record" if attempt else "run-file",
                        session=session, checkpoint=checkpoint, run_id=github_run_id, brief_run=brief_run,
                        size=len(data), sha256=put(store, data), **{"origin": "workflow", **marks}))
    if bundle and Path(bundle).is_file() and not Path(bundle).is_symlink() and (is_eligible or not require_eligible):
        data = Path(bundle).read_bytes()
        new.append(dict(path=f"{prefix}/continuity/bundle.json", kind="continuity-bundle", session=session,
                        checkpoint=checkpoint, run_id=github_run_id, brief_run=brief_run, size=len(data),
                        sha256=put(store, data), origin="workflow"))
    return dict(files=len(new), rows_added=add_rows(store, batch, new), prefix=prefix, eligible=is_eligible)


# --- the public copy of a run (MB_RUN_CUSTODY) ---------------------------------------------------------

def dump_run_file(value):
    """A run's JSON file as the pipeline writes it."""
    return (json.dumps(value, indent=2, ensure_ascii=False) + "\n").encode()


def withhold(value):
    """Replace every list of daily prices in parsed JSON, wherever it stands, by its length. Returns how many prices."""
    count = 0
    for key, item in value.items() if isinstance(value, dict) else enumerate(value) if isinstance(value, list) else ():
        if key in BARS and isinstance(item, list) and item:
            value[key] = {"withheld": len(item)}
            count += len(item)
        else:
            count += withhold(item)
    return count


def public_copy(runs, out, attempt=None):
    """Write to `out` what the public artifact may hold of `runs/`: every file but the continuity folder, and in place
    of a file with a vendor's daily prices its `<name>.public.json` without them. `WITHHELD.json` then names every
    file of the run with its sha256. The full files go to the private archive only. A run without such prices is
    copied whole and gets no notice. A JSON file that cannot be read is withheld whole: nobody can say what it holds."""
    runs, out = Path(runs), Path(out)
    partial = out.with_name(out.name + ".part")
    for folder in (out, partial):
        if folder.exists():
            shutil.rmtree(folder)
    partial.mkdir(parents=True)
    files, withheld = {}, []
    for path in sorted(p for p in runs.rglob("*") if p.is_file() and not p.is_symlink()):
        name = path.relative_to(runs).as_posix()
        if name.startswith("continuity/"):
            continue
        data = path.read_bytes()
        files[name], public, count = sha256_bytes(data), data, 0
        if name.endswith(".json"):
            try:
                value = json.loads(data)
                count = withhold(value)
                public = dump_run_file(value) if count else data
            except (ValueError, RecursionError):
                public = None
        target = name
        if public is not data:
            target = name.removesuffix(".json") + ".public.json" if public else None
            withheld.append(dict(file=name, sha256=files[name], size=len(data), prices=count or None, public=target))
        if target:
            (partial / target).parent.mkdir(parents=True, exist_ok=True)
            (partial / target).write_bytes(public)
    if withheld:
        notice = dict(schema=PUBLIC_SCHEMA, attempt=str(attempt or 1), withheld=withheld, files=files,
                      why="Daily opening, high, low and closing prices belong to the data vendor and are not passed "
                          "on. The files named under `withheld` are kept privately; the sha256 is the full file's.")
        (partial / NOTICE).write_bytes(dump_run_file(notice))
    partial.rename(out)  # whole or not there at all: a copy cut short never looks like one
    return dict(files=len(files), withheld=[row["file"] for row in withheld],
                prices=sum(row["prices"] or 0 for row in withheld))


def public_members(data):
    """`(notice, members)` of a run artifact; the notice is None for one that holds the whole run."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        members = {name: archive.read(name) for name in archive.namelist() if not name.endswith("/")}
    notice = json.loads(members.pop(NOTICE)) if NOTICE in members else None
    if notice is not None and notice.get("schema") != PUBLIC_SCHEMA:
        raise ValueError("a notice of another kind")
    for row in (notice or {}).get("withheld", ()):
        if row["public"]:
            row["copy"] = members.pop(row["public"])
    return notice, members


def daily_prices(packet):
    """`{(symbol, field): {day: price}}` of an evidence packet."""
    return {(row.get("symbol"), field): dict(zip(row["dates"], row[field]))
            for row in packet.get("history") or [] for field in BARS if isinstance(row.get(field), list)}


def refill(copy, donors, expected):
    """The full evidence file again, from its public copy and the bars of other runs, or None. Every run of a session
    carries the same bars, so a sibling has them all; across sessions the first or last days differ, so what several
    runs hold is also put together. What decides is the sha256 of the full file, never a likeness."""
    together = {}
    for donor in donors:
        alone = daily_prices(donor)
        for key, days in alone.items():
            together[key] = {**days, **together.get(key, {})}
        for held in (alone, together):
            packet = json.loads(copy)
            for row in packet.get("history") or []:
                for field in BARS:
                    if isinstance(row.get(field), dict):
                        days = held.get((row.get("symbol"), field), {})
                        row[field] = [days.get(day) for day in row["dates"]]
            data = dump_run_file(packet)
            if sha256_bytes(data) == expected:
                return data
    return None


def is_public_copy(data):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return NOTICE in archive.namelist()


def whole_run(data, donors):
    """`(attempt, {name: bytes})` of the whole run behind a public copy, or None while its bars cannot be put back.
    `donors(session)` yields evidence packets of other runs, the likeliest first. Every file is checked against the
    notice."""
    notice, members = public_members(data)
    for row in notice["withheld"]:
        full = refill(row["copy"], donors(row["file"].split("/")[0]), row["sha256"]) if row.get("copy") else None
        if full is None:
            return None
        members[row["file"]] = full
    if {name: sha256_bytes(body) for name, body in members.items()} != notice["files"]:
        return None
    return notice["attempt"], members


# --- sweep of earlier runs' accounting artifacts -----------------------------------------------------

def take_whole(store, batch, entry, data, donors):
    """Archive the whole run behind a swept public copy, as its own push would have: the same files under the same
    path. False while its bars cannot be put back."""
    try:
        found = whole_run(data, donors)
    except (ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile, SystemExit):
        return False
    if found is None:
        return False
    attempt, members = found
    with tempfile.TemporaryDirectory() as folder:
        for name, body in members.items():
            target = (Path(folder) / name).resolve()
            if Path(folder).resolve() not in target.parents:
                return False
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
        ingest_run(store, batch, folder, None, str(entry["workflow_run"]["id"]), attempt, keep_all=True,
                   origin="workflow-sweep", rebuilt_from=str(entry["id"]))
    return True


def held_ids(rows_):
    """The artifacts the archive has: as the zip, or as the run's files put together from its public copy."""
    return {str(row[key]) for row in rows_ for key in ("artifact_id", "rebuilt_from") if row.get(key)}


def child_env(*extra):
    return {key: os.environ[key] for key in (*PASS_ENV, *extra) if key in os.environ}


def gh_api(args, binary=False, timeout=60):
    """`gh api` with only the read token in its environment. Every failure is a SystemExit without the response."""
    try:
        result = subprocess.run(["gh", "api", *args], capture_output=True, check=False, timeout=timeout,
                                env=child_env(*GH_ENV))
    except (OSError, subprocess.TimeoutExpired):
        raise SystemExit("GitHub API request failed or timed out") from None
    if result.returncode != 0:
        raise SystemExit("GitHub API request failed")
    if binary:
        return result.stdout
    try:
        return json.loads(result.stdout)
    except ValueError:
        raise SystemExit("GitHub API response malformed") from None


def artifact_kind(name):
    for kind, pattern in KINDS:
        if pattern.match(name):
            return kind
    return "other"


def sweep_note(store, batch, entry, filename, reason, expected, observed, attempts, threshold):
    """Manifest rows recording one failed attempt on one artifact, and the quarantine once `attempts` reaches
    `threshold`. Both are small JSON objects of their own, so a store without them is unchanged and restore, verify
    and status read them like any other row. The attempt's path carries the batch, so concurrent pushes never record
    one path with two contents; the quarantine's content is the same whichever push writes it."""
    identity = str(entry["id"])
    base = dict(session=None, checkpoint=None, run_id=None, brief_run=None, swept_artifact=identity,
                origin="workflow-sweep")
    note = dict(schema="mb-sweep-attempt/1", artifact_id=identity, artifact=str(entry.get("name")), file=filename,
                reason=reason, attempt=attempts, github_digest=expected, observed_sha256=observed, batch=batch)
    data = (dumps(note) + "\n").encode()
    out = [dict(base, path=f"sweep/{identity}/attempt-{attempts}-{batch}.json", kind=ATTEMPT_KIND, size=len(data),
                sha256=put(store, data), reason=reason)]
    if attempts >= threshold:
        record = dict(schema="mb-sweep-quarantine/1", artifact_id=identity, artifact=str(entry.get("name")),
                      file=filename, after_attempts=threshold)
        data = (dumps(record) + "\n").encode()
        out.append(dict(base, path=f"sweep/{identity}/QUARANTINED.json", kind=QUARANTINE_KIND, size=len(data),
                        sha256=put(store, data)))
    return out


def sweep_history(rows_):
    """`(attempts, quarantined)` from archive rows: content-failure attempts per artifact id, and the ids already given
    up. An attempt row whose `reason` is `download_failed` (written by an earlier tree, before a failed download stopped
    counting) is not evidence about the artifact and is ignored. Rows written before the reason was kept in the row
    carry none and cannot be told apart without their blob, which a sparse clone does not hold; no archive holds such
    rows (the push has never been enabled)."""
    attempts, quarantined = {}, set()
    for row in rows_:
        identity = str(row.get("swept_artifact") or "")
        if not identity:
            continue
        if row.get("kind") == ATTEMPT_KIND:
            if row.get("reason") == "download_failed":
                continue
            attempts[identity] = attempts.get(identity, 0) + 1
        elif row.get("kind") == QUARANTINE_KIND:
            quarantined.add(identity)
    return attempts, quarantined


def _source_key(repository):
    """The source repository as a path segment (`owner/name` -> `owner--name`)."""
    return str(repository).replace("/", "--")


def sweep_watermark(rows_, repository=None):
    """`(watermark, floor)` from the archive's own rows for one source repository (MI-ULTRAREVIEW-02-R1), or
    `(None, None)` before its first coverage row. Every wanted artifact with an id from `floor` up to `watermark` was
    seen by a push that archived it, quarantined it or recorded it pending (`sweep_pending`); `floor` is the oldest
    artifact the first (baseline) push listed, and anything older predates the archive. Concurrent pushes each record
    their own; the highest watermark stands, since none records one past what it listed whole. Rows of another source
    repository (a drill pointed at the real archive) are never read."""
    marks, floors = [], []
    for row in rows_:
        if row.get("kind") != COVERAGE_KIND or (repository is not None and row.get("source") != repository):
            continue
        mark, floor = row.get("covered_through"), row.get("baseline_from")
        if type(mark) is int and mark >= 0:
            marks.append(mark)
        if type(floor) is int and floor >= 0:
            floors.append(floor)
    return (max(marks) if marks else None), (min(floors) if floors else None)


def sweep_pending(rows_, repository=None):
    """`{artifact id: file name}` of the wanted artifacts an earlier push saw and left unresolved (a failed download, a
    content failure not yet quarantined, a deferral). A pending artifact is fetched by its id on every later push until
    it is archived or quarantined, so its place in the listing never matters."""
    pending = {}
    for row in rows_:
        if row.get("kind") == PENDING_KIND and (repository is None or row.get("source") == repository):
            identity, filename = str(row.get("swept_artifact") or ""), row.get("file")
            if identity.isdigit() and isinstance(filename, str) and ARTIFACT.match(filename):
                pending[identity] = filename
    return pending


def _bookkeeping(store, path, record, **row):
    """One small JSON object of the sweep's own, and its manifest row. Every caller's content is a function of the
    path alone, so concurrent pushes never record one path with two contents."""
    data = (dumps(record) + "\n").encode()
    return dict(dict(session=None, checkpoint=None, run_id=None, brief_run=None, origin="workflow-sweep"), path=path,
                size=len(data), sha256=put(store, data), **row)


def expired_note(store, repository, entry, filename):
    """The quarantine of a wanted artifact that expired before the archive held it: it can never be downloaded."""
    identity = str(entry["id"])
    record = dict(schema="mb-sweep-quarantine/1", source=repository, artifact_id=identity,
                  artifact=str(entry.get("name")), file=filename, reason=EXPIRED_REASON)
    return _bookkeeping(store, f"sweep/{identity}/EXPIRED.json", record, kind=QUARANTINE_KIND, swept_artifact=identity,
                        source=repository, file=filename, reason=EXPIRED_REASON)


def pending_note(store, repository, entry, filename):
    identity = str(entry["id"])
    record = dict(schema="mb-sweep-pending/1", source=repository, artifact_id=identity,
                  artifact=str(entry.get("name")), file=filename)
    return _bookkeeping(store, f"sweep/{identity}/PENDING.json", record, kind=PENDING_KIND, swept_artifact=identity,
                        source=repository, file=filename)


def coverage_note(store, repository, batch, covered, baseline_from=None):
    """The coverage row of one push (`sweep_watermark`). The path names the source, the watermark and the batch."""
    record = dict(schema="mb-sweep-coverage/1", source=repository, covered_through=covered, batch=batch,
                  **({} if baseline_from is None else dict(baseline_from=baseline_from)))
    return _bookkeeping(store, f"sweep/coverage/{_source_key(repository)}/{covered}-{batch}.json", record,
                        kind=COVERAGE_KIND, source=repository, covered_through=covered,
                        **({} if baseline_from is None else dict(baseline_from=baseline_from)))


def _filename(entry):
    return f"{str(entry.get('created_at') or '')[:10]}_{entry.get('name')}_{entry.get('id')}.zip"


def sweep_artifacts(store, batch, repository, known_ids=(), gh_json=None, gh_bytes=None, kinds=SWEEP_KINDS,
                    branch="main", max_pages=3, limit=50, budget=75.0, max_bytes=5_000_000, clock=time.monotonic,
                    history=None, threshold=QUARANTINE_AFTER, max_listing_pages=None, donors=lambda session: ()):
    """Add the receipt, paid-attempt, run and continuity artifacts the archive does not hold yet.

    The receipt is written after the push step and the attempt record is uploaded after it (both pinned last in the
    workflow), so a run cannot push its own; the next run's push sweeps them. A run or continuity artifact is taken
    only when the archive does not hold that run's own files (`HELD_AS`): its push failed, or it was not eligible. Reads
    the source repository's artifact
    list (read-only), keeps unexpired artifacts of the wanted kinds from this repository's own `branch` runs whose
    artifact id is not in `known_ids`, downloads at most `limit` of them oldest first inside `budget` seconds, and
    checks each sha256 against the digest GitHub reports before storing it under the same
    `artifacts/<created>_<name>_<id>.zip` path the laptop capture uses. Anything left over is `deferred` to the next
    run; a digest mismatch or a failed download is reported and nothing of that artifact is stored.

    `history` is the archive's own earlier rows (`sweep_history`). An artifact whose content has failed `threshold`
    times (a digest mismatch, bytes that are not a zip; never a failed download, which is retried on every push and
    counts as `unresolved`) is quarantined: this push records the attempt and the give-up in the archive and no later
    push tries it again, so it is `quarantined` (named), not a failure of the push (`unresolved` counts only failures
    still being retried).
    An artifact GitHub lists with no digest is accepted but marked `digest_status` `unverified_none_listed` in its
    row and counted and named under `unverified`; a digest GitHub lists is always checked.

    Completeness (MI-ULTRAREVIEW-02-R1). An artifact this push leaves unresolved (a failed download, a content failure
    not yet quarantined, a deferral) is recorded pending in the archive, and every later push fetches it by its id
    until it is archived or quarantined: it never depends on the listing again. New artifacts are found by listing:
    at least the newest `max_pages` pages, then on until a whole page lies at or below the archive's coverage
    watermark or the listing ends, within `max_listing_pages` pages and `budget`. Only a listing that is whole (its
    `total_count` the same on every page, so nothing moved under it) records a new watermark. A listing cut short by
    the page cap or the budget is a `coverage_gap`: unresolved, and no watermark is recorded. The first push records
    the baseline: its listing's newest `max_pages` pages, the oldest id it saw (`baseline_from`) marking where the
    archive's own reconciliation begins. A wanted artifact that expired before the archive held it is quarantined with
    the reason `expired_before_archive` when it was pending or is not older than the baseline; older ones predate the
    archive and are not the sweep's to report.

    A run artifact that is a public copy (`public_copy`) is not the run. Its bars are put back from the runs `donors`
    yields, and the whole run is archived as files (`take_whole`). While that fails it is `unrestored`: named,
    unresolved, and tried again on every push.

    An artifact over `max_bytes` is never downloaded. It is named under `oversize` by every push whose listing shows
    it, and is not a failure of the push: it has to be taken by hand."""
    gh_json = gh_json or gh_api
    gh_bytes = gh_bytes or (lambda request: gh_api(request, binary=True))
    if not REPOSITORY.match(repository or ""):
        raise SystemExit("sweep: source repository must be OWNER/NAME")
    store = init(store)
    started = clock()
    max_listing_pages = MAX_LISTING_PAGES if max_listing_pages is None else max_listing_pages
    known = {str(i) for i in known_ids} | held_ids(r for _, _, r in rows(store))
    history = history if history is not None else [row for _, _, row in rows(store)]
    prior, given_up = sweep_history(history)
    watermark, floor = sweep_watermark(history, repository)
    pending = sweep_pending(history, repository)
    outstanding = {identity: name for identity, name in pending.items()
                   if identity not in known and identity not in given_up}
    baseline = watermark is None
    # Runs pushed as files, by this push (its rows are in the local store already) or an earlier one: their artifact
    # is the same content zipped, and is not taken a second time.
    pushed = {(row.get("kind"), str(row.get("run_id"))) for row in (*history, *(r for _, _, r in rows(store)))
              if row.get("kind") in HELD_AS.values()}

    def held(entry):
        """An artifact already owed (pending) is never dropped here: it stays pending until archived or quarantined."""
        return (str(entry.get("id")) not in outstanding
                and (HELD_AS.get(artifact_kind(entry["name"])), str(entry["workflow_run"].get("id"))) in pushed)

    def wanted(entry):
        run = entry.get("workflow_run")
        identity, name = str(entry.get("id")), str(entry.get("name") or "")
        size = entry.get("size_in_bytes")
        fits = (artifact_kind(name) in kinds and identity.isdigit() and identity not in known
                and isinstance(run, dict) and run.get("head_branch") == branch
                # A fork's pull-request run can upload an artifact of any name from a branch it called main.
                and type(run.get("repository_id")) is int and run.get("repository_id") == run.get("head_repository_id")
                and ARTIFACT.match(_filename(entry)) is not None and type(size) is int and not held(entry))
        if fits and size > max_bytes:
            if not entry.get("expired"):
                oversize.add(_filename(entry))   # never taken, always named
            return False
        return fits

    def lost(identity):
        """An expired wanted artifact is the sweep's to report when it was owed (pending) or is not older than the
        archive's baseline; one older than the baseline predates the archive."""
        return identity in outstanding or (floor is not None and int(identity) >= floor)

    listed, candidates, skipped, expired, seen, totals, oversize = 0, [], [], [], set(), set(), set()
    newest = oldest = None
    page, reached, complete, out_of_time = 0, False, False, False
    while page < (max_pages if baseline else max_listing_pages) and (page < max_pages or not reached):
        if page and clock() - started > budget:
            out_of_time = True
            break
        page += 1
        listing = gh_json([f"repos/{repository}/actions/artifacts?per_page=100&page={page}"])
        if not isinstance(listing, dict) or not isinstance(listing.get("artifacts"), list):
            raise SystemExit("sweep: artifact listing malformed")
        totals.add(listing.get("total_count") if type(listing.get("total_count")) is int else None)
        listed += len(listing["artifacts"])
        ids = [entry["id"] for entry in listing["artifacts"]
               if isinstance(entry, dict) and type(entry.get("id")) is int and entry["id"] >= 0]
        if ids:
            newest = max(ids) if newest is None else max(newest, max(ids))
            oldest = min(ids) if oldest is None else min(oldest, min(ids))
            # Reached once a whole page lies at or below the watermark: an old id out of order cannot end it early.
            reached = reached or (watermark is not None and max(ids) <= watermark)
        for entry in listing["artifacts"]:
            if not isinstance(entry, dict) or str(entry.get("id")) in seen or not wanted(entry):
                continue
            identity = str(entry["id"])
            seen.add(identity)
            if entry.get("expired"):
                # Never downloadable again: recorded and named when the sweep owed it, never dropped unseen.
                if identity not in given_up and lost(identity):
                    expired.append((entry, _filename(entry)))
                continue
            if identity in given_up:
                skipped.append(_filename(entry))
                continue
            candidates.append(entry)
        if len(listing["artifacts"]) < 100:
            complete = True
            break
    whole = len(totals) == 1 and None not in totals
    gap = not baseline and not (reached or complete)
    # Pending artifacts the listing did not show: fetched by id, oldest first, inside the same limit and budget.
    fetch_failed, unfetched = [], 0
    for identity in sorted((i for i in outstanding if i not in seen), key=int):
        if len(candidates) >= limit or clock() - started > budget:
            unfetched += 1
            continue
        try:
            entry = gh_json([f"repos/{repository}/actions/artifacts/{identity}"])
        except SystemExit:
            entry = None
        if not isinstance(entry, dict) or str(entry.get("id")) != identity:
            fetch_failed.append(outstanding[identity])
            continue
        seen.add(identity)
        if entry.get("expired"):
            expired.append((entry, _filename(entry)))
        elif wanted(entry):
            candidates.append(entry)
        else:
            fetch_failed.append(outstanding[identity])
    candidates.sort(key=lambda entry: int(entry["id"]))
    new, failed, mismatches, errors, taken, unverified, rebuilt = [], [], [], 0, 0, [], []
    for entry in candidates[:limit]:
        if clock() - started > budget:
            break
        taken += 1
        filename = _filename(entry)
        expected = str(entry.get("digest") or "").removeprefix("sha256:") or None
        try:
            data = gh_bytes([f"repos/{repository}/actions/artifacts/{entry['id']}/zip"])
        except SystemExit:
            errors += 1
            failed.append((entry, filename, "download_failed", expected, None))
            continue
        digest = sha256_bytes(data)
        if expected and expected != digest:
            mismatches.append(filename)
            failed.append((entry, filename, "digest_mismatch", expected, digest))
            continue
        if len(data) > max_bytes or not zipfile.is_zipfile(io.BytesIO(data)):
            errors += 1
            failed.append((entry, filename, "not_a_zip", expected, digest))
            continue
        if artifact_kind(entry["name"]) == "run" and is_public_copy(data):
            if take_whole(store, batch, entry, data, donors):
                rebuilt.append(filename)
            else:
                failed.append((entry, filename, "bars_missing", expected, digest))
            continue
        row = classify(filename, data)
        if not row.get("run_id") and entry["workflow_run"].get("id") is not None:
            row["run_id"] = str(entry["workflow_run"]["id"])
        row.update(path=f"artifacts/{filename}", size=len(data), sha256=put(store, data), origin="workflow-sweep",
                   github_digest=expected, digest_status="verified" if expected else "unverified_none_listed")
        if not expected:
            unverified.append(filename)
        new.append(row)
    notes, newly = [], []
    for entry, filename, reason, expected, observed in failed:
        if reason in ("download_failed", "bars_missing"):
            continue  # not evidence about the artifact: no attempt, no count, retried next push, reported unresolved
        attempts = prior.get(str(entry["id"]), 0) + 1
        notes += sweep_note(store, batch, entry, filename, reason, expected, observed, attempts, threshold)
        if attempts >= threshold:
            newly.append(filename)
    lost_names = []
    for entry, filename in expired:
        notes.append(expired_note(store, repository, entry, filename))
        newly.append(filename)
        lost_names.append(filename)
    # Whatever this push leaves unresolved is recorded pending (once), so no later listing has to find it again.
    left = [entry for entry, filename, *_ in failed if filename not in newly] + candidates[taken:]
    notes += [pending_note(store, repository, entry, _filename(entry)) for entry in left
              if str(entry["id"]) not in pending]
    covered = None
    if whole and not gap and not out_of_time and newest is not None and (watermark is None or newest > watermark):
        covered = newest
        notes.append(coverage_note(store, repository, batch, covered, oldest if baseline else None))
    ingested = add_rows(store, batch, new)
    add_rows(store, batch, notes)
    quarantined = sorted(set(skipped) | set(newly))
    unrestored = [f[1] for f in failed if f[2] == "bars_missing"]
    unresolved = len([f for f in failed if f[1] not in newly]) + len(fetch_failed) + (1 if gap or out_of_time else 0)
    return dict(listed=listed, candidates=len(candidates), ingested=ingested,
                deferred=len(candidates) - taken + unfetched, digest_mismatches=mismatches, download_errors=errors,
                unresolved=unresolved, quarantined=quarantined, newly_quarantined=sorted(newly),
                unverified=unverified, pages=page, watermark=watermark,
                covered_through=covered if covered is not None else watermark, coverage_gap=gap or out_of_time,
                listing_whole=whole, pending=len(left) + unfetched + len(fetch_failed), expired=sorted(lost_names),
                pending_unreachable=sorted(fetch_failed), oversize=sorted(oversize),
                **({"rebuilt": rebuilt} if rebuilt else {}), **({"unrestored": unrestored} if unrestored else {}))


# --- verify / restore -----------------------------------------------------------------------------

def verify(store, present=None):
    """Every object's name is its sha256; every manifest row names an existing object of that size; a path is never
    recorded with two different contents. Returns a report; `ok` is False on any problem.

    `present` (a sparse clone during `push` only) names objects the remote tree already holds whose bytes are not
    checked out: a row may reference one, and it is counted as `objects_not_reread`, never as verified bytes. A full
    clone verified without `present` is the complete check."""
    store = Path(store)
    present = set(present or ())
    problems = []
    marker = store / "ARCHIVE-STORE.json"
    if not marker.is_file() or json.loads(marker.read_text()).get("format") != FORMAT:
        problems.append("missing or wrong ARCHIVE-STORE.json")
    objects = {}
    for path in sorted((store / "objects").glob("*/*")):
        if path.name.startswith("."):
            problems.append(f"stray temporary file {path.relative_to(store)}")
            continue
        actual = sha256_file(path)
        objects[path.name] = path.stat().st_size
        if actual != path.name or path.parent.name != path.name[:2]:
            problems.append(f"object {path.relative_to(store)} has sha256 {actual}")
    paths, referenced, count = {}, set(), 0
    for shard, number, row in rows(store):
        count += 1
        digest, logical = row.get("sha256"), row.get("path")
        where = f"{shard}:{number}"
        if not digest or not logical:
            problems.append(f"{where} row lacks path or sha256")
            continue
        referenced.add(digest)
        if digest not in objects:
            if digest not in present:
                problems.append(f"{where} {logical}: object {digest} missing")
        elif row.get("size") is not None and objects[digest] != row["size"]:
            problems.append(f"{where} {logical}: size {objects[digest]} != manifest {row['size']}")
        if paths.setdefault(logical, digest) != digest:
            problems.append(f"{where} {logical}: recorded with two different contents")
    unreferenced = sorted(set(objects) - referenced)
    report = dict(ok=not problems, objects=len(objects), rows=count, paths=len(paths),
                  unreferenced_objects=len(unreferenced), problems=problems)
    if present:
        report["objects_not_reread"] = len((referenced & present) - set(objects))
    return report


def history_problems(store):
    """Commits of a cloned archive that did anything but add files or extend a manifest shard (`verify --history`).

    `verify` compares the rows with the objects, so a manifest row deleted together with its object leaves nothing for
    it to notice; the clone's own history does. A rewritten (force-pushed) history shows nothing here either: only an
    inventory kept somewhere else can (`compare`)."""
    top = git("rev-parse", "--show-toplevel", cwd=store, check=False).stdout.strip()
    if not top or Path(top).resolve() != Path(store).resolve():
        return ["no git history of this store here: --history needs a full clone"]
    if git("rev-parse", "--is-shallow-repository", cwd=store).stdout.strip() != "false":
        return ["the clone is shallow: --history needs a full clone"]
    log = git("log", "--format=commit %H", "--no-renames", "--numstat", "--diff-filter=MDT", "-m", "HEAD", cwd=store)
    problems, commit = [], None
    for line in log.stdout.splitlines():
        if line.startswith("commit "):
            commit = line.split()[1][:12]
        elif line.strip():
            _, removed, name = line.split("\t", 2)
            if removed != "0" or not name.startswith("manifests/"):
                problems.append(f"commit {commit} rewrote or deleted {name}")
    if git("status", "--porcelain", cwd=store).stdout.strip():
        problems.append("the working tree differs from its last commit")
    return problems


def _attempt(row):
    """The workflow attempt whose files a pushed row belongs to, from its path (`runs/<session>/<checkpoint>/<id>` is
    attempt 1, `<id>.<n>` attempt n)."""
    parts = str(row.get("path")).split("/")
    suffix = parts[3].partition(".")[2] if len(parts) > 3 else ""
    return int(suffix) if suffix.isdigit() else 1


def compare(store, inventories):
    """The archive against inventories that do not come from it: what they list and it lacks.

    A line is either a logical file (`path`, `sha256`) of an inventory kept elsewhere, or a GitHub artifact (`id`,
    `name`, `digest`, `workflow_run`), as `gh api --paginate repos/O/R/actions/artifacts --jq '.artifacts[]'` prints
    it. A run or continuity artifact the archive does not hold as a zip counts as held when the archive has that run's
    own files. A re-run shares its run id and GitHub's listing does not say which attempt made an artifact, so one
    attempt's files answer for one artifact of that kind only, and never for one listed after more earlier ones than
    the attempt has predecessors. When artifacts are left over, all the run's unmatched ones are named as unproven."""
    by_path, by_artifact, pushed, runs = {}, {}, {}, {}
    for _, _, row in rows(store):
        intact = object_path(store, row["sha256"]).is_file()
        if not intact:
            continue
        by_path[row["path"]] = row["sha256"]
        if row.get("artifact_id"):
            by_artifact[str(row["artifact_id"])] = row["sha256"]
        if row.get("kind") in HELD_AS.values():
            pushed.setdefault((row["kind"], str(row.get("run_id"))), set()).add(_attempt(row))
    listed, held, as_files, ignored, problems = 0, 0, 0, 0, []
    for inventory in inventories:
        for line in Path(inventory).read_text().splitlines():
            if not line.strip():
                continue
            entry = json.loads(line)
            if "path" in entry:
                listed += 1
                name, expected, actual = entry["path"], entry.get("sha256"), by_path.get(entry["path"])
            elif artifact_kind(str(entry.get("name"))) != "other":
                listed += 1
                name = f"{entry['name']} (artifact {entry['id']})"
                expected = str(entry.get("digest") or "").removeprefix("sha256:") or None
                actual = by_artifact.get(str(entry["id"]))
                kind = HELD_AS.get(artifact_kind(entry["name"]))
                if kind:
                    group = (kind, str((entry.get("workflow_run") or {}).get("id")))
                    runs.setdefault(group, {})[int(entry["id"])] = None if actual else name
                    if actual is None and group in pushed:
                        continue   # judged below, with every artifact of that run
            else:
                ignored += 1
                continue
            if actual is None:
                problems.append(f"{name}: not in the archive")
            elif expected and expected != actual:
                problems.append(f"{name}: the archive holds other bytes")
            else:
                held += 1
    for group, artifacts in runs.items():
        attempts = sorted(pushed.get(group, ()))
        unmatched = [(rank, artifacts[i]) for rank, i in enumerate(sorted(artifacts), 1) if artifacts[i]]
        if not attempts or not unmatched:
            continue
        free = list(attempts)
        for rank, _ in unmatched:
            fit = next((a for a in free if a >= rank), None)
            if fit is None:
                problems += [f"{name}: not proven held; the archive has the files of attempt "
                             f"{', '.join(map(str, attempts))} of run {group[1]} only" for _, name in unmatched]
                break
            free.remove(fit)
        else:
            as_files += len(unmatched)
    return dict(ok=listed > 0 and not problems, listed=listed, held=held, held_as_run_files=as_files, ignored=ignored,
                problems=problems)


def artifact_listing(repository, gh_json=None, pages=MAX_LISTING_PAGES, seconds=None, clock=time.monotonic):
    """Every artifact GitHub lists for `repository`, whole or not at all: a list that moved while it was read, or one
    longer than `pages` pages or `seconds`, is an error, never a shorter list."""
    if not REPOSITORY.match(repository or ""):
        raise SystemExit("custody: source repository must be OWNER/NAME")
    gh_json, found, totals, started = gh_json or (lambda request: gh_api(request, timeout=15)), [], set(), clock()
    for page in range(1, pages + 1):
        if seconds is not None and clock() - started > seconds:
            raise SystemExit("custody: the artifact list took too long")
        listing = gh_json([f"repos/{repository}/actions/artifacts?per_page=100&page={page}"])
        if not isinstance(listing, dict) or not isinstance(listing.get("artifacts"), list):
            raise SystemExit("custody: artifact listing malformed")
        totals.add(listing.get("total_count"))
        found += listing["artifacts"]
        if len(listing["artifacts"]) < 100:
            if len(totals) != 1:
                raise SystemExit("custody: the artifact list changed while it was read; ask again")
            return found
    raise SystemExit(f"custody: the artifact list is longer than {pages} pages")


def custody(archive_rows, listing, now, grace=CUSTODY_GRACE):
    """What GitHub still holds and the archive does not. `listing` is GitHub's own list, `archive_rows` the manifest
    rows.

    Counted: unexpired artifacts of the kinds the sweep takes, from this repository's own `main` runs. Held: the archive
    has the artifact itself, or the run's own files (`HELD_AS`). One that is not held is `waiting` for `grace` (a day
    has eight or more pushes, each of which takes what is left) and then `overdue`, also when the sweep gave it up:
    `names` has the first ones to be deleted, `first_expiry` the day GitHub deletes the first."""
    known = {str(row.get("artifact_id")) for row in archive_rows if row.get("artifact_id")}
    pushed = {(row.get("kind"), str(row.get("run_id"))) for row in archive_rows if row.get("kind") in HELD_AS.values()}
    listed, held, waiting, overdue = 0, 0, 0, []
    for entry in listing:
        run = entry.get("workflow_run") if isinstance(entry, dict) else None
        if (not isinstance(run, dict) or entry.get("expired") or run.get("head_branch") != "main"
                or run.get("repository_id") != run.get("head_repository_id")):
            continue
        name, kind = str(entry.get("name")), artifact_kind(str(entry.get("name")))
        if kind not in SWEEP_KINDS:
            continue
        listed += 1
        if str(entry.get("id")) in known or (HELD_AS.get(kind), str(run.get("id"))) in pushed:
            held += 1
        elif now - _moment(entry.get("created_at")) <= grace:
            waiting += 1
        else:
            overdue.append((str(entry.get("expires_at"))[:10], f"{name} (artifact {entry.get('id')})"))
    overdue.sort()
    return dict(listed=listed, held=held, waiting=waiting, overdue=len(overdue),
                first_expiry=overdue[0][0] if overdue else None, names=[name for _, name in overdue[:5]])


def _moment(value):
    """A time from GitHub's list; an unreadable one is long ago, so that it is reported and not excused."""
    try:
        return datetime.strptime(str(value), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return datetime(1970, 1, 1, tzinfo=timezone.utc)


def restore(store, out, prefix=""):
    """Materialise every logical path (under `prefix`) from its object into an empty `out`, re-checking each sha256."""
    out = Path(out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} is not empty")
    restored, problems = 0, []
    seen = {}
    for _, _, row in rows(store):
        if not row["path"].startswith(prefix) or seen.get(row["path"]) == row["sha256"]:
            continue
        seen[row["path"]] = row["sha256"]
        source = object_path(store, row["sha256"])
        target = (out / row["path"]).resolve()
        if out.resolve() not in target.parents:
            problems.append(f"{row['path']}: escapes the restore directory")
            continue
        try:
            data = source.read_bytes()
        except OSError:
            problems.append(f"{row['path']}: object missing")
            continue
        if sha256_bytes(data) != row["sha256"]:
            problems.append(f"{row['path']}: object bytes do not match the manifest sha256")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        restored += 1
    return dict(ok=not problems, restored=restored, problems=problems)


# --- status: the operator's cheap check ---------------------------------------------------------------

def _number(value):
    text = str(value or "").split(".")[0]
    return int(text) if text.isdigit() else -1


def status(store, recent=60):
    """`last archived run` against `last published run`, from the store's manifests and its own receipts.

    A workflow run is archived when the store holds its run folder (`run-file` rows) or its run artifact (`run`
    rows). Each of the newest `recent` archived receipts that claims a published page or an advanced continuity names
    a run that must be archived; any that is not is listed, and `ok` is False. A re-run's receipt needs the files of
    its own attempt (or a run artifact, which does not say its attempt). The newest run's own receipt arrives
    with the next run's push, so compare `last_archived_run` with GitHub's newest successful run for the last hour."""
    store = Path(store)
    kinds, archived, receipts, attempts = {}, {}, {}, {}
    for _, _, row in rows(store):
        kinds[row.get("kind")] = kinds.get(row.get("kind"), 0) + 1
        run = str(row.get("run_id") or "")
        if row.get("kind") in ("run", "run-file") and _number(run) >= 0:
            archived.setdefault(run.split(".")[0], dict(run_id=run.split(".")[0], session=row.get("session"),
                                                        checkpoint=row.get("checkpoint")))
            # A run artifact (a zip) does not say its attempt, so it answers for any.
            attempts.setdefault(run.split(".")[0], set()).add(str(_attempt(row)) if row["kind"] == "run-file" else None)
        elif row.get("kind") == "receipt" and _number(run) >= 0:
            receipts[(_number(run), _number(row.get("artifact_id")), row["path"])] = row
    newest = sorted(receipts)[-recent:] if recent else sorted(receipts)
    unreadable, published, missing = 0, [], []
    for key in newest:
        row = receipts[key]
        run = str(row["run_id"])
        try:
            _, receipt = _zip_json(object_path(store, row["sha256"]).read_bytes(), ".json")
        except (OSError, zipfile.BadZipFile, ValueError):
            receipt = None
        if not isinstance(receipt, dict):
            unreadable += 1
            continue
        entry = dict(run_id=run, session=receipt.get("session_date") or row.get("session"),
                     checkpoint=receipt.get("checkpoint") or row.get("checkpoint"), outcome=receipt.get("outcome"))
        if receipt.get("published") is True or receipt.get("outcome") in PAGE_OUTCOMES:
            published.append(entry)
        elif receipt.get("continuity") != "advanced":
            continue
        claimed = str(receipt.get("run_attempt") or "")
        if run not in archived or (claimed and not {claimed, None} & attempts[run]):
            missing.append(dict(entry, run_attempt=claimed) if claimed not in ("", "1") else entry)
    last = max(archived, key=_number) if archived else None
    return dict(ok=not missing, kinds=dict(sorted(kinds.items(), key=str)), archived_runs=len(archived),
                last_archived_run=archived.get(last), last_archived_receipt=(
                    dict(run_id=str(receipts[newest[-1]]["run_id"]), session=receipts[newest[-1]].get("session"),
                         checkpoint=receipts[newest[-1]].get("checkpoint")) if newest else None),
                last_published_run=published[-1] if published else None, receipts_checked=len(newest),
                receipts_unreadable=unreadable, published_or_accepted_without_run=missing)


# --- push ------------------------------------------------------------------------------------------

def remote_origin(remote):
    """scheme://host[:port] of an http(s) remote, or None for a local path. A URL carrying credentials is refused."""
    parts = urllib.parse.urlsplit(str(remote))
    if parts.scheme not in ("http", "https"):
        return None
    if "@" in parts.netloc or parts.username or parts.password:
        raise SystemExit("refusing to push: the remote URL must not carry credentials")
    return f"{parts.scheme}://{parts.netloc}"


def git_env(remote=None, token=None):
    """The whole environment of every git child. System and user git configuration are switched off, no credential
    helper or prompt can run, and the token (when there is one) exists only here, as an http.<origin>.extraheader
    supplied through GIT_CONFIG_COUNT/KEY/VALUE: never in argv, in a URL or in a config file."""
    env = dict(child_env(), **GIT_ENV, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    settings = [("credential.helper", ""), ("core.askPass", ""), ("gc.auto", "0"), ("maintenance.auto", "false")]
    origin = remote_origin(remote) if remote is not None else None
    if token:
        if origin is None:
            raise SystemExit("refusing to push: a token is only sent to an http(s) remote")
        host = urllib.parse.urlsplit(origin).hostname
        if not origin.startswith("https://") and host not in ("127.0.0.1", "localhost", "::1"):
            raise SystemExit("refusing to push: a token is only sent over https")
        basic = base64.b64encode(f"x-access-token:{token}".encode()).decode()
        settings.append((f"http.{origin}/.extraheader", f"AUTHORIZATION: basic {basic}"))
    env["GIT_CONFIG_COUNT"] = str(len(settings))
    for index, (key, value) in enumerate(settings):
        env[f"GIT_CONFIG_KEY_{index}"] = key
        env[f"GIT_CONFIG_VALUE_{index}"] = value
    return env


def scrub(text, token=None):
    """`text` without the token in either form git or this tool ever holds it."""
    text = str(text)
    if token:
        for secret in (token, base64.b64encode(f"x-access-token:{token}".encode()).decode()):
            text = text.replace(secret, "***")
    return text


def git(*args, cwd=None, check=True, env=None):
    try:
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, timeout=TIMEOUTS["git"],
                                env=env if env is not None else git_env())
    except subprocess.TimeoutExpired:
        raise SystemExit(f"git {args[0]} timed out") from None
    if check and result.returncode != 0:
        # git's own output is never echoed: it can name the remote.
        raise SystemExit(f"git {args[0]} failed ({result.returncode})")
    return result


def tree_objects(clone, env=None):
    """sha256 names of the objects the clone's HEAD tree holds (tree data only: no blob is fetched)."""
    listing = git("ls-tree", "-r", "--name-only", "HEAD", "--", "objects", cwd=clone, env=env).stdout
    return {line.rsplit("/", 1)[-1] for line in listing.splitlines() if line}


def copy_new(store, clone, present=()):
    """Copy objects and manifest shards the clone lacks. An existing manifest shard is extended by its new lines only;
    an object the remote already holds (`present`, or a file in the clone) is never rewritten. Each copied object is
    re-hashed where it lands."""
    store, clone = Path(store), Path(clone)
    init(clone)
    copied = 0
    for path in sorted((store / "objects").glob("*/*")):
        target = clone / path.relative_to(store)
        if path.name in present or target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)
        if sha256_file(target) != path.name:
            raise SystemExit(f"refusing to push: object {path.name} does not match its name")
        copied += 1
    for shard in sorted((store / "manifests").glob("*.jsonl")):
        target = clone / "manifests" / shard.name
        have = set(target.read_text().splitlines()) if target.exists() else set()
        lines = [line for line in shard.read_text().splitlines() if line and line not in have]
        if lines:
            with open(target, "a", encoding="utf-8") as handle:
                handle.write("".join(line + "\n" for line in lines))
    return copied


def staged_is_append_only(clone, env=None):
    """Whether the staged commit only adds files, or extends a manifest shard. Anything else is never pushed."""
    listing = git("diff", "--cached", "--name-status", "--no-renames", cwd=clone, env=env).stdout
    for line in listing.splitlines():
        state, _, name = line.partition("\t")
        if state != "A" and not (state == "M" and name.startswith("manifests/")):
            return False
    return True


def push(store, remote, workdir, message, attempts=3, token=None, before_copy=None, backoff=5, seeded=False):
    """Shallow, blob-less, sparse clone; add what the remote lacks; verify; commit; push (see the module docstring).

    `before_copy(clone_rows)` runs after the clone with the remote's manifest rows, and may add to `store` (the
    workflow's sweep). The local store is verified in full; the clone is verified with the remote's own objects taken
    as present. The clone is removed whatever happens.

    With `seeded` (the workflow step) a remote without a commit is refused: the archive was seeded before the push was
    switched on, so an empty one was emptied or replaced, and starting a new archive there would hide the loss."""
    workdir = Path(workdir).resolve()
    env = git_env(remote, token)
    if workdir.exists():
        shutil.rmtree(workdir)
    workdir.parent.mkdir(parents=True, exist_ok=True)
    try:
        # cwd is outside every repository, so no other checkout's configuration (or credential) applies.
        git("clone", "--quiet", "--depth=1", "--no-tags", "--filter=blob:none", "--sparse", str(remote),
            str(workdir), cwd=workdir.parent, env=env)
        empty = git("rev-parse", "--verify", "--quiet", "HEAD", cwd=workdir, check=False, env=env).returncode != 0
        if empty and seeded:
            raise SystemExit("refusing to push: the archive repository has no commit on its default branch; it was "
                             "never seeded, or its history was deleted. Do not re-seed it before looking at the "
                             "second copy")
        if empty:
            git("symbolic-ref", "HEAD", "refs/heads/main", cwd=workdir, env=env)
        else:
            git("sparse-checkout", "set", "manifests", cwd=workdir, env=env)
            if not (workdir / "ARCHIVE-STORE.json").is_file():
                raise SystemExit("refusing to push: the remote is not an archive store")
        if before_copy is not None:
            before_copy([row for _, _, row in rows(workdir)])
        local = verify(store)
        if not local["ok"]:
            raise SystemExit("refusing to push: " + "; ".join(local["problems"][:5]))
        present = set() if empty else tree_objects(workdir, env)
        copied = copy_new(store, workdir, present)
        report = verify(workdir, present)
        if not report["ok"]:
            raise SystemExit("refusing to push: " + "; ".join(report["problems"][:5]))
        # Only what is in the working tree: objects the remote holds are not checked out and are left alone.
        git("add", "--sparse", "--", *[name for name in ("ARCHIVE-STORE.json", "manifests", "objects")
                                       if (workdir / name).exists()], cwd=workdir, env=env)
        if git("diff", "--cached", "--quiet", cwd=workdir, check=False, env=env).returncode == 0:
            return dict(pushed=False, reason="nothing new", objects_copied=copied, verify=report)
        if not staged_is_append_only(workdir, env):
            raise SystemExit("refusing to push: the commit would delete or rewrite an archived file")
        git("commit", "--quiet", "-m", message, cwd=workdir, env=env)
        branch = git("rev-parse", "--abbrev-ref", "HEAD", cwd=workdir, env=env).stdout.strip()
        for attempt in range(1, attempts + 1):
            if git("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=workdir, check=False,
                   env=env).returncode == 0:
                head = git("rev-parse", "HEAD", cwd=workdir, env=env).stdout.strip()
                return dict(pushed=True, commit=head, branch=branch, objects_copied=copied, verify=report,
                            push_attempts=attempt)
            if attempt < attempts:
                # Another run pushed first. Batches only add files, so replaying this one commit on the new tip is
                # conflict-free; never forced. A remote that still has no branch is simply tried again.
                time.sleep(backoff * attempt)
                if git("fetch", "--quiet", "--depth=1", "--no-tags", "origin",
                       f"+refs/heads/{branch}:refs/remotes/origin/{branch}", cwd=workdir, check=False,
                       env=env).returncode == 0:
                    root = git("rev-parse", "--verify", "--quiet", "HEAD~1", cwd=workdir, check=False,
                               env=env).returncode != 0
                    git("rebase", "--quiet", "--onto", f"origin/{branch}", *(["--root"] if root else ["HEAD~1"]),
                        cwd=workdir, env=env)
                    report = verify(workdir, tree_objects(workdir, env))
                    if not report["ok"]:
                        raise SystemExit("refusing to push: " + "; ".join(report["problems"][:5]))
        raise SystemExit("push refused after retries; the 30-day artifacts are unchanged")
    finally:
        shutil.rmtree(workdir, ignore_errors=True)


def token_end(header, now):
    """What may be said in public of the day a token ends: that day when it is near, else `later`; `none` when GitHub
    named no end, `unread` when it named one in a form this does not know."""
    if not header:
        return "none"
    try:
        day = datetime.strptime(str(header)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return "unread"
    return "later" if day - now > timedelta(days=CREDENTIAL_NEAR_DAYS) else day.date().isoformat()


def repository_is_private(repository, token, timeout=20, note=None, now=None):
    """Whether GitHub reports `repository` as private to this token. Anything else (public, not found, a redirect,
    no answer) is False: evidence is never pushed to a repository that cannot be confirmed private. `note`, a dict,
    gains `expires` from the same answer (`token_end`)."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    request = urllib.request.Request(
        f"https://api.github.com/repos/{repository}",
        headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                 "User-Agent": "market-brief-archive"})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=timeout) as response:
            if note is not None:
                note["expires"] = token_end(response.headers.get(EXPIRY_HEADER), now or datetime.now(timezone.utc))
            return json.loads(response.read()).get("private") is True
    except (OSError, ValueError, AttributeError):
        return False


def announce_failure(reason):
    """Same line shape as the Brief's operational alarms, so one grep finds them all; a warning, never an error:
    the run it belongs to is not failed by the archive."""
    action = (f"{reason}. This run's page is unaffected and its 30-day artifacts are unchanged; reconcile the "
              "private archive from them (docs/run-archive-v2.md).")
    print(f"ALARM / archive-push / {action}", flush=True)
    if os.environ.get("GITHUB_ACTIONS") == "true":
        print(f"::warning title=Market Brief archive push failed::{action}", flush=True)


def archive_run(runs, scratch, bundle=None, remote=None, source_repository=None, environment=None, sweep=True,
                private_check=repository_is_private, gh_json=None, gh_bytes=None, now=None):
    """The workflow step: this run's folder and bundle (when eligible), its paid-attempt record, and the receipts and
    attempt records of earlier runs the archive lacks, in one verified push. Never raises: the result's `state` is
    `archived` (this run is in the archive), `not_eligible` (nothing of this run had to be; the sweep still ran),
    `sweep_incomplete` (this run's part is pushed; earlier receipts or attempt records are not, and the sweep is still
    retrying them) or `failed`; the last two carry `error` and are the step's failure. Artifacts the sweep gave up on
    (quarantined) and artifacts it accepted without a digest are in `sweep`, not in `state`. Reads MB_ARCHIVE_REPO
    and MB_ARCHIVE_TOKEN unless `remote` is given (a local drill). With MB_ARCHIVE_WATCH `on`, `token` says when the
    archive token ends (`token_end`), and the push at the close adds `custody`: GitHub's whole list against the archive
    as this push left it."""
    environment = os.environ if environment is None else environment
    token = None if remote else (environment.get("MB_ARCHIVE_TOKEN") or None)
    scratch = Path(scratch)
    watching = environment.get("MB_ARCHIVE_WATCH") == "on"
    result, seen = dict(state="failed"), []
    try:
        run_id, attempt = environment.get("GITHUB_RUN_ID"), environment.get("GITHUB_RUN_ATTEMPT")
        if not remote:
            repository = environment.get("MB_ARCHIVE_REPO") or ""
            if not repository or not token:
                raise SystemExit("not configured: MB_ARCHIVE_REPO or MB_ARCHIVE_TOKEN is missing")
            if not REPOSITORY.match(repository):
                raise SystemExit("not configured: MB_ARCHIVE_REPO must be OWNER/NAME")
            if repository.lower() == (environment.get("GITHUB_REPOSITORY") or "").lower():
                raise SystemExit("refusing to push: the archive repository is the Brief repository itself")
            note = {}
            private = private_check(repository, token, **({"note": note} if watching else {}))
            if note:
                result["token"] = note["expires"]
            if not private:
                raise SystemExit("refusing to push: the archive repository could not be confirmed private (first check "
                                 "whether the token has expired or been revoked)")
            remote = f"https://github.com/{repository}.git"
        if scratch.exists():
            shutil.rmtree(scratch)
        store, batch = scratch / "store", f"run-{run_id or 'local'}-{attempt or 1}"
        result["run"] = ingest_run(store, batch, runs, bundle, run_id, attempt, require_eligible=True,
                                   keep_all=environment.get("MB_RUN_CUSTODY") == "on")

        def donors(session):
            """Evidence of other runs: those of the same session, then one of each of the nearest others."""
            mine, others = [], {}
            for row in [*(row for _, _, row in rows(store)), *seen]:
                if row.get("kind") == "run-file" and row["path"].endswith("/evidence.json") and row.get("session"):
                    if row["session"] == session:
                        mine.append(row)
                    else:
                        others.setdefault(row["session"], row)
            near = sorted(others, key=lambda day: abs((date.fromisoformat(day) - date.fromisoformat(session)).days))
            for row in [*mine, *(others[day] for day in near[:DONORS])]:
                kept = object_path(store, row["sha256"])
                data = kept.read_bytes() if kept.is_file() else git(
                    "cat-file", "blob", f"HEAD:{object_path('.', row['sha256']).as_posix()}", cwd=scratch / "clone",
                    env=git_env(remote, token)).stdout.encode()
                if sha256_bytes(data) == row["sha256"]:
                    yield json.loads(data)

        def swept(clone_rows):
            seen.extend(clone_rows)
            if not sweep or not source_repository:
                return
            known = held_ids(clone_rows)
            try:
                result["sweep"] = sweep_artifacts(store, batch, source_repository, known, gh_json, gh_bytes,
                                                  history=clone_rows, donors=donors)
            except SystemExit as exc:  # the run's own files are still pushed
                result["sweep"] = dict(error=str(exc))

        checkpoint = environment.get("CHECKPOINT") or "run"
        result["push"] = push(store, remote, scratch / "clone", f"Archive {checkpoint} {run_id or 'local'}",
                              token=token, before_copy=swept, seeded=True)
        result["push"].pop("verify", None)
        result["state"] = "archived" if result["run"]["eligible"] else "not_eligible"
        if watching and checkpoint == "CLOSE_1M" and source_repository:
            try:
                result["custody"] = custody([*seen, *(row for _, _, row in rows(store))],
                                            artifact_listing(source_repository, gh_json, seconds=40),
                                            now or datetime.now(timezone.utc))
            except SystemExit as exc:  # the push stands; tomorrow's close asks again
                result["custody"] = dict(error=str(exc))
        swept_result = result.get("sweep") or {}
        # A failure still being retried is a failed sweep; one given up on (quarantined) is reported on its own.
        if swept_result.get("error") or swept_result.get("unresolved"):
            result.update(state="sweep_incomplete", error="this run's own files are pushed, but the sweep of earlier "
                          "receipts and attempt records is incomplete"
                          + ("; the artifact listing did not reach the archive's coverage watermark within its page "
                             "cap and time budget" if swept_result.get("coverage_gap") else "")
                          + (f"; {len(swept_result['unrestored'])} earlier run(s) are only in their public copy, "
                             "without the vendor's bars" if swept_result.get("unrestored") else ""))
    except SystemExit as exc:
        result["error"] = scrub(exc, token)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result["error"] = type(exc).__name__  # contents never enter the log
    finally:
        shutil.rmtree(scratch, ignore_errors=True)
    return result


def announce_sweep(sweep):
    """What the sweep gave up on or accepted without checking, as warnings (never errors: the run is not failed by the
    archive, and a quarantined artifact is not a failed push). Silent when there is nothing to say."""
    lost = set(sweep.get("expired") or [])
    newly = [name for name in sweep.get("newly_quarantined") or [] if name not in lost]
    kept = [name for name in sweep.get("quarantined") or [] if name not in lost]
    if lost:
        action = (f"{len(lost)} earlier artifact{'s' if len(lost) != 1 else ''} the sweep owed expired on GitHub "
                  f"before the archive held {'them' if len(lost) != 1 else 'it'} ({', '.join(sorted(lost)[:5])}"
                  f"{' and others' if len(lost) > 5 else ''}); recorded as quarantined. GitHub no longer has "
                  f"{'them' if len(lost) != 1 else 'it'}: reconcile from another copy if one exists")
        print(f"NOTICE / archive-push / {action}", flush=True)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=Market Brief archive sweep lost an expired artifact::{action}", flush=True)
    if kept:
        action = (f"the sweep gave up on {len(kept)} earlier artifact{'s' if len(kept) != 1 else ''} after "
                  f"{QUARANTINE_AFTER} failed attempts ({', '.join(kept[:5])}"
                  f"{' and others' if len(kept) > 5 else ''}); "
                  + ("newly quarantined this run: " + ", ".join(newly) + "; " if newly else "")
                  + "reconcile them by hand from the 30-day artifacts while they exist (docs/run-archive-v2.md)")
        print(f"NOTICE / archive-push / {action}", flush=True)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=Market Brief archive sweep quarantined an artifact::{action}", flush=True)
    large = sweep.get("oversize") or []
    if large:
        action = (f"the sweep skipped {len(large)} artifact{'s' if len(large) != 1 else ''} over its size limit "
                  f"({', '.join(large)}); take {'them' if len(large) != 1 else 'it'} by hand from the 30-day artifacts "
                  "while they exist (docs/run-archive-v2.md)")
        print(f"NOTICE / archive-push / {action}", flush=True)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=Market Brief archive sweep skipped an oversize artifact::{action}", flush=True)
    if sweep.get("unverified"):
        print(f"NOTICE / archive-push / {len(sweep['unverified'])} swept artifact"
              f"{'s' if len(sweep['unverified']) != 1 else ''} accepted without a digest check (GitHub listed none)",
              flush=True)


def write_result_record(runs, result, environment=None):
    """Leave `<runs>/archive-push-result.json` for the receipt step: the sweep's quarantine and unverified counts,
    tied to this workflow run and attempt. Best effort and silent: the receipt simply carries no `sweep` without it."""
    environment = os.environ if environment is None else environment
    sweep = result.get("sweep") or {}
    record = dict(schema=SWEEP_RESULT_SCHEMA, run_id=environment.get("GITHUB_RUN_ID"),
                  run_attempt=environment.get("GITHUB_RUN_ATTEMPT"), state=result.get("state"),
                  quarantined=len(sweep.get("quarantined") or []), unverified=len(sweep.get("unverified") or []),
                  quarantined_artifacts=list(sweep.get("quarantined") or [])[:10],
                  **({"token": result["token"]} if result.get("token") else {}),
                  **({"custody": result["custody"]} if result.get("custody") else {}))
    try:
        Path(runs).mkdir(parents=True, exist_ok=True)
        (Path(runs) / SWEEP_RESULT_FILE).write_text(json.dumps(record, indent=1, sort_keys=True) + "\n")
    except OSError:
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    a = sub.add_parser("ingest-artifacts")
    a.add_argument("--store", required=True)
    a.add_argument("--batch", required=True)
    a.add_argument("--origin", required=True)
    a.add_argument("--source-manifest", action="append", default=[])
    a.add_argument("sources", nargs="+")
    r = sub.add_parser("ingest-run")
    r.add_argument("--store", required=True)
    r.add_argument("--batch", required=True)
    r.add_argument("--runs", required=True)
    r.add_argument("--bundle")
    r.add_argument("--github-run-id")
    r.add_argument("--github-run-attempt")
    r.add_argument("--require-eligible", action="store_true")
    v = sub.add_parser("verify")
    v.add_argument("--store", required=True)
    v.add_argument("--history", action="store_true", help="also refuse a clone whose history removed or rewrote a row")
    c = sub.add_parser("compare")
    c.add_argument("--store", required=True)
    c.add_argument("--inventory", action="append", required=True)
    k = sub.add_parser("custody", help="what GitHub still holds and the archive does not")
    k.add_argument("--store", required=True)
    k.add_argument("--source-repository", help="read GitHub's list now (gh, read-only)")
    k.add_argument("--inventory", help="or a saved list, one artifact a line")
    s = sub.add_parser("restore")
    s.add_argument("--store", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--prefix", default="")
    t = sub.add_parser("status")
    t.add_argument("--store", required=True)
    t.add_argument("--recent", type=int, default=60)
    p = sub.add_parser("push")
    p.add_argument("--store", required=True)
    p.add_argument("--remote", required=True)
    p.add_argument("--workdir", required=True)
    p.add_argument("--message", default="Archive Market Brief runs")
    p.add_argument("--token-env", help="name of the environment variable holding the token (never the token)")
    p.add_argument("--git-timeout", type=int, default=TIMEOUTS["git"], help="seconds per git command")
    w = sub.add_parser("archive-run")
    w.add_argument("--runs", required=True)
    w.add_argument("--scratch", required=True)
    w.add_argument("--bundle")
    w.add_argument("--source-repository")
    w.add_argument("--remote", help="a local remote for a drill; without it MB_ARCHIVE_REPO/_TOKEN are used")
    w.add_argument("--no-sweep", action="store_true")
    o = sub.add_parser("public-copy", help="what the public artifact of a run may hold")
    o.add_argument("--runs", required=True)
    o.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    token = None
    if args.command == "ingest-artifacts":
        result = ingest_artifacts(args.store, args.batch, args.origin, args.sources, args.source_manifest)
        ok = not result["digest_mismatches"] and not result.get("public_copies_left_out")
    elif args.command == "ingest-run":
        result = ingest_run(args.store, args.batch, args.runs, args.bundle, args.github_run_id,
                            args.github_run_attempt, args.require_eligible)
        ok = True
    elif args.command == "verify":
        result = verify(args.store)
        if args.history:
            result["problems"] += history_problems(args.store)
            result["ok"] = not result["problems"]
        ok = result["ok"]
    elif args.command == "compare":
        result = compare(args.store, args.inventory)
        ok = result["ok"]
    elif args.command == "custody":
        if bool(args.source_repository) == bool(args.inventory):
            parser.error("custody needs --source-repository or --inventory")
        listing = artifact_listing(args.source_repository) if args.source_repository else [
            json.loads(line) for line in Path(args.inventory).read_text().splitlines() if line.strip()]
        result = custody([row for _, _, row in rows(args.store)], listing, datetime.now(timezone.utc))
        ok = result["listed"] > 0 and not result["overdue"]
    elif args.command == "restore":
        result = restore(args.store, args.out, args.prefix)
        ok = result["ok"]
    elif args.command == "status":
        result = status(args.store, args.recent)
        ok = result["ok"]
    elif args.command == "push":
        token = os.environ.get(args.token_env) if args.token_env else None
        if args.token_env and not token:
            raise SystemExit(f"{args.token_env} is not set")
        TIMEOUTS["git"] = args.git_timeout
        result = push(args.store, args.remote, args.workdir, args.message, token=token)
        ok = True
    elif args.command == "public-copy":
        result = public_copy(args.runs, args.out, os.environ.get("GITHUB_RUN_ATTEMPT"))
        ok = True
        if result["withheld"] and os.environ.get("ARCHIVE_IS_ON") != "true":
            announce_failure("the public copy leaves out prices and the private archive is switched off: the full "
                             "evidence of this run is kept nowhere")
    else:
        token = os.environ.get("MB_ARCHIVE_TOKEN")
        result = archive_run(args.runs, args.scratch, args.bundle, args.remote, args.source_repository,
                             sweep=not args.no_sweep)
        ok = result["state"] in ("archived", "not_eligible")
        if not ok:
            announce_failure(result.get("error") or "the archive push failed")
        announce_sweep(result.get("sweep") or {})
        write_result_record(args.runs, result)
        output = os.environ.get("GITHUB_OUTPUT")
        if output:
            with open(output, "a", encoding="utf-8") as handle:
                handle.write(f"result={result['state']}\n")
    print(scrub(json.dumps(result, indent=1, sort_keys=True), token))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
