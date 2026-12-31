# The composed Brief (`brief_composition`)

MI-BRIEF-COMPOSITION-01, refined by MI-BRIEF-COMPOSITION-02 and its R1 reconciliation. A presentation flag for the native reading surface
only, off in the repository. It changes where things are, what is shown open, what is grouped and which shared
explanations are stated once. It adds no measurement, calls no model, reads no archive and changes no stored record,
the production page, the Markdown or the analyst request. With the flag off the page is byte-identical to the page
without this change.

It arranges whatever the page already holds, so it works with any combination of `macro_relationships`,
`analysis_depth` and `participation_section`; a part whose view is absent is simply not drawn.

## Reading order

| | Standard native page | Composed page |
|---|---|---|
| 1 | Opening, Take, What changed, the read | The same editorial unit: headline and synthesis (under the read's clock label on a carried page), the two clocks, the Take with its supporting observation and figure. On a carried page the figure is **Latest prints**. Then **Standing out in the evidence**, What changed (since the analysis first), the read |
| 2 | What matters next (events, watches, flagged, the record) | **What matters next**: only what is still ahead at this page's clock |
| 3 | Macro & rates | **Equity structure**: the stored read, breadth at the open, sector ETFs, mega-caps, one column key, flagged names |
| 4 | Participation | **Macro & rates**: the stored read, the curve table, four relationship heads each with its disclosure, then metals and the daily clock |
| 5 | Sector view, Equity structure | **The record**: what has passed, earlier reads, the earlier-watches tally, How this read has held; then the guide and sources |

## Rules (all in `src/market_brief/amon_composition.py`)

**Latest prints (-02, placed by R1).** A page that carries an earlier read shows the market as last observed inside
its editorial unit, so the inherited headline never stands alone as the current state. R1 restored the unit: the
headline and synthesis come first under the label "The 8:01 AM read · as written, unchanged", the two clocks
(market data and analysis) follow, and the band takes the place of the read's own figure in the Take row, never
before or between the headline and its synthesis. Its caption says it is observed, not the written analysis. The read's own lead figure names its instruments; for each,
the band draws the latest print on a common zero, with a tick and a small figure at its print when the read was
made. A row is comparable only when the current print is the same evidence row on the same unit, baseline and
source, with a usable status (the rule `since_analysis` already applies). All or nothing: when any lead instrument
lacks a comparable print there is no band and the read's own figure stays. With the band, the read's "At the
analysis" figure is omitted (its values are the band's ticks and small figures); the clocks always stay. The headline, deck and every analytical sentence are
printed as stored; nothing is re-written or generated. The band states its own rows' time, never the page's
market-data clock (MI-ULTRAREVIEW-01-R1): the read's lead may be a group the equity tables do not print, such as a
Treasury daily change. Its caption gives the latest row's clock (a daily observation's date; dated when the print
is from another session), "delayed" or "provisional" (a near-close print) when every row is, and the rows' own basis
("change vs the previous regular close", "daily change vs Tue, Dec 8", otherwise the stored baseline as written).
A row older than the tables' shared-clock tolerance (five minutes) carries its own clock under its name ("Wed, Dec 9
· 1:40 PM" when it is another day), and a row carries its status when the others do not. The note wraps inside the
name column rather than widening it, so every row keeps the common zero, and the figure's text alternative repeats
each note. A lead print with no observation time gives no band.

**The read under its own clock (-02).** On a carried page each stored interpretation (the read, the Equity
structure read, the Macro & rates read) is labelled "The {clock} read".

**What is ahead, and what has passed (-02).** What matters next holds the read's watches whose horizon has not
passed, earlier watches still open and releases not yet due. Watches past their horizon or already judged,
releases whose scheduled time passed and retired watches move to The record. The read's What-matters-next paragraphs
travel with its watches: ahead on the page that made the read, or while any of its watches is open. On a carried
page the section names its source ("From the 8:01 AM read"). Nothing is re-worded or dropped.

**Session-start note (-02).** "First edition of this session; nothing is carried forward yet." is omitted when
the record shows what the read inherited from an earlier session (it would contradict it). On a page that carries
the read it is dated to the read: "The 8:01 AM read had no earlier edition of this session to carry forward."
An edition whose evidence has `continuity.first_analysis` (docs/BRIEF_SCHEMA.md) says instead "First accepted analysis
of this session; earlier calls from the previous session were not reviewed." or one of its variants, and "The 8:01 AM
Vancouver time read was the first accepted analysis of this session; ..." on a page that carries the read. That note is
printed as it comes: the omission above does not apply to it.

