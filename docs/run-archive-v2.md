# Run archive v2 and the durable archive store

MI-CONVERGENCE-03 WP1 (decisions D3 and D4), hardened in MI-ARCHIVE-PRODUCTION-01. Status: the archive store and its
scheduled push are prepared and **off**. Nothing here creates a repository, a token, a secret or a variable; the owner
does that, in the order of the activation checklist below.

## Run archive v2 (`mb-run-archive/2`)

A separate change (MI-CONVERGENCE-03 WP1 `run_archive.py`). The archive store below does not depend on it: it stores
whatever members a run folder holds, so v1 and v2 run archives are both archived and restored byte for byte. This
section describes v2 for readers of the store; it is in force only on a tree that contains that change.

Each run folder (`runs/<session>/<mode>-<checkpoint>-<hhmmss>-<hash>/`, uploaded as the 30-day
`market-brief-run-<CHECKPOINT>-<run_id>` artifact) gains two members and two metadata keys. Everything else is
unchanged: `evidence.json`, `analyst_context.json`, `narrative.json`, the page, and their hashes are byte-for-byte
what v1 wrote. The additions are on by default; run archives are not served.

| Member / key | Content | Written when |
|---|---|---|
| `interpretation_record.json` | The interpretation record the edition carries: the same object production stores in the continuity bundle (`bundle.interpretation`) and `continuity.admit_interpretation` accepts, serialised like every other run file. A synthesis run writes the record it produced; a refresh, close or degraded run writes the record it carried (its `content_hash` equals `metadata.interpretation.content_hash`). | Only for an accepted run (`validation` `PASS` or `DEGRADED`) that has a record. A data-only page, a rejected run and a close without an interpretation write none. |
| `glance.json` (`mb-glance/1`) | The Global Equity Proxies line as data: `status` (`ok`, `unavailable`, `not_collected`), `shown` (the page carries the block), `unit` (`%`), `measure`, `price_basis`, `as_of` (latest `observed_at` shown), `target_time`, `observations` (code, label, `change_pct`, unit, `observed_at`, `reason` per fund), `record` (the `glance.resolve` output verbatim) and `view` (the exact `glance.view` the template received). | Every run that reaches the end of the pipeline. |
| `metadata.archive_schema` | `"mb-run-archive/2"` | Set only after both members are written. |
| `metadata.archive_members` | Sorted list of the v2 members this run wrote. | With `archive_schema`. |
| `metadata.archive_error` | Why the members could not be written; the archive then stays v1. | Only on failure. Writing the archive never fails a run. A failure is also logged, recorded in the receipt and reported by the audit (next section). |

An archive without `archive_schema` is v1: every retained production run up to this change. Readers use
`market_brief.run_archive.read(folder)`, which returns `(schema, record or None, glance or None)`.

### A failed v2 write is visible (and still never fails the run)

`run_archive.complete` leaves the run folder a v1 archive when it cannot write the v2 members, and records why in
`metadata.archive_error`. Since MI-CONVERGENCE-05 WP1 that is also visible where operators look, without changing the
page, publication, evidence, continuity or the run's result:

1. **In the run's log**: one `ALARM / archive-write / ...` line and, on Actions, a `::warning` annotation (never
   `::error`). The text is one bounded line.
2. **In the run's receipt**: `archive_write: {version, state, error}` (see "The receipt's archive records"), present
   only on failure.
3. **In the daily receipt audit**: a report-only `ARCHIVE WRITE / <session> / ...` line naming the checkpoints. It never
   changes the exit code or a headline. Reason: the v2 write is always on once merged, falls back to exactly today's
   v1 archive and loses nothing (the 30-day artifact is complete), so a failure is not a reader or evidence failure;
   exit 6 is owned by the archive push, which is off by default and whose failure does mean files are missing.

When glance is unavailable (`glance.resolve` ended with an exception) each observation in `glance.json` carries the
record's own `reason` (the exception name) instead of "not collected" (MI-CONVERGENCE-03 B-13). A run with no glance at
all (no credentials, an experiment) is unchanged: `status` `not_collected`, no observations.

What this buys:

