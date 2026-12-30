# Offline replay of narrative admission

`admission_replay.py` judges the stored model answer of every retained run again, as production would, under the rules
of `analyst.repairs` in a named configuration. No call is made. It writes one table: each analysis production refused,
its error, the outcome under the candidate and exactly what was changed or left out; and whether each analysis
production accepted is still admitted to the same narrative, byte for byte (exit 1 if not, or if a file does not match
its recorded hash). Run it before any change to `analyst.repairs`, the validator or the continuity rules:

```
PYTHONPATH=src python tools/eval/admission_replay.py <archives dir> [...] --rebuilt --received --md out.md
```

`--rebuilt` judges the answers against the context this checkout would build; `--received` shows what every edition
would have been given by the one before. Archives hold vendor prices: keep them, and any `--json` output, out of the
repository. The limits are in the file's own description. An answer admitted here is valid, not proved right.

# Evaluation harness: canonical versus tabular context, and the analytical-depth fields

Decision D8 proposes a paid evaluation (cap $10) of the tabular context layout before the `context_projection` flag
is turned on, and of the depth fields before `depth_fields` is. This harness prepares it offline. Run from the repository root with
`PYTHONPATH=src`.

## Arms

- **current**: each retained synthesis request rebuilt with the canonical layout (flag off). Its output exists
  already: the run archive holds the narrative production accepted, or the one it rejected. No paid call.
- **tabular**: the same saved context in the exact tabular layout (`analysis.context_projection`). Paid, one call per
  request.
- **depth**: tabular plus `prompts/synthesis-depth.md` in a separate `system.depth.txt` and the `narrative.v3` schema
  with the `depth` object (`analysis.depth_fields`). Paid. Its completion allowance is an assumption (2,500 tokens),
  not a measurement.
- **projected**: the lossy `compact` layout, an explicit opt-in. Sized and written, not planned by default.

## Dry run

```
python tools/eval/harness.py build <archives dir> <out dir> [--from D] [--through D]
```

Writes `requests/<item>.{tabular,depth,projected}.json` (the user messages), `system.txt`, `system.depth.txt`,
`pairs.jsonl` (per request: bytes of each arm, round-trip results, the offline score of the recorded output),
`summary.json` and `manifest.json` (SHA-256 of every request file, and the spend plan per arm: calls, expected and
worst-case dollars, request sizes against the 64,000 B limit, headroom, how many calls fit the cap at worst case).
No clock, no randomness: two builds of the same archives are byte-identical.

## Scoring

1. **Validator acceptance** (primary). Each output is passed through the enabled citation repairs and
   `validate_narrative` against the canonical saved context and the run's evidence, exactly as production decides.
   Gate: the tabular (or depth) arm's acceptance rate is not lower than the current arm's.
   `python tools/eval/harness.py score <out> <archives> --outputs <dir of <item>.json narratives> [--arm depth]`;
   `--arm depth` scores against the depth contract and its validator rules.
   The dry run already scores the recorded current-arm outputs: on the 54 requests through 2026-12-10, 53 have a recorded output; the 47
   that production accepted are all still accepted by today's validator.
2. **Blind read** (secondary). `python tools/eval/harness.py blind <out> --current <dir> --projected <dir>
   [--seed S]` writes `blind-read.json`: one entry per item with the two outputs as `X` and `Y` (banner, summary,
   take, watches as plain text). Which arm is `X` is fixed by `sha256(seed:item)` and written only to
   `blind-key.json`, which the reader does not receive. For each item the reader records: which reading is more
   useful, any statement not supported by the evidence, and any figure or direction that is wrong. Gate: no figure
   changes on the page (it renders from the full-precision record) and no new unsupported statement.

## Paid path (not run)

```
python tools/eval/harness.py execute <out> --arm tabular|depth|projected --execute --budget-usd N [--max-calls K]
```

Refuses (exit 3, nothing sent) unless all hold: `--execute` is given; `--budget-usd` is given and greater than 0 and
at most 10; **the worst-case spend of the calls selected fits the budget** (each call at its prompt bytes / 1.9 per
token, below the 1.961 minimum measured over the retained calls, at $4 per million, plus the full 7,000 output
tokens at $20 per million; it is not the expected spend);
`--max-calls` is at least 1 when given; every request file and the arm's system prompt still match the dry run's
manifest; `OPENROUTER_API_KEY` is set. The refusal says how many calls fit. `--max-calls K` takes the first K requests
in item order. While running, it never sends a call whose worst case could take the billed total past the budget; a
response without a billed cost counts as its worst case. The payload is production's, with the arm's user message,
system prompt and schema. It was not run in MI-CONVERGENCE-03 or -05.

Plan for the 54 requests through 2026-12-10: tabular 54 calls, expected $7.83, worst case $13.41 (40 fit $10);
depth 54 calls, expected $8.91, worst case $14.10 (38 fit $10). The tabular largest request is 49,853 B and the depth
largest 52,573 B, both under the 64,000 B limit.

## Flag-off identity: two tools, two claims

- `wire_identity.py <code root> <archives> <out.json>` (the wide check). For every retained run archive that holds a
  narrative it drives `synthesize_openrouter` with the archive's saved context and evidence and a stand-in requester
  that returns the recorded narrative, and hashes the full request payload, the `on_request` attempt records, the
  returned model record, each rejection's attempt record and the outcome, plus the analyst context rebuilt from the
  evidence. It cannot reach the network (no API key, socket and urllib guarded, only the stand-in requester is
  accepted). Run it on an extracted base revision (`git archive <rev> src config prompts`) and on this tree, then `cmp`
  the two outputs. Result for base `53dd433` against this tree: 53 archives (47 accepted), identical.
- `flag_off_identity.py <code root> <archives> <out.json>` (the narrow check). It hashes only the system and user
  message of `construct_prompt` over the saved context and a stub packet. It proves the prompt text built from a
  saved context is unchanged and nothing more; it does not see the payload, the attempt records, the model record or
  how the context is built.
