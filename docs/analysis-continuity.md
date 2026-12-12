# Analytical continuity on the page (MI-CONVERGENCE-05 WP3b)

`market_brief.analysis_depth.view(edition, earlier)` builds, from retained records only, the blocks of a reading
treatment: what the standing read is, what changed, what would change it, and how earlier calls have gone. It makes no
model call and no network call. It is behind the `analysis_depth` flag, off in committed files; with the flag off the macros emit zero
bytes and the site is byte-identical (see "Flag-off proof").

## Rule of the module

Every statement is derivable from the retained record of the edition being rendered and of strictly earlier editions.
Where the record cannot support a block the block is absent or says so plainly. No verdict is invented: a verdict the
page shows is one the analyst stored, with its own time, or an arithmetic fact about two stored numbers.

## Inputs

`from_desk(edition, archive)` turns one admitted edition (the shape `amon_ledger.edition_inputs` returns) into
`{packet, interpretation, meta, slug, data_only, degraded, state, handoff}`. `state` is the run's `edition_state.json` and
`handoff` its `session_handoff.json` (close editions only), both read from the archive and accepted only when their
content hash verifies (`members`). `view` takes the edition and the list `earlier` of the same shape.

## Leakage guarantee

`view` filters `earlier` itself: an edition not strictly before this edition's evidence cutoff, or with the same run id,
is dropped and counted in `earlier_dropped`; duplicates are removed; the rest is sorted newest first, so the result does
not depend on the caller's order. A stored assessment dated after the cutoff is dropped. The next scheduled edition
comes from `schedule.next_checkpoint`, never from the edition list. Tests plant a canary string in a later edition's rows,
events, context, watch text, take and handoff and assert it never appears.

## Blocks

| Block | Content | Absent when |
|---|---|---|
| `read` | who made the standing read and when; carried or fresh; editions since; the verdicts stored about the read before it (`prior`) and a status | no interpretation (data-only) |
| `changed` | for each window, same-basis moves of the cited observations with a stated materiality rule, gaps, stored verdict changes | first of session with no earlier edition, data-only |
| `rival` | the analyst's stored "could also be" lines and stored weakened or reversed verdicts | none stored |
| `scheduled` | releases since the preceding edition, whether already on its calendar, new context items, due-but-unrecorded events, and the fixed "market-implied expectations are not observed" note | nothing new and nothing scheduled |
| `invalidation` | the take's stored breaker; each live watch's contradiction, horizon clock, stored evaluability; the next scheduled edition. In the data only: the page already prints the take and each watch's "Changes it" | no take |
| `watch_prints` | for each watch on the page whose horizon has passed and that has no stored verdict: its cited observations at the print the analysis (or the edition that set it) saw and at this edition's print, same rules and clocks as `changed`; keyed by the watch's condition text (`text` as the page prints it, `raw` as stored) and its index in the interpretation's watch list | no such watch, or no comparable print |
| `sessions` | what the session inherited from the previous close; what a close carries forward; age in sessions (XNYS calendar) | no state record |
| `earlier_calls` | counts of ended watches and relationships and the stored verdict history | no state record |

What the page prints (round 2, "add only what the page does not already say"):

- `depth_changed` (inside What changed): rows only for material changes, at most 3 against the preceding edition and 4
  against the analysis, largest first. With nothing material the window is one sentence naming the largest routine moves.
  Everything else is one "N more cited observations moved" line. One short basis sentence; the full rule is in the disclosure.
- `depth_read` (before What matters next): only the analyst's judgement of the read before this one ("2 of 3 earlier watches
  judged: held; 1 not judged"), stored counter-verdicts the page does not already show in What changed, and what was
  released or arrived since the preceding edition (with the not-observed sentence as fine print). It prints nothing when none
  holds. The stored alternatives, the take and the watches' "Changes it" are on the page already and are not repeated.
- `depth_watch_prints(d, condition)`: one compact line inside a watch (nothing when there is no data). The later print is
  the last retained edition inside the watch's horizon when there is one (the same rule as the Earlier calls rows), labelled
  "the last edition inside its horizon"; otherwise this edition's print, labelled "the latest print, after its horizon ended".
  A print taken from a delayed row is marked "delayed" on whichever side it stands, in windows, watch lines and Earlier calls.
- "Released or new since the <edition>" lists only releases and context items published after that edition's cutoff (an item
  published earlier and first collected here is kept in the data as `first_collected`, not shown as new) and names the day
  when that edition was a session earlier. Verdicts the page's What changed already prints for the carried analysis are not
  repeated. An instrument that appears twice in a list names its measure.