- A refresh edition replays from its own archive: no continuity artifact is needed to admit its interpretation,
  and the strict check is unchanged (D4).
- The page replays byte for byte, HTML included: rendering with `glance.json` `view` reproduces `brief.html`
  (tested). v1 archives match only after the glance line is removed.

The glance stays out of `evidence.json` and `analyst_context.json`, so `evidence_hash`, `context_hash` and what
the analyst sees are unchanged.

## Durable archive store (`mb-archive-store/1`)

`scripts/archive_store/archive_store.py` (standard library only). A store is a plain directory, and the same
directory committed to a private git repository:

```
ARCHIVE-STORE.json            {"format": "mb-archive-store/1"}
objects/<sha[:2]>/<sha256>    content-addressed bytes
manifests/<batch>.jsonl       path, kind, session, checkpoint, run_id, brief_run, size, sha256, origin
                              (+ github_digest, artifact_id, created, artifact for GitHub artifact zips)
```

Batches only add files, so two pushes never edit the same file and a replay on a moved tip never conflicts. A logical
path recorded twice must name the same bytes.

| Command | Does |
|---|---|
| `ingest-artifacts --store S --batch B --origin O [--source-manifest M] ZIPS_OR_DIRS` | Adds GitHub artifact zips (`<created>_<name>_<id>.zip`), classified by name and contents; checks each sha256 against the GitHub digest in a preservation manifest when given. Exit 1 on a digest mismatch. |
| `ingest-run --store S --batch B --runs runs [--bundle F] [--github-run-id ID] [--github-run-attempt N] [--require-eligible]` | Adds one workflow run's `runs/` folder (as the artifact uploads it, without `runs/continuity/`) and its continuity bundle under `runs/<session>/<checkpoint>/<github run id>/` (`<id>.<n>` for a re-run). With `--require-eligible`, a folder with no eligible run adds only its paid-attempt records. |
| `verify --store S` | Every object's name is its sha256, every row names an existing object of its size, no path has two contents. Exit 1 on any problem. Run it on a full clone: that is the complete check. |
| `verify --store S --history` | The same, and refuses a full clone in which any commit deleted a file or rewrote a manifest row. |
| `compare --store S --inventory F.jsonl ...` | Completeness against lists that do not come from the archive: logical files (`path`, `sha256`) kept elsewhere, or GitHub's own artifact listing. Exit 1 names what the archive lacks or holds with other bytes. |
| `custody --store S --source-repository OWNER/NAME` | Reads GitHub's whole artifact list now and names what the archive lacks: `waiting` for up to a day (every push takes what is left), then `overdue`, with the day GitHub deletes the first. Exit 1 when anything is overdue. `--inventory F.jsonl` takes a saved list instead. |
| `restore --store S --out DIR [--prefix P]` | Writes every logical path into an empty directory, re-checking each sha256. Exit 1 if anything is missing or altered. |
| `status --store S [--recent N]` | The operator's check: last archived run against last published run (below). Exit 1 if a published or accepted run is missing. |
| `push --store S --remote URL --workdir DIR [--message M] [--token-env NAME] [--git-timeout SECONDS]` | Adds what the remote lacks and pushes (mechanics below). `--token-env` names the environment variable that holds the token; the token itself is never an argument. |
| `public-copy --runs runs --out DIR` | What the public artifact may hold of a run (`MB_RUN_CUSTODY`, below). |
| `archive-run --runs runs --scratch DIR [--bundle F] [--source-repository OWNER/NAME] [--remote URL]` | The workflow step: `ingest-run --require-eligible`, the sweep, and one push. Reads `MB_ARCHIVE_REPO` and `MB_ARCHIVE_TOKEN`; `--remote` (a local path) is for drills. |

Removing a manifest row is not a plain `verify` failure. `verify --history` on a full clone finds the commit that did
it, and the push refuses to create one. The workflow step also refuses an archive with no commit (its `main` deleted, or
never seeded) instead of starting a new one. A force-pushed, rewritten history can only be found from outside: the
workflow would go on pushing to it and report `archived`. Keep a second clone that accepts fast-forwards only, fetch it
at least once a week (activation checklist, step 10), and use `compare`.

