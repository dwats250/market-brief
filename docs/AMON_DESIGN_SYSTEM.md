# Amon Hen design system

Normative rules for every reading-desk page (AH-BRIEF-03; refined by AH-BRIEF-04 after the owner's Pixel review;
extended by AH-BRIEF-05 to Dotty's AH-EDITORIAL-GRAMMAR-01, mailbox `e2f6398`, and the Director's accepted Macro &
rates composition). Dotty holds visual authority; this file records what was
accepted so that no page, agent or edit has to reinterpret it.

**Canonical reference: AH-VISUAL-01.** The owner-accepted split-screen comparison
`image(20261209-074220).png`, sha256 `98fbd73d4cf11f729938cfd765bbc069f79d62091571a2b85e402eeb20624453`.
Its right half is the AH-BRIEF-02 candidate `e53cbc2`, flags on, at a 945 px viewport. It is the owner's capture, so
it is held locally, not in this repository. The implementation authorities beside it are:

- that candidate;
- the Second Read originals pinned in `experiments/amon-hen/letters.json`.

## Files

| File | Holds | Used by |
|---|---|---|
| `templates/amon-foundation.css` | Tokens, frame, masthead, focus and skip, labels, numerals, disclosure geometry | Every page |
| `templates/_amon_masthead.html.j2` | The one masthead | Every page |
| `templates/_amon_brief.css` | Brief type, the Brief's components snapped to the foundation | Native Brief |
| `templates/_amon_components.html.j2` | Reusable Brief components (`relation`, `bp_tone`) | Native Brief includes |
| `templates/_amon_sr_chrome.css` | Placement of the Second Read card in the frame | Second Read index and issues |
| `templates/letter.css` | The accepted Second Read stylesheet, byte for byte | Second Read |
| `templates/amon.css` | Research, About and the editions archive on the foundation | Section pages |

The legacy Market Brief page (target `legacy`) carries none of this. Its HTML and markdown are byte-identical with
and without the reading desk.

## Tokens

**Colour.** The Brief's palette, also the Nord values the Second Read uses:

| Token | Dark | Use |
|---|---|---|
| `--paper` | `#2e3440` | Page |
| `--surface` | `#252a34` | Insets: supporting observation, moves, rates takeaway |
| `--ink` | `#eceff4` | Text, figures, Macro & rates label subjects |
| `--muted` | `#a7b2c6` | Label basis, secondary text |
| `--faint` | `#98a5bb` | Clock notes, captions under figures |
| `--teal` | `#6cc4b4` | Masthead rule, role labels, links, markers |
| `--positive` / `--negative` | `#a3be8c` / `#e0876f` | Gains and losses: returns, return spreads in pp |
| `--rate-up` / `--rate-down` | `#88c0d0` / `#c39ac0` | Basis-point changes only; direction, never good or bad |
| `--amber` | `#ebcb8b` | Notices, recorded-edition line, named gaps |

Light values come from the Brief's own light theme. The Brief is the only reading-desk page with one. The two rate
tokens carry their own light values (`#2b5f70`, `#6f4369`), set in the Brief layer and never in the foundation, so a
page that stays dark never receives them.

Every label and rate colour clears 4.5:1 on its background in both themes. The Macro & rates subheadings (owner
finding) name their subject in ink, at 7:1 or better. Captions on the accepted surfaces keep their accepted muted
colour: the supporting observation, Sector view, Equity structure and the eyebrows.

**Space.** One scale: `--s1` 4, `--s2` 8, `--s3` 12, `--s4` 16, `--s5` 24, `--s6` 32, `--s7` 48 px. At 600 px and
below the larger steps are tighter on every page (MI-BRIEF-COMPOSITION-02-R1, canonical): `--s5` 18, `--s6` 24,
`--s7` 32 px; `--s1`–`--s4` keep their values.
- Sections are separated by `--section-gap` above a 1 px `--line` rule and `--section-pad` below it: 48 + 16 px on a
  desktop, 24 + 12 px on a phone. The Brief's sections, Research and About section heads and the Second Read's
  sections all use the pair.
