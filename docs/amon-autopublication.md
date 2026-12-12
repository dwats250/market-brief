# Automatic Amon Hen publication (candidate)

AH-AUTOPUBLICATION-01. Status: a local candidate on `ah-autopub-01`, default-disabled, not merged, not wired to any
workflow, schedule or collector, nothing deployed. It succeeds the offline edition-ledger proof
(MI-CONVERGENCE-02 P2/P2b, MI-CONVERGENCE-03 WP2) and keeps the accepted native renderer and editorial experience:
`render.py` changes only inside the data-only branch that a ledger edition with no published page reaches (below), and
the hand-list build of the frozen launch tree is byte-identical to before.

## What it adds

| Part | Where | Role |
|---|---|---|
| Ledger-to-record binding | `amon_ledger.py`, `amon_replay.py` | A ledger row pins the record it renders; the build refuses anything that does not bind. |
| Newest-refused fallback | `amon_publish.front_page` | States what the front page is when newer runs were refused, and holds when the desk refused a run the Brief published. |
| Reconstructed-edition provenance | ledger rows, handoff, one data-only sentence | Says, per edition, whether it was published that day and where its record came from. |
| Publication handoff | `amon_publish.py`, flag `experiments/amon-hen/autopublish.json` | One deterministic JSON document between the build and any publisher. |
| Hand-list rollback | `experiments/amon-hen/rollback-pin.json`, `autopublish.py rollback-check` | The accepted edition list still rebuilds the accepted tree. |
| Shadow comparison | `experiments/amon-hen/shadow_compare.py` | Ledger against the Brief's own receipts, session by session. |
| Archive-v2 dependency | this document, `archive_v2_dependency` in the handoff | What the ledger consumes from run archive v2 and how far that is met. |

## 1. Ledger-to-record identity binding

The ledger is `amon-edition-ledger/2`. Every admitted row that renders an interpretation (`analysis`, `carried`) pins
it twice: `interpretation_hash` (the record's own content hash) and `record_sha256` (the sha256 of the record in
canonical form: sorted keys, compact; independent of the key order the records file keeps). A published data-only row
pins none. Three bindings are enforced, all fail-closed:

1. **Header to records file.** The header pins `records_sha256`. `amon_ledger.load_records` (used by the
   `amon_replay` command line and the driver) refuses a records file that is not the one the header pins. This closes
   MI-CONVERGENCE-03 B-7. A ledger paired with another run's records no longer builds.
2. **Row to built edition.** `amon_replay.build` calls `bind_edition` for every ledger entry after the edition is read
   and its record resolved. The run id, session, checkpoint, evidence time, edition kind, interpretation hash and
   record digest the build produced must equal the row's. A row edited after admission, or an archive that now yields
   a different record, refuses the whole build ("does not bind the edition built from it").
3. **v2 archive to its own metadata.** An accepted v2 edition must carry `interpretation_record.json`; an own-analysis
   edition's record must be the record of that run (a hash-valid record of another run is refused), and a carried one
   must carry exactly the record its metadata names. A v2 archive that contradicts itself is refused; the ledger no
   longer falls back to a continuity bundle or a recomputation for it, because that would hide a production defect.

A hand-written edition list carries no binding and is not checked. That is deliberate: it is the rollback.

## 2. Newest refused run

The desk's front page is the newest admitted edition by evidence time (`amon_replay.build` sorts by it). When newer
runs were refused the desk keeps the previous edition, and `amon_publish.front_page` says what it kept and what it
passed over. Each refused run is classed from what the Brief itself did with it:

| Class | Meaning | Effect |
|---|---|---|
| `brief_did_not_publish` | the run's own record says it published nothing (failed validation, rejected synthesis, refusal) | expected; the desk agrees with the Brief |
| `experiment`, `not_production` | a manual or non-production run | expected |
| `superseded` | a later run of the same checkpoint replaced it | expected |
| `desk_refused_a_published_run` | the Brief published a page and the desk would not admit it | **blocking** |

The handoff `status` is `current` (the front page is the newest run offered), `fallback` (newer runs were refused for
expected reasons; `fallback.passed_over` names each, and `crosses_session` says whether the front page is from an
earlier session), or `hold`. A blocking refusal newer than the front page, no admitted edition at all, a recorded gate
failure, a revision that is not a clean commit (publish mode), or any binding problem is a `hold`. A refused run the
Brief published counts as blocking even when its time cannot be read (it cannot be shown to be older), and a blocking
refusal anywhere in the store, newer than the front page or not, holds. A `fallback` never changes the served tree by itself: a publisher that
compares `served.list_sha256` with what is live finds nothing to do.