In `compare`, a run pushed as files answers for its run and continuity artifacts, one artifact of each kind per archived
attempt. GitHub's listing does not say which attempt of a re-run made an artifact, so when more are listed than attempts
are archived, all the unmatched ones are named as not proven held. Give it GitHub's list without a filter on `expired`
when a re-run is in question: once the first attempt's artifact is off the list, a lone second one looks like the first.

### Coverage: what the scheduled push archives

**Every production run that published a page or was accepted.** Decided by the tool from the run's own
`metadata.json`, not from a workflow step's outcome:

- production: `mode` is `LIVE`, and neither `experiment` nor `commissioning` is set;
- published a page: `published` is `true`, whatever the validator said of the synthesis. A data-only page after a
  rejected or failed synthesis (`validation` `FAILED`, `publication` `DATA_ONLY`) and a data-only refresh are
  archived, with the rejected narrative the run kept;
- or accepted: `continuity.advanced` is `true` (a close that records without a page).

With such a run go all files of its `runs/` folder and the continuity bundle on disk, when one exists (a data-only
run carries the restored bundle unchanged). Whatever the run was, its paid-attempt record (`runs/attempts/*.json`) is
archived: money was spent. A rejected run that published nothing is not pushed as a folder, but the sweep below keeps
its run artifact: what the sources showed at that minute cannot be collected again. The step does not run for an
experiment or a commissioning run; a later push sweeps the artifacts such a run left on `main`.

Applied to the 232 retained production run archives (2026-10-19 to 12-09): 209 eligible (206 accepted with a page,
1 accepted close without a page, 2 data-only pages), 23 not (20 rejected with no page, 3 experiments).

### Receipts, attempt records and missed runs: the sweep

A run cannot push its own receipt: the receipt is written by the workflow's last steps, which are pinned last (they
describe everything before them, the push included), and the attempt artifact is uploaded just before them. So each
push also **sweeps**: it lists the Brief repository's artifacts (read-only, the job's own token; how far back is
below), takes the unexpired `market-brief-receipt-*` and `market-brief-attempt-*` artifacts of this repository's own `main`
runs that the archive does not hold yet (by artifact id), downloads at most 50, oldest first, checks each against the
sha256 digest GitHub reports, and stores them as `artifacts/<created>_<name>_<id>.zip` (the same path a laptop
capture uses, so a seeded archive and a swept one never duplicate). A run's receipt therefore reaches the archive with
the next run's push, usually within the hour and at the latest at the next session's first checkpoint; until then it
is a 90-day artifact (run archives and attempt records are 30-day artifacts).

Trade-off, chosen deliberately: the alternative was a second gated step after the receipt, or a second job. The first
breaks the pinned order (`the receipt runs last and can never fail the run`); the second cannot report into the run's
own receipt and delays the next run by a runner start. The sweep keeps the job's step order as it was and also
repairs itself: a receipt missed by one push is taken by the next. Its cost is the one-run lag.

**Nothing owed ages out** (MI-ULTRAREVIEW-02-R1). Until then the sweep read only the newest 300 artifacts, so an
artifact it was still retrying, or had deferred, left reconciliation unreported once 300 newer artifacts existed, and
the push went green. Now:

- **Pending.** An artifact a push leaves unresolved (a failed download, a content failure not yet quarantined, a
  deferral past the 50-download limit or the time budget) is recorded once as a `sweep-pending` row
  (`sweep/<artifact id>/PENDING.json`). Every later push fetches it by its id, whatever its place in the listing,
  until it is archived or quarantined.
- **Coverage watermark.** Each push records a `sweep-coverage` row (`sweep/coverage/<owner>--<name>/<id>-<batch>.json`,
  carrying the source repository) at the newest artifact id it listed. The next push reads at least the newest three
  pages, then on until a whole page lies at or below the watermark or the listing ends, at most 50 pages inside the
  sweep's 75-second budget. So an outage of the push (an expired token) is caught up by the first push after it.
- **A listing that moved** while it was read (GitHub's `total_count` differs between pages: an artifact was added or
  deleted) records no new watermark, and the next push lists back to the old one again.