- Components inside a section are separated by `--s5`.

**Type roles.** `--body` / `--body-lh` 17 px / 1.6 (16.5 px / 1.55 on a phone) for reading text and `--deck` 20 px
(18 px) for the deck, on every page. These are the Brief's accepted values.

**Geometry.**

| Token | Value | What it measures |
|---|---|---|
| `--frame` | 1000 px | Content box with gutters |
| `--gutter` | 54 px (16 px at 600 px and below) | Outer margin; nothing but hung markers and card surfaces enters it |
| `--hang` | 16 px (12 px at 600 px and below) | How far a marker hangs into the gutter. Set by the consolidated Brief stylesheet; the Brief layer also uses it as the supporting observation's side padding |
| `--top` | 36 px (14 px) | From the viewport top to the masthead rule, on every page |
| `--measure` | 700 px | Prose, relation cells, synopsis |
| `--narrow` | 640 px | The then → now rows, as accepted. The take's cap when the take row stacks below 860 px; beside the supporting observation the take's column is the frame less the aside and a 32 px gap (590 px at full width) |
| `--inset` | 560 px | Surfaces and compact tables: moves, rates takeaway, rates table, signed chart, rates in context |
| `--aside` | 270 px | The supporting observation beside the take; `--inset` when the row stacks |
| full frame | 100 % | Wide tables (sectors, mega-caps, metals), the take row, the disclosures. The clock block and the reading guide take `--measure` (AH-BRIEF-04) |
| card | 46 rem (736 px) | The Second Read card, text edge on the frame line |

**Breakpoints.** There are nine, and nothing else:
- 860 px: the take row stacks.
- 720 px: the full clocks in Session details go to two columns.
- 700 px: explanatory figures switch from their wide drawing (700 px and up) to their phone drawing (AH-BRIEF-04).
  The wide drawing needs its full 560 px to print labels at 12 px.
- 600 px: phone gutter, top and type. The Second Read card runs edge to edge and its labelled blocks hang their bar
  in the gutter.
- 480 px: the Second Read's three key values size their columns to their content (`_amon_sr_chrome.css`).
- 420 px: the session timeline's time spans may wrap. Without this, the consolidated no-wrap spans overflowed 320 px.
- 360 px: the full clocks go to one column; the masthead's route spacing (10 px) and tracking (0.04em) tighten to
  keep one row in Inter and in Roboto; Brief table cells pad 3 px a side, so the five-column equity tables fit 320 px.
- 481–760 px: the Second Read's labelled metrics may wrap (`_amon_sr_chrome.css`, carried from AH-BRIEF-02).

Spacing outside the scale is the accepted opening's own measure, named here.

The consolidated page also used 900 px; it is retired. The opening's rhythm (AH-BRIEF-04, built on AH-VISUAL-01):
- 26 px from the masthead to the status row (20 px on phones);
- 12 px from the status row to the headline;
- 18 px from the deck to the clock block;
- 26 px above the take row;
- 40 px down to What changed.

## Layout anchors

1. **One frame line.** The masthead brand and every column-starting block begin on the frame's left edge:
   - the Brief's headline, dek, take row, clocks, section heads, prose, tables and disclosures;
   - the Second Read card's text, and on phones the text of its labelled blocks;
   - Research and About headings.
2. **Deliberate hangs only.** These enter the gutter, by an exact amount:
   - Markers (What changed squares, watch rules) hang by `--hang`.
   - The Second Read card's surface hangs by its own inset: 26 px padding plus 1 px border. At 600 px and below the
     card runs edge to edge (AH-BRIEF-04, Pixel review): no side border or radius, padding equal to the gutter. A card
     4 px short of the screen edge read as a sliver. Either way its text sits on the frame line.
   - On phones a Second Read labelled block (Measured, Interpretation, Rule…) hangs its 3 px bar and 8 px gap in the
     gutter, so labelled and plain paragraphs share one left edge.

   Insets keep their own padding inside the column.