## 3. Reconstructed-edition provenance

Every admitted row carries `provenance`:

| Field | Values |
|---|---|
| `publication` | `published_at_time` (the run published this checkpoint), `reconstructed_no_page` (it published nothing; the edition exists only in the desk), `unknown_historical` (a v0 run that predates the flag) |
| `record_basis` | `archive_v2`, `continuity_bundle`, `recomputed`, `origin_edition` (carried, resolved through its origin), or null |
| `record_matches_current_code` | whether today's code recomputes that record's content hash; false means a stored record is rendered through the current renderer though today's code would write a different one |
| `archive_schema` | `mb-run-archive/1` or `/2` |
| `reconstruction` | flags: `record_restored_from_continuity_bundle`, `no_page_published_that_day` |

Reader-visible disclosure is limited to the one edition kind that was never a page: a flagged data-only edition for a
run that published nothing. Its page says "This page was assembled afterward from the recorded observations of the
run; no page was published for this checkpoint at the time", and the editions index says "analysis unavailable ·
rebuilt afterward from the recorded run, no page was published". That wording resolves MI-CONVERGENCE-03 B-6; it is
**proposed editorial text for the owner to confirm**, and the flag `data_only_editions` stays off, so no edition
carries it in any current build. Pages that were published (including production data-only pages) are untouched, and
a test pins that the sentence is the only difference. Stored-record provenance for published editions is carried in
the private manifest and the handoff, not on the reader's page.

## 4. The publication handoff

`amon-publication-handoff/1`, written by `amon_publish.build_handoff` and `experiments/amon-hen/autopublish.py
prepare`. Sorted keys, fixed indent, no clock, no path, no environment: the same ledger, records, served tree, private
manifest, code revision, variant, mode and recorded gate results always give the same bytes.

| Field | Content |
|---|---|
| `mode` | `shadow` (what a comparison produces; never deployable) or `publish` (needs the flag) |
| `status`, `hold_reasons`, `deployable` | `current` / `fallback` / `hold`; `deployable` only for `publish` mode with the flag on and no hold |
| `code` | revision, renderer, ledger schema |
| `inputs` | ledger and records sha256, archives offered / admitted / refused, refusals by class, desk refusals of published runs |
| `binding` | verified, problems, records the ledger does not reference |
| `front_page`, `newest_offered`, `fallback` | section 2 |
| `editions` | per edition: reader route, session, checkpoint, evidence time, run id, kind, archive file and sha256, native page path and sha256, original page sha256, pinned interpretation, provenance |
| `counts` | editions by kind, by publication, by reconstruction flag |
| `served`, `private_manifest_sha256` | file count, bytes, and the sha256 of the sorted `sha256  path` list (the format of the frozen manifests), the sha256 of the private manifest |
| `checks` | release-scan findings, links checked and broken, second build identical |
| `rollback` | section 5 |
| `archive_v2_dependency` | section 7 |

`amon_publish.verify` re-derives the handoff from the ledger, the records file, the served tree and the private record
and requires the bytes to match. `autopublish.py verify --for-publication --rebuild` additionally refuses a shadow
handoff, a hold, a flag that is off, and a rebuild whose served list differs. A deployment step, which this candidate
does not contain, must call it and must not act on anything else.

## 5. Hand-list rollback

`experiments/amon-hen/replays.json` still builds the accepted eight editions. `rollback-pin.json` records the sha256
of that list and the served-file lists of the two accepted launch variants (release and release-flags-on, 15 files
each, the lists Hermes pins). `autopublish.py rollback-check` rebuilds both from the pinned inputs and fails unless
every list matches; the handoff states the same pin and whether the repository's hand list still matches. The pin is
evidence for one release tree: re-issue it with every release. Switching back is not a code change: build with
`--manifest experiments/amon-hen/replays.json` and no `--records`. A ledger over the same eight archives builds the
same served tree (tested), so the two paths agree on what they share.

## 6. Ten-session shadow comparison

Prepared, not started. Procedure, per evening, from the durable archive copy (never from live collection):

1. Restore the retained run archives and receipts into one folder.
2. `autopublish.py prepare --mode shadow --inputs <folder> --letters <issues> --work <dir>`: ledger, two builds,
   scan, link check, handoff.