- **A listing cut short** by the page cap or the budget is a **coverage gap**: counted as unresolved, so the push reports
  `sweep_incomplete` and the audit goes red, and no watermark is recorded.
- **Baseline.** The first push with no watermark reads the newest three pages, as before, and records the oldest id it
  saw (`baseline_from`). Artifacts older than that predate the archive: they are the laptop seed's, not the sweep's.
- **Expired before archiving.** A wanted artifact the sweep owed (pending, or inside the archive's range from the
  baseline on) that GitHub expired before the archive held it can never be downloaded. It is quarantined with the
  reason `expired_before_archive` (`sweep/<artifact id>/EXPIRED.json`), named once in a warning, and counted with the
  quarantined artifacts in the receipt and on the audit line. Reconcile it from another copy if one exists.

**A missed run repairs itself** (MI-CHRISTMAS-02). The sweep also takes the `market-brief-run-*` and
`market-brief-continuity` artifacts of any run whose own files the archive does not hold, so a failed push, or an
expired token renewed within 30 days, is caught up by the pushes after it (50 artifacts each, about 36 are made a
session). A run already pushed as files is not taken a second time. Limit: a re-run of a workflow run whose first
attempt is archived shares its run id, so if the re-run's own push fails its artifact is not swept. `compare` and
`status` name it; take it by hand.

**An artifact over 5 MB is never swept, and always named** (MI-CHRISTMAS-02): under `sweep.oversize` in the step's result
and as a `NOTICE / archive-push /` line with a warning annotation, on every push whose listing still shows it. It does not
change the push's state. Take it by hand. The largest artifact of December 2026 is 0.11 MB.

**One bad older artifact is given up on, not retried forever** (MI-CONVERGENCE-05 WP1). A swept artifact whose
*content* is bad, meaning the bytes do not match the digest GitHub lists or are not a zip, is recorded as a failed
attempt in the archive itself: a small `sweep-attempt` manifest row (`sweep/<artifact id>/attempt-<n>-<batch>.json`, the
row carries `reason`). Each push starts from a clean scratch store, so the count is read from the archive's own
manifests. After **3** failed attempts across pushes the artifact is **quarantined**: a `sweep-quarantine` row
(`sweep/<artifact id>/QUARANTINED.json`) is added, every later push skips it (no download), and it is reported as
quarantined, named, in the step's log (`NOTICE / archive-push /`, plus a warning annotation), in the receipt
(`archive_push.sweep`) and on the audit's `ARCHIVE /` line. Until the third attempt the push still reports
`sweep_incomplete`; from the third on it reports `archived` (or `not_eligible`): a quarantined artifact is not a failed
push. Nothing of a failed artifact's bytes is stored.

**A failed download is never an attempt.** It says nothing about the artifact (an outage of the zip endpoint fails every
swept artifact at once, and pushes run at every checkpoint), so it writes no row, counts toward no quarantine, and is
retried on every push. The push reports it unresolved (`sweep_incomplete`, so the audit shows `ARCHIVE FAILURE` and exit
6) for as long as it fails, and takes the artifact on the first push where the download works. Attempt rows that name
`download_failed` are ignored when counting.

To close a quarantined artifact, capture it by hand from the 30-day artifacts while it exists and `ingest-artifacts` it
(see "Reconciling after a failed push"): its artifact id is then known and the sweep never considers it again. The
records are append-only and verified like any other row (`verify`, `restore` and `status` read them).

**An artifact GitHub lists with no digest is still accepted, but not silently.** The sweep checks every listed digest;
when GitHub lists none the artifact is stored with `digest_status: unverified_none_listed` and `github_digest: null` in
its row (a checked one has `digest_status: verified`), counted and named in the step's result (`sweep.unverified`) and
the step's log, and counted on the audit's `ARCHIVE /` line ("accepted without a digest check"). It is report-only.

### A failed push is visible and never fails the run

The step is `continue-on-error` with a 3-minute timeout and sits after every page, continuity and run-archive step, so
it can gate none of them. Its outcome is recorded three ways:

1. **In the run's log**: `ALARM / archive-push / <reason>` and a `::warning` annotation (never `::error`).
2. **In the run's receipt**: `archive_push: {step, result, state}` (plus `sweep`, below). `state` is `archived`,
   `not_eligible`, `sweep_incomplete` (the run's own files are pushed; a swept earlier receipt or attempt record is
   still failing and being retried) or `failed` (anything else, including a step killed by its timeout, which reports
   nothing). It is accounting only: `steps`, `outcome`, publication and delivery are unchanged by it. With the archive
   off the key is absent and the receipt is byte for byte what it was.
3. **In the daily receipt audit**: an `ARCHIVE / <session> / ...` line, and when any checkpoint's push did not end
   `archived` or `not_eligible`, an `ARCHIVE FAILURE / ...` headline and **exit code 6**, so GitHub's failure email
   reports it. The headline names a push that never reached the archive ("not in the private archive") apart from a push
   whose own run is archived but whose sweep of earlier receipts is incomplete ("sweep incomplete"). A missed wake (1), a silent publication failure (5), a sustained synthesis failure or operational
   alarm (4) and a failing source (3) keep precedence. Without archive records the audit's report
   and exit codes are unchanged.

A switched-on push that is misconfigured (variable or secret missing, the archive repository is the Brief repository,
or GitHub does not confirm the archive repository is private) is a failure of this kind, before any git command runs.

### The receipt's archive records

Receipt schema `market-brief.receipt.v2` is **unchanged**: `audit.receipt_payload` demands an exact match, so a bump would
make every older receipt unreadable to the audit. Both records are optional keys that older readers ignore, and a
receipt with neither is byte for byte what it was. Every reader of receipts in this repository (`audit.py`, `usage.py`,
`archive_store.py status`, `experiments/amon-hen/shadow_compare.py`, the alarm step in `cli.py`) is tested with and
without them (`tests/test_mi_conv_05_wp1_archive_visibility.py`).

| Key | Present when | Fields |
|---|---|---|
| `archive_push` | The push step ran (`MB_ARCHIVE_PUSH` on) and reported `success`, `failure` or `cancelled` | `step` (the step's outcome), `result` (the tool's own result, or null), `state` (`archived`, `not_eligible`, `sweep_incomplete`, `failed`). Optional `sweep`: `{version: 1, quarantined, unverified, quarantined_artifacts: [file names, at most 10]}`, present only when the step's own result file (`runs/archive-push-result.json`, schema `mb-archive-push-result/1`, written by the step and tied to this workflow run id and attempt) says there is something to report |
| `archive_write` | The run's v2 write failed (`metadata.archive_error` is set) | `{version: 1, state: "failed", error}`; `error` is one line of at most 160 characters |

The step writes the result file beside the run folder; the receipt step reads it from the same `runs/` directory, so the
workflow needs no new input. A missing, unreadable or foreign file adds nothing.

### Operator check: last archived run against last published run

```
git clone https://github.com/OWNER/ARCHIVE-REPO.git archive && cd archive
python /path/to/market-brief/scripts/archive_store/archive_store.py status --store .
gh run list --repo OWNER/BRIEF-REPO --workflow schedule.yml --branch main --status success --limit 1 \
  --json databaseId,createdAt
```

`status` reports `last_archived_run`, `last_published_run` (the newest archived receipt that claims a page) and
`published_or_accepted_without_run`: each of the newest 60 archived receipts that claims a published page or an
advanced continuity must have its run folder (or run artifact) in the archive. An empty list and exit 0 is the
answer wanted. The newest run's own receipt is not archived yet, so compare `last_archived_run.run_id` with the
`databaseId` GitHub prints: they are equal when the last published run is archived.

### Is everything kept before GitHub deletes it? (off)

With the repository variable `MB_ARCHIVE_WATCH` set to `on`, the push at the close also compares GitHub's whole list with
the archive as it just left it (`custody`, nine requests today). The receipt carries the count, the first names and the
first day of deletion. Anything older than a day that is missing fails the daily audit with the archive's code 6, though every
push of the day may have succeeded. A list that cannot be read is said and is no alarm. The same switch notes when the
archive token ends (`docs/credentials.md`).