3. **Different widths by intent.** The Brief index, the Brief and the Second Read keep different reading widths
   (700 px prose, the 46 rem card) but one masthead and one left edge. No page has an offset that this file does not
   name.

## Typography

One type system on every page (MI-BRIEF-COMPOSITION-02-R1, owner-directed: the refined Brief's type is the
publication's). The Second Read column supersedes the R3 monospace set; the accepted article stylesheet is unchanged
and the shared chrome layer (`_amon_sr_chrome.css`) sets these faces after it.

| Role | Brief, Research, About, special | Second Read issues and entrance |
|---|---|---|
| Display | Serif 500 `clamp(34px,5.6vw,52px)/1.06` | Serif 500 `clamp(34px,5.6vw,48px)/1.08`, inside the card |
| Section head | Serif 600 `clamp(22px,3.2vw,28px)/1.2` | Same; the issue's sections fold under a serif 600 summary |
| The take | Serif 400 23/1.38 (20.5 on phones) | — |
| Deck | Sans 400 `--deck` / 1.5 | Same |
| Prose | System sans `--body` / `--body-lh` | Same |
| Labels | Sans 650 11 px, 0.12em caps; basis muted. Role labels (The take, At the analysis) teal; Macro & rates subjects ink | Same (card head, labelled-block names) |
| Figures | Sans, tabular; 20–24 px 600 for the figure that matters. Key values in the special and Second Read tiles: mono | Mono key values, as before |
| Technical IDs | Mono, in Technical details only | — |
| Masthead | Sans 600 11 px, 0.1em caps; the brand 700, 0.15em, teal | Same |
| Disclosure title | Sans 650 15 px ink, marker faint, detail muted 13 px | — |

## Numerals and colour

- Every figure is tabular and does not wrap.
- A figure's colour states its kind:
  - **Returns and return spreads** use positive or negative.
  - **Basis-point changes** use rate-up or rate-down. Unchanged is muted.
  - **Levels**, such as a yield, a percentile or a payroll count, stay ink.
- Arrows in the rates table sit in a fixed 1.1 em box, and the label column has a fixed minimum width, so every
  row's arrow shares one centre.

## Components

| Component | Rule |
|---|---|
| Masthead | 4 px teal rule. Brand left, four routes right, 44 px tall targets. Current route in ink. Identical box on every page. Below 360 px the route spacing tightens so the routes stay on one row |
| Evidence marker (`§ evidence`) | An inline target in prose, so not held to 44 px. Its padded hit area (9 px by 10 px; 6 px by 8 px on phones and in moves) is pulled back by an equal negative margin on both sides, so the mark sits exactly where the text puts it |
| Status pill (AH-BRIEF-04) | Above the headline: the date in ink, then a pill with one phase name, then what the phase is measured against. With the session timeline: the exchange phase at generation, which the timeline's script moves to now on a live page. Without it: the phase of the edition's checkpoint (Before the open, Opening minutes, Morning session, Afternoon session, After the close) beside the edition's name. A recorded edition always says so. One line, centred on the date |
| New York clocks (AH-BRIEF-05) | Session details gives New York (ET) beside every Vancouver time, from the same instant. The New York date is added where it has rolled past Vancouver's, and always on the next-update clock. The summary says "Vancouver and New York". A comparison window keeps its zone ("Vancouver time"), because two zones are now on the page |
| Clocks (AH-BRIEF-04) | Under the deck, small and grouped: market data and analysis only, side by side, value 15 px, one short note each that never says more than its full note. Everything else about the session (the date and next-update clocks, the full notes, the recorded-edition and review-flag lines, the session timeline) is in one Session details disclosure directly below. The full clocks keep four columns, two below 720 px, one below 360 px. A replay's next update is history, never a countdown; a live page past its next update says so in the Session details line |
| Take row | Take and signed chart on the left; the supporting observation (`--aside`) on the right; one column below 860 px |
| Signed comparison | One scale, a common zero placed by the plotted range, values at the right |
| What changed | Then → now as two numbers, each on its clock, and their difference on the same basis. Rows share baselines (subgrid). Anything not comparable is a named gap. Each comparison window is labelled once. A read verdict already stated with its watch is not repeated. The analysis-unchanged and delayed-print qualifications stay. The continuity line (rates, breadth, credit) closes the section with its own window label |
| Relation | The macro and cross-asset rows the analysis cites, as it saw them: topic, measure, figure, group and clock. Auto-filling 190 px cells. No display cap (AH-BRIEF-05): every cited row is shown, and a row already shown in the broader backdrop is not repeated |
| Rates group | The curve table, with its dated qualification ("Daily change versus …; not a measurement of today's intraday reaction") and any material limitation, stays in the reading flow, never in a drawer. So does the 2s10s line linking to Explore the curve. When the analysis cites two or more maturities, the dated curve drawing joins the flow under the table |
| No rates interstitial (AH-BRIEF-05) | Nothing about rates stands between What matters next and the opening. When rates support the take, the supporting inset links to `#macro` |
| Broader backdrop (AH-BRIEF-05) | `figure.backdrop`, a surface inset at the head of Macro & rates after the analysis's own paragraphs. It holds only the history measures the analysis cites: 20-session 10Y change (teal, signed) and the 10Y volatility percentile (amber). Figures are 32 px, one line each, with name above and basis below. A percentile adds the "Historical volatility rank" track: 0/50/100 labelled, the marker on its value. One sentence beneath says what the number measures (SD of the last 20 daily changes, ranked among the trailing 252 readings, current included). "Unusual" is a fixed rule: at or above 90 (or at or below 10) |
| Curve gap figure (AH-BRIEF-05) | `figure.gapfig` in Explore the curve: 2Y and 10Y as dots on one line, padded 30 % of the span, both endpoints inside the column; a bracket between the dots; the spread in 26 px. Inverted uses the falling-rate colour. The sentence beneath says whether the gap changed and against which date. The comparison across longer windows stays in its own dated frame |
| Nominal decomposition (AH-BRIEF-05) | `figure.partsfig` in Real yields and inflation: the 10Y nominal yield, a split bar (real in frost, compensation in amber) in proportion to the two legs, the legs with their daily moves. The equation line in the accepted words follows ("10Y 5.01% = real 2.89% + inflation compensation 2.12% — …"), then the caveat that compensation includes inflation-risk and liquidity premiums, with the Federal Reserve methodology link |
| Relationship disclosure (AH-BRIEF-05) | `details.explore`: one per relationship (Explore the curve, Real yields and inflation, Rates history and volatility, Overnight funding, More observations). The title is 600 15 px; a descriptive subtitle is 13 px, muted. Closed by default, with the disclosure row geometry. Each body is composed: figure, sentence, rows (horizon rows read "1 day: …"), caveat, then the Reference Library entry and the exact-values group it draws on |
| Exact values (AH-BRIEF-05) | One "View exact values & baselines" disclosure at the foot of Macro & rates, grouped: Nominal by maturity, Curve spreads, Nominal/real/compensation, History & volatility, Funding (`#values-*`). A link opens the referenced group (the reveal script opens closed ancestors), and a link is shown only when its group exists |
| Table caption and headers (AH-BRIEF-05) | Every table caption names its subject in ink with its basis muted. Headers are sans, 11 px. A maturity anchors its row with a sector name's weight (600, the cell's size, ink). One dated note serves only a genuinely common basis ("Prices and daily history on the same basis as the sector table"), and each benchmark stays in its own header |
| Disclosure | One row geometry for every drawer: 44 px minimum, 12 px padding, marker in a 14 px box on the first text line. Nested disclosures share it |
| Session timeline | Inside Session details, closed: one line saying the exchange phase. A recorded edition is painted once, at its generation time, never ticks, and labels its marker "Generated" |
| How to read the Brief | Its own disclosure and link target, `#how-to-read`, just ahead of Sources & coverage, never inside the technical record. A link to it opens it. About's "How to read the desk" links to it. Its summary is a title ("How to read this brief", the weight and size of Sources & coverage) over "Clocks, comparisons and evidence marks"; one rule separates it from Sources & coverage, open or closed |
| Sources & coverage | One closed disclosure at the foot, holding coverage limitations, sources, the evidence ledger and technical details |
| Explanatory figure | See below. `svg.fx`, drawn by `amon_figures`; wide and phone drawings of one figure, one shown |

