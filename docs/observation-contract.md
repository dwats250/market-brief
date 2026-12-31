# Observation contract (`mi-observation/1`) and the participation digest — Brief side

MI-CONVERGENCE-03 WP3. Two flags, both `false` in `config/experiments.json`. Nothing here changes a figure, the page
or the analyst's context while they are off.

| Module | What it does |
|---|---|
| `src/market_brief/observation_contract.py` | Brief evidence row → `mi-observation/1`; a port of the reference validator and differencing rule; `annotate()` for flag `observation_contract` |
| `src/market_brief/participation.py` | Reads the Lab's `mi-participation-digest/1`, applies the reader gates, yields Lab rows or "not measured"; `attach()` for flag `participation_digest` |
| `conformance/mi-observation-1/vectors.json` | Shared vectors (byte-identical in Brief and Lab) |
| `conformance/mi-observation-1/brief-rows.json` | Brief-only extension: unit sets and pinned adapter outputs (`brief_rows`); split out at integration so `vectors.json` stays the foundation bytes |
| `conformance/mi-participation-digest-1/vectors.json` | Lab-authored canonical digest vectors (`produce`, `read`), byte-identical in Brief and Lab |

## Units

Every evidence row kind in the 232 retained production run archives has a contract unit:

| Brief unit / metric | Contract unit | Baseline or coverage |
|---|---|---|
| `%` returns (print, daily, 20-session) | `pct_change` | baseline = prior close / the close 1 or 20 sessions back, dated |
| `%` distance from 50DMA | `pct_change` | baseline = the fifty-session average; `session_date` = first session of the window, `value` = the average |
| `% yield`, `% rate` | `percent_yield` | — |
| `bp spread` | `bp_spread` | — |
| `bp` (1-day, 5- and 20-entry changes) | `bp_change` | baseline = the dated official entry (`window_start` for horizons) |
| `pp` relative to a benchmark | `pp` | baseline = the close 20 sessions back |
| `USD` average / close | `price` | — |
| `percentile` (10Y vol, 252 sessions) | `pct_of_members` | coverage `{n: sample_count, expected: 252}` |
| `percent change` (hourly earnings) | `pct_change` | baseline = the prior month / same month a year back, as `YYYY-MM-01` |
| `bp/day` (10Y yield volatility) | **`bp_per_day`** (proposed) | — |
| `percent` (unemployment rate) | **`percent_level`** (proposed) | — |
| `thousand jobs` (payrolls, revisions) | **`thousand_jobs`** (proposed) | baseline = prior month / revised month |

The contract's unit set is closed and the foundation owns it. The three proposed units are named and carried; the
unchanged reference validator answers `E_UNIT` for them (189 of the rows in the 232 archives; 28 in the P3 twin set). **Owner decision:** add the
three units to `mi_analytics/observation.py UNITS` (one line), or keep those rows outside the contract.

MI-CONVERGENCE-05 pins the proposal as data: `conformance/mi-observation-1/extension-units.json` (byte-identical in the
Lab) holds the three units and ten cases, each with the codes under the closed set and under the extension (a missing
or same-day baseline for `thousand_jobs`, a near-miss unit name, a closed unit unaffected). `vectors.json` is still the
foundation's exact bytes. Both validators apply the extension only when asked: `validate(o, proposed=True)`; the
default is the closed set and nothing becomes default without the owner's approval.

A month has no session: a monthly baseline is written as its first day. A window baseline (the 50-day average) is
identified by its first session. Both conventions are stated in the baseline's `basis`.

## Baseline dates

Rate horizon rows say "official entry 5 entries earlier". That text is the measurement's identity (comparison keys),
so it is not changed. The adapter reads the actual date from the row's own `window_start`; with the flag on,
`annotate()` also writes it as `baseline_date` on the row. A horizon row without a date is still refused (`E_BASELINE`).

## Session labels

The internal metric `premarket return` is identity and stays. In the 55 twin checkpoints of the P3 proof, 834 of
1,005 rows with that metric are not premarket prints (793 regular-session, 41 after-hours). The contract never repeats
the word: every print is `brief.change_vs_prior_close`, and the session phase is in the price basis
(`alpaca_iex_last_trade_premarket|regular|after_hours|overnight`), from the Brief's one phase rule (`editorial.phase`).

