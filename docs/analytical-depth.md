# Analytical depth (MI-CONVERGENCE-03 WP4, revised by MI-CONVERGENCE-05 WP3a)

Offline work only. Nothing here sends a request to a model provider, and nothing activates in production on merge:
every behaviour is a flag in the `analysis` section of `config/experiments.json` (read by
`experiments.analysis_enabled`, kept apart from the presentation `flags`) that ships `false`.

| Flag | Default | What it changes when on |
|---|---|---|
| `context_projection` | `false` | The user message of a synthesis request uses the exact tabular layout below. The saved `analyst_context.json`, its hash, `supplied_ids` and the validator are unchanged. The attempt record gains `context_projection: "tabular"` (absent means canonical). Re-admission rebuilds the request from the recorded layout, not from today's flag. |
| `usage_record` | `false` | Each synthesis attempt that received a response gains `usage_record` (`docs/inference-usage.md`), on the OpenRouter route and on the Claude CLI fallback route, including a paid rejection. |
| `session_basis_labels` | `false` | The analyst's context names a regular-session or after-hours intraday print as such (`session return`, not `premarket return`); the metric string alone reads `premarket return` for every intraday print (B-3). Nothing else in the row changes. |
| `depth_fields` | `false` | The narrative contract becomes `market-brief.narrative.v3` with a required `depth` object, the system prompt gains `prompts/synthesis-depth.md`, the validator enforces the depth rules, and the standing read is carried to the next edition. Specified in `docs/analytical-depth-schema.md`. The attempt record gains `depth_fields: true`. |

With every flag off, every request is byte-identical to the base revision (proof below) and the attempt record has
no new key. The flag file in the repository need not list a flag: an unlisted flag reads off.

## 1. Exact tabular context projection (decision D8; B-15, B-16)

`context.project_context(context, mode)` returns the context as the analyst reads it.

- `canonical`: the context unchanged.
- `tabular` (what the flag selects): every list of three or more records with the same keys **in the same order**
  becomes `{"cols": [the records' key order], "rows": [[...]]}`. It is exact: decoding gives back the same values,
  with the same types (`1`, `1.0` and `true` stay distinct) and the same key order. Nothing is rounded.
- `compact`: number and clock hygiene first (floats to four decimals, an integral result written as an integer;
  sub-second clock digits dropped), then the tabular layout. It is lossy, so the flag never selects it. It is an
  explicit `construct_prompt(projection="compact")` opt-in used by the evaluation harness's third arm.

Before it is used the projection is decoded and compared to the original, byte for byte on the canonical encoding and
on the key order. If it differs, or a record already looks like a table, or the context already has a
`context_layout` key, the canonical context is sent and `canonical` is recorded. A one-sentence `context_layout` key
tells the analyst how to read rows. The output schema copy is never re-laid out.

Proof (`tools/eval/projection_evidence.py`, an independent decoder over the retained requests, 2026-11-03 to
2026-12-10): lossless 54/54 requests (27 sessions). Median saving 9,126 B (19.6%); the largest 13,737 B; **the
smallest is -203 B**: on a small degraded context (2026-12-04 OPEN_30M) the layout note costs more than the table
saves. 1,359 tables, 1,357 of them with a non-alphabetical header (so the header order is data, not sorted keys).
Worst request by size: 2026-12-10 PREMARKET, 61,795 B canonical (2,205 B under the 64,000 B limit), 48,478 B tabular
(15,522 B under). Largest tabular request: 2026-12-01 OPEN_30M, 49,853 B. Tests:
`tests/test_mi_conv_05_wp3a_projection.py` (adversarial values, a 3,000-context seeded property test, and the same
property over every retained archive when present).

Re-admission (B-15): `cli.data_only_fallback` rebuilds the request from the attempt's recorded `context_projection`
and `depth_fields`, never from today's flag; an unknown recorded layout is refused with a reason. Claude CLI route
(B-16): the attempt records the layout and a `usage_record`, as the OpenRouter route does.

One finding: run metadata also has `synthesis_projection` (`full` / `bounded`). It is a different thing (which
payload was selected, not how it is laid out), it is only written and never read, and it does not record the layout.
The layout is `metadata.model.context_projection`.

Flag off, what is proven and by which tool:

- `tools/eval/wire_identity.py` (wide): over the 53 retained archives that hold a narrative (47 accepted, 6
  rejected), driving the OpenRouter synthesis route with a stand-in requester and no network, the full request payload,
  every attempt record, the returned model record, each rejection's attempt record, the outcome, and the analyst
  context rebuilt from the archive's evidence are identical between base `53dd433` and this tree (both outputs sha256
  `27316dd9...`). A mutation that made the session-basis labels apply with the flag off changed 26 of the 53
  archives' hashes, so the tool can see a change in how the context is built.