3. `shadow_compare.py --inputs <folder> --ledger <dir>/editions.jsonl --handoff <dir>/handoff.json --blobs <product
   clone> --sessions 10 --out <report.json>`.

The comparison is accepted only when all six hold; a criterion that was not evaluated (no `--handoff`, no `--blobs`)
counts against it, and the report separates `window_agrees` (C1–C4) from `accepted`. A receipt that cannot be read, or
lacks the session, checkpoint or run id, is listed under `unreadable_receipts` and fails C2. The handoff must have been
built from the ledger being compared. The six are: the window is ten closed sessions (C1); no run is anomalous,
meaning none is published but refused, admitted but unpublished, identity-mismatched, missing its archive, or an
admitted archive with no receipt (C2); each session's committed checkpoints equal its admitted checkpoints (C3); each
session's front page is the last page the Brief committed, or neither published (C4); every committed page the product
history can supply is byte-identical to the archive's original (C5); and the handoff for the final state is not on
hold and its gates passed (C6). A failed deploy with a committed page counts as a match and is named.

A retrospective run of exactly this procedure over the ten retained closed sessions 2026-11-25 to 2026-12-09 is in the
receipt. It is a check that the comparison works and a baseline, not the shadow period: the ledger rules were written
looking at that data.

## 7. The archive-v2 dependency (not implemented here)

The ledger reads run archive v2 through three things only, which MI-ARCHIVE-PRODUCTION-01 owns and this candidate
neither writes nor assumes beyond:

- `metadata.json` `"archive_schema": "mb-run-archive/2"`, set only after every v2 member is written; absent means v1.
- `interpretation_record.json`: for an accepted run, the interpretation record the edition renders or carries, exactly
  as the continuity bundle stores it, passing the unchanged `continuity.admit_interpretation`. For a refresh it is the
  carried record, with `content_hash` equal to `metadata.interpretation.content_hash`.
- Nothing else. (`glance.json` is not read by the ledger.)

Without them every carried edition resolves its record from a continuity bundle, which lives 30 days, or from the
origin run's recomputation, which depends on the code revision. The handoff measures how far the dependency is met
(`archive_v2_dependency`): editions needing a record, how many came from archive v2, from a continuity bundle, or
through the origin edition, the number of v1 and v2 archives, and the latest session still on v1. The synthetic v2
archives in `tests/test_ah_autopublication_01.py` pin the contract without the writer; the end-to-end test that runs
the real run path (`tests/test_ah_autopublication_01_v2_forward.py`, moved forward from `d3b7309`) skips until the
writer is on the tree and then must pass.

## 8. Known limits

Found by the verification pass and left as stated, because each needs a decision or is outside the pass:

- A ledger row is bound on `BOUND_FIELDS` only. `run_state`, `reason`, `provenance`, `admitted` and `carried_from` are
  trusted as generated; `verify` re-derives from the same ledger and cannot catch a post-hoc edit to them. The ledger
  and its header hash should be treated as a build output and kept with the handoff, not edited.
- `verify` takes `checks`, `variant`, `mode` and the code revision from the stored handoff. `autopublish.py verify`
  recomputes the scan and the link check, and `--rebuild` the second build; a deployer must pass `--rebuild`, and must
  not pass `--flags` (that argument exists for tests and overrides the repository flag file).
- A `/1` ledger header skips row binding in `amon_replay.build` (it is the compatibility path). The handoff holds on
  any non-/2 ledger, so only direct callers of the builder are exposed.
- The record digest ignores key order. A caller that passes `records` as a dict bypasses the header's byte check; the
  command line and the driver do not.
- Front-page ordering compares evidence times as strings. Every retained row is `+00:00`, so a mixed-offset store is
  theoretical; the builder sorts the same way.
- `amon_ledger.generate` stops with an exception on an archive that is not a readable zip. It writes no ledger, so it
  fails closed.

## 9. What this does not do

No workflow step, schedule, collector or CLI path calls any of it. No archive is written, pushed or stored. No deploy,
route, domain or hosting change. No change to the frozen launch artifacts or to `render.py` outside the sentence above.
Observation, participation and depth work (MI-CONVERGENCE-03 WP3 and WP4) are not part of this candidate.

Activation gates are in the mailbox receipt `ACTIVATION-GATES.md`.