Every rendered label on the 232 retained pages was checked against the print's own clock (Premarket / Intraday /
Near-close vs prior close): 354 labels, 0 mismatches. The page needed no change. Two sites still show the metric
string where a reader could misread it; they are outside this package:

- the analyst's context (`context.py`, WP4): facts and the `baselines` legend carry `premarket return` at OPEN_30M (39
  occurrences on 2026-12-09). Suggested: carry `editorial.return_basis()` text, behind a flag;
- the evidence row itself: flag `session_relative_label` (existing, off) adds `basis_label`.

## Distribution adjustment as structure (MI-FOUNDATION-02-R1)

With `distribution_adjusted_prints` on, a print the distribution gate examined carries the outcome as fields, never only
as prose (Astra `d3bbfe7`: a consumer searching the "less a ..." words labelled a 100 prior, 99 trade, 2 distribution
row +1.02% split only):

| Brief evidence row | `mi-session/1` (R1 contract) | `mi-observation/1` (this adapter) |
|---|---|---|
| `distribution` = `{removed, components, verified, record}`: dollars a share removed (0 when withheld), the issuer's four components with zeros (`null` when withheld), `verified`, and `record` = the gate's decision record (`mb-distribution-check/1`: decision, reason, issuer record schema, revision, hash and admission time, provider ids and dates, every comparison) | `baseline.distribution` | `baseline.distribution` |
| `adjustment` = `split_dividend`, present only when a verified distribution was removed (`distribution_gate.adjustment_label`) | `baseline.adjustment` = `split_dividend`; a row without `adjustment` is `split` (the prior close is a split-adjusted daily bar) | `baseline.adjustment` (on examined rows); `price_basis` gains `_less_distribution` |
| `baseline` prose ("… less a $X cash distribution (…, as the issuer states)"), generated from `distribution` | reader text only: never parsed | `baseline.basis` |

Evidence admission (`evidence.distribution_problem`) refuses a row whose prose, label and structure disagree, so an
adjusted row cannot be labelled split only and a price-only row cannot read as adjusted. Rows the gate did not examine,
and every row with the switch off, are unchanged.

## Price bases stay separate

Brief bases are codes no Lab basis shares (`alpaca_*`, `treasury_*`, `nyfed_*`, `bls_*`); the Lab's are `yahoo_*`;
digest rows are `market_lab:<Lab basis>`. `subtractable()` refuses every Brief/Lab pair (P3 rerun, 24 sessions to 2026-12-09: 0 of 1,034 twin
pairs). The participation reader reads no Brief price.

## Participation digest reader

