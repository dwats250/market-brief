# Activation dependencies

One sheet for the owner: every switch that exists in the integrated tree and is **off**, what turns it on, what has to be
true first, what shows it worked, and the way back. Facts only, taken from the code in this tree and from the packets
named in the last column. Anything not verified is marked **not verified** and says why. Nothing in this document
activates anything; every switch below is off in the committed files (`MB_ARCHIVE_PUSH` and `MB_ARCHIVE_REPO` are
unset, `MB_ARCHIVE_TOKEN` does not exist).

## Ids used

| Id | Where | Meaning |
|---|---|---|
| G0–G9 | AH-AUTOPUBLICATION-01 `ACTIVATION-GATES.md` | Gates before automatic publication: G0 accept the design, G1 land it, G2 archive v2 live, G3 editorial acceptance of reconstructed data-only wording, G4 authorise the shadow period, G5 ten-session shadow comparison accepted, G6 rollback pin re-issued for the release tree, G7 publication handoff verified, G8 flip `automatic_publication`, G9 a publisher (not built) |
| C1–C8 | MI-ARCHIVE-PRODUCTION-01 consolidated receipt | Archive decisions: C1 merge the push step (off), C2 coverage rule, C3 a failed push turns the audit red, C4 one-run-late receipts, C5 create and seed the private repository, C6 create the credential, C7 activate `MB_ARCHIVE_PUSH`, C8 keep manual capture for a week. Not to be confused with the shadow-comparison criteria C1–C6 inside G5 (`docs/amon-autopublication.md` section 6) |
| B1, B2 | same receipt | B1 merge archive v2, B2 keep the half-written-file cleanup |
| O1–O10 | MI-CONVERGENCE-03 `DECISIONS.md` | Owner decisions: O1 merge order, O2 durable storage, O3 vectors split, O4 three missing units, O5 Lab labels, O6 participation digest, O7 historical data-only editions, O8 paid evaluation of the projected context, O9 editorial read of early editions, O10 collectors |
| B-n | MI-CONVERGENCE-03 `BACKLOG.md` | Residual items (B-1 digest `as_of`, B-6 data-only wording, and so on) |

## 1. Private archive push (workflow; off)

Read by `.github/workflows/schedule.yml` step `archive_push`. The only `vars.` and `secrets.` the push uses.

| Switch | Kind | Off now | What turns it on | Must be true first | What verifies it | Rollback |
|---|---|---|---|---|---|---|
| `MB_ARCHIVE_PUSH` | repository variable | Unset. The step condition is `vars.MB_ARCHIVE_PUSH == 'true'`; any other value, or unset, skips it. With the step removed the workflow is line for line what it was (pinned by `tests/test_archive_push.py`) | Set the variable to exactly `true` (C7) | C1 (step merged, already on the integration tree), C5 (private repository created and seeded: `docs/run-archive-v2.md` checklist steps 1, 5 and 6, including a restore drill), C6 (token), `MB_ARCHIVE_REPO` set. B1 (archive v2) is not required for the push to work, but G2 wants it live before anything relies on it | Run log shows the step's JSON with `"state": "archived"`; the run's receipt has `archive_push.state` `archived`; the archive repository has a commit `Archive <CHECKPOINT> <run id>`; the second run's push carries the first run's receipt; `archive_store.py status` exits 0; the daily audit prints an `ARCHIVE /` line with no `ARCHIVE FAILURE`. One deliberate forced-failure run must leave the run green (C7). Keep the weekly laptop capture for a week and one more restore drill (C8). **Not verified:** nothing has run on GitHub Actions or against github.com; the first activated run is the first real test | Delete the variable. The step is skipped from the next run; receipts lose `archive_push`, the audit loses its `ARCHIVE` line. The page, continuity bundle and 30-day artifacts never depended on the archive |
| `MB_ARCHIVE_REPO` | repository variable | Unset | Set to `OWNER/NAME` of the private archive repository (C5/C6) | The repository exists, is private and is not the Brief repository (the step refuses otherwise, before any git command) | A push that reaches `Archive ...` commits; a misconfiguration fails visibly (`not configured`, `could not be confirmed private`) | Delete the variable (push then fails visibly if the switch is still on: switch off first) |
| `MB_ARCHIVE_TOKEN` | repository secret | Does not exist | Create a fine-grained token on the archive repository only, Contents read and write, with an expiry (C6), and store it as the secret | The repository exists | The token never appears in a URL, argv, file or log (offline test against an authenticated local git server). An expired token is a failed push, visible as above | Delete the secret, after switching the push off |