The audit reads the same switch. If `MB_ARCHIVE_PUSH` is then deleted or misspelt, the push step is skipped and no receipt
mentions the archive; the audit takes that for the failure it is (code 6) the same evening. To stop the archive on purpose,
set `MB_ARCHIVE_WATCH` to `off` as well. What stays unheard is the loss of `MB_ARCHIVE_WATCH` itself: failed pushes still
fail the audit, but a lost `MB_ARCHIVE_PUSH` does not.

A missed push needs nothing by hand: the next push takes that run's artifacts from GitHub. This check is what proves it.

### The restore drill

`drill.py --archive URL_OR_FOLDER --code BRIEF_CLONE --work EMPTY_FOLDER --source-repository OWNER/NAME` clones the archive
fresh, checks it, restores everything, compares the newest run with GitHub's own artifact, builds its page again with the
code of the commit that made it, and looks the page up in the published history. It reads only and uses your own git login.
`--runs N` or `--run ID` choose runs. Runs archived before December 14, 2026 keep their page but not all it was built from; the
drill says so. Repeat it after a change to the archive tool, and once a month.

### What the public artifact holds (`MB_RUN_CUSTODY`, off)

Anyone with a GitHub account can download the artifacts of a public repository. A run's `evidence.json` carries 65 days of
opening, high, low and closing prices of 22 symbols (`history[]`: `opens`, `highs`, `lows`, `closes`), which belong to the
price vendor. With the repository variable `MB_RUN_CUSTODY` set to `on`:

- **The artifact `market-brief-run-*` is a public copy** (`archive_store.py public-copy`). Every file of the run is in it,
  except that `evidence.json` becomes `evidence.public.json`, with `{"withheld": 65}` where a list of prices stood. The same is
  done to such a list in any other JSON file. A JSON file that cannot be read is left out whole.
- **`WITHHELD.json` names every file of the full run by its sha256** and says which were changed. The public copy and the
  archive can so be matched at any time: the archive keeps a file under its sha256 (`objects/<ab>/<sha256>`).
- **The full run goes to the private archive only.** Every run is pushed as files, also one that was rejected. An experiment
  or a commissioning run still pushes nothing itself; the next push takes it as below.
- **A failed push loses nothing.** The next push finds the public copy, puts the bars back from another run of that session
  (all of them carry the same) or from the sessions on both sides, and archives the run if the sha256 of the full file comes
  out. Until then it is `unrestored`: the push reports `sweep_incomplete`, the audit fails with code 6, and it is tried on every
  push. It is never given up while GitHub holds the copy (30 days).
- **What reads the archive reads whole runs.** The Amon Hen publisher takes the withheld file from the archive by its sha256.
  The version of it that can do so must be running before this is switched on: an older one refuses such a run for good.

`public-copy` changes nothing in `runs/`, so continuity, the attempt record, the receipt and the page are what they were. If the
copy cannot be made, no run artifact is uploaded and the run ends red; the full files are never uploaded in its place. With the
variable unset the workflow does what it did before (pinned by test). To go back, delete the variable: the next run's artifact is
whole again. Keep `MB_ARCHIVE_PUSH` on: with it off the full evidence is kept nowhere, and each run says so in its log.

### Push mechanics and credential handling

- **Cost does not grow with the archive.** The clone is `--depth=1 --filter=blob:none --sparse` with only
  `manifests/` checked out: no earlier object is downloaded. What is verified before the push: the local store in full
  (every byte re-hashed), every copied object re-hashed where it lands, and the clone's manifests (no row without an
  object in the remote tree or the working tree, no path with two contents). Earlier objects are counted as
  `objects_not_reread`; their bytes are checked by `verify` on a full clone (the restore drill, and whenever wanted).
- **Never forced.** A rejected push is replayed on the fetched tip (`git rebase --onto origin/main HEAD~1`), verified
  again and retried, three attempts in all.
- **Append-only.** A commit that would delete a file, or change anything but a manifest shard it extends, is refused.
  A non-empty remote without `ARCHIVE-STORE.json` is refused: the tool never writes into some other repository.