**Change windows (-02).** What changed shows the read's own window (since the analysis) before the latest step
(since the preceding edition). The same windows, rows and words.

**Standouts.** At most three, breadth before rates. Each is an observation the page already computes that is
extreme on the scale the measure itself states:

- an index whose move and breadth disagree under the participation rule (its `divergent` class), on an opening
  edition with a measured reading only. A carried edition never surfaces the opening reading as current;
- 2s10s at the highest or lowest entry of its retained path;
- 10-year volatility at or above the 95th, or at or below the 5th, percentile of its own trailing readings;
- real yield and inflation compensation offsetting each other in the latest daily change.

The list is labelled as composed by fixed rule and not part of the written analysis. It states no cause. A row's
date is not repeated when its own text already ends on it (-02).

**Promotion.** The first rates standout the page holds a figure of, and only that one, shows its full figure in
the main read: the 2s10s path, or the contribution bars. Volatility has no figure of its own, so a volatility
standout promotes nothing. Every other relationship keeps its miniature, its numbers and one sentence on the page;
its full figure is in the disclosure directly beneath its head. A day with no such standout promotes nothing.

**One statement, once.** A sentence shown in a relationship head is not printed again inside the disclosure
beneath it. The funding head is subtitled "overnight rates against the 2-year" only when the policy comparison is
present; otherwise it is "secured and unsecured overnight rates" and carries the funding trend. In -02, a head's
miniature does not repeat the date the section already states (the funding miniature keeps its New York Fed business
day); the curve table note does not restate its column head ("Daily change versus Tue, Dec 8."); the promoted 2s10s
figure does not repeat its date range in its caption and axis note (its axis ends and source line state it).

**One equity key.** The sector and mega-cap tables share one footer only when both state the same change basis, the
same clock, the same notes and a 20-session return spread. In -02 that footer is a key, one entry per column (the
spread columns, Change, 20D · 50DMA), each stored note kept word for word after its column name; a note that names no
column stays a sentence. One exact-values disclosure follows. When the bases differ (a premarket edition, for
example) each table keeps its own caption, notes and exact values. The metals table, when it states the same basis,
clock and notes, points to the key instead of repeating them, and its exact values join the section's exact-values
disclosure (-02).

**Breadth.** A measured opening reading sits after the stored equity read and before the tables. A carried
reading is a dated reference after the current tables, with its original clock and when its capture began; its
heading already says it is a dated reading, so the note does not repeat it (-02). When every index is measured, the
sentence comparing the two indexes ("The two indexes read differently: …") is omitted: it restates the two labels
printed on the figure directly above it. It is kept when an index is not measured.

**Continuity.** One mark per ended watch, grouped by the last verdict the analyst stored (strengthened, weakened,
reversed) or "ended without a verdict". Counts of stored records only: no hit rate, score or derived verdict. The
record grows with the archive and the page does not (MI-ULTRAREVIEW-01-R1): at most 40 marks are drawn, two rows
on a 390 px phone. Beyond 40 ended watches the marks are drawn in proportion (largest remainder; every group with a
stored outcome keeps at least one, and a larger count never draws fewer marks) and the note says so. The key and the text alternative always state every count.

**Ended watches (R1).** In the record, an ended watch keeps its question, evidence mark and status in view; its
cited prints and tests are one disclosure. The stylesheet leaves it closed on a phone (a 44 px "Prints and tests"
row) and shows it, without a summary, on a wider screen. One markup for both.

**Evidence marks (R1).** Each evidence mark is bound to the word before it by a no-break space, so a mark never
starts a line alone.

**Rules and grids (R1).** A rule between top-level regions (clocks, standouts, sections, the read, the page foot)
spans the full column, as the Take row does; rules inside a section follow the text measure. The six-figure daily
clock is three by two (two by three below 360 px), never four and two.

**Phone spacing scale (R1).** On a phone only, the larger spacing tokens step down (gutter 18→16, top 22→14,
s5 24→18, s6 32→24, s7 48→32; s1–s4 unchanged) and the phone page's fixed section, What-changed, Take-row, status
and clock gaps map onto them: a section transition is 24 + 12 px (was 38 + 17). Type, line-height, the 44 px touch target, table cell padding and charts are unchanged; desktop is unchanged.
The scale and the section pair (`--section-gap`, `--section-pad`) now live in `amon-foundation.css`, canonical for every
page ([AMON_DESIGN_STANDARD.md](AMON_DESIGN_STANDARD.md), canonical successor); the Brief renders identically.
On a phone, an evidence mark's 44 px touch area grows leftward from the mark, so a mark that ends a line never
reaches past the column.

