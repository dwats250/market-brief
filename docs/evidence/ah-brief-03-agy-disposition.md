# AH-BRIEF-03: disposition of AGY verification (rounds 1 and 2)

AGY (gemini-4-neon-high, plan mode, sandboxed) read the harness, references, CSS and design document on 2026-12-09.
Its verdict was **NOT VERIFIED**: seven blocking findings and three non-blocking. Each is answered below; nothing
was waived. Every change is in the successor candidate.

| # | Finding | Disposition |
|---|---|---|
| 1 | Frame, gutter and top not anchored; the frame was derived from the masthead | **Fixed.** `geometry.cjs` computes the frame from the numbers: `min(W,1000)`, gutter 54 or 18, top 36 or 22. It asserts the masthead box and the rule's top against them; every edge is measured from the computed frame line. Mutations "frame 900", "gutter 40" and "masthead top 30" are caught |
| 2 | Closed and nested disclosures invisible; rates in a drawer would pass | **Fixed.** New views at 412 and 1140 with every disclosure open run every check. "Rates group in the reading flow" fails if `table.rates` or `.spreads` sits in a `details`. "Rate arrows are drawn" requires visible arrows. Mutation "rates into a drawer" is caught |
| 3 | Disclosure, clock, masthead, kind, type and serif checks had false negatives | **Fixed.** Disclosure rows must be 44 px with a marker present, centred on the first text line (absolute `::before` measured), on every page kind. Clock labels are grouped by grid row, and columns are checked 4 / 2 / 1. The masthead count adds `.ah-mast` and legacy headers, and needs four routes, 44 px targets, one row and the current route in ink. Page kind is asserted from the path. Brief type roles are asserted. The serif check covers every serif family in the stack's first position. All are caught by mutation |
| 4 | Light theme untested; foundation flipped rate tokens on dark-only pages | **Fixed.** Light-scheme views at 412 and 1140. The light rate values moved from the foundation into the Brief layer, the only page with a light palette. Mutation "light rate contrast" is caught |
| 5 | `visual01.py` masked surface, rule and contrast losses; the 13 px shift search absorbed drift | **Fixed.** Threshold 8/255 with a one-row tolerance for the capture's scroll. Limits: 1 % globally, 20 % per 64 px tile, 120 px on one row. Shift search 3–5 px around the measured 4. Planted losses fail: surface, rule, 6 px drift, bars, a take recoloured muted. A 3 px marker shift is below its resolution; `geometry.cjs` catches that one. Token colours belong to the contrast checks |
| 6 | `--compare` ignored the manifest, was non-portable, skipped missing components on freeze, ran few views | **Fixed in part.** `--freeze` writes `hashes.json` and fails on a missing component; `--compare` reads the manifest and writes `actual/`. Letters are sorted. Fonts are awaited and animations disabled. Views are 320, 412, 800 and 1140. **Accepted limitation:** exact hashes are a same-machine reference, as the harness header and design document now say |
| 7 | Evidence marker not 44 px; two disclosure geometries | **Partly a doc error, partly fixed.** The evidence marker is an inline target in prose, exempt from a 44 px rule. The document wrongly claimed 44 and now states the real geometry; the both-sides cancel is asserted. The foundation's `details.ah-disclosure` now carries the same geometry as the Brief's drawers: 44 px, 12 px padding, absolute 14 px marker |
| 8 | `--hang` undefined in the foundation | **Documented.** It is set by the consolidated Brief stylesheet (16 px, 12 px on phones), which the Brief layer sits on. It is now in the token table |
| 9 | Unchecked widths and rhythm | **Fixed.** Asserted: `.synopsis`, the take's row column, stacked `.support`, `section.audit`, the 46 rem card, relation cells (at most four, at least 190 px) and the opening rhythm. The `--narrow` row now says the take's column is 590 px beside the aside |
| 10 | Minor drift | **Fixed or documented.** Role labels are teal by the accepted design (AH-VISUAL-01), now stated. The ink contrast change is scoped to Macro & rates, so accepted captions keep their colour. Masthead brand weight, all six breakpoints and the Second Read metrics wrap are documented. `bp_tone` accepts an ASCII minus. The "dead" `.signed` margin was not dead: removing it moved What changed, which visual01 caught, so it is now explicit on the take row |

**Evidence**, on `local/site-flags-on` and `local/site`:
- `geometry.cjs`: 0 failures over 15 pages × 10 views.
- `geometry_mutations.py`: 19 of 19 caught.
- `visual01.py`: 0.25 % against a 0.21 % floor.
- Legacy output byte-identical with flags off and on.

## Round 2

AGY re-verified the disposition above. Round-1 findings 1, 4, 7, 8, 9 and 10 were **RESOLVED**; 2, 3, 5 and 6 were
**PARTLY RESOLVED**. The verdict stayed NOT VERIFIED on four new blocking defects, all real and all fixed:

| # | Severity | New defect | Fix |
|---|---|---|---|
| R2-1 | blocking | `frozen-components.json` nested its hashes under `renders`, which `--compare` did not read | `--compare` accepts either form. Copying the committed manifest to `<dir>/hashes.json` compares cleanly: 0 failures |
| R2-2 | blocking | Brief section heads collected but not asserted serif | Asserted; mutation "brief section head sans" added |
| R2-3 | blocking | `guide-moves` and the session-timeline summary unchecked; marker centring skipped when not absolute | Both selectors checked; the marker must be absolute. Mutations "marker in flow" and "timeline row short" added |
| R2-4 | blocking | visual01 tolerance one-sided; luma conversion hid single-channel shifts | Largest per-channel difference; one-row tolerance in both directions, so a rule that appears is counted as well as one that vanishes. `visual01_mutations.py`: 7 of 7 caught, including an added rule and a blue-only shift |
| R2-5 | non-blocking | Curve's move unchecked; empty arrows passed; a hidden table skipped | All asserted; mutations "empty rate arrow" and "curve move into a drawer" added. The `.more-macro-content>.curve-move` rule is not dead: the yield decomposition in the drawer uses that class |
| R2-6 | non-blocking | Stacked take, `.signed` and `.spreads` widths | Asserted; mutation "stacked take wide" added |
| R2-7 | non-blocking | Missing current route skipped; displaced clock cell formed its own row; no light+open view; a failed freeze still wrote the manifest | All fixed; mutations "current route unmarked" and "displaced clock cell" added |
| R2-8 | non-blocking | Stale comments and numbers | Fixed in the CSS, visual01 and the design document |

After round 2:
- `geometry.cjs`: 15 pages × 11 views, 0 failures.
- `geometry_mutations.py`: 27 planted defects (see the receipt for the run).
- `visual01.py`: 0.48 % against a 0.42 % floor; `visual01_mutations.py` 7 of 7.

## Round 3

AGY confirmed the round-2 fixes. R2-1 to R2-6 and R2-8 were **RESOLVED**; R2-7 was **PARTLY**. New items: none. Verdict
**VERIFIED WITH FINDINGS**: 0 blocking, 2 non-blocking residuals under R2-7. Both are now closed:

- **Current route on Research and About.** It is now required on every page with a masthead route; only the editions
  archive is exempt. Shown by removing `aria-current` from Research: 11 failures, one per view.
- **Freeze with failures.** `--freeze` writes `hashes.json` only when the whole run has no failures.