- **The token** is read from the step's environment (`MB_ARCHIVE_TOKEN`) and reaches git only as
  `http.https://github.com/.extraheader`, supplied through `GIT_CONFIG_COUNT` / `GIT_CONFIG_KEY_n` /
  `GIT_CONFIG_VALUE_n`. It is never in a remote URL, never in argv and never written to a `.git/config`: nothing is
  persisted, and a URL that carries credentials is refused outright. It is sent only over https.
- **Isolation.** Every git child runs with system and user configuration off (`GIT_CONFIG_NOSYSTEM`,
  `GIT_CONFIG_GLOBAL`), no credential helper, no prompt, outside the Brief checkout (so the checkout's own persisted
  credential never applies), and with an environment that carries none of the job's other secrets. `gh` gets only the
  job's read token; git never does.
- **Nothing left behind.** The scratch store and the clone under `$RUNNER_TEMP` are removed when the step ends; a step
  killed by its timeout leaves a clone that holds no credential. git's own output is never printed (it can name the
  remote), and the tool's output has the token scrubbed in both of its forms.
- Before pushing, the step asks the GitHub API whether the archive repository is private and refuses if that is not
  confirmed: evidence the public repository does not publish is never pushed to a public one.

## Workflow step (prepared, off)

`schedule.yml` step "Push this run to the private archive repository" (`id: archive_push`) runs only when the
repository variable `MB_ARCHIVE_PUSH` is exactly `'true'`. It is unset, so the step is skipped; with the step and the
two receipt inputs removed, the workflow is line for line what it was (pinned by test). It never runs for an
experiment or a commissioning run. It sits after the run-archive upload and before the paid-attempt and receipt steps,
whose order and position are unchanged.

| Setting | Kind | Value |
|---|---|---|
| `MB_ARCHIVE_PUSH` | repository variable | `true` to switch on; anything else, or unset, is off |
| `MB_ARCHIVE_REPO` | repository variable | `OWNER/NAME` of the private archive repository |
| `MB_ARCHIVE_TOKEN` | repository secret | fine-grained personal access token, below |
| `MB_RUN_CUSTODY` | repository variable | `on`: the public run artifact leaves out the vendor's daily prices |

**Token, minimum scope (the owner creates it; nothing in this repository can):** a fine-grained personal access token
whose repository access is *Only select repositories* → the one archive repository, with repository permission
**Contents: Read and write** and nothing else (Metadata: Read-only is added by GitHub and is what the private check
uses). No access to the Brief repository, no account permissions. Set an expiry and note it: an expired token is a
failed push, visible as above.

Size, measured in a rehearsal with one real December session: about 1.2 MB a session once packed, so about 0.3 GB a year
against GitHub's recommended 1 GB and enforced 10 GB per repository.

## Activation checklist (each step is the owner's; none is done)

The token is created on GitHub's own page and pasted straight into GitHub's secret form. It is never sent in a chat, a
message, a file or a command line. Do steps 1 to 6 in one sitting, outside a session.

1. **Repository.** github.com/new: private, no README, no licence, no `.gitignore`. In its Settings > Actions > General
   choose *Disable actions*. Add no collaborator, deploy key or Pages site.
2. **Token.** Profile picture > Settings > Developer settings > Personal access tokens > Fine-grained tokens >
   *Generate new token*.
   - Expiration: a custom date at most 180 days away, not on or next to a market holiday.
   - Repository access: *Only select repositories*, and select the archive repository alone.
   - Repository permissions: **Contents: Read and write**. Metadata: Read-only is added by GitHub. Nothing else, and no
     account permission.
   - *Generate token*, copy it, and go directly to step 3 in another tab.
3. **Secret.** Brief repository > Settings > Secrets and variables > Actions > *New repository secret*: name
   `MB_ARCHIVE_TOKEN`, paste, *Add secret*. Copy something else afterwards so the token leaves the clipboard. GitHub
   never shows it again. If it was pasted anywhere else, revoke it and start step 2 again.
4. **Reminder.** A calendar entry 14 days before the expiry date, and one on the date itself, saying "renew
   MB_ARCHIVE_TOKEN: *Regenerate token*, then update the secret". An expired token is a failed push: the daily audit
   goes red (exit 6), no page is affected, and nothing is lost if it is renewed within 30 days.
