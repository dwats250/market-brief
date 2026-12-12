# Visual language

Read this before changing how the brief looks. It states the grammar; the stylesheet in
`templates/brief.html.j2` is its only implementation, and the tests gate its contrast and phone layout.

## Character

A research note: calm, sparse, serious. The page is dark-first, in a Nord-derived palette shared with the
research editions (Issue 000 R3), and falls back to a warm paper light theme on a light preference or choice. It should
read as something a person cared about, never as a dashboard, a terminal, a card grid or a fintech app.
Numbers lead where a number is the content: a real figure is large, tabular and mono; prose stays sans.

## Rules

1. **Editorial narrative stays on the page surface.** Headline, dek, paragraphs, the take, What changed,
   flags and events are ink on paper with nothing behind them.
2. **The inset surface is reserved for deterministic, checkable facts.** See the test below.
3. **Active questions use the teal gutter.** A watch carries a 2px rule in the left margin; a retired watch
   carries the same rule in grey. Nothing else uses a left rule in the gutter.
4. **Containers hold the column edge.** Marks sit in the gutter (`--hang`); shaded surfaces and the notice start
   at the column edge and inset their text by their padding.
5. **Whitespace and alignment replace rules before ornament is introduced.** Space first, a hairline
   second, the strong rule only between sections.
6. **Teal is structural.** It marks what is live: the masthead, links and `§`, the watch gutter, the list
   marker in What changed, the current curve. It is never decoration.
7. **Positive and negative colour is for numeric direction, never editorial judgment.** It appears on
   signed figures in tables. Rates and release values stay neutral. Prose is never coloured.
8. **Amber marks a limit**: a notice, an overdue clock.
9. **No general card language.** No borders, radii or shadows around blocks, and no tint behind prose, a
   table or a section.
10. **No asset-class icon vocabulary.** An instrument is its name and its ticker.
11. **Mobile reading width outranks decorative treatment.** No device may take width from the text column
    on a phone.

## Planes

| Plane | Holds | Its one signature |
|---|---|---|
| Narrative | Headline, dek, paragraphs, the take, What changed, flags, events | None: ink on paper |
| Evidence | Tables, the curve module, the release card, opened `§` evidence (its rows and, when useful, its chart), the before → after lines under a verdict, the one-line rates takeaway after the take, the "Since the analysis" check on a carried page | Caps caption and tabular figures; compact objects on the inset surface |
| Watch | Open and carried watches | The teal gutter rule, grey once the horizon has passed |
| Audit | The guide, Sources & coverage, the footer | Small muted type behind a disclosure; the Sources & coverage summary shows limitation/source/evidence counts, and Coverage limitations open when there are any |

A new element names its plane and reuses that plane's signature. If it needs a new one, change this
document in the same pull request.

## Progressive disclosure

The headline, interpretation, and one rates takeaway stay on the normal reading path. When the lead does not cite
a Treasury row, the rates takeaway uses the already-rendered first front-versus-long-end note and links to the
complete Rates in context module. That module's native disclosure summary keeps its title, Treasury-entry date,
and row count; opening it reveals every table row, chart, spread, horizon note, funding value, caveat, and exact-value
citation.

Sources & coverage is one native disclosure. Its summary keeps the heading and shows coverage-limit, checked-source,
unavailable-source, and evidence-row counts. Opening it reveals Coverage limitations first; that nested disclosure
opens by default when limitations exist. Source status, the complete evidence ledger, and technical details remain
in their own disclosures. Evidence links keep their original fragment IDs; the page opens the target disclosure and
every enclosing disclosure before scrolling. Native summaries and links remain keyboard-operable.

## The inset surface

An object earns `--surface` only when all three hold:

1. it is observed fact, not interpretation;
2. it is self-contained, with its own label and time;
3. it is compact, no taller than about half a phone screen.

Today: the economic-release card, the rates summary after the take, the "Since the analysis" check (a carried page whose live prints moved materially since its analysis: caption with both clocks, one sentence, the measures as `then → now`, a `§` with both clocks' rows), the before → after movement group under a verdict, opened `§` evidence and proof lines, and a targeted ledger row. An opened `§` inside the movement group shows its rows on that same surface, never a second one.

The tint has 6px corners, no border and no shadow. Like the sample/replay notice, it sits on the column edge
with its text inset by one `--hang` of padding, at most the 560px data width; it never bleeds into the gutter,
which is reserved for marks. Never two surfaces side by side, never one inside another, never a surface and a
gutter rule on the same object.

The surface moves away from the ink in both themes, lighter than the page in light and darker in dark, so
text on it never loses contrast.

## Marks

This is the whole set. There are no icons.

| Mark | Means | Where |
|---|---|---|
| `§` | Evidence behind this claim | After a claim, or on the window line of its before → after rows; never in tables |
| Teal square, 5px, in the gutter | A change since the last read | What changed |
| Teal rule, 2px, in the gutter | An open question (grey once its horizon has passed or it is retired) | Watches |
| `▸` / `▾` | Collapsed / open | Every drawer and ledger group |
| `→` between two values | The same measurement at two clocks; never the path between them | Before → after rows: ticker, values, arrow and verb as one left-aligned group, the window under them |
| `↑` `↓` `→` in direction colour | The sign of the move the text beside it names | Before → after rows |
| Small caps label (`Watch`, `Relationship`, `Confirm`, `Changes it`) | The role of the line that follows | Under a verdict; inside a watch |
| `·` `—` `→` `−` `+` | Separator, label dash, revision, sign | As typed |

## The evidence chart

An opened `§` drawer may draw at most two small figures, under its rows and above one shared legend, and only
where a figure shows what the rows cannot: the drawer cites the instrument's history (a twenty-session return or
spread, its fifty-session average or distance from it, the close that crossed it) or at least three prints of one
session. Two prints are two numbers; the before → after line and the rows carry them and nothing is drawn. Each
figure is geometry over values the ledger already holds: the last twenty regular closes as a teal path ending at
the previous close on a hairline at zero, the fifty-session average as a dotted rule when it is cited or already
in view, and the drawer's cited prints as isolated dots in direction colour, labelled with their clocks and never
joined, because no path between them was observed. Table proofs never draw. Real OHLC is drawn only when real
OHLC is held; none is today.