**Spacing (-02).** One rule between regions: Macro & rates' last disclosure does not draw a second rule above The
record, and How to read this brief and Sources & coverage sit directly under the record's last disclosure, one rule
each. On a phone, a label's sub-line stands under the label rather than wrapping beside it, and a relationship's
miniature stays beside its numbers.

## Proposed component variants (not accepted design)

Each uses foundation tokens and the Brief's type scale only; the stylesheet adds no colour, font or asset.

| Variant | Class | What it is |
|---|---|---|
| Standouts list | `.standouts` | A labelled list of at most three rows: group, bold observation, its scale, its date |
| Relationship head | `.rel-head` | A label, the existing miniature and numbers, one sentence, optionally one full figure; the existing disclosure follows without a rule between them |
| Continuity tally | `.continuity`, `.tally` | At most 40 12 px marks (two rows on a phone) with a counted key |
| Latest prints (-02) | `.since-read`, `.read-kicker` | The existing signed-bar figure with a tick at the earlier print, in the read's figure slot (R1); a teal label naming the read's clock |
| Ended-watch detail (R1) | `details.past-detail` | Prints and tests of an ended watch: closed on a phone, always shown wider |
| Column key (-02) | `.eq-key` | A two-column definition list: column name, its basis |

Shared components are consumed unchanged except one optional argument: `spread_history(h, lean)` omits the
sentence that reads the plot back when the figure is shown in the main read (the sentence remains the plot's text
alternative and is printed in the disclosure) and, in -02, the date range in its caption and axis note.

## Dependencies not built here

- For the written analysis itself to weigh a standout (rather than the page naming it beside the analysis), the
  analyst context would need the rank and extreme fields. That changes the paid request and needs an evaluation.
- Rows in the equity tables carry no flag for "cited by the analysis"; marking them would need that field.
- A dated, deterministically generated Rates & funding page (persistent charts, historical relationships,
  educational context) would let the Brief keep consequential rates developments and link to the full reference
  surface. Recorded as a future concept; not built.

## Reading-path switches (2026-12-30, off and undated)

Three dated switches in `config/experiments.json`. Each changes presentation only; with one off, or for a session
before its date, the page is byte-identical. Each falls back to the former block if it cannot be composed.

| Switch | Module | What it does |
|---|---|---|
| `policy_funding_scale` | `amon_funding` | Policy and funding as one yield scale: EFFR and SOFR in the target range, the 2-year, the gap. Closed, two sentences by fixed rule (MI-FOUNDATION-03): the size of the gap and what it is consistent with (within 10 bp: neither way), then that the gap also contains a term premium and is not a clean reading of what is expected. Open, what a 2-year yield is made of, that this page observes only the sum, and what would separate the parts. Every sentence about the target range names the day it is for, and the closed block speaks of the range only when a rate was outside it. Overnight rates are a day late: when the calendar (`config/event_calendar.json`), the Fed's own statement item or a decision this run read lies between the rates' date and the edition, the block gives the gap and the range as they were, and nothing as current. When the picture cannot be drawn the former block stands with its range dated, and says so when the 2-year and EFFR are not held for one date. The daily changes, windows and SOFR − EFFR detail move to the Funding group of the exact values |
| `opening_measures` | `amon_measures` | The first figure's caption states the span of its rows' clocks; a supporting row of another measure names it |
| `figures_drawer` | `amon_drawer` | The exact-value drawers become one, "Figures on this page", in Sources & coverage before the ledger. Every figure keeps its evidence link and every `#values-…` address |

Published pages take their styles from the accepted head, so what these templates write in `<head>` shows in native
renders only. To publish, list each stylesheet before its switch's first session (see `amon-supporting-pages.md`):

```bash
for s in measures figures funding; do "$PY" -B experiments/amon-hen/supporting.py style \
  templates/_amon_brief_$s.css --from-session DATE --note "What the reader sees."; done
```

The publisher reads its switches from `experiments/amon-hen/treatment-05.json`, so the dates go there as well.