## Editorial prominence

Information earns prominence through relevance, not availability. On the native Brief, a macro or cross-asset
observation enters the reading flow only when the accepted analysis cites it: the take, a summary paragraph or a
macro paragraph. It enters:

- in the **opening** (`Macro in this read`, after the summary), when the take or summary cites it;
- at the **head of Macro & rates** (`In the analysis`, after the analysis's own macro paragraphs), when those
  paragraphs cite it.

Other rules:

- Rows are grouped as the page already groups them: Rates, Funding, Releases, Metals.
- Rows keep their citation order. There is no display cap (AH-BRIEF-05, Director refinement 1): citation is the
  starting mechanism, not an exclusion rule, and material contradictions and coverage limitations stay visible.
- A row already shown, such as in the supporting observation, is not repeated.
- A cited release and cited metals join the flow.
- Everything else waits in a relationship disclosure of its own (AH-BRIEF-05): Explore the curve (gap figure, other
  spreads, which end did the work, the latest daily move, the dated curve), Real yields and inflation, Rates history
  and volatility, Overnight funding, and More observations (non-lead releases, facts, uncited metals). Exact values
  close the section, grouped.
- The page order is: opening, What changed, the read, What matters next, Macro & rates, Sector view, Equity
  structure, How to read this brief, Sources & coverage.

Nothing is ranked, inferred, fetched or removed. The functions are `render.macro_prominence` and
`render.macro_composition`; the second only arranges rows the edition already holds.

## Explanatory figures (binding)

**The rule.** When a concept depends on relative magnitude, change, spread, distribution or mechanism, a compact
explanatory figure carries it and the prose explains it; prose alone is not enough. This is the MI-235 comparison
principle (two estimates and their intervals on one scale, read at a glance), and it binds the Brief, Research and
The Second Read. It is a presentation rule, not a licence for new analysis: a figure draws only numbers its page
already states (a test holds every Research figure to that), with its clock and basis, and the material caveat
stays outside any disclosure.

**Order.** Visual first: heading, then the figure, then the prose that interprets it.

**Components** (`src/market_brief/amon_figures.py`), each drawn twice, for the reading column (560 px) and for a phone
(310 px), because one drawing scaled to both shrinks its labels on a phone or inflates them on a desktop:

| Component | Carries |
|---|---|
| `interval` | Point estimates with intervals on one scale; zero, when a reference, a dashed mark behind each interval and a key below |
| `gap` | Two values on one scale and the distance between them, labelled once |
| `bars` | Magnitudes from a common zero, each with its own figure; a bar may split into named parts (a decomposition) |
| `dot_strip` | A distribution on one line; discs stack upward where they would touch, never moving along the scale |

Every figure has a title and description (its text equivalent), labels at 12 px in the drawing (10 px or more on
screen at 320, 12 px or more from 390), no label outside the drawing or over another, and no disc over another.

**Where it applies now.** Research: the MI-235 baseline (gap), its resolving power (bars) and the two estimates
(interval); the Reference Library's yield-curve gap and financing margin (bars) and the real-yield decomposition
(split bar). The Brief already carries its magnitudes as figures (the signed comparison, then → now, the rates
chart and table, the sector and equity figures); AH-BRIEF-04 adds none to it. The Library's clock mechanism ("Which
market was open?") and substantial new explanation are left to the library integration assignment.

**Frozen figures.** A Second Read issue's figures are part of its frozen record and stay as drawn from 700 px up.
Below that, a figure listed in `letters.json` (`phone_figures`) is shown as a phone composition redrawn with these
components from the original SVG's own numbers and coordinates: positions stay linear, nothing is added, dropped or
reworded, the title and description are the original's, and a parser that finds a different structure fails the
build. Issue 000's dot plot drew nine discs over each other in 25 px; its phone composition stacks them. Issue 001's
interval figure is recomposed so its labels hold 10 px at 320 px.

## Verification

**`experiments/amon-hen/geometry.cjs`** checks these rules in Chrome on a built site. It covers every page at 320,
390, 412, 800 and 1140 px, at 200 % zoom, at 412 and 1140 with every disclosure open, and at 412 and 1140 in the
light scheme, and at 1140 light with every disclosure open. Its header lists every rule. In short:

- the frame is anchored to the numbers above, not to the masthead;
- the masthead: one per page, four routes 44 px tall on one row, the current route in ink, the same box everywhere;
- page kinds follow their path;
- edges, widths and the card;
- the opening rhythm;
- the rates group is never in a drawer, and the curve table keeps its dated qualification in the flow;
- AH-BRIEF-05: no rates interstitial; the page order; backdrop figures on one line; the rank on a labelled scale
  with the marker on its value; the gap figure's endpoints apart and inside the column, the bracket on the dots;
  the parts bar in proportion; each relationship disclosure titled, subtitled and closed by default; every fragment
  link reaching a target; New York beside each Vancouver time; each read verdict stated once; table captions in
  ink, headers sans, maturity weight; the guide matching Sources & coverage, one rule apart;
- relation cells;
- alignment of arrows, disclosure rows and markers, evidence markers, then → now, supporting values and clocks;
- clock columns;
- the opening's order and rhythm, the pill, the two small clocks, the reading guide as a link target (AH-BRIEF-04);
- the Second Read phone card and its hanging bars;
- explanatory figures: one drawing shown, labels inside and apart, discs apart, label size;
- type roles, including no serif in the card;
- contrast in both schemes;
- overflow.

**`experiments/amon-hen/geometry_mutations.py`** plants 56 defects, one or more per rule family, in copies of a built
site (`JOBS=n` runs them in parallel). It confirms the harness names each one; all 56 are caught on the AH-BRIEF-05
candidate.

The harness runs with the generic sans resolved two ways: Inter, the owner's desktop (`owner-fonts.conf`), and
Roboto, Android's (`pixel-fonts.conf`). Both pass on both builds.

**AH-BRIEF-06 freeze.** `frozen-components.json` is now the AH-BRIEF-06 set (review build, flags on, Inter); the
AH-BRIEF-05 set is kept as `frozen-components-ah-brief-05.json`. Against it, 44 of 72 renders are pixel-identical.
The 28 that change are in components the release findings name: the take row (ticker definition), Explore the curve
and the exact values (closed-row previews and subtitles), the reader guide (ticker key), Sources & coverage at phone
widths (Technical details removed), and sub-pixel shifts (Macro backdrop, curve table and rates table at phone widths, and
the Research yield-curve figure) with no visible change.

**`--freeze` / `--compare`** freeze 72 component renders (18 components at 320, 412, 800 and 1140 px) as exact
hashes, listed in `experiments/amon-hen/frozen-components.json` (AH-BRIEF-05). The AH-BRIEF-04 set is kept as
`frozen-components-ah-brief-04.json`. Against it, AH-BRIEF-05 leaves 43 renders pixel-identical: the masthead,
status, take row, then → now, the Second Read pages and figures, and the Reference Library figures. It changes
13, all in components the charge names: the clocks (New York), the guide, the rates table, and one sub-pixel shift
of Sources & coverage at 1140. It removes the relation and More macro renders from the front page, because the
backdrop and the disclosures replace them. Copy it to `<dir>/hashes.json` to compare without
the images. A missing or changed component fails, and what was
seen is written to `actual/`. The hashes depend on the host's Chrome, fonts and Skia, so they are a same-machine
reference, not a portable one.

**`experiments/amon-hen/visual01.py`** renders the Brief at the AH-VISUAL-01 viewport and offset, using the owner's
desktop sans. It compares the render to the canonical capture using the largest per-channel difference, with a
one-row tolerance in both directions for the capture's scroll. It fails on any of three limits: more than 1 % of
pixels, more than 20 % of one 64 px tile, or a run of more than 120 px on one row.

| Build | Pixels differing | Worst tile | Longest run |
|---|---|---|---|
| e53cbc2 (floor) | 0.42 % | 6.2 % | 4 px |
| AH-BRIEF-03 | 0.48 % | 9.7 % | 21 px |
| AH-BRIEF-04, clock block set aside (`--hide .ah-clocks`) | 0.48 % | 9.7 % | 21 px |
| AH-BRIEF-04, whole page | 16.99 % | 99.8 % | 837 px |
| AH-BRIEF-05, clock block set aside | 0.48 % | 9.7 % | 21 px |

AH-BRIEF-03's difference is the evidence marker moving onto its line. AH-BRIEF-04 moves the clocks under the deck by
owner direction, which shifts everything below; with that one block set aside the headline, deck, take and
everything below are pixel-for-pixel where AH-BRIEF-03 had them. `visual01_mutations.py` plants eight defects and all
fail: a surface removed, a rule removed or added, a 6 px drift, the signed bars, a take recoloured muted, a blue-only
paper shift, the deck pushed down by the clock block.

**Run against the AH-BRIEF-02 build,** the same harness fails on each owner finding: the masthead and frame, the
Second Read alignment, the rate arrows, the Sources & coverage marker, the evidence marker offset and overflow at
320 px.

## Publication (AH-BRIEF-06)

- **Served tree.** A built tree holds only `.html` and `.svg` reader pages. The byte-exact originals
  (`legacy.html`) and the internal manifest are written to `<tree>-private/`, beside the served tree and never inside
  it; the build refuses a private record inside the output. The manifest's `served` map binds every served file to
  its sha256.
- **Reader routes.** An edition is served at `editions/<session date>-<checkpoint>/` (for example
  `2026-12-08-close-1m`). Run IDs, checkpoint IDs, UTC cutoffs, interpretation runs and the Technical details drawer
  are the production page's diagnostics: a native page carries none of them. The legacy page is unchanged.
- **Scanner.** `experiments/amon-hen/release_scan.py <tree> [--release]` fails on any file type other than HTML or
  SVG, configuration or manifest files, private mailbox references, local paths, run and checkpoint IDs, raw UTC
  stamps, diagnostic fields, credential signatures and email addresses. With `--release` it also fails on any
  marker of a release hold.
- **Release holds.** `experiments/amon-hen/release-holds.json` lists material whose distribution rights are
  undecided. `amon_replay --release` leaves it out of the served tree and states the reason in reader terms. The
  review build and the pinned originals keep it. The first hold is the MI-235 summary statistics: the Research
  study and Issue 001.
- **Unpublished sources.** A source with no reader-facing address reads "internal record, not published". The
  private provenance is kept outside the repository (`local/private-provenance.json`, gitignored) and is never rendered.
- **Closed-row previews.** A relationship disclosure's closed row carries the relationship's dated numbers. A
  decorative miniature of its figure sits beside them (curve gap, nominal = real + compensation bar, volatility rank
  mark); the numbers are its text equivalent. On phones the preview sits under the title and subtitle. The
  disclosure marker is teal.
- **Tickers.** The first use of each ticker on a page is an `<abbr>` with its name, so the words read are unchanged.
  The reader guide lists every ticker on the page (`TICKER_NAMES` in `render.py`).
- **Events.** On the native page, the day's events sit directly under What matters next, ahead of the watches.
- **Touch targets.** Compact controls keep their drawn size. A transparent, centred hit area makes each at least
  44 × 44 px: the evidence mark, a figure's value link, a breadth number and every primary navigation link.
  `experiments/amon-hen/touch_targets.cjs` checks the rendered hit areas, point by point.
- **Numerical cells.** A figure stays on one line. The clock beneath it may wrap within the column.

