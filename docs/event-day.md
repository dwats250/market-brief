# Fed decision days (`market_brief.event_day`)

Display only, native page only, off. Switch: `flags.event_day` with `event_day.from_session` in the flag file the page is
rendered with (the publisher reads `experiments/amon-hen/treatment-05.json`, not `config/experiments.json`).

## What the reader gets

| edition | added |
|---|---|
| the previous session's close; the decision day until the statement | at the head of What matters next: "Fed decision", its clocks, the target range the page already holds, "What the market expects is not observed here." |
| from the first edition whose evidence holds the statement, to the close | "Since the Fed statement": SPY, QQQ and GLD at this edition's prints, a tick at the last prints before the statement |
| the next session's premarket | the same block: before the statement and near the decision day's close, then the premarket prints on their own basis |
| three weeks after a decision, until 2:00 PM New York | "Fed minutes", below the day's releases |

On each of the first three, one line under the deck (`fed-notice`) names the event with its clocks and links to the
part below; on a decision-day page that carries an earlier read it also states that read's own clock, so the two clocks
stand together on the first screen and no order has to be claimed. The press conference stays in the line until it begins. A minutes day gets no such line.

The composed page only (`brief_composition`). The block stands directly under the read's own figure; it is drawn from the
`standouts` macro because the opening calls that macro there. It uses classes the accepted page header already has, so no
stylesheet has to be listed before it.

## The calendar (`config/event_calendar.json`)

Typed by hand from the Federal Reserve's calendar page; `source` says when it was read. The page gives no clock times: the
2:00 PM statement and 2:30 PM press conference are the Committee's practice, and the file says so. A meeting with
`statement: null` (the October 2027 strategy meeting) announces nothing here and has no minutes date. Minutes dates are
not in the file: they are derived from the page's three-week rule and the reader is told so.

Upkeep: read the page again after each meeting (a date is tentative until the meeting before it), and add the next year's
dates before December 2027. After the last meeting in the file the switch does nothing.

## What cannot happen

- **No request, evidence or stored record changes.** The view is made when a page is drawn, from archives.
- **A defect cannot cost an edition.** A damaged calendar gives no meetings; any other fault leaves the block out, with one
  line in the log.
- **Nothing is estimated.** No earlier print of the same session before the statement, no statement in the run's own
  evidence, a print older than the statement, another source or baseline: that row, or the whole block, is absent.
- **One line when the Fed's own item is late.** The block needs the statement in the run's own evidence. If the press feed
  has not carried it when the 2:00 PM edition is prepared, that page has no block. The line under the deck says when the
  statement was due and that the page was prepared before its sources held it. Nothing is said of the decision.
- **One line when there are no prints to compare.** The statement's clock and, when the run read it, the target range.
- **No cause.** Prints are about an hour apart. The first minutes after the statement are not observed, and it says so.

## The decision itself

The press feed gives a title and a time. The block shows those and says the decision is not collected. When a run was made
with the collector's `fed_target_range` on (`config/sources.json`, off), its evidence holds the range and the change, and
the block states them in place of that line.

## Publishing

A page with this block reads earlier editions, so with the flag on the publisher renders every edition again on each build
(`autopub_tick`, as for `analysis_depth`) and compares it with what is out. Under sealed history a published page may not
change. It would, and the build would be refused, if an edition another page measures from first reached the publisher, or was
run again, after that page was out: an edition from before the statement (every later page of the day reads its prints), or
the decision day's close edition (the next premarket page reads it). The remedy is an entry under `sealed_history.corrections`. For the same reason
a date in the calendar is not changed once a page has used it, and `from_session` is set to a session not yet published.
