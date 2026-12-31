# Brief schema and presentation

## Reader contract

Every brief has a session/date, generated time, evidence cutoff, and coverage
line. A fresh document does not imply fresh market observations. The banner's
qualitative state is labeled INTERPRETATION; underlying measurements are OBSERVED.
WATCH means a conditional observation to revisit, never permission to trade.

The proposed Markdown and HTML editions contain the same substantive content.
Target 600–900 words, no more than six banner facts, three attention names, three
watches, and a short source strip. Missing sections get a compact limitation,
not filler. Avoid repeated summaries of the same moves in multiple sections.

## Human-facing hierarchy

| Order | Section | Content and limits |
|---|---|---|
| A | Header | Masthead with the date; a status line only when not LIVE (`SAMPLE · Premarket edition`); three clocks: `Prices` (latest table print or `prior close <date>`), `Analysis` (`<time> · premarket` / `opening structure`), `Next` (`<time> · price refresh` / `analysis update` / `close snapshot`, or `<date> · <time> · premarket analysis`), or one `Prices & analysis` line when a synthesis's two clocks coincide; sample or commissioning truth stated once |
| B | Headline, character, executive read | One headline claim (the condition); the session character (the latest tape) with no visible label — the qualitative state is recorded, not displayed; one or two short paragraphs (the mechanism); then "The take:" in one line (the stance and what would break it) when the analyst committed to one; missing domains in plain language. No figure strip: the tables and their captions are the current-print surfaces |
| C | What changed | A section captioned by its anchors ("vs the previous close · date", "vs premarket and the 6:31 AM PT refresh"), ending on a carried page at its analysis ("· through the 7:01 AM PT analysis"). Adjudication of the prior accepted state, once: verdicts on carried watches (strengthened / weakened / reversed), then verdicts on carried relationships, then analyst-interpreted `changed` comparisons; a lower-priority record that cites no current evidence beyond what an earlier bullet cited is the same conclusion twice and is not shown; "unresolved" never renders here; a plain note when nothing comparable changed or continuity is unavailable |
| D | What matters next | The watches continuity will carry forward, at most three: new watches with natural horizons ("Into the close…", "By the 7:00 AM PT update") and their confirm / changes-it criteria, then still-active carried watches as questions with their horizon and confirm / changes-it criteria (never their verdict, which What changed holds); every other carried watch (expired or set aside without a verdict, reassessed or not) in one collapsed "Earlier watches" drawer; attention items only for instruments the lead, What changed and the live watches do not already cover (empty is normal); today's and next-session events |
| E | Macro & rates | The rates module first: "U.S. Treasury par curve · <date> · official daily observation" (or "latest official daily observation"), 2Y/5Y/10Y/30Y with yield (`5.18%`) and paired daily change (whole bp, neutral colour), 2s10s and 5s30s lines ("31 bp · 5 bp steeper"), the named curve move in bold with its sentence, an inline chart of the observed tenors with the prior entry dashed, notes (release-after-curve, stale, missing spread); then the analyst's paragraph (why the move matters; gold and miners when they move the story); then the proof; then the Metals table under its own caption and its own clock (one row per metal instrument with its named benchmark, spread emphasised) |
| F | Sector view | Sector names first, tickers muted, ranked by the labeled 20-session spread vs SPY strongest to weakest; a separate dated change column; missing ranks last |
| G | Equity structure | Interpretation first, then the mega-cap table (dated change, 20D, vs QQQ · 20s, vs 50DMA) |
| H | Cuttingboard context | Optional literal quotation; omitted when absent |
| Guide | How to read this brief (collapsed, HTML only) | The latest curve move, 2s10s, 5s30s, bull and bear, the par curve, the three clocks, § evidence, all curve moves |
| Footer | Sources & coverage (collapsed) | Basis, limitations, source ledger, evidence ledger, technical details including continuity status |