## Instruments

Name in semibold, then the ticker in the one muted `.ticker` style, on one line: **Technology** XLK. The
ticker alone where it is the name. Tables and flags use the same form. Evidence lines and the ledger use
`Name · TICKER · measure`, which is a path, not a label.

## Type and space

- Mono (`--mono`) for `h1`, `h2`, captions, small-caps labels and figures (tables, before → after values, rates, release
  values, evidence row ids); the system sans for everything else. No serif since WP2-A.
- Bold is a label, not emphasis: The take, verdict words, instrument names, the curve move.
- Figures are tabular, with a true minus and an explicit plus.
- Do not add a font size, weight or spacing value when an existing one is within 2px.
- Spacing tiers: 2–8px inside a component, 12px between paragraphs, 24px between components, 32px between
  subsections, and the section break. Only the section break shrinks on phones.
- Widths: prose 700px, compact data 560px (the rates table, spreads, chart, release card and the before → after
  rows share it), five-column tables the full column.

## Themes and phones

- Every colour is a token defined in the theme blocks: `:root` (dark) and the light block, which exists twice (explicit
  choice and system preference) and is identical.
- Ink clears 7:1 and every other text token 4.5:1, on the page and on any surface it sits on.
- Direction is never carried by colour alone: the sign is in the text.
- The default page is dark: Nord polar night (`#2e3440`), the inset surface darker (`#252a34`). The light page, chosen
  with the Theme control or by a light system preference, is warm paper, visibly off-white beside white. Nothing glows.
- Check 320, 390 and 1280px in both themes. Nothing scrolls sideways, with every drawer open, and figures
  never wrap.

## Before adding a visual element

1. Which plane is it on, and does that plane's signature already cover it?
2. Does it improve grouping, scanning or identity? If it only decorates, stop.
3. Does it reuse existing tokens and the spacing tiers?
4. Does the text still hold the column edge, and does a phone keep its reading width?
5. Is it right in light and dark at 320, 390 and 1280px?

## Charts and definitions (WP2-A)

- Every figure is a single column, one axis, units in its caption; a dot sits at each real observation, so a missing
  session shows as a gap, never an interpolated line.
- Every figure carries a text alternative (`role="img"` and an `aria-label` built from its own labels); where a table or
  the rows beside it hold the values, the label says so. Nothing in the label is a new fact.
- Acronyms in the page's own chrome are defined where first used (`abbr` on the first table's `20D` and `50DMA`, on the
  rates horizon `bp`) and the guide's terms are `dfn`. Prose from the analyst is not rewritten.
- `synopsis` is an empty slot after the dek: it renders nothing unless the view supplies one.

## Market session timeline (flag `session_timeline`, default off)

Plane: Evidence (inset surface, caps caption, tabular figures; reuses the existing tokens). Its only new signatures are
the lane bars: solid teal for the regular session, hatched for pre-market and after-hours, dashed amber for the Nasdaq
night session, dotted for the ATS overnight lane, and a NOW marker. Every lane is also named in text and in a table, so
colour is never the only encoding. Exchange, night-session and ATS lanes are never merged; the three statements below
the chart (measurement coverage, last successful observation, next scheduled publication) are separate on purpose.
Local time is resolved only in the reader's browser; without scripts the block shows Eastern time and UTC.

## Reading desk opening (target `amon_hen`, AH-BRIEF-02; owner acceptance pending)

The native target renders this same template with `native` set. Only the opening differs (`_amon_opening.html.j2`);
everything from What matters next down is this page unchanged, flags included. `_amon_brief.css` restores the approved
Brief type for that target only: serif `h1`/`h2`, system sans prose and figures (tabular), mono for technical IDs. The
legacy page is byte for byte unaffected.

| Element | Plane | Signature reused |
|---|---|---|
| One masthead: site name and routes | — | The teal masthead rule |
| Clock group: Market Brief date, Market data, Analysis, Next update | Audit, promoted | Caps labels; one value and one short line each; a replay's next update is history, never a countdown |
| The take | Narrative | Serif sentence under a teal caps role label; no surface |
| Supporting observation | Evidence | The inset surface: the take's frozen rows, at the analysis's clock |
| Signed comparison | Evidence | One scale, a common zero placed by the plotted range, signed values at the right; prints, not closes |
| What changed since the analysis | Evidence, in What changed | Teal square in the gutter; then → now as two numbers with their clocks, and their difference on the same basis; anything not comparable is a named gap |

AH-BRIEF-03 replaced the per-page layer with a shared foundation. Its normative rules (tokens, frame, masthead,
widths, type roles, numerals, components and editorial prominence) are in `docs/AMON_DESIGN_SYSTEM.md`.
