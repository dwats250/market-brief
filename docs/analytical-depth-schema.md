# Proposed narrative contract `market-brief.narrative.v3` (analytical depth)

Status: proposed, implemented behind `analysis.depth_fields` (off), **not evaluated with a model**. Everything below
is proven offline against synthetic narratives and the production validator; whether a model fills these fields well,
and whether they make the brief more useful, is not known. Code: `src/market_brief/synthesize.py` (`DEPTH`,
`validate_depth`), `src/market_brief/continuity.py` (the carry), `prompts/synthesis-depth.md` (the instruction).
Tests: `tests/test_mi_conv_05_wp3a_depth.py`.

With the flag off the contract is exactly v2, the prompt and request bytes are unchanged, and a v3 narrative is
rejected. With it on, `schema_version` is `market-brief.narrative.v3` and a `depth` object is required. Every field
inside it may be empty or say "not testable": nothing is forced, because a forced field is an invented one.

## Fields

Reader labels: **Observed** is an evidence figure; **Our read** is the analyst's interpretation; **Open test** is
what would settle it; **Not observed** says a thing was looked for and was not there. The last column names the Director
requirement the field answers (R1 to R17 of `recon/R2-analysis-inventory.md` section 3: R1 synopsis, R2 falsifiable
questions and verdicts, R3 materiality, R5 rival, R6 unresolved when unscorable, R7 what would alter the read, R9
evidence labels, R10 and R13 rival and falsifier, R12 what changed and a visible response, R14 dated rival, R15
retrospective assessment). R16 (single observation, no causal language) governs every text.

| Field | Shape and limits | Purpose (reader label) | Validator rule | Rule |
|---|---|---|---|---|
| `read` | `carried_id` (a prior read, or null), `status` (new, held, weakened, mixed, not_testable), `text` (at most 180), `evidence_ids` (0 to 4) | The one standing interpretation the brief makes (Our read) | Cited ids must be supplied evidence. `held`, `weakened` or `mixed` needs a `carried_id` that the prior state holds. | R1, R2, R9 |
| `rival` | `text` (140), `favored_by` (100), `evidence_ids` | The best competing explanation and the observation that would favour it (Open test) | The explanation and what would favour it come together or not at all. | R5, R10, R13 |
| `counterevidence` | up to 3 of `evidence_id`, `note` (100) | Evidence against the read (Observed) | Must be supplied evidence and may not repeat the read's own support. | R5, R13 |
| `changed_since` | up to 2 of `comparison_id`, `effect` (supports, weakens, neutral), `text` (140), `evidence_ids` | What moved since the previous edition and which way it pushes the read (Observed, then Our read) | `comparison_id` must be a supplied comparison. | R1, R2, R5 |
| `expectation` | `state` (scheduled_known, new_since_previous, not_observed), `text` (140), `evidence_ids` | What is due next, or the plain statement that none was observed (Not observed) | May cite only calendar events or release-frequency rows. | R3, R12 |
| `breaks_if` | `condition` (120), `horizon` (a stated horizon or `EVENT(id)`), `evidence_ids` | What would end the read (Open test) | Horizon must be a known one; the condition cites supplied evidence. | R2, R7, R13, R14 |
| `prior_calls` | up to 2 of `carried_id`, `verdict` (held, weakened, mixed, not_testable), `reason` (120), `evidence_ids` | A verdict on the previous edition's read | A carried read needs a verdict and the read's `status` must equal it. A prior read the context marks not assessable allows only `not_testable`. | R2, R6, R15 |

Rules that apply to every depth text, whichever field (`read`, `rival` and `favored_by`, `counterevidence` notes,
`changed_since`, `expectation`, `breaks_if`, `prior_calls`), through one function (`synthesize.depth_language_problem`):

- Pricing and expectation claims are rejected, because the Brief admits no market-implied data: "priced in", "pricing
  in", "prices in", "priced for", "already in the price", "the market / traders / investors / analysts / economists
  expect(s), anticipate, are betting on, are positioned for, are discounting", "futures", "FedWatch", "consensus",
  "whisper", "odds", "market-implied".
- Trade advice is rejected: buy and sell (the v2 rule), adding or trimming, overweight and underweight, "go / be /
  stay long or short", long or short positions, shorting, take profit, stop-loss, and "worth / consider / time to /
  should" followed by add, trim, buy, sell, hold, own, reduce, increase, rotate, hedge and similar. "Sell-off" is
  exempt, and descriptive uses such as "short-dated yields" or "the long end" are not matched.
- Causal wording is rejected unless at least two distinct observations are cited by that text (R16). The vocabulary
  covers because, caused, due to, driven by, drove, led to, as a result of, owing to, thanks to, on the back of, in
  response to, in reaction to, weighed on, lifted, fuelled, sparked, triggered, pushed up or down and similar. A
  `counterevidence` note names one observation by construction, `expectation` and `breaks_if` cite what they cite, so
  causal wording in a note is always rejected and in the others only on fewer than two observations.
- Numbers in depth text pass the same placeholder rule as the rest of the narrative: a figure is not typed, it is
  cited.
- Every cited id must be in the context the analyst was sent (`supplied_ids`), and a frozen interpretation carried to
  a later edition is checked against its own edition's supplied set.

These are **lexical screens**. They match wordings, not meaning, so they cannot be complete: a paraphrase passes, and
some descriptive sentences that use a listed word on one observation ("the survey lifted ...") are rejected. They have
**never been run against model output**; their only evidence is the synthetic accepted and rejected sentence sets in
`tests/test_mi_conv_05_wp3a_depth.py`, including the sentences an independent review found accepted by the first
version.

## The carry

`continuity.read_record` stores the standing read in the edition state (`assessment["read"]`) only when the narrative
holds depth. The next edition's prior state shows it, with `evaluability` (can the supplied evidence settle it?), so
the analyst can assess it in `prior_calls`. A refresh or a carried edition carries the read unchanged. The read id is
stable while it is continued (`read-<run id>` for a new one; `origin_run_id` is the first edition's) and assessments
accumulate. No prose from an earlier brief is carried, only this structured record.

**Rollback.** With `depth_fields` off the stored read is not admitted (`admit_prior_state`): the next request equals the
request built from the same bundle with every depth key removed, and no edition or refresh written afterwards carries
it. It is dropped at admission, not rewritten in storage: the bundle's close pointer keeps it, dormant, until the next
close writes a new handoff (a close accepted with the flag off carries none). Turning the flag on again before that
close would admit it again; after it, a new read starts. Rollback needs no data migration.

## What this cannot show without a model evaluation

- Whether a model fills the fields truthfully and usefully. The validator checks form, citation and forbidden
  language, not whether a rival is a good rival or a verdict is right.
- `expectation.state = new_since_previous` cannot be verified mechanically: the validator cannot know the analyst's
  claim that an event is new.
- The headline and the take are still not scored by anything here.
- The grammar size under the provider's strict structured-output mode is untested: the v3 contract is larger than v2
  and may be refused or slowed. The dry run measures request size (about 6,000 B more than tabular, largest request
  52,573 B against the 64,000 B limit) but not the provider's schema limits.
- `changed_since` overlaps `changes`; whether both are worth the space is a question for the paid comparison.
- The completion length of a depth response (assumed 2,500 tokens in the plan) is a guess.

The evaluation that would settle these is the depth arm of `tools/eval/harness.py` (not run).