Editions share one contract; `config/editions.json` sets the budget profile and word guidance
for the two synthesis checkpoints (rich premarket, light opening structure). Deterministic
checkpoints (open +1M, hourly refreshes, close snapshot) render the last accepted synthesis from
its frozen interpretation record (`market-brief.continuity.v1`, kind `interpretation`: the
narrative, every cited row at the values the analyst saw (the take's included), the prior state it assessed (each
carried watch with its question and criteria), resolved horizons, selected triggers) under this run's observed
record. The header therefore names each clock for
what it measures: "Prices" (the latest table print), "Analysis" (the interpretation and its edition) and
"Next" (the scheduler's next update, which the page marks "Update due … has not published" once it is
overdue in the reader's browser). Each row keeps its own observation clock. The "What changed" heading
carries a sub-caption naming the anchors and, on a carried page, the analysis it runs through.

One idea has one home. The lead claims it (headline: condition; character: latest tape; summary: mechanism;
take: stance and breaker), one evidence section proves it, one watch tests it, and What changed carries every
verdict on an earlier hypothesis exactly once. The order is fixed and top-down: the macro backdrop with metals,
then breadth, then the names. Numbers share one style everywhere: `+0.53%`, `−5.30 pp`, `−6 bp`, `90.02 USD`
(no space before a percent sign, a true minus for every negative); on phones numeric cells never wrap and the
tables flex to the width.

## Narrative record

Schema name: `market-brief.narrative.v2` (v1 plus `take`). Besides `schema_version` and `mode`, the narrative
holds only analyst content; run identity, evidence hash, model identity and route, prompt hash and schema hash
are caller-owned provenance in `metadata.json`. Fields:

- `banner`: `label`, `class=INTERPRETATION`, `evidence_ids`, `limitation`.
  Allowed qualitative labels: RISK-ON, RISK-OFF, MIXED, INDETERMINATE, recorded in every
  continuity record and never displayed on the page. Optional improving/deteriorating
  modifier only with comparable prior evidence.
- `summary`: up to two paragraph records.
- `take`: the one interpretation the analyst could turn out to be wrong about: `text` (one short sentence,
  160-character target), class INTERPRETATION, up to four current evidence IDs. Empty (no text, no evidence)
  when the evidence is too thin; never text without evidence or evidence without text. Current supplied
  evidence only, grounded placeholders, no literal numbers, no trade language (the market noun "sell-off"
  is allowed). A narrative frozen under v1 has no take and renders without one.
- `sections`: keyed macro/equities/attention/cuttingboard/events; each paragraph
  has text, class OBSERVED or INTERPRETATION, evidence IDs, uncertainty, and an
  alternative if it proposes a causal relationship. Factual tables come from
  the evidence renderer, not freeform model-authored numbers.
- `attention`: up to three items, each an admitted attention trigger `id` with a short `why`;
  the selected IDs are derived from these items, and no invented triggers.
  A `why` that holds a placeholder or a brace is accepted but not printed, because the item cites no rows to fill it
  from: the page, the Markdown and the Amon page give the trigger's own computed reason instead.
- `watches`: condition, observable confirmation, contradiction, horizon,
  evidence IDs. Class is always WATCH. The criteria must be observable by the horizon (from
  premarket, NEXT_BRIEF is the opening-structure update thirty minutes after the open).
- `character`: one short paragraph on the session's character with current evidence IDs;
  after a substantiated close it becomes the closing character.
- `relationships`: up to three; `carried_id` null with assessment `new`, or an exact carried
  ID with strengthened / weakened / reversed / unresolved, each carried record at most once.
- `watch_updates`: assessments of carried watches by exact ID; only `unresolved` is allowed
  when the watch is not `assessable` on current comparisons. A verdict is the change: the same
  move is not written again as a `changes` or `relationships` record.
- `changes`: up to three, each naming a deterministic `changed` comparison ID and citing only that comparison's
  `current_ref` and `prior_ref`. A comparison is `changed` only for a later entry whose value moved.

Prior facts are cited as `anchor:evidence-id` (`previous_close:`, `premarket:`, `latest:`) and
only inside the three continuity records above.

## Artifact contracts per run

| Artifact | Schema | Authority |
|---|---|---|
| `evidence.json` | `market-brief.evidence.v0` (+ `identity` per row, `continuity.comparisons`) | Factual record |
| `analyst_context.json` | `market-brief.analyst-context.v1` | Exact model input; `evidence_hash`, `edition`, `selection`, `prior_state`, `comparisons` |
| `narrative.json` | `market-brief.narrative.v2` | Model output, validated |
| `narrative.returned.json` | `market-brief.narrative.v2`, unvalidated | Only when a repair ran: the response as the analyst returned it. `metadata.repairs` records each change |
| `edition_state.json` | `market-brief.continuity.v1`, kind `edition_state` | `observed` (deterministic) + `assessment` (interpretation), content-hashed |
| `session_handoff.json` | `market-brief.continuity.v1`, kind `session_handoff` | Close-designated state, only after COMPLETED_SESSION or PROVISIONAL_NEAR_CLOSE |
| `metadata.json` | — | Hashes (prompt provenance is the prompt hash), model identity/route/profile/usage, validation, continuity outcome; on synthesis editions, `editorial` overshoots and advisory `style` telemetry, never a gate; a rejected generation keeps its call, route and (when a response arrived) usage and cost |
| `runs/attempts/<session>-<checkpoint>.json` | `market-brief.synthesis-attempt.v1` | Attempt accounting, never continuity: written before a production synthesis sends its provider request, uploaded as `market-brief-attempt-<session>-<checkpoint>`; the scheduler never pays twice for a checkpoint that has one |

### An analysis with no earlier edition of its session

`continuity.first_analysis` (flag `first_analysis_wording` in `config/experiments.json`, off) in the evidence, kept in
the edition state (`observed`) for the refreshes that follow, is present only on an analysis written after the premarket
checkpoint with no accepted state of its session. `first` is true only when the stored state proves that no analysis of
the session was accepted before it; `unreviewed` is true when the previous session's close held watches or
relationships, which this analysis was not given. The page then says "First accepted analysis of this session; earlier
calls from the previous session were not reviewed." It is reader wording: the analyst's context never holds it, and
neither does the interpretation record, which Amon Hen works out again with its own code. Evidence without the key (the
flag was off, or it did not exist yet) keeps the old sentence, "First edition of this session; nothing is carried
forward yet.", so no published page changes. Refreshes follow the analysis they carry, whatever the flag says by then.

**Amon Hen first, and then not simply back.** Two limits, both rehearsed on a copy of the publication (2026-12-22):

- Until Amon Hen's copy of `render.py` knows the key it prints the old sentence. Bringing the change there after such a
  page is out would change that page, and its sealed history refuses that. So Amon Hen's release must be live and
  verified before the flag goes on here.
- Once a page with the new sentence is out on Amon Hen, Amon Hen cannot simply go back to a release before this one (its
  commit must hold `render.first_analysis_note`): the older code would print the old sentence on that page, sealed
  history refuses the build, and **no later edition is published** until the newer code is back or every such page is
  listed under `sealed_history.corrections`, `keep` (Amon Hen's docs/amon-autopublication.md, section 12). To undo the
  wording, set the flag to `false` here and leave Amon Hen's code in place.

**A run that ends cancelled.** An analysis can be published and its run still end cancelled; its state is then not
restored, and the next page has no analysis and replaces it. While this flag or `carry_past_premarket` is on, a page
without an analysis therefore carries `data-earlier-analysis="published"` on its `html` element (and
`data_only.earlier_analysis` in `metadata.json`) when the page it replaces showed an analysis of the same session or
carried that mark. `none_accepted_today` reads it, so `first` is not claimed and the previous session's watches are not
given out a second time. No reader sees it, and Amon Hen's pages do not have it.

### How a watch ended

`continuity.watch_outcomes` (flag `watch_outcomes` in `config/experiments.json`, off; absent when there is nothing
to say) holds how each accepted watch's own two tests ended, settled by the edition that holds the prices, analysis
or not (`market_brief.outcomes`; one grammar and one judge with `verdict_check`). `rule` is its version; `today`
lists this session's settled watches, `pending` those not due, and `previous` {`session`, `items`} the previous
session's closing watches up to the 10:02 edition; `groups` is the text of the page, printed as stored. An item
keeps the watch as written and, for `confirmation` and `contradiction`, `words`, `state`, `why`, `parts` and
`evidence` (value, row reference, clock, status). `basis` says which prices: `closing_prints` (the last fifteen
minutes), `completed_bars` (the next morning), `either_side` (one from the last half hour before the end of the
opening hour and one after it: none is held at its end) or `edition` (the first after the horizon). `settled` is the run
that did it and, when a completed bar changed the answer of the close, `earlier` keeps the first one.

States: `met`, `partly_met` (a companion, "alongside NVDA", that did its part is not a part that came true),
`not_met` (every part is known to have failed), `not_fully_met` (a part failed and another is open), `too_close`
(within SMALL of `config/magnitude.json`, or two prices held disagree), `payout` (a possible payout could change the
answer), `evidence_missing` (no price, or the words ask for more than the prices show: `why` is `path` for the time
before the horizon, which is not checked, and `end` for the end of the opening hour) and `needs_judgement` (words no
rule reads). Of `path` and `end` the page tells how the test stood ("True at the close", "Partly true at the prices
before and after the hour ended"), and neither is ever `met`. For `payout` it says which it is: a date listed for the
instrument, or no confirmed dates held for it. "Holds its gain" and "gives back its gain" are settled only when the price is known
to have been up when the watch was written, in the same session; the first is met only by a gain at least as large as
then. "Turns higher" is left open where a payout was possible: it alone may be why the price stood lower before. When
a test is open for several reasons, one that would leave it open without a payout is given before the payout. A price
of an earlier moment than the close carries its clock, in the line and in the note. They are about the words of the
test, never about the idea or the analyst.

Two kinds of price are kept with a watch that needs them. `opened` holds the session's first prints, for a test about
the opening ("opens lower", "on first prints"): it is settled when they and the next edition's give the same answer.
`seen` holds each later edition's prices before the horizon, for a test about the whole way ("stays ... into the
close") or about one moment of it ("trades lower in the session"). For both the side has `along` (`editions`, `true`,
`open`, `first`, `against`, `apart`). An edition counts as true only when every part of the test was, as `open`, with the
reason, when that could not be said (too close, a possible payout), and as not true otherwise; the page tells the three
apart. For the first it says "True at every price held", or when it was not true. Such a side is never `met`: nothing is
held between two editions. The second is met by the first edition after its writing that saw it all true, and `at` is
that moment; that no edition saw it proves nothing. The opening half hour is not read: our second price is from after it.
A payout whose amount is on file (`config/payouts.json`, known when the run began) is counted, at the horizon and at the
editions before it: the answer stands when the price and the price with the payout both give it.

Words that say something changed ("overtakes", "gives up its lead", "reclaims its prior close", "closes back above")
are met only when the prices of the same session, when the watch was written, stood the other way, and "keeps its lead"
only when there was one. Otherwise the side is `needs_judgement` with `why` `stood`, and the page says how it stood.

A test without such words may have been true already when the watch was written. Where the prices it was written on say so
for the whole test, each part clear of its line by SMALL, the side has them as `already`. The state is the same, but the
page says "True when written, and at the close", with the prices of both moments, and not that something was met. It does
not say "still": the test may have been untrue in between. Nothing is said of it without a price of that moment, or for
a time that had not begun ("after the release"). For words of staying without a time ("stays lower") the line adds that
the time between was not checked. A test that failed, or half failed, is told with its moment ("Partly met at the
close"): its words may allow an earlier hour at which it was true.

The edition state keeps the record without `groups` (`observed.watch_outcomes`), so a later page never works it out
again. A page without an analysis stores no state, and the next edition settles the same bars again. The record is
in neither the interpretation record nor the analyst's context; both change only in `evidence_hash`, the seal of the
evidence they were made from.

### A verdict the prices contradict

`verdict_checks` (flag `verdict_check` in `config/experiments.json`, off; absent when there is nothing to say) lists,
in the interpretation record, each verdict on an expired watch whose own stated confirmation the completed session
contradicts: `strengthened` though it was not met, or not fully, or any other verdict though it was met. Each entry has
`path`, `carried_id`, `assessment`, `status`, `session`, `facts` (the instruments that decide it), `partly` (only when a
part failed and not every part is known to have: the sentence then says "not fully met" or "did not fully happen"),
`by_price` (below)
and `text`, the sentence printed under the verdict on this page and on every refresh that carries the analysis. The
other statuses: `change_not_met` (`reversed`, but what the watch said would change it did not happen, and its
confirmation is not known to have failed), `change_met` (`strengthened` or `unresolved`, but it did happen), `row_held`
(the reason says an instrument's closing row is missing, and this run holds it) and `true_so_far` (`weakened` or
`reversed` on a watch still running whose confirmation one moment is enough for, as "trades lower in the
session", and this edition's prices make true, none of which has moved against it). Never before its time for a test of
a close, a whole session, an opening hour's end or an event: 8:01 can neither meet nor fail those. Nor for words that
ask how the price stood before, such as "hold their gains" or "turns lower". The verdict, its reason and the analyst's
request are never changed, and no analysis is refused. A test is read only when
every word of it is in the grammar of `market_brief.verdict_check`. Anything else is left without a word, and so is a
result nearer to the line than the SMALL magnitude of `config/magnitude.json` (0.25 points), a session outside every
period in `covered` of `config/ex_dates.json`, and a result that a payout could have made. A payout can only lower a
fund's price, so a fund that closed above a line, or ahead of an instrument that made no payout, did so whatever the
payout was; that it closed below or behind decides nothing. **One test is read all the same, by price alone:** that
an instrument stands above or below its average, when every part of the test is about an average and only a possible
payout keeps it open, or keeps one failed average open beside another whose miss is certain, so that both are named;
inside `covered` or not. The watch and the page's own figure measure price there. The entry then has `by_price: true` and its sentence begins "By closing price alone" and ends "payouts not counted". A reason that
denies a row this run holds (`row_held`) is answered first. A closing price cannot prove a test about the way there:
"through the session", or "stays", "holds", "remains", "trades" or "is" with "into the close" or "to the close", can
be refuted by it and is otherwise left without a word. "Closes", "turns", "falls", "slips", "reclaims", "recovers" and
comparisons of the day ("beats", "leads", "outperforms") are read at the close, but "keeps leading" is not. Two limits
are accepted and are why the line begins "On closing prices" (or "By closing price alone"): "stays higher" with no word
of time is read at the
close, and "turns positive", "reclaims" or "trades above", unless "in the session" is added, is refuted by the close
although an earlier hour may have met it. An instrument may have made a payout when a record of any status lists it, or
when no period of `covered` that names it holds all the days asked about: the session, or an average's fifty sessions.
Each entry of `covered` has `symbols`, `from`, `through`, `sources` and `admitted_at`, and a run knows only those
added before it began. QQQ, whose dates come from vendors, is in none. The absence of an entry does not mean that a
verdict was found right.
Pages print the stored `text`, so turning the flag off never changes an edition already written. A reader that does not
know the key ignores it and shows the verdict alone.

### Repairs of a returned response

`analyst.repairs` in `config/editions.json` lists the enabled rules; each is applied to a copy, the validator then runs
in full, and no second request is made. An unlisted rule changes nothing. Four are
listed: `comparison-alias.v1`, and since the first release of MI-FOUNDATION-03 the three that leave a failing record out.

- `comparison-alias.v1` (enabled) rewrites a comparison id cited as evidence to the two observations it compares.
- `evidence-id-order.v1` (**off**, not listed: held by the owner) corrects an evidence id in the citation list of the banner, character,
  take, summary or a section when it names nothing supplied and its hyphenated parts are exactly those of one supplied
  id and no other. An id with two parts that each name a maturity or a rate (`5s-30y`, `effr-sofr`) is left refused:
  there the order is part of the meaning. No word is touched, and nothing a watch, verdict, relationship or change cites. It corrects a name;
  it does not show that the sentence, or anything else in the analysis, is true.
- `attention-row-name.v1` (**off**, not listed: held by the owner) corrects an attention id that is `attention-` and the id of the one row
  a supplied trigger rests on (`attention-SLV-spread20` for `attention-SLV-spread`). Only triggers resting on one row
  count: a row that two of them rest on, a row only a two-row trigger (a cross) rests on and a trigger already chosen
  are left refused, while a two-row trigger that shares the row does not stand in the way.
- `untestable-relationship.v1` (**off**, not listed: held by the owner) is an acceptance rule, not a rewrite: a carried relationship left
  `unresolved` may name the carried record's own instruments when this edition has no row for them. Any other verdict
  still needs the rows. What the sentence says is not checked, so it must stay unshown: no page or Markdown prints an
  unresolved relationship, and continuity keeps the carried statement. An analysis
  accepted only because of this rule says so in the run's own `repairs`, with the reason it would otherwise have been
  refused; the public log gives the rule's name alone.
- `optional-record.v1` (enabled) withholds the one optional record that holds a rejected
  response's whole fault: a new watch, an attention item or a new relationship. It applies only when leaving out that
  record, and no other, makes the rest valid, and only when no remaining sentence may point at it. The core and every
  `changes` item are never withheld, and a verdict on an earlier watch or relationship only by its own rule below.
  The repair keeps the record and the reason; the page's coverage limitations and technical details (also on
  refreshes that carry the analysis), the receipt's `synthesis.withheld`, the audit's `SYNTHESIS` line and a run
  warning each say what was withheld and why, in fixed words (the validator's own message can quote the analyst and stays in the run's
  `repairs`). The record's text is on none of them and never reaches continuity. A short note in plain words also stands
  beside the watches or the flagged names, wherever a watch or an attention item is missing. It is the renderer's own
  (`render.PLAIN_REASONS`); the interpretation record is unchanged. A new relationship is listed on no page and has none.
  Amon Hen's reader must understand every rule listed here before the list goes live: older readers refuse such an
  archive.
- `carried-verdict.v1` (enabled) withholds, by the same test, a verdict on a watch or relationship the analyst was
  handed, when that verdict fails its evidence check. It is left out, never accepted. The page says in What changed
  which question lost its verdict and why, and on the watch itself; the interpretation record's `withheld` entry names
  the carried record (`carried_id`). Continuity records `unresolved` in our own words and keeps the record open
  (`verdict_withheld`), past its horizon and the limit of three, until the next analysis has had its turn; that
  analysis ends it as any other, and a second withholding does not hold it again. An expired watch can be judged then
  only if its horizon's prints are supplied again, which is part of the flag `carry_past_premarket` because it changes
  the request; with the flag off it can only be left unresolved.
- `section-paragraph.v1` (enabled) withholds one paragraph of a section (macro, equities, attention, events) the same
  way. A section may be empty; the banner, character, summary and take are the core and may not.
- The ceiling over these three rules is two records in one analysis (`MAX_WITHHELD`), of which at most one is not a
  verdict on something carried. One more fault, or a fault in the core, and the analysis is refused whole.
- `horizon-daily-row.v1` (**off**, not listed) changes no response: it widens what the validator accepts. A verdict on an
  expired watch may also cite an instrument's distance from its fifty-session average, dated the session its horizon
  closed, when the watch's own test is that this instrument, named by symbol, closes above or below that average. No
  other measure is admitted, nor an instrument the test only mentions, and a test whose subject is not plain admits
  nothing (`continuity.averaged`). The watch must be declared for a close (SESSION or NEXT_CLOSE) and its horizon be
  that session's official one; the row must carry a date and no time, and that exact date. A horizon print is still
  required beside it. It does not judge whether the verdict is right, so **it is not to be listed while the flag
  `verdict_check` is off**: alone it would have published "weakened" on 2026-12-22 for a test that was met.
- `horizon-daily-row.v2` (**off**, not listed: the owner's hold on v1 covers it) admits the same row under the same conditions, and refuses a verdict that cites it
  when the closing prices say the opposite, by the judge of `verdict_check` (`synthesize.refuse_contradicted`). It
  needs no flag. Where that judge cannot decide it is silent, so an admitted verdict is not proved right.
- `stray-text.v1` (**off**, not listed) removes what is not the analysis: invisible characters, a doubled full stop, a
  missing space between sentences, and bare interjections at the end ("squeeze.Hmm.Wait."). It writes no word, and it
  never cuts a sentence that breaks off, because that may take back the one before it. What it cannot mend it empties
  where the field may be empty; elsewhere the answer is refused. The repair keeps the text
  as returned. The run log names the place only.
- `release-level.v1` (**off**, not listed) finds a revision quoted as the month's figure, or the reverse, from the
  release rows themselves. It drops the number where the sentence states the direction and stands without it ("cut close
  to flat at -57k"); otherwise the answer is refused.

`level-watch.v1` was withdrawn before it was ever listed (independent review, 2026-12-23). It let a new watch rest on a
small distance from a fifty-session average. It read the prior close's distance and never the day's price, so it
accepted "defends its 50DMA" of a fund below it and "loses its 50DMA" of a fund already below, in 19 of 19 tried cases,
and it saved no lost analysis. A watch on an average cites the instrument's `sma50` row instead.

Absent source evidence cannot be recovered through model confidence. "No major
news" is forbidden when collection only checked Fed releases. "No matching
items in the checked Fed feed" is a bounded observed statement. Economic releases
may precede price moves without proving causation. Compare actual versus survey
consensus only when both observations have sources.

## Visual direction

The standing visual grammar is `docs/VISUAL_LANGUAGE.md`; this section is the original brief it grew from.

Use an editorial note layout: warm off-white paper, dark charcoal body text, one
muted teal accent, amber for limitations, fine rules, and generous line-height
within a compact page. Serif headline, system sans-serif body, tabular numerals
for measurements. Keep the main reading column roughly 70–85 characters wide;
use small tables for facts and prose for relationships. This product has its own
identity and need not reproduce Cuttingboard's technical cockpit.

The top third should answer "What is the day setting up to be, and what evidence
supports that?" Avoid a grid of cards, huge colored scores, ticker crawls, dense
terminal typography, badges on every sentence, or a chat bubble layout. Source
links should sit near claims with fuller detail in a compact end section.

In the first implementation, HTML uses inline CSS, system fonts, no external
assets or JavaScript, semantic headings/tables, print styling, and labels that do
not rely on color. Check desktop and 390, 360 and 320 px widths for clipped or wrapped numbers and
wide tables. The seed's Markdown example demonstrates tone and hierarchy; no HTML
renderer or visual implementation is included tonight.

## Sharing later

Local-first reports may include personal attention and Cuttingboard quotations.
Future sharing defaults to omitting both, plus any source material without
verified sharing rights. Do not embed hidden local metadata in exported HTML.
Revalidate that interpretation remains supported after omissions; do not retain
a conclusion whose supporting evidence was removed. Optional PDF can come after
the HTML is worth reading. No hosting or publishing mechanism is in v0.
