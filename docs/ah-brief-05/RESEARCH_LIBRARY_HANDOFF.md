# AH-BRIEF-05 → Research Library: component handoff

Prepared for the pass that integrates the AH-LIBRARY-01 collection (`~/ah-library-01` at `b6c422f`, not imported
here). It says which Brief components point at which library entries, what the integration has to change, and what
must not change. No collection content, route or asset was added in AH-BRIEF-05.

## Routes

One table, `render.LIBRARY_ROUTES`, holds every Brief → library link:

| Key | Brief component (Macro & rates) | Collection stable id | Today's anchor (`research/index.html`) |
|---|---|---|---|
| `curve` | Explore the curve: "Reading the yield curve in the Reference Library" | `#yield-curve` | `#yield-curve` |
| `real` | Real yields and inflation: "Real yields in the Reference Library" | `#real-yields-and-breakevens` | `#real-yields` |
| `funding` | Overnight funding: "Overnight funding in the Reference Library" | `#overnight-money` | `#funding` |

Until the collection's routes resolve on this site, `library_links()` sends each link to today's anchor, and each
disclosure keeps its own explanation (Dotty, AH-EDITORIAL-GRAMMAR-01). At integration:

1. Point `library_links()` at the collection's route for each stable id (the collection's `dist/collection.json`
   gives each entry's fragment path and anchors). Change nothing else in the Brief.
2. `tests/test_amon_brief_05.py::test_every_library_route_resolves_on_todays_research_page` then needs its target
   page swapped for the integrated route. Keep its assertion that every link resolves.
3. Keep the local explanations in the disclosures. The library entry deepens them; it does not replace them.
4. Run `geometry.cjs`: its "every fragment link reaches a target" rule is in-page. Cross-page links are checked by the
   collection's own builder (`build/build.py` fails on any unknown cross-reference or anchor).

## Shared component roles to reuse in the collection

These rules now hold across the Brief. The Research pages and the Letter index should take them where a component
serves the same purpose, without flattening the Letter's own typography:

| Role | Rule | Source |
|---|---|---|
| Table caption | Subject in ink, basis muted, 11 px caps (`.caption:has(+table)`) | `_amon_brief.css` |
| Table header | Sans, 11 px, muted; mono only for technical ids | `_amon_brief.css` |
| Row label (maturity, sector, symbol) | 600, the cell's size, ink | `_amon_brief.css` |
| Relationship disclosure | Title 600 15 px over a descriptive 13 px subtitle; disclosure row geometry (44 px, marker on the first text line); closed by default; composed body: figure, sentence, rows, caveat, then links | `ah.explore` in `_amon_components.html.j2` |
| Exact-value group | `#values-*` groups in one disclosure; a link opens its group | `_amon_macro.html.j2` |
| Footnote | 13–14 px, muted, under its own figure or table, never orphaned | `p.fine` |
| Rank track | Labelled 0/50/100 scale, marker on its value, sentence saying what is ranked and among what | `ah.backdrop` |
| Gap figure | Two dots on one line with a bracket and the spread; endpoints inside the column | `ah.gap_figure` |
| Split bar | Two legs in proportion, each with its value and move, then the equation line in words | `ah.parts_figure` |

The figure macros take plain dicts (see `render.macro_composition`) and need no Brief state. A library entry that
wants one of them passes the same shape.

## Not in this pass

- No collection import, no new routes, no copy of entry text into the Brief.
- The Reference Library section page (`research/index.html`) is unchanged apart from the shared table and caption
  rules, which it does not yet use.