Gates (any failure → "Constituent participation: not measured", which is the Brief's behaviour today):

| Code | Rule |
|---|---|
| `E_SCHEMA` | `schema` exactly `mi-participation-digest/1` |
| `E_PRODUCER` | `source.producer` is `market-lab` |
| `E_SESSION_DATE` | digest `session_date` = Brief session date |
| `E_AS_OF`, `E_AS_OF_AFTER_CHECKPOINT`, `E_AS_OF_STALE` | `as_of` has an offset, is not after the Brief's `target_time`, and not more than 20 minutes before it |
| `E_PREMARKET` | `as_of` before 09:30 ET on the session date (defensive: the Lab must not emit premarket breadth) |
| `E_BASIS` | `basis.price` and `basis.baseline` present |
| `E_BASELINE_DATE` | a date in `basis.baseline` is the exchange session before `session_date` |
| `E_BREADTH:<idx>`, `E_COVERAGE:<idx>` | SPX and NDX present, finite figures, integer counts, `n/of >= 0.90` (integer test) |
| `E_SPREADS` | the four spreads present and finite |

With the flag on, an admitted digest adds eight `page_only` rows (advancers share and median member per index, four
spreads) under source `market-lab`, which is not a permitted analyst source: the analyst's context is unchanged. The
page's evidence ledger lists them, labelled "Market Lab". The digest location is `data/participation/digest.json`
(how it arrives there is the integration step's decision). Expected timing: OPEN_30M (10:01 ET) admits the Lab's
OPEN30 (10:00 ET); CLOSE_1M (16:01 ET) never admits the Lab's CLOSE (16:05 ET, after the checkpoint).

The Lab is expected to state its baseline close date in `basis.baseline` (e.g. "previous regular-session close
2026-12-05"); the adapter takes that date for the contract baseline.

## MI-CONVERGENCE-05 WP2: component times, identity, the OPEN_30M view

**Digest `/2`.** The Lab's `mi-participation-digest/2` carries a time on every component (each index's breadth, each
spread, each index move) and states `as_of_oldest` and `as_of_newest`. The reader admits `/1` exactly as before and `/2`
with these gates:

| Code | Rule |
|---|---|
| `E_AS_OF`, `E_AS_OF_RANGE` | every component has a usable time; the stated oldest and newest equal the components' |
| `E_AS_OF_AFTER_CHECKPOINT` | any component after the Brief's own checkpoint refuses the **whole** digest |
| `E_AS_OF_STALE` (per component) | a component more than 20 minutes before the checkpoint is "not measured" on its own; the others stand. With none left, the block is not measured |
| `E_COVERAGE`, `E_BREADTH`, `E_NUMBER` (per component) | below 90%, an incomplete or non-finite figure: that component alone is not measured |
| `E_IDENTITY` | `record_sha256` is 64 lowercase hex, `record_schema` is `market-lab-observation/<n>`, `checkpoint` is a Lab checkpoint (applies to `/1` too) |
| `E_CHECKPOINT_BINDING` | the Brief edition's checkpoint can read the digest's: `OPEN_30M` reads `OPEN30` and nothing else (checked when the edition states its checkpoint) |
| `E_RECORD_ERROR` | the source record's own errors name the tape or breadth lane |

Why whole-digest refusal for the future and per-component for the rest: a component dated after the Brief's own
checkpoint shows the producer's cut was wrong, so none of the block is trusted; staleness and coverage are honest
properties of one component and the reader can say which. `/1` has one `as_of` (the oldest time), so it cannot show a
later tape print (B-1); the shared vectors (`conformance/mi-participation-digest-2/vectors.json`) include that case.
The block records the producer (`origin`: `github-lab`, `host:<name>`, `unrecorded`) with the run and capture time.

**The view.** `participation.section(digest, packet)` returns everything the page needs, or `None` outside `OPEN_30M`
(the only edition the frozen gates let a Lab digest serve): figures as numbers and display strings, each component's
clock, the rule's verdict, concentration and tails, a plain "not measured" reason when a gate fails, the source line
and the exact values. Template `_amon_participation.html.j2` (variable `participation_view`) draws it with CSS
`_amon_brief_participation.css`; neither is referenced by a committed template. The lead wires the section behind a
flag `participation_section` (off).

**The rule `participation-rule/1`** sets the direction of the Lab's own index fund (SPY, QQQ, from the same frame as the
spreads, never a Brief print) against the share of members rising. Declared constants: a move under 0.10% is flat;
40% or fewer rising is weak breadth, 60% or more strong; a rising index with weak breadth or a falling one with strong
breadth is a divergence, direction and breadth that agree a confirmation, anything between mixed. Concentration is the
equal-weight fund minus the cap-weight fund (RSP minus SPY, QEW minus QQQ): beyond 0.25 pp either way, the larger
weights or the equal weights led. Tails are the members beyond +/-1%, "wide" from 50% and "tight" up to 20%. The full
distribution is not in the record, so no standard deviation is claimed. The rule does not use the median stock minus the
index (Market Review's finding that this line mostly tracks semiconductors). Thresholds are tested at their boundaries.
Version `/2` leaves a reading open that the payout of a fund listed for the day could change (`PAYOUT_MAX_PCT`). `/3`
does the same where a payout is not known not to be due: SPY on every day after its dates end, and QQQ, whose issuer's
dates were never held, from the 15th of March, June, September and December to the end of the month. On other days a
payout of QQQ would not be seen.

**Replay.** `tools/participation/replay_open30.py` runs every retained OPEN30 variant of each session through the Lab
producer and these gates at that session's Brief OPEN_30M target time and writes the table.

**Round 2: the lines the section speaks.** The concentration line is direction-aware. It gives both legs from the Lab's
own figures (the cap-weight fund's move, and the equal-weight fund's move, which is that move plus the spread) and no
cause. In a decline a cap-weight fund ahead means the largest weights fell *less* than the typical member, so the index
understates the decline; it does not mean they carried the move. Six cases (index up, down or flat, by which fund was
ahead) plus "within 0.25 pp" are tested at the 0.10% direction band and the 0.25 pp edge. With no index move in the
digest the line states only which fund was ahead. The line under the figure is one joint sentence: the two indexes
agree (both show the same thing) or read differently, naming what an index move hides ("a flat index that hides weak
breadth"). It is empty when only one index is measured.

**Dated reference on a carried edition.** `participation.carried_reference(digest, packet, origin, reason=None)`
returns a `kind: "carried_reference"` view, or None. `origin` is the carried interpretation's origin (`checkpoint`,
`target_time`, `run_id`). It is returned only for a later checkpoint of the same session whose origin is OPEN_30M. The
digest goes through the same gates against the origin's target time, never the later edition's, so a Lab file that
postdates the analysis is refused there even though the later edition's own clock would have admitted it. Not
measured returns None: a carried edition says nothing. The view is one dated line per measured index, the Lab clock, a
note that it is the opening reading and not a current one, and `route` (`<session>-open-30m`) for the link. The partial
renders it as a short block when `participation_view.kind == "carried_reference"`.

**Round 3: what the labels did not tell you.** (1) A /2 digest carries `source.captured_at`, the moment the Lab's
process started. The reader refuses the whole digest when it is missing, has no offset, or is after the checkpoint
instant (`E_CAPTURED_AT`, `E_CAPTURED_AFTER_CHECKPOINT`), for the section and for the carried reference (judged at the
origin instant). The component `as_of` labels are the start of the 5-minute bar still forming and the price is the last
trade at fetch time, so the labels alone cannot prove a price was read before the checkpoint. Decision: no other field
in the record bounds the fetch time (`collection.delay_min` and `collected_at` describe the start, not the downloads),
so a digest with no usable `captured_at` is not measured. Because the start is not the end, an admitted digest carries
the limitation `FETCH_END_NOT_RECORDED` (seconds between capture start and the checkpoint), printed as a plain sentence
in the disclosure, and the source line gives the capture time. No margin is assumed. Proposal for the Lab (docs only,
nothing changed in the collector): record the fetch completion time per lane in the observation, so the reader could
prove it. (2) Plausibility ranges, declared constants shared with the Lab: a share 0..100, tails and the quoted count
within the members, `of` within 5% of the nominal membership (503, 101), and an index fund move, member median or mean
or relative spread within 25 points (the S&P 500's worst day on record is about -20.5% and trading halts at -20%). A
component outside them is "not measured" with reason `E_RANGE`; nothing is clamped. The same ranges gate /1 on the
attach path. (3) `section` and `carried_reference` do not present a /1 digest as measured (`E_NO_COMPONENT_TIMES`): it
has one time for the whole block. The `participation_digest` attach path still reads /1. (4) A /2 index move may carry
the equal-weight fund's own move (`equal_weight: {symbol, pct}`), additive and optional. The concentration line uses it
only when it agrees with the stated spread to rounding (0.02 pp) and never derives it from the spread, because the two
are rounded separately; without it the line gives the gap and who did better. (5) The concentration line has an
explicit case for every sign combination: both legs in the same direction (fell or rose less or more), opposite
directions ("the two moved in opposite directions, so the index move does not show the typical member's direction"),
one leg flat, and a flat index.

## Rollback

Flags off (default) = no behaviour change. Code: `git revert` the WP3 commits; the two modules and the conformance
files are new, the `cli.py` hook is six lines and `experiments.py`/`config/experiments.json` gain two names.
