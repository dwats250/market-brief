# Visual-first explanation: hand-off to the library integration assignment

AH-BRIEF-04, 2026-12-09. The owner made the MI-235 comparison principle binding across the Brief, Research and The
Second Read: when a concept depends on relative magnitude, change, spread, distribution or mechanism, prefer a
compact explanatory visual over prose-only presentation. The rule, the components and their checks are in
`docs/AMON_DESIGN_SYSTEM.md` ("Explanatory figures"). This note records what AH-BRIEF-04 did and what it left, so the
library integration assignment starts from the same list. Nothing here asks for new data, inference or collection.

## Done in AH-BRIEF-04 (from numbers the pages already state)

| Page | Concept | Component |
|---|---|---|
| Research · MI-235 · The baseline | Two baskets' timing statistic and their difference | `gap` |
| Research · MI-235 · Why the question stays open | Smallest detectable shift against the baseline difference | `bars` |
| Research · MI-235 · Amendments | Draft and late-run estimates with 95 % intervals | `interval` |
| Reference · Reading the yield curve | The 2s10s gap at two observations | `bars` |
| Reference · What overnight funding costs | Financing cost against accrual; the margin between them | `bars` |
| Reference · Real yields | Nominal yield split into real yield and inflation compensation | `bars` (split) |
| Second Read · Issue 000 | The dot plot, recomposed for phones (discs stacked, none hidden) | `dot_strip` |
| Second Read · Issue 001 | The interval figure, recomposed for phones | `interval` |

A test holds every Research figure to numbers its page states.

## Left for the library integration assignment

- **Reference · Which market was open?** A mechanism (venue windows and trade-date assignment across midnight). Its
  honest drawing needs the venue windows the entry names, on one clock, which is new explanatory content. The session
  timeline's lane drawing (`_session_timeline.html.j2`) is the natural basis.
- **The Second Read, prose sections.** Several labelled blocks in both issues explain change or relative magnitude
  in words: participation through a session, a funding spread against its range, the thresholds a follow-up is scored
  against. The issues are frozen records; a figure for them belongs to a revised edition or to its Library
  companion, under the issue's own rights status (Issue 001 is limited circulation), not to presentation work.
- **The AH-LIBRARY-01 collection** (`~/ah-library-01`, not owner-reviewed) already holds an MI-235 interval chart
  and others drawn to the earlier Library style. Integration should redraw them with `amon_figures` so the desk has
  one figure grammar, and should keep each chart's source data beside it.
- **The Brief.** Its magnitudes already carry figures (signed comparison, then → now, rates chart and table, sector
  and equity figures). No Brief figure was added; any new one is analytical scope and needs its own charge.