The seed no longer puts a token in an environment variable: it is built in a local bare repository and pushed with git's
own GitHub sign-in (`docs/run-archive-v2.md`, step 5).

New in this tree (MI-CONVERGENCE-05 WP1), visible only once the push is on: a sweep that finds the
same older artifact's content bad (digest mismatch, not a zip) three times quarantines it (named on the audit's
`ARCHIVE /` line, not a failed push; a failed download never counts and is retried and reported incomplete on every
push), and artifacts GitHub lists without a
digest are accepted, marked and counted. Neither adds a switch.

## 2. Automatic publication and historical editions (repository files; off)

| Switch | Kind | Off now | What turns it on | Must be true first | What verifies it | Rollback |
|---|---|---|---|---|---|---|
| `automatic_publication` | `experiments/amon-hen/autopublish.json` `flags.automatic_publication` | `false`. Read only by `market_brief.amon_publish` when an operator runs it: no workflow, schedule, collector or CLI path reads it | An owner-reviewed commit that flips it to `true` in the same change that names the tree (G8) | G0 accept the design; G1 land it in the stated order; G2 archive v2 live (B1) with `archive_v2_dependency.latest_v1_session` no longer advancing; G3; G4 authorise the shadow period; G5 ten consecutive closed sessions with shadow C1–C6 true and zero anomalies (a retrospective run does not count); G6 rollback pin re-issued for the release tree; G7 `autopublish.py verify --for-publication --rebuild` exits 0 on a clean worktree in `publish` mode with no hold; G9 a publisher (new infrastructure, not part of any candidate) | G7's exit 0 and handoff sha; G5's `shadow_compare.py` report; G6's `autopublish.py rollback-check` exit 0 against the re-issued pin. **Not verified on this tree:** that `rollback-check` passes (the AH-AUTOPUB receipt records that it fails by design on any release tree that differs from the pinned launch; this integration tree has a different served tree). **Not verified:** the shadow comparison over the retained sessions on this tree | Flip the flag back to `false`; build with `--manifest experiments/amon-hen/replays.json` (the hand list). Previous tree stays up |
| `data_only_editions` | desk flag, `experiments/amon-hen/desk-flags.json` `flags.data_only_editions` | `false`. Read only by `market_brief.amon_ledger` (a value that is not exactly `true` reads off) | A reviewed edit to the file; review builds can use `--desk-flags` without editing it | G3 (editorial acceptance of the reconstruction wording for editions rebuilt after the fact) and O7 (approve after the wording fix, B-6): historical data-only pages say no analysis was accepted but not that no page was published that day | `python -m market_brief.amon_ledger` over the retained archives: flag on adds `data_only_unpublished` editions. **Verified in this work (WP1):** over the 241 retained archives, flag off gives 217 admitted (47 analysis, 166 carried, 4 data-only), flag on gives 224 (the same plus 7 `data_only_unpublished`); both with the 24 refused reduced to 17. The earlier release scan and link check (`0 findings`, `41,529 links, 0 broken`) were recorded on MI-CONVERGENCE-03's integration and **have not been re-run on this tree by WP1** | Leave or set the flag `false`; nothing reconstructed is served |

## 3. Presentation and analyst candidates, `config/experiments.json` (off unless the row says **On**)