- `tools/eval/flag_off_identity.py` (narrow): hashes only the system and user message `construct_prompt` builds from the
  archive's saved context and a stub packet, 54/54 identical to base (sha256 `b11d75c3...`). It does not see the
  payload, the attempt records or how the context is built (the same mutation left it unchanged), so it is evidence
  about the prompt text only.

Whether the analyst reads the tabular layout as well as the canonical one is not established offline. That is the
paid evaluation decision D8 proposes (section 4).

## 2. Day sheet (daily review input)

`python -m market_brief.day_sheet <archives dir> --session YYYY-MM-DD [--ledger editions.jsonl] [--format json|md]`
(from the repository root, with `PYTHONPATH=src`).

The sheet (`mi-day-sheet/1`) is built only from the session's run archives and, optionally, the edition ledger:

- `editions`: each run archive in checkpoint order, with run id, kind, publication, validation, synthesis status
  (`accepted`, `rejected`, `none`), the interpretation it carried, the archive file and SHA-256, and the ledger row
  for that archive (`admitted`, `reason`, `carried_from`, and whether the ledger's SHA-256 matches).
- Each edition also carries (B-18) `edition_id` (the site's slug, for example `2026-12-10-open-30m`), `route`
  (`editions/<slug>/` when the ledger admitted it, else null), `edition_kind` (the ledger's `analysis`, `carried`,
  `data_only`, `data_only_unpublished`), and `ledger_run_id_matches` and `ledger_interpretation_hash` beside the
  existing file and SHA-256 link. The keys are additive; the schema stays `mi-day-sheet/1`. The ledger reader skips
  the version 2 header line (it failed on it before).
- `calls`: each synthesis checkpoint's accepted call (banner label and title, take, character, attention, changes,
  watch updates with their carried ids), or its status when none was accepted.
- `watches`: every watch any edition state of the session holds, at its latest state, with the assessments.
- `close`: the CLOSE_1M run's rows observed on the session date, with its data status. Metric names are as the run
  recorded them (the session-label correction belongs to WP3).
- `missing_checkpoints`.

The JSON form has sorted keys and no clock: the same archives give the same bytes. Built twice each with the
MI-CONVERGENCE-02 ledger, 2026-11-25, 2026-12-01 and 2026-12-02 gave identical SHA-256 (`c71cb9b7…`, `aa556372…`,
`df4740ca…`); every 2026-12-01 edition matched its ledger row and archive hash. The Markdown form is rendered from
the JSON alone.

The Market Review routine is not changed here; it can read this sheet in place of stripping the published HTML.

## 3. Inference usage accounting

`src/market_brief/usage.py`; the schema, the fields, the validator, the Claude CLI route and the record Market Review
must write are in `docs/inference-usage.md`. Over the retained receipts through 2026-12-02 it reproduces
MI-CONVERGENCE-02 (60 paid calls, $9.887, 32 sessions, 5 paid but rejected calls $0.844; the token-price estimate also
sums to $9.887). Through 2026-12-10: 72 calls, $11.734, 38 sessions, 7 paid but rejected calls $1.157. Market Review
spend is reported `unrecorded`, not zero (B-19).

## 4. Evaluation harness

See `tools/eval/README.md`. The dry run is offline and deterministic and plans three arms (tabular, depth and the
opt-in compact). The paid path refuses without `--execute` and `--budget-usd` (at most 10), compares the budget with the
**worst-case** spend of the calls selected (B-17; it compared the expected spend before), and was not run. Over the 54
retained requests the worst case of 54 calls is $13.41 (tabular) or $14.10 (depth): more than the $10 cap, so a paid
run needs `--max-calls` (40 tabular calls or 38 depth calls fit at worst case). The worst case prices the prompt at
1.9 bytes per token, below the 1.961 minimum measured over the 53 retained calls with usage (34 of the 53 ran below
the 2.0 used for the expected figures), and the full 7,000-token output allowance.

## 5. The input limit (`raised_input_limit`, on)

`input_limit_bytes` dates from 2026-09-08 (`db4a697`). It bounds spend; it is not a model or provider limit. The
pinned model reads a million tokens at one price, and the largest retained request (61,795 B) was 35,948 tokens. A
request over the limit is refused whole, never cut. It is refused before anything is sent, so no attempt is on record
and `data_only_fallback` cannot publish: over budget, a premarket run has no page at all. With the flag on that point is
80,000 B, and it is still there.

Over the 68 retained requests (2026-11-03 to 2026-12-21) tokens are close to 6,778 + 0.475 per byte, so a request at the
raised 80,000 B costs about $0.03 more than one at 64,000 B at $4 per million. With the flag on, only a request that
would have been refused changes. Size it again before adding evidence to the packet.

## Rollback

Flags off (the committed default) is today's behaviour. To remove the work, revert the WP4 commits; the only edits
outside WP4's files are `experiments.analysis_enabled` (16 lines in `experiments.py`) and the `analysis` section of
`config/experiments.json`.