5. **Seed**, from the laptop that holds the store, with git's own GitHub sign-in (no new credential, nothing to paste).
   First run the capture, so that the seed is at most a few days old: the first push looks back 300 artifacts, about
   eight sessions. Then:
   ```
   archive_store.py verify --store STORE
   git init --bare --initial-branch=main seed.git
   git -C seed.git config uploadpack.allowFilter true
   archive_store.py push --store STORE --remote "$PWD/seed.git" --workdir work --git-timeout 1800 --message "Seed"
   gh api repos/OWNER/ARCHIVE-REPO --jq .private        # must print true
   git -C seed.git push https://github.com/OWNER/ARCHIVE-REPO.git main:main
   ```
   The workflow step refuses an archive that has no commit, so this always comes before step 7.
6. **Restore drill on GitHub's copy.** `git clone https://github.com/OWNER/ARCHIVE-REPO.git drill`, then
   `verify --history --store drill`, `restore --store drill --out EMPTY`, and completeness against GitHub's own list:
   ```
   gh api --paginate "repos/OWNER/BRIEF-REPO/actions/artifacts?per_page=100" \
     --jq '.artifacts[] | select(.expired == false)' > live.jsonl
   archive_store.py compare --store drill --inventory live.jsonl
   ```
   All must exit 0.
7. **Variables.** Brief repository > Settings > Secrets and variables > Actions > *Variables*: `MB_ARCHIVE_REPO` =
   `OWNER/ARCHIVE-REPO`, then `MB_ARCHIVE_PUSH` = `true`. The next checkpoint run pushes.
8. **After the first run:** its log shows `"state": "archived"`, its receipt carries `archive_push.state` `archived`, and
   the archive has a commit `Archive <CHECKPOINT> <run id>`. After the second run the first run's receipt is in the
   archive.
9. **After the first full session:** the daily audit shows an `ARCHIVE /` line and no failure; repeat step 6.
10. **Second place.** Keep a clone off GitHub, made once, and fetch it **at least once a week**:
    ```
    git clone --bare https://github.com/OWNER/ARCHIVE-REPO.git archive-second.git      # once
    git -C archive-second.git fetch origin main:main                                   # weekly
    ```
    Never add `--force` or a `+`. The fetch refuses a history that was rewritten, restarted or deleted and keeps what it
    had. **A refused fetch is an alarm:** switch the push off and compare the two copies before anything else. This is
    the only check that finds a force-push; the workflow does not. Weekly matters because GitHub's own copies live 30
    days: what a rewrite dropped can still be taken again from them. Losing the GitHub account would otherwise lose the
    Brief and its archive together.
    Keep the laptop capture until ten sessions have passed without a failure and a second drill has succeeded.

## Reconciling after a failed push

From a laptop, while the 30-day artifacts exist: download the missing runs' artifacts
(`gh api repos/OWNER/BRIEF-REPO/actions/artifacts/<id>/zip > <created>_<name>_<id>.zip`), then
`ingest-artifacts --store STORE --batch reconcile-<date> --origin laptop ...zips` and `push` to a bare clone of the
archive, then `git push` that clone, as in step 5. Runs missed within 30 days need none of this: the sweep takes them. The store
accepts both forms of a run (the workflow's files and the artifact zip); `status` counts either.

## Rollback

- **Switch off:** delete the variable `MB_ARCHIVE_PUSH` (or set it to anything but `true`). The step is skipped from
  the next run on; receipts lose the `archive_push` key and the audit loses its `ARCHIVE` line. (A failed v2 write still
  records `archive_write`: that is not part of the push.) Nothing else changes:
  the page, the continuity bundle, the 30-day and 90-day artifacts never depended on the archive.
- **Withdraw access:** revoke the token and delete the secret `MB_ARCHIVE_TOKEN`. With the switch still on, every
  push then fails visibly; switch off first.
- **Remove the code:** revert this change. Receipts written while it was on keep their extra key, which older code
  ignores.
- The archive repository itself is only ever added to. Deleting it is the owner's decision and loses nothing the
  local store and the artifacts still hold.
