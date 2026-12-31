# Inference usage record: `mi-inference-usage/1`

One small JSON object per model call, the same shape for every process that pays for inference, so spend can be
summed without reading prose. Code: `src/market_brief/usage.py` (`usage_record`, `cli_usage_record`, `receipt_record`,
`validate_record`, `aggregate`). Offline: nothing here calls a provider.

## Versioning

The schema name is `mi-inference-usage/1`. A field is added, removed, renamed or given a new meaning only under a new
number (`/2`), with this document updated in the same change; `validate_record` rejects a field it does not know, so a
writer cannot drift silently. The fields `context_projection`, `usage_status`, `usage_reason` and
`prompt_tokens_estimate` were added by MI-CONVERGENCE-05 before any record had been stored outside a test, so they
belong to `/1`.

## Fields

Every field is present in every record; a value that is not known is `null`, never a guess.

| Field | Type | Meaning |
|---|---|---|
| `schema` | string | Always `mi-inference-usage/1`. |
| `process` | string | Who paid: `market-brief.synthesis`, `market-review` (below), or another process's own name. |
| `session_date` | `YYYY-MM-DD` or null | The exchange session the call served. |
| `checkpoint` | string or null | The Brief checkpoint (`PREMARKET`, `OPEN_30M`); null for a process with none. |
| `run_id` | string or null | The run or review the call belongs to. |
| `requested_at` | string or null | When the request was sent. |
| `route` | string or null | `openrouter`, `claude-cli`, or null (a receipt does not say). |
| `model` | string or null | The model that answered (resolved), else the one requested. |
| `response_id` | string or null | The provider's response id. |
| `finish_reason` | string or null | Why generation stopped. |
| `calls` | integer or null | Requests made (2 when the one permitted retry was sent). |
| `request_bytes` | `{system, user}` | UTF-8 bytes of the system prompt and the user message; each integer or null. |
| `context_projection` | `canonical`, `tabular`, `compact` or null | The context layout the request was sent in; null where unknown (a receipt). |
| `usage_status` | `measured`, `estimated`, `unavailable` | How the token counts are known (below). |
| `usage_reason` | string or null | Required unless `measured`: why the counts are estimated or absent. |
| `prompt_tokens_estimate` | integer or null | Only when `estimated`: request bytes divided by 2.0 (the ratio measured over the retained calls). |
| `prompt_tokens` | integer or null | Measured prompt tokens, cached tokens included. |
| `completion_tokens` | integer or null | Measured completion tokens. |
| `cached_tokens` | integer or null | Prompt tokens read from the provider's cache. |
| `cache_write_tokens` | integer or null | Prompt tokens written to the provider's cache. |
| `cost_usd` | number or null | The provider's billed figure; only a billed figure belongs here. |
| `cost_estimate_usd` | number or null | A price estimate: the billed tokens at `PRICES_USD_PER_MTOK`, or the Claude CLI's own client-side figure. A model with no listed price has none. |
| `cost_basis` | `billed`, `estimate`, `unavailable` | Which of the two costs stands. |
| `outcome` | string | Receipts only: the checkpoint outcome. |
| `status` | string | Receipts only: the synthesis status (`accepted`, `rejected`). |
| `receipt_run_id` | string or null | Receipts only: the workflow run that wrote the receipt; null when the receipt names none. |
| `receipt_run_attempt` | string or null | Receipts only: that run's attempt. |

### Coherence rules (checked by `validate_record`)

- `measured`: both token counts present. `estimated`: `prompt_tokens_estimate` present, `prompt_tokens` null.
  `unavailable`: no token count at all. The last two must state `usage_reason`.
- `billed`: `cost_usd` present. `estimate`: `cost_estimate_usd` present and `cost_usd` null. `unavailable`: neither.
- Counts are non-negative integers (not booleans, not fractions); costs are finite non-negative numbers.

## What each route gives

| Route | `usage_status` | Notes |
|---|---|---|
| OpenRouter synthesis | `measured` (the response's `usage`), `estimated` if the response carries none | `cost_usd` is the billed `usage.cost`. |
| Claude CLI (fallback when no OpenRouter key is configured) | `measured` from the CLI envelope's `usage` (input, cache-creation and cache-read tokens make the prompt), else `estimated`/`unavailable` | The CLI's `total_cost_usd` is its own figure, not a bill: it is recorded as `cost_estimate_usd` and `cost_basis` is `estimate`. |
| Published receipt | `measured` when the receipt holds token counts, else `unavailable` | The only record of 2026-10-19 to 2026-11-02; no request bytes, route or layout. |

A run does not store this record. On the OpenRouter route, the one production uses, the run's own `model` record holds
the tokens, cost, cache and reasoning counts of every attempt, a paid rejection included, and `usage_record` works the
shared form out from it. A run over the Claude CLI keeps no token counts. The switch that stored this record beside
both (`analysis.usage_record`) was never on in production and was retired by MI-FOUNDATION-03 on December 30, 2026.

## Market Review

Market Review's own inference (the daily review, the weekly letter, research sessions) is not recorded anywhere today,
and it lives in another repository, so it is not changed here. To be summed with the Brief's synthesis it must append,
for each model call, one compact JSON object per line to its own `usage.jsonl`, in this shape:

```json
{"schema": "mi-inference-usage/1", "process": "market-review", "session_date": "2026-12-10", "checkpoint": null,
 "run_id": "daily-2026-12-10", "requested_at": "2026-12-10T22:05:11+00:00", "route": "claude-cli",
 "model": "<resolved model>", "response_id": null, "finish_reason": null, "calls": 1,
 "request_bytes": {"system": null, "user": null}, "context_projection": null,
 "usage_status": "measured", "usage_reason": null, "prompt_tokens_estimate": null,
 "prompt_tokens": 0, "completion_tokens": 0, "cached_tokens": null, "cache_write_tokens": null,
 "cost_usd": null, "cost_estimate_usd": null, "cost_basis": "unavailable"}
```

Use the real token counts and cost the tool reports; where it reports none, say `estimated` or `unavailable` with the
reason rather than leaving the record out. Check a file with
`PYTHONPATH=<brief>/src python -m market_brief.usage --validate usage.jsonl`.

## Aggregation

`python -m market_brief.usage <archives dir> [--from D] [--through D] [--records out.jsonl]` sums the retained receipts
and prints the totals as sorted-key JSON, plus `record_problems` (empty when every record conforms).
`aggregate(records)` lists every expected process under `processes`. A process with no record is reported as
`unrecorded`, with no cost figure: its spend is unknown, and the totals above cover only the recorded processes.
`market-review` reads `unrecorded` until it writes records.

One record is one execution (MI-ULTRAREVIEW-02-R1). A checkpoint run more than once, by a duplicate wake that skipped
or an owner's repay, gives one record per workflow run and attempt; a skipped run has no tokens and no cost, and a
repay's second paid call is counted as the paid call it was. The same receipt captured twice is read once. Two
different receipts that name the same execution stop the command with an error naming it, because neither can be
shown to be the true one. `by_checkpoint.<checkpoint>.checkpoints` counts sessions (editorial checkpoints), not runs;
`records` counts executions.

Re-run over the retained receipts (offline), the totals the earlier campaign recorded are reproduced exactly:

| Through | Paid calls | Billed | Sessions | Paid but rejected |
|---|---|---|---|---|
| 2026-12-02 | 60 | $9.887 | 32 | 5 calls, $0.844 |
| 2026-12-10 | 72 | $11.734 | 38 | 7 calls, $1.157 |

The token-price estimate sums to the same figures.