- `depth_held`: the single closed disclosure, "How this read has held": inherited and carried calls, earlier calls (with their
  cited prints where the data exists), and the full comparison rule with the not-observed sentence when no release block
  already carries it.

A data-only edition returns only `scheduled`. A degraded edition is labelled and carries the earlier read. A carried
edition adds a second window against the frozen evidence of the analysis when the preceding edition is not the origin.

## Comparison and materiality (`analysis-depth/1`)

Two prints are compared only if topic, metric, unit, baseline, source and frequency match, both are usable, the later clock
is strictly later, and an intraday print is set against another print of the same ET session. The delta is arithmetic on the
two stored numbers, each shown with its own clock. Nothing between the two prints was observed. Units compared: `%`, `pp`,
`bp`, `% yield`.

Rows are shown for material pairs only; routine moves are named in one line. A pair is material if its absolute change reaches the packet's NOTABLE step (1 pp, 10 bp) for a measure that is one
session's own move (an intraday print, a yield, a daily return or daily change; a 20-session return drifts when a bar is
added, so it only counts through the next test), or reaches the SMALL step (0.25 pp, 3 bp) and either turned sign (both
non-zero at two decimals) or crossed a packet magnitude class. A stored weakened or reversed analyst verdict made in this
edition, the loss of a source, and a cited intraday print the earlier edition of the same session had and this one lacks are
also material. A change in how an edition labels its data (the close edition's provisional near-close status) is not a loss:
the prints are still timestamped and compared. (Round 1 read that relabelling as "intraday observations ended", which was
false on every close page.) An identical value at a new
clock is `unchanged`, not a move.

"Nothing cited moved past its test." is written only when at least one pair was compared. When none
could be compared the window says so and says nothing about change.

## Status rule `stored-verdicts-v1`

Maps stored analyst verdicts only: strengthened gives held; weakened or reversed gives weakened; both give mixed; all
unresolved with a non-assessable stored evaluability give "not testable"; otherwise "not assessed". The standing read's own
status is "not assessed" until the next analysis edition judges it; `read.prior` carries the verdicts about the read before
it. The page never prints a bare label: it says how many of the earlier watches the analysis put to a verdict and lists the
verdict words with counts ("2 of 3 earlier watches judged: 1 strengthened, 1 weakened; 1 not judged"). The count, the words
and the summary label all come from the one set: the watch verdicts (stored in the state or in the analysis's own watch updates),
restricted to the watches the analysis was handed (`prior_state`). Relationship verdicts are counted and worded apart
("1 relationship judged: 1 strengthened") and never colour the watch label. `unresolved` is the analyst declining to judge and
counts as not judged.

## What is deliberately not done

All 223 live watch entries in the 2026-12-01..10 window store `values: {}`: every confirmation and contradiction is prose.
So the module never decides whether a condition was met, shows no hit rate, and says no score is stated (fewer than 20
sessions of retained history). Release rows carry no consensus or prior, so "priced in" and surprise are never stated.
Positional ids such as `fed-item-0` are not stable across editions; events and context items match on title and time.

## Wiring (lead-owned files; not applied here)

The lead has wired this (`amon_replay.desk_views`, `render(..., desk=...)`, the macros in `brief.html.j2` and
`_amon_opening.html.j2`). The one call added in round 2 is the watch line: import `depth_watch_prints` with the other macros
in `brief.html.j2` and call it inside each watch block that can show "horizon passed": after the meta line of a new watch,
`{{ depth_watch_prints(analysis_depth, w.condition) }}`, and inside each carried and each earlier (retired) watch,
`{{ depth_watch_prints(analysis_depth, c.hypothesis) }}`. It prints nothing for a watch without data.

## Replay

`python tools/depth/replay.py --inputs <run archives> --from 2026-12-01 --to 2026-12-10 --json depth-replay.json --md
depth-replay.md [--notes comparison-notes.md]` computes the view for every admitted edition of the window with only strictly
earlier editions as history and writes both files. Two runs are byte-identical.

## Flag-off proof

Every macro returns nothing when its view is None (tested: `test_determinism_and_flag_off_zero_bytes`). A full-site render
with the flag off, once through a copy whose `brief.html.j2` also calls `depth_watch_prints`, once through the committed
wiring, compared byte for byte with `diff -r` (140 files, identical). Round 1 recorded the same comparison against the
base revision for all 78 admitted editions.