Read at run time from that file only (`market_brief.experiments`; no environment variable, no network). A value that is not
exactly `true`, a missing entry or an unreadable file reads as off. Turning one on is a reviewed edit of the committed
file; a run's `metadata.experiments` lists the flags that were on (only when there are any), so a page's provenance names
them. Rollback for every row: set the flag back to `false`; the next run reads it. Flag-off output is pinned byte-identical
to the base by each flag's own tests. For the two distribution switches that claim is narrower:
`tools/eval/distribution_off_identity.py` shows that with both off the legacy page, its Markdown, the Amon Hen page, the
glance view, the archived glance block and two stubbed collection drives (in session, and after the close with a
recovered close trade) are byte-identical to `origin/main` (`f759cb6`): re-run for MI-FOUNDATION-02-R1 over the 36
retained runs of Dec 14–17 (36 rendered, 0 refused, 75 lines, `cmp` identical).
**Not identical, and not switched: evidence timestamps.** Since R1 a new run stamps each provider response when it
arrives (Astra "Clocks"): the daily history and daily source by the bars response, a recovered close trade by its own
lookup, the intraday source by the last input it needed. So `retrieved_at` values in evidence (and any page text that
prints a source's check time) differ on new runs with both switches off; the proof removes `retrieved_at` before
comparing.
Retained artifacts are not rewritten: their unknown or bounded times stay as they are.
It does not cover receipts or the receipt audit either, which change in this tree with no switch (DB-02, below), so
turning both distribution switches off does not restore `origin/main` behaviour as a whole.

| Flag (section) | What it changes when on | Decision / prerequisite | Verified by |
|---|---|---|---|
| `observation_contract` (`flags`) | Adds `contract_unit` and `baseline_date` to each observation row (`annotate`, additive). `docs/observation-contract.md` | O4: three units (`bp_per_day`, `percent_level`, `thousand_jobs`) are outside the contract, 189 rows across 232 archives answer `E_UNIT` until the foundation adds them; O3 keep the vectors split | `tests/test_mi_conv_03_wp3_*`. Flag-off identity recorded in MI-CONVERGENCE-03; **not re-run by WP1** |
| `distribution_adjusted_proxies` (`flags`) | Compares the Global Equity Proxies line with the previous close less a cash distribution going ex this session (MI-INTEGRITY-01-R1, backlog DB-01), only where the price provider's record and an admitted issuer record (`config/issuer_distributions.json`) agree on the ex-date, the payment date, every component the provider states and the total, each within $0.0005 a share, with no split that day (where the provider files one amount for parts the issuer splits, such as income and return of capital, they are compared at that level and the basis says so) (`distribution_gate`, MI-FOUNDATION-02). R1: an amount on a component the issuer states as zero, capital gains filed both split and unsplit, a record id listed two ways, a payment or processing date that differs (matched separately), or an issuer record that fails admission (below) also withholds. Otherwise the change stays the price change, is not ranked, and says why; the heading names those funds. The record keeps the gate's versioned decision records (`distribution_checks`, `mb-distribution-check/1`) and is marked `issuer-checked`; a record from the provider-only code (`checked`) is shown as the provider listed it, never as issuer-confirmed. With the switch on and the lookup failed, the fine print dates the fall to the ex-date. Off, the line is labelled a price change, not adjusted for distributions | One more request per run to the existing price provider (`/v1/corporate-actions`), shared with the row below: owner authority, a separate release, and issuer records admitted from the issuers' own per-share tables (none is retained: the file ships empty, so with the switch on every distribution would still stay in the price change). On Dec 15, 2026 the provider held only the capital-gains part of EWY and EWT in an answer with no further page | `tests/test_distribution_gate.py`, `tests/test_distribution_basis.py`; offline check of a saved answer and a candidate record file: `python -m market_brief.distribution_gate` (below). **Not verified:** a live answer, a real issuer record |
| `distribution_adjusted_prints` (`analysis`) | The same gate for the intraday prints the analyst reads. An adjusted row carries the adjustment as structure, `distribution` {removed, components, verified, record} and `adjustment: split_dividend` (set from that structure only), and its `baseline` prose is generated from it, so it is a different measurement from a price-only row and the two are never compared; evidence admission refuses prose, a label or structure that disagree, and the equity table reads the structure (mapping: `docs/observation-contract.md`). An adjusted row's `retrieved_at` is no earlier than the distributions answer. A distribution the gate withholds leaves the row price-only, its reason and the equity table say so, and the price source is DEGRADED. Daily, twenty-session and 50DMA rows stay price-only | As above, and acceptance that the analyst's inputs change on ex-dates, and the same table notes in Amon Hen, which renders these rows with its own copy. A failed lookup or an undated record marks the price source DEGRADED | As above |
| `distribution_context` (`analysis`) | Disclosure only (MI-CHRISTMAS-01, DB-01): on a session with a listed ex-date, or the session after one, the analyst's saved context gains `distributions` {funds, note} from `config/ex_dates.json` (`ex_dates.analyst`). About 1.1 to 1.3 KB; on every other day the request is unchanged. No number moves and nothing is fetched | **On** since the release of Dec 21, 2026. Its effect on the analysis is unmeasured until live editions are read. Rollback: set it to `false`; the next request is then built as before | `tests/test_ex_dates.py`: exactly one key is added, off is identical |
| `distribution_note` (`flags`) | Disclosure only, Amon Hen Brief only: on an ex-date, and on the next premarket page when it shows that day's changes, one note beside the opening moves and a pointer under the sector table, and a standing "Payouts" entry in the reader guide (`ex_dates.reader`). Needs the flag **and** `distribution_note.from_session` (a date) in the same file; sessions before it never change | `from_session` later than the last published session. Dates are kept in `config/ex_dates.json`: add a record before its session reaches a reader and never edit one, because every edition is rendered again from the table. The table ends 2026-12-31 | `tests/test_ex_dates.py`; publisher rebuild with a future `from_session` equals the published assembly |
| `participation_digest` (`flags`) | Attaches the Lab's participation digest, or "not measured", as page-only rows (`participation.attach`) | O6: (a) nothing transports the digest to `data/participation/digest.json`, (b) the digest `as_of` is the oldest of its parts (B-1: fix before turning on), (c) only OPEN_30M can admit a Lab digest under the 20-minute and not-after gates; D5 one Lab producer; also B-2, B-4. Needs the Lab side (see section 4) | `tests/test_mi_conv_03_wp3_participation.py`, `..._pipeline.py`. Recommendation recorded: hold off until (a) and (b) are decided |
| `context_projection` (`analysis`) | The synthesis request's user message uses the exact tabular layout (type-strict, order-strict, falls back to canonical on any mismatch); the saved `analyst_context.json`, its hash and the validator are unchanged; re-admission rebuilds from the layout recorded with the attempt (`docs/analytical-depth.md`) | O8: no paid evaluation has been run, so the layout's effect on analyst quality is unmeasured. The harness worst case for all 54 calls ($13.41) exceeds the $10 cap; a run needs `--max-calls 40`. Recommendation: keep off until evaluated | `tests/test_mi_conv_03_wp4_*`, `tests/test_mi_conv_05_wp3a_projection.py`; lossless 54/54 retained requests; flag-off identity: `tools/eval/wire_identity.py` over 53 retained archives (whole payload, attempt and model records) and the narrower `tools/eval/flag_off_identity.py` over 54 requests |
| `usage_record` (`analysis`) | Each synthesis attempt that got a response gains a `usage_record` in the attempt/model record | No owner decision id in the packets WP1 was given. **Not verified:** whether one is required | `tests/test_mi_conv_03_wp4_*`; `docs/analytical-depth.md` |
| `session_basis_labels` (`analysis`) | An intraday print in the analyst's context is labelled `session return` or `after-hours return` in place of `premarket return` (B-3); only the metric label changes | Owner decision not yet requested. Changes the paid request, so it belongs with the O8 evaluation | `tests/test_mi_conv_05_wp3a_accounting.py`; flag-off identity as for `context_projection` |
| `raised_input_limit` (`analysis`) | A synthesis request over its edition's `input_limit_bytes` (64,000) is sent, up to `input_limit_raised_bytes` (80,000, `rich` and `opening` profiles), instead of refused. Nothing is ever cut in either state. A request within 64,000 bytes is the same bytes on or off | **On** in the release that carries this line. The limit is a cost choice, not a provider limit (docs/analytical-depth.md, section 5). Over the limit a premarket run publishes nothing. No request above 64,000 bytes has been sent before this release, so the first one is unproven. Rollback: set it to `false` | `tests/test_raised_input_limit.py`; 68 of 68 retained requests (2026-11-03 to 2026-12-21) identical on and off |
| `depth_fields` (`analysis`) | The contract becomes `market-brief.narrative.v3` with a `depth` object (read, rival, counterevidence, changed-since, expectation, breaks-if, prior calls) and a prompt addendum; the standing read is carried to the next edition (`docs/analytical-depth-schema.md`) | **Never produced or scored by a model.** Needs a paid evaluation (worst case $14.10 for 54 calls, 38 fit $10) and a check that the provider's structured-output mode accepts the larger schema. The wording screens are lexical and cannot be complete. Rollback: with the flag off a stored read is not admitted into any request or new state | `tests/test_mi_conv_05_wp3a_depth.py` (rollback test included) |
| `macro_relationships` (`flags`) | Native page only: 2s10s history path, nominal = real + compensation contribution view, policy and funding sentence, rates beside metals and equities on one daily clock, source lines (`docs/editorial-macro-support.md`) | Design authority: the new component variants (`spreadfig`, `contribfig`, `alignfig`) are proposals under AH-DESIGN-STANDARD-01, not accepted design | `tests/test_mi_conv_05_wp4_macro.py`; flag-off publication build byte-identical to `aee01a8` |
| `participation_section` (`flags`) | Native page only: the OPEN_30M participation section and, on carried editions, a dated reference to it, read from a digest file per session | O6a: nothing transports a digest in production; the reading desk reads a named folder (`amon_replay --participation`). D5 one Lab producer. Design authority: the participation scale is a proposal | `tests/test_mi_conv_05_wp2_*`; shared vectors `conformance/mi-participation-digest-2/` |
| `analysis_depth` (`flags`) | Native page only: what changed against the preceding edition and the analysis, how the prior read was judged, cited prints under expired watches, cross-session inheritance, earlier calls (`docs/analysis-continuity.md`) | None beyond owner acceptance of the reading. Built from retained records only; states no score | `tests/test_mi_conv_05_wp3b_*`; flag-off publication build byte-identical to `aee01a8` |
| `brief_composition` (`flags`) | Native page only: recomposes the page (on a page carrying an earlier read, the read under its own clock with the latest prints inside its editorial unit; standouts after the Take; What matters next holding only what is still ahead; one equity-market section with one column key; relationship heads in Macro & rates; the record of what has passed with the continuity tally) from views it already holds (`docs/brief-composition.md`) | Owner acceptance of the reading, of three proposed component variants (MI-BRIEF-COMPOSITION-01) and of the latest-prints figure and the phone spacing scale (MI-BRIEF-COMPOSITION-02, R1). Arranges whichever of `macro_relationships`, `analysis_depth`, `participation_section` are on; adds no measurement | `tests/test_mi_brief_composition_01.py`, `tests/test_mi_brief_composition_02.py`; flags-off build byte-identical to `aee01a8`; the three earlier flags on without this one byte-identical to `7a1f8b0` |
| `source_health_gate` (`flags`) | Skips the paid synthesis when both Alpaca price sources are down, and a refused refresh records the refusal that decided it (`cli.py`) | WP2-B candidate (MI-WEEKEND-01). **Not verified:** its decision record is not in the packets WP1 was given | `tests/test_source_health_gate.py` |
| `session_handoff_line` (`flags`) | Adds the session handoff line to the page: trading date, the stage the newest print belongs to, its own time and basis, and the anchor its return is measured against (`editorial.handoff_line`) | WP2-B candidate. **Not verified:** decision record not in the given packets | `tests/test_session_handoff_line.py` |
| `continuity_line` (`flags`) | Adds "Since the last page: ..." computed from the stored previous block (`editorial.continuity_line`) | WP2-B candidate. **Not verified:** decision record not in the given packets | `tests/test_continuity_line.py` |
| `session_relative_label` (`flags`) | Adds `basis_label` to placeable intraday prints; additive, no existing field changes (`editorial.label_return_bases`) | WP2-B candidate. **Not verified:** decision record not in the given packets | `tests/test_session_relative_label.py` |
| `synopsis` (`flags`) | Prints the opening synopsis and "What changed our read?" built from the analyst's own output (`synopsis.py`, `editorial.view`) | WP2-B candidate. **Not verified:** decision record not in the given packets | `tests/test_synopsis.py` |
| `session_timeline` (`flags`; display settings in the `session_timeline` section) | Renders the market session timeline partial | MI-WEEKEND-02 candidate. **Not verified:** decision record not in the given packets | `tests/test_session_timeline.py` |

The page-side flags change what a reader sees: after turning one on, inspect one rendered page of each affected kind.

### Issuer records: admission, and checking a candidate before it (MI-FOUNDATION-02-R1)

`config/issuer_distributions.json` is schema `mb-issuer-distributions/2` and ships **empty**; nothing is admitted by this
work. A record is admitted only with (owner decision 3, Astra `d3bbfe7`): currency, an explicit `split` (omitted is not
`null`), income, return of capital, short- and long-term gains (zeros stated), total, payable date, the ex-date and
figures from the issuer's own per-share record (`source.kind: issuer_per_share`), the `sha256` of the original bytes
(retained privately, never committed), `retrieved_at` ≤ `admitted_at` ≤ the run, and a revision chain (n+1 supersedes
n, admitted later; a correction is a new revision, never an edit; a run uses what was admitted by its own time).

To check privately retained records for SPY (ex Dec 18) or the eleven sector funds (ex Dec 21) before admitting any:
`python -m market_brief.distribution_gate ANSWER.json --day 2026-12-21 --records CANDIDATE.json --as-of <run time>
--original <retained document> [--original ...]` (offline; `ANSWER.json` a saved provider answer). Exit 0: every record
admissible, its hash among the originals, every distribution removed; 1 withheld; 2 answer refused; 3 a record not
admissible or no original matches its hash. Whether the document supports the figures stays a human check.

## 4. Lab switch (not in this repository)

| Switch | Kind | Off now | What turns it on | Must be true first | What verifies it | Rollback |
|---|---|---|---|---|---|---|
| `LAB_OBSERVATION_LABELS` | Lab workflow environment (`lab.yml` `env`) plus a repository variable, in the Lab repository | Off, per the MI-CONVERGENCE-03 receipt | An owner edit to `lab.yml` env plus a repository variable (O5) | D5 one Lab producer (recommendation: approve after it); when it goes on, remove the foundation's A-04 and D-04 strict xfails | Receipt: byte-identical to Lab `31f6cba` across all 36 committed dates when off. **Not verified here:** this repository contains no reference to the name (searched `src`, `tests`, `docs`, `.github`, `scripts`), so WP1 could not check it | Remove the variable or the env line (**not verified**) |

## Things that are on at merge and are not switches

These need no activation and have no flag; the sheet lists them so the owner does not look for one.

| Behaviour | Where | Effect | Rollback |
|---|---|---|---|
| Run archive v2 write (B1) | `run_archive.complete`, called from the run path | Every run's folder gains `glance.json` (and, for an accepted run, `interpretation_record.json`) and `metadata.archive_schema`. Uploaded inside the existing 30-day `market-brief-run-*` artifact; no reader-facing change. A failure falls back to v1 and never fails the run | Revert the archive-v2 commit. Receipts written meanwhile keep their extra keys, which older code ignores |
| `archive_write` receipt record (WP1) | `receipts.archive_write` | Present in a receipt only when a v2 write failed; plus an `ALARM / archive-write /` log line and a report-only `ARCHIVE WRITE /` audit line. Receipt schema stays `market-brief.receipt.v2` | Revert the WP1 commit; older readers ignore the key |
| Audit exit code 6 | `audit.py` | Reachable only when a receipt carries an `archive_push` record, so only after `MB_ARCHIVE_PUSH` is on. The five older verdicts keep their codes | Delete `MB_ARCHIVE_PUSH` |
| Receipt `benchmarks` record (MI-FOUNDATION-02 DB-02) | `receipts.benchmark_prints`, `receipts.build_receipt` | **Unswitched.** Every receipt declares `benchmark_record_version: 2`, and every receipt from a run that wrote a folder gains a `benchmarks` record of version 2 stating, for SPY and QQQ, the run's own evidence row's status, value, source time (`observed_at`) and receipt time (`received_at`), or `{"version": 2, "error": "evidence unreadable"}`. The record decides nothing; the audit judges it (MI-FOUNDATION-02-R1; version 1 was never released). The receipt's bytes and key order change; the schema name stays `market-brief.receipt.v2`. Neither distribution switch affects it | Revert the receipt and audit change together; older readers ignore both keys |
| Provider response stamps (MI-FOUNDATION-02-R1, Astra "Clocks") | `collect.alpaca_collect`, `_regular_session_trades`, `alpaca_probe` | **Unswitched.** Each response is stamped when it arrives: daily history and the daily source by the bars response, a recovered close trade by its own lookup, the intraday source by the last input it needed. Only `retrieved_at` values on new runs change; retained artifacts keep their times. No figure, status or page text changes (identity proof above) | Revert the R1 clocks commit |
| Session-completeness verdict and audit exit code 7 (DB-02) | `audit.py` | **Unswitched.** Every audit with readable receipts adds a `SESSION /` line and benchmark and delivery details on each checkpoint line, and, for any shortfall (a page not published by a successful run, an analysis not accepted, a run not retained, a regular-hours checkpoint without a valid SPY or QQQ print collected (usable status AVAILABLE, DELAYED or PROVISIONAL, finite value, source and receipt time in order, on the session date, inside the regular session), or, once any receipt of the session or of the previous session's analyst checkpoints declares the record, with a missing, null, unreadable or other-version record; a recorded delivery failure), an `INCOMPLETE SESSION /` headline and exit 7 where `origin/main` exited 0. A session with no declaring receipt is legacy: a `LEGACY SESSION /` headline says completeness is not established and the benchmark fact unknown, its other three facts are still judged, and the unknown alone keeps exit 0 (a red run for every pre-record session would read as failed). The benchmark fact is evidence collected at the checkpoint, not proof the page displayed it. Neither distribution switch affects it | Revert the receipt and audit change together |

## Recorded residuals (MI-FOUNDATION-02 review, not fixed)

Recorded from the independent review of the integration candidate; no code change was made for them.

- **B5, issuer-record admission: narrowed in R1.** Admission now refuses a `retrieved_at` later than `admitted_at`, a
  revision whose predecessor is not on file or was admitted later, an omitted `split`, and a record not stated as taken
  from the issuer's per-share record. Still not checked at run time: the `sha256` against the document's bytes (the
  bytes are private and not in the run; the offline command checks it with `--original`) and that the document
  supports the stated components (a human check). Admitting a record remains a human trust boundary. The file ships
  empty.
- **B6, exit 0 without verified completeness (wording fixed in MI-FOUNDATION-02-R1, code unchanged).** When
  `audit.audit` is called without `gh_bytes` (a library path; the CLI supplies it), or an explicit trading-session
  date is audited before its close plus grace, the first line is now `NOT AUDITED / …` and says "this exit 0 is not
  a pass". The exit code stays 0 because tests pin it (`test_receipt_audit`); anything that reads exit 0 as a pass
  must also read the first line.
- **B7, a benchmark counted as current on any usable status (fixed in MI-FOUNDATION-02-R1).** The record no longer
  carries a writer's `current` flag; the audit judges status (never BACKGROUND or STALE), value, clocks, session date
  and regular-session phase itself. Not checked: how old a valid print is relative to its checkpoint beyond what the
  evidence status already says (STALE after twenty minutes).
- **B8, fixed in R1.** The gate's records are marked `distributions: "issuer-checked"`; a record marked `"checked"`
  by the provider-only code (`17e32f1` and before), and an evidence row whose baseline says "less a ..." without the
  structure, are shown as "as the price provider listed it, not checked against the issuer" (`glance.view`, `render`
  table notes, `run_archive.LEGACY_MEASURE`, `brief.html.j2`).
- **Not changed with the switch off: the glance note.** `templates/brief.html.j2`, the Global equity proxies
  `<p class="fine">`, last branch of `{% if glance.adjusted %}…{% elif glance.legacy %}…{% elif glance.ex_wording %}…
  {% else %}`: with `distribution_adjusted_proxies` off it still says, as on `origin/main`, "On the day a fund pays a
  distribution its price falls by about that amount, and the change shown includes that fall". The price falls on the
  ex-date. With the switch on and not adjusted (`ex_wording`), R1 already prints the proposed text: "On the day a fund
  goes ex-distribution its price falls by about the amount distributed, and the change shown includes that fall".
  Making it the switches-off text is a production page change of its own (one `{% else %}` branch).

## What is not in this sheet

The Cloudflare scheduler, collectors, systemd or cron, deployment of the publication Worker, Options Observatory and
paper trading are outside this work package and are not described here.
