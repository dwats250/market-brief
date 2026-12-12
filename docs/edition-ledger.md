# The Amon Hen edition ledger

MI-CONVERGENCE-03 WP2. Promotes the edition-admission proof of MI-CONVERGENCE-02 (P2, P2b) into the native
renderer. Nothing here runs in production: the ledger and the desk build are local, offline commands. No network,
no model, no deployment.

## What it is

`market_brief.amon_ledger` offers every production run archive in a folder to the accepted Amon Hen gate and writes
one ledger row per archive, admitted or refused with its reason. `amon_replay.build` reads the ledger's admitted
rows in place of the hand-written edition list.

```
python -m market_brief.amon_ledger --inputs <artifacts> --ledger <out>/editions.jsonl --records <out>/records.json
python -m market_brief.amon_replay --inputs <artifacts> --manifest <out>/editions.jsonl \
    --records <out>/records.json --letters <letters> --output <site> --release
```

The hand-written list keeps working unchanged (`--manifest experiments/amon-hen/replays.json`, no `--records`).
That is the rollback: it builds the accepted eight editions byte for byte as before.

## Ledger format (`amon-edition-ledger/2`)

AH-AUTOPUBLICATION-01 moved the format from /1 to /2: rows now pin the record they render, carry `provenance`, and the
header's records file is checked at build time. See `docs/amon-autopublication.md`. A /1 ledger still reads, without
row binding.

JSON Lines, sorted keys. Line 1 is a header: schema, archives offered, whether data-only editions were on, and the
sha256 of the records file. Then one row per run archive, in file-name order:

| Field | Meaning |
|---|---|
| `file`, `sha256`, `source` | the archive and the bytes the build pins |
| `session`, `checkpoint`, `run_id`, `observed` | edition identity (from the run's own evidence) |
| `code_revision` | the code that produced the run, when the run recorded it |
| `edition` | `analysis` (its own accepted analysis), `carried` (refresh under a carried interpretation), `data_only` (a data-only page published that day), `data_only_unpublished` (flagged, below), or null when refused |
| `carried_from` | the origin run of a carried interpretation |
| `interpretation_from` | where the rendered interpretation record came from |
| `admitted`, `reason` | the admission decision and its reason; a refused row also carries `run_state` |
| `interpretation_hash`, `record_sha256` | the record the edition renders: its content hash and the canonical digest (/2) |
| `provenance` | publication, record basis, whether today's code recomputes the record, archive schema, reconstruction flags (/2) |

`records.json` (`amon-interpretation-records/1`) holds the stored interpretation records the ledger relied on, keyed
by content hash, with the source of each.

## Strict historical admission

A carried interpretation is admitted only through the unchanged `continuity.admit_interpretation` (schema, content
hash, origin, session) plus the identity check `amon_replay.build` already makes. The record is looked up in order:

1. `interpretation_record.json` inside a v2 run archive (`metadata.json` `"archive_schema": "mb-run-archive/2"`,
   written by WP1). Absent in every retained production run so far; read against a synthetic v2 fixture in tests.
2. The record production stored in a continuity bundle.
3. The record recomputed from the origin run's archive (the accepted builder's own rule).

There is no relaxed lineage rule. Two further rules match what `build` would otherwise raise for the whole site: the
origin run must itself be an admitted edition, and one edition per (session, checkpoint), the later run superseding.

An origin edition renders its stored record when one exists, verified against its own archive (run id, mode,
checkpoint, evidence cutoff, evidence hash, session, content hash). That is what makes the refreshes that cited that
record by hash resolve inside the unchanged build. When a v2 archive and a bundle both hold a record for the same
origin run, the v2 archive's record wins.

Gate ergonomics: `amon_replay.inputs` now checks the run's state before reading its page, so a failed run refuses
with "archive has no accepted reading surface" instead of a `KeyError` on the missing `brief.html`; a missing member
of an otherwise accepted run is named ("archive has no brief.html").

## Data-only editions (decision D9)

Production has published data-only pages for a refresh with no accepted analysis since WP-MB-RECOVERY-01
(`cli.refresh_data_only`); those archives carry `publication: DATA_ONLY` and the ledger admits them as `data_only`
with no flag. Runs before that (for example 2026-11-25, when both syntheses were rejected) published nothing.

With the desk flag `data_only_editions` on (`experiments/amon-hen/desk-flags.json`, default **off**; review builds use
`--desk-flags`), such a refresh becomes a `data_only_unpublished` edition, under fail-closed gates:

- a production LIVE refresh checkpoint, not an experiment or commissioning run, with a valid run identity;
- the evidence hash verifies; the run carried no interpretation and published no page;
- the run's own recorded error is "no accepted interpretation for this session";
- current premarket coverage and `cli.current_session_gate` (a usable print from this session at or before the
  cutoff), the same gates the live data-only refresh uses;
- no interpretation of the same session was admitted earlier in the ledger.

The page is the existing data-only render: "Analysis unavailable — current market observations only" and "No
analysis of this session has been accepted ... nothing from an earlier analysis". It carries no narrative, no carried
record and nothing from the rejected responses. The editions index marks it "analysis unavailable"; the private
manifest records `original: null` (there was no page that day). Synthesis checkpoints (PREMARKET, OPEN_30M) and the
close are not turned into data-only editions here.

## Replay

`experiments/amon-hen/ledger_replay.py <artifacts> <letters> <work> [--data-only-flags F]` generates the ledger,
builds the release desk twice, runs the release scan and a relative-link check, and offers the eleven deliberate
defects of MI-CONVERGENCE-02 P2 to the gate. Results for the 232 retained production runs are in the
MI-CONVERGENCE-03 receipt.

## Portability

New module plus a hook in `amon_replay` (the `records` argument, the ledger-aware manifest reader, the state-first
gate, and tolerance for an edition with no original page). No template, CSS or render change; `render.py` is not
touched, so the change applies unchanged on the frozen release successor.
