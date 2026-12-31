# Project State

## Now

*Written December 31, 2026. This section says what is true today and is replaced, not extended. The record below it says
how it came to be; its "after merge" notes were written at the time and most were never ticked off.*

**What runs.** Every trading day Cloudflare wakes `schedule.yml` for up to nine checkpoints (six on a 13:00 ET close,
none on a holiday; the scheduler takes that from the exchange calendar). Each run collects, writes the evidence, renders
one page, commits `publish/index.html` to `main` and deploys it to GitHub Pages. Two of the nine are paid analyses,
PREMARKET and OPEN_30M (Claude Opus 5.5 through OpenRouter, one request each); the others refresh the numbers under the
last accepted analysis. A second request is sent in three cases only, each a refusal before anything was written, and
never a third (`src/market_brief/synthesize.py`):

- Anthropic's limit on grammar compilations per minute (a 400): the same request again after 60 seconds.
- Anthropic's "Service temporarily unavailable" (a 503): the same request again after 10 seconds.
- OpenRouter finds no endpoint for the model (a 404): once to the fallback model, Claude Fable 5.

No other failure and no rejected answer is asked again. When one record of an analysis is at fault, or two and at least one
is a verdict on an earlier watch, those are left out, the rest is checked again as it stands, and the page says what is
missing and why. An analysis that fails otherwise is not published: its page carries the data and says so.

**What watches it.** A receipt per run; the audit at 23:30 UTC, with a backstop at 02:30 UTC, which counts the day's
checkpoints, analyses and sources and turns red on a shortfall. Run artifacts expire after 30 days; since the evening of
December 22 each run is also pushed to a private archive repository (`docs/run-archive-v2.md`).

**Who reads it.** People read the page. Amon Hen, a separate private repository, reads every run archive with its **own
copy** of `src/market_brief`, `templates` and `config`, works the analysis record out again, and refuses an archive that
disagrees. So a change to the evidence, the context or the analysis record goes to Amon Hen first, then here. What shows
whether Amon Hen can read a change is the gate there, `tools/brief_compat.py <this checkout> <commit> --gate`, run before
every release. The tests here do not show it: `tests/test_reader_contract.py` fails when the analysis record changes, and
stays green when a field of the evidence or the context does.

**What is switched on.** New behaviour ships off. On today:

- `distribution_context` and `raised_input_limit` (`config/experiments.json`): payout dates for the analyst near an
  ex-date, and a higher size limit for its request;
- `fed_target_range` (`config/sources.json`): for two days after a Fed statement each run reads the target range from the
  statement's own page. On other days it asks for nothing and adds nothing;
- four repair rules (`analyst.repairs` in `config/editions.json`): `comparison-alias.v1`, `optional-record.v1`,
  `carried-verdict.v1` and `section-paragraph.v1`. The first replaces the name of a comparison, cited as evidence, by
  the two observations it compares. The other three leave a failing record out. The rules that are held are named in
  `docs/BRIEF_SCHEMA.md`.

Every other switch, with what it needs first: `docs/activation-dependencies.md`. The page switches in
`docs/page-switches.md` are dated in Amon Hen's own settings, not here.

**Known limits.** Prices are IEX trades and price-only returns; no live Treasury yields, volatility, credit or
currencies; the payout dates of the eleven sector funds end on December 31, 2026, and until the issuer's next schedule is
entered a job of its own beside the audit fails on the first session of each week, which is no fault of the session.

## Record: September to December 2026

Scheduled and commissioning briefs collect deterministically, save the exact analyst context, synthesize
once through OpenRouter under an edition budget profile, validate fail-closed (references must exist in
admitted evidence *and* in the supplied context), render, and deploy to Pages. Market Brief v0.1
(2026-09-09, branch `feature/market-brief-v01`) added:

- `analyst_context.json`: versioned, hashed projection per run (`context.py`); light editions receive a
  deterministic "changed" selection that names what it omitted.
- `continuity.py`: previous-close and same-session anchors admitted by exchange session, comparisons keyed by
  stable metric identity, code-owned watch/relationship IDs with append-only analyst assessments,
  `edition_state.json` per accepted edition and `session_handoff.json` after a substantiated close,
  a hashed bundle restored from and uploaded to Actions artifacts (thirty-day horizon).
- `config/editions.json`: one configured analyst, rich/light budgets, per-checkpoint guidance.
- Presentation: status and clocks, character, what changed, what matters next, the Treasury curve module
  with the metals table, ranked sectors, 50DMA distance, collapsed sources.

Measured on the fixture (2026-09-09): rich context 8.6–8.9 KB (~2.2k tokens) and light 8.1 KB before the
7.2 KB output schema; fixture responses 3.9–4.3 KB. Generation ceilings are 7,000 rich / 4,500 light tokens (hard
exposure limits, not usage targets); the wire schema is inlined and bounds are enforced locally.

The hold of 2026-09-10 was lifted on 2026-09-11 (`docs/SYNTHESIS_COST_CONTAINMENT.md`); the first full
production Monday was 2026-09-14, when PREMARKET, OPEN_1M, OPEN_30M and AFTERNOON published and the rich
CLOSE_1M failed closed at 68,093 bytes against its 64,000-byte budget.

**Cadence (2026-09-14, merged to `main` 2026-09-15 as PR #26).** Rich interpretation is scarce: PREMARKET (NYSE
open −30 minutes, rich) and OPEN_30M (open +30 minutes, light) are the day's only analyst calls. OPEN_1M
(open +1 minute), HOURLY_1100 … HOURLY_1500 (exchange-clock hours) and CLOSE_1M (close +1 minute) are
deterministic: they refresh the observed record under the last accepted synthesis, frozen as the bundle's
hashed `interpretation` record, and never call the analyst or rewrite the record. Checkpoints are anchored to
the exchange session and displayed in Pacific time (British Columbia keeps UTC−7 from 2026, so the opening
structure update reads 7:00 AM PT in New York daylight time and 8:00 AM PT in standard time). The close is a snapshot that hands the session off from deterministic state (its own closing
snapshots, the carried assessment labeled with the checkpoint that interpreted it). Every page states its
clocks and the scheduler's next update (since the Rates & Reading Pass: Prices, Analysis, Next). The standalone rich close
edition and the AFTERNOON synthesis are gone; `schedule.CHECKPOINT_KINDS` is the one statement of the day
and `config/editions.json` profiles only the two synthesis checkpoints. Presentation polish landed with it:
one table clock with per-row exceptions, the three-word absence vocabulary (`no print`, `—`, `not
collected`), unsigned neutral zero, `vs SPY` / `vs QQQ` headers with the window in the caption, the Basis
line moved to Technical details, a readable `--faint`, sentence-case watch metadata, "What changed" with an
anchor sub-caption, verdict-first relationship bullets, trigger tags on flagged names, figure clocks only
when they differ from the data clock, and a soft eight-to-ten-word headline target recorded as an
editorial note. PR #24 (quiet provenance) was incorporated in the same branch, so #24 was closed as
superseded.

**Rates & Reading Pass (2026-09-25, branch `feat/rates-reading-pass`, local; PRD
`docs/2026-09-25-rates-reading-pass.md`).** Treasury collection adds the 30Y, bridges the year boundary and
rounds changes to whole bp; `curve.py` derives the 2s10s/5s30s spreads, judges the curve's freshness against
weekdays, names the curve move with a deterministic classifier and notes releases the curve predates. Macro &
rates leads with a dated par-curve module (four tenors, spread lines, the named move, an inline chart, notes),
rates are neutral in colour and shown as `5.18%` / whole bp. The header states three clocks (Prices, Analysis,
Next) with a silent LIVE and a dated masthead, and an overdue page says its update has not published. Section
hierarchy, a retuned light palette with no opacity-dimmed text, a labelled `§ evidence` marker, "Metals", and a
collapsed "How to read this brief" guide complete the reading pass. The analyst reads the curve rows and a
read-only curve record and may write `2s10s`/`5s30s`; the narrative schema is unchanged.

**Editorial compression pass (2026-09-28, branch `feat/editorial-compression`; plan and rulings in the Market
Brief project: `plan-editorial-compression-2026-09-27`, `monday-review-2026-09-28`).** One idea has one home.
Render: the figure strip and the label pill are gone (the label is recorded, never displayed); What changed is
adjudication once (watch verdicts, then relationship verdicts, then changes, with a lower-priority record that
repeats a verdict's evidence not shown, and "unresolved" never shown); What matters next carries exactly the
watches continuity carries (new first, then live carried ones not reversed, at most three) as questions with
horizons, and every other carried watch in one collapsed "Earlier watches" drawer; a flag renders only when
its instrument is not already in the story; Metals fold into Macro & rates under their own caption and clock;
sections run Macro & rates → Sector view → Equity structure; numbers share one style (`+0.53%`, `−5.30 pp`)
and never wrap on phones (checked at 390, 360 and 320 px). Prompt (+829 bytes under an 11,000-byte ceiling):
the lead roles, the summary as the mechanism now, the take as the stance and its breaker, the macro paragraph
as why (with gold and miners when they matter), criteria observable by the horizon, a verdict as the change,
attention only when uncovered. No schema, continuity, context, validator, cadence or data change.

**Carried-watch criteria and push CI (2026-09-29, follow-up to PR #38).** F2: the frozen interpretation record
keeps each carried watch's confirm / changes-it criteria beside its question, so a live carried watch renders
them, at the values its author saw, on the synthesis page and every refresh under it. Additive under
`market-brief.continuity.v1`: no new state, identity or lifecycle; the live set, ordering, verdicts and horizons
are unchanged; the analyst context is byte for byte unchanged (it already read the criteria from the carried
state); an interpretation frozen earlier renders its carried watches as questions alone. CI: `tests.yml` also
runs on pushes to `main`, except a push whose only change is `publish/index.html`, the scheduler's whole
publication write surface (its pushes use the workflow token and start no workflow in any case).

**Accepted continuity survives a failed publication (R1, 2026-09-29).** Restore took only artifacts of runs
that concluded `success`, but the continuity upload comes before the push and the Pages deployment, so a push
rejected after a concurrent merge, or a failed deployment, made an accepted bundle ineligible and the next
runner rolled back to an older bundle or cold-started. `select_artifact` now also admits a run that concluded
`failure` and checks the artifact's own name: the upload runs only when every earlier step succeeded, so the
artifact proves acceptance (a workflow test pins that gate). A rejected synthesis still uploads nothing (since W43, a rejected opening synthesis publishes as a refresh instead);
cancelled and unfinished runs stay ineligible; admission and the publication, cadence and model-call rules
are unchanged. One consequence follows from the bundle's completion proof: a queue-delayed wake of the same
checkpoint after such a failure now skips where it used to run the checkpoint again (for a synthesis, a
second paid call), so a page that failed to push waits for the next checkpoint's publish.

**One paid synthesis per checkpoint, across runners (R2, 2026-09-29).** Duplicate suppression proved only
acceptance (marker, checked-out page, restored bundle), so a rejected paid generation left nothing a fresh
runner could see, and a second runner inside the same twenty-minute window paid again; the rejected run's
metadata also said `calls: 0` / `model_route: none`. A production synthesis now writes
`runs/attempts/<session>-<checkpoint>.json` immediately before its provider request (no record, no request);
the workflow's last, `always()` steps upload it as `market-brief-attempt-<session>-<checkpoint>`; `scheduled()`
skips a synthesis checkpoint with a local record or that artifact from a `schedule.yml` run on `main`, and
fails closed (no request) when it cannot list them. The concurrency group makes that upload finish before
another run starts. Attempt records are accounting only; continuity, validation, publication, cadence, the
fallback and deterministic refreshes are unchanged. A rejected generation now records `calls: 1`, its route,
requested model and, when a response arrived, usage and cost.

**Continuity restores only this repository's own runs (S1, 2026-09-29).** `select_artifact` checked the artifact
name, branch name, workflow path and conclusion, all of which a fork's pull_request run can satisfy: it executes
the pull request's own edit of `schedule.yml`, from a branch it can name `main`, and can upload an artifact of any
name. The bundle's hashes are public content digests and its origin fields are self-declared, so a forged bundle
passed every content check and its interpretation would have been rendered by the next refresh. Eligibility now
also requires the run lookup's `head_repository.id` to equal `repository.id` (integers; schema-required, though a
deleted fork's head comes back null); anything missing, null or malformed is not eligible, so a foreign artifact
never outranks an older valid one. R2's attempt lookup now decides origin the same way, on its run details,
instead of the listing's optional ids (which let two absent ids compare equal).
Existing artifacts from this repository's own runs stay eligible; no workflow, bundle or admission change.

**Evidence integrity (E1, 2026-09-29).** Two authority gaps closed without a new clock, source or comparison
system. (1) A stale Treasury curve (`curve_freshness`: more than five calendar days old) already rendered levels
only, but its daily tenor and spread change rows still passed the authority filter and could be cited, or offered
through a `changed` comparison, as current movement; `curve.stale_movement` now withholds them from `model_packet`
(the analyst context and the validator) and from `_current_by_key` (comparisons), exactly when the page blanks them.
Dated levels stay citable; every row stays in the evidence record. (2) A `change` named a changed comparison but
could cite any admitted evidence; it now cites only that comparison's `current_ref` and `prior_ref`. The prompt's
comparison sentence says so and shrinks (10,997 → 10,990 bytes under the 11,000 ceiling).

**Pre-freeze cleanup (2026-09-29).** Four fixes from the final sign-off, nothing else. (F1) The run archive is
diagnostic and now follows the continuity upload and publication (still `always()`), so its own failure gates
neither. (F2) A comparison is `changed` only for a later entry whose value moved: the same value at a later entry
is `no_new_observation`, an entry dated before the prior state is `not_comparable`, and `validate_state` re-derives
the move before it accepts a change. When nothing moved, the page's "What changed" note now says so where the old
rule counted a re-stamped value as a change. (F3) A body cut off mid-read or an unparseable status line takes the
transport path (no automatic paid retry), and a 200 whose response, choice or message is not an object is a
diagnosed rejection that keeps the paid attempt's accounting, never a traceback. (F4) Only the absence of an
eligible continuity bundle is a cold start; a restore that cannot finish (the GitHub API, a run lookup, the
download, a timeout, installing the bundle) exits non-zero, so the run stops before collection and uploads no cold
bundle over accepted state.

**Scheduler liveness (L1, 2026-10-01).** On 2026-09-30 the HOURLY_1300 wake (#203) took the `market-brief-pages`
group and its `brief` job never received a runner (its github-pages deployment got no status for 9 h 05 m; root
cause not observable, a GitHub-side stall before runner assignment), so the HOURLY_1400, HOURLY_1500 and CLOSE_1M
wakes were each replaced behind it and never published. Before each dispatch the Cloudflare Worker now normal-cancels
one never-started Cloudflare wake that a later checkpoint has superseded (twenty minutes, the synthesis window,
first reached at the next wake) while the queue is live; anything it cannot establish leaves every run alone.
Replayed against Sep 30, only HOURLY_1300 is lost. Wake runs are named `Cloudflare wake-up`, the next run prints the
Worker's `Liveness:` note, `resolve-scheduled` logs `SKIP / - / no checkpoint due at …`, Pages deploys only `main`'s
page (`NOT DEPLOYED / … / this checkout's page is behind main`), and Workers Logs persist the Worker's decisions.
Unchanged: the group, checkpoint windows, paid-attempt dedupe, continuity and the validator
(`docs/2026-09-30-scheduler-liveness.md`).

**BLS release calendar (2026-10-02).** The BLS calendar had been unavailable (HTTP 403) on every production run, so
CPI (2026-09-11) and the Employment Situation (2026-10-02) never appeared as scheduled releases. The cause was BLS's
robot policy, not the file: its firewall refused the anonymous client on every BLS page, the monthly List View
included, and served the same request once it carried the owner's contact. BLS requests now identify the owner from
the `BLS_CONTACT` secret (used only for that identity), and when the calendar file cannot be fetched or read the
collector falls back to the official monthly List View pages for today's and the next session's months, which count
only when each proves its month, its columns and its Eastern clock. A recovered calendar is AVAILABLE with the page it
read as its URL. The file's own `US-Eastern` time zone, which would have stopped the whole collection on the first
successful fetch, now reads as New York time. Two latent faults the first real events would have met are fixed with
it: both paths number releases by time and release name (so `bls-event-<n>` names one release whichever path a run
read), and a watch timed `EVENT(bls-event-0)` is no longer rejected as a literal number after the paid call. The analyst
reads each admitted release whole (`id`, `title`, `scheduled_at`, `session_relation`, `source_id`, `status`), where
it had read `{id, status}`, which costs 125 to 145 more bytes per release on 2026-10-02's real requests (a
four-release day adds about 0.9 KB in all).
Measurements keep their compact record and Fed items are unchanged. Release values (issue #23's larger gap) are not
in this slice. Known limit, unchanged: a release on a market holiday (the Employment Situation on Good Friday) falls
between today and the next session and is not admitted. Merged as PR #47 (`e108fe3`, 2026-10-02 17:52 UTC, on the
owner's instruction in this session; the auto-mode audit note "Merge Without Review" refers to that merge). The first
run after it, HOURLY_1400 (run 37044676692), read `BLS calendar · Available` linked to the calendar file.

**BLS release actuals (2026-10-02, issue #23's release-values half).** On a BLS release morning the page now shows what
printed. When today's admitted calendar lists the Employment Situation or the CPI and its scheduled time has passed,
the collector reads that family's fixed current-edition page (`empsit.nr0.htm`, `cpi.nr0.htm`; nothing else on BLS
beyond the calendar) with the same identified request, and admits it only as the scheduled release: its embargo line's
official time is the event's and its reference month is the one the calendar names. The CPI's headline and core,
monthly and 12-month, come from Table A; the Employment Situation's payrolls, unemployment rate, average hourly
earnings (m/m, y/y) and the two prior months' payroll revisions with their combined revision come from BLS's standard
sentences, each pinned by real releases and checked against the others. Values are ordinary observation rows
(`frequency: release`, current only in the session that published them) with stable IDs (`bls-empsit-payrolls`,
`bls-cpi-core-mm`, …), so they reach the analyst (light contexts always keep them), are citable, and survive every
refresh. One deterministic card opens Macro & rates (`Payrolls +29k`, `Unemployment 4.2%`, `Avg hourly earnings
+0.1% m/m · +3.0% y/y`, `Revisions Jul +21k → −10k …`), uncoloured, on the observed clock, in HTML and Markdown; the
released event leaves What matters next. A page that is stale, refused, malformed or not the scheduled release leaves
the event standing and says why in Coverage limitations, and the brief publishes as before; revisions that do not
read cleanly are left out and the source reads Degraded. No consensus, no surprise score, no prompt change, no new
model call. Today's real requests with the release: PREMARKET 49,805 / 64,000 and OPEN_30M 34,529 / 40,000 (+1,940
each). Not yet automated: consensus, other releases (BEA, ISM, claims), live yields for market transmission.
Known limits, accepted for now: every run reads the page afresh and nothing carries an admitted release within the
session, so a BLS failure on one later refresh hides that run's card and lists the event again (the next run restores
it; the alternative is carrying release rows in continuity); an analyst may still time a watch `EVENT(<id>)` to a
release that has already happened (unchanged behaviour for past events; rejecting it would discard a paid synthesis);
a shutdown-delayed release that revises other than the two prior months shows its values without revisions; and
`fetch` checks its deadline between attempts, not while a slow body arrives.

**Visual planes pass (2026-10-03, branch `feat/visual-planes`; review and proof in the Market Brief project:
`visual-design-review-2026-10-03`).** Presentation only; the information architecture, content, prompt, schema,
validator and cadence are unchanged. Four kinds of content had one look (ink on paper, a hairline between). Each
now has one signature, recorded in `docs/VISUAL_LANGUAGE.md`: narrative stays on the page; checkable facts (the
release card, opened `§` evidence, a targeted ledger row) sit on one inset surface that bleeds into the gutter
while the text holds the column edge; live watches carry a 2px teal gutter rule in place of hairlines (grey once
retired); the rates table, spreads and caption share the chart's 560 px. Hairlines between flags and events, the
line over "Earlier watches" and the guide's bottom line are gone; What changed uses square gutter markers; every
drawer uses the ledger's ▸/▾; spacing has three tiers (inside a component, 24 px between components, 32 px between
subsections); a flag names its instrument as the tables do. Tokens: `--surface` (light = the `--notice` value,
dark `#1b2224`), `--hang` (16 px, 12 px on phones), and a light `--paper` one step darker (`#e2dac6`). Three
defects fixed with it: a headline evidence row no longer overflows a phone, a bare label after the take's last
sentence is not shown, and a targeted ledger row in dark sits on the surface (faint text 4.2:1 → 5.5:1). Checked at
320, 390 and 1280 px in both themes with every drawer open. `examples/` and `publish/index.html` are not
regenerated here: the scheduler's next run renders the page under the new template.

**Evidence cutoff after collection, session cutoff, no silent drops (2026-10-11/12, branch `fix/evidence-cutoff-after-collection`).**

The W41 reconciliation counted a mean of 14.6 of 21 current prints on 35 in-session pages. NVDA was missing on 25, AAPL on 22, SPY on 20 and XLRE on 2, while the close pages lost none. Oct 12 repeated it: 15 of 21 at 7:02 AM PT and 17 at 8:02.

**Cause (strongly supported, not yet confirmed against Alpaca's trade record):**
- `cli.run` used the run's start as the evidence cutoff, and `_alpaca_intraday` dropped any trade stamped after it.
- The IEX snapshot is requested seconds later, after Treasury, BLS, Fed and the daily bars, so the busiest tickers' latest trade read as "future" and was discarded without a note.
- A missing ticker keeps its daily rows, and SPY always trades at mid-session. That leaves only the time filter.

**Changes:**
- The evidence cutoff is now when collection finished. A trade is bounded by its own snapshot response, which becomes its `retrieved_at` and the source's checked time. Collection still runs on the start time, and `collection_started_at` and "Generated UTC" keep it.
- **Session cutoff.** An intraday trade stamped after the regular-session close is refused as session evidence and named. Every close page Sep 25–Oct 9 had admitted two to four 4:00–4:02 PM trades as session prints.
- **No silent drops.** A symbol without a current print is named with its reason, and a partial snapshot reads Degraded. The Sources drawer status wraps, so a long reason does not overflow at 390 px.

ARCHITECTURE now separates run start, observation window, evidence cutoff and session cutoff. No source, schema, prompt or cadence change. Tests: `tests/test_evidence_cutoff.py` (7) and `tests/test_reader_truth.py` D1.

**Global Equity Proxies (2026-10-13).** One `<details>` under the clocks shows EWY, EWJ, EWT, EWH and EWG, each against its previous US close, labelled as proxies.
- One Alpaca snapshot request per run; existing freshness rules; display only; quiet on failure.
- No baseline file is committed yet, so nothing is highlighted until one is built (`glance-baseline`).
- Tests: `tests/test_glance.py`.

**Readability pass (2026-10-14, branch `feat/readability-refinement`, PR #55).** Presentation and one deterministic
classifier; the information architecture, content, prompt, schema, validator, continuity and cadence are unchanged.
(1) What changed leads with what was observed (the verdict's reason), names the watch or relationship it judged as
a labelled second line, and, when its citations hold one instrument's measurement at two clocks, shows `SPY ·
−0.53% → +0.21% · ↑ turned higher` as one left-aligned group with the window under it (`Premarket 5:41 AM →
Intraday 12:06 PM PT · vs prior close §`, the `§` opening the provenance under the comparison); each clock's phase
is named, the arrow joins two measurements and never a path, and a pair the sentence already spells out is not
repeated. (2) An opened `§` drawer draws up to two evidence charts only when a chart shows what the rows cannot: the
drawer cites the instrument's history (twenty-session return or spread, fifty-session average or distance, a cross)
or at least three prints of one session; two prints alone draw nothing. A chart is the last twenty regular closes
ending at the previous close on a zero rule, the 50DMA dotted when cited or already in view, and the cited prints as
isolated labelled dots; a carried page draws the prints its analyst saw. Geometry only, from the history and rows the
page already holds; no OHLC until real OHLC is held. (3) Rates reach the opening only when the lead (headline,
character, summary or take) cites a Treasury row: one small line after the take with the module's observed tenors and
daily changes, both spreads, the move label, the curve's own dated caption, the note that places the curve before a
release, and a link to the full module; the sentence, chart and spread detail stay in Macro & rates. (4) The curve
classifier is `curve-move.v2`: a parallel shift needs both legs at the threshold in one direction; only the leading
leg there is `Broadly higher/lower, mild steepening/flattening` by the sign of Δs (Tue, Oct 13: 2Y −1, 10Y −3 read
"Parallel shift lower" under v1). Two releases on one clock are named once in the curve's release note. (5) Wording:
the no-change note reads "Nothing comparable has moved …"; a listed event whose time has passed without admitted
values reads `released · values not collected`; a retired watch shows its horizon line above its question. (6)
Watches carry a state (`active`, `unresolved`, `judged`, `expired`, `completed`): the gutter turns grey once a horizon
has passed, and a live watch with a verdict points to it (`verdict in What changed`) without repeating it. (7) Sources
& coverage: a smaller heading, Coverage limitations open and counted when there are any (`none recorded` otherwise).
Markdown carries the same line, lines and states. Tests: `tests/test_readability_pass.py` (35 incl. three
phone-width in headless Chrome with every drawer open). `examples/` and `publish/index.html` are not regenerated here.
Known fixture artefact, not a defect: the test harness reuses one narrative at every checkpoint, so a preview over
`carried_setup` shows three distinct watch records (Friday close, Tuesday premarket, Tuesday opening) with identical
wording; production's analyst writes new watches only for questions not already carried.

## Checks planned at the time

Readability pass: after merge, on the first live page check the before → after lines under each verdict against
their `§` rows, open a `§` on a watch that cites a print and confirm the chart's dots match the rows' values and
clocks, confirm the strip's tenors equal the Macro & rates table, and read the curve label on a day the old rule
would have called parallel. Not in this slice, each a follow-up decision: real OHLC candles (Alpaca's daily bars
already carry `o`/`h`/`l`; `_alpaca_history` keeps `c` only, so the smallest safe addition is three additive arrays
beside `closes` in the history record, validated to the same length, with the renderer drawing the previous session as
one candle beside the close path and showing its open and close in the chart head), intraday bars for a continuous
path between prints (a new collection scope), and a prompt line asking the analyst to say plainly when a carried
watch's premise has changed and to keep each verdict reason to one observed fact (the prompt sits at 10,990 of 11,000
bytes, so it needs a trim elsewhere and a paid-synthesis judgment).

Evidence cutoff after collection: after merge, check these.
- **In-session pages:** 21 of 21 current prints. Otherwise the Alpaca source reads Degraded and names each missing symbol and why.
- **Technical details:** an evidence cutoff a few seconds after Generated UTC.
- **Close pages:** two to four fewer prints, each named "after-hours trade".
- **Confirming the cause:** if a mid-session page names SPY, NVDA or AAPL as "trade stamped after the snapshot response", the cause is a clock fault. Any other missing reason means the cause is elsewhere: reopen with the run archive's `evidence.json`. The trade-level check (market-review `discussions/2026-10-11-print-coverage.md`) confirms or refutes the cause.

BLS release actuals: after merge, the next run on a release day (the next is the CPI, Wednesday 2026-10-14, 8:30 AM ET)
should show the `Economic release` card at the top of Macro & rates from the premarket on, `BLS Consumer Price Index ·
Available` in the Sources drawer, and the event gone from What matters next. A Coverage limitation `BLS Consumer Price
Index: …` means the page was not admitted and names why (`the page still shows the September 11, 2026 release` while
BLS has not yet switched the page); a later refresh adds the card once it reads. Issue #23 stays open for consensus and
market transmission.

Scheduler liveness (L1): merging deploys the Worker. Before merging, record the deployed Worker version
(`wrangler versions list --config cloudflare/wrangler.toml`) for a rollback, and confirm `GH_DISPATCH_TOKEN` still
dispatches. After merge, the first wake's run is named `Cloudflare wake-up`; Workers Logs show `{"liveness":"idle"}`
on a quiet tick with its CPU time; the 21:01 UTC summer wake logs `SKIP / - / no checkpoint due at …`. A stalled wake
should next read `{"liveness":"cleared",…}` in Workers Logs and `Liveness: cleared run …` in the following run's log.

Editorial compression: after merge, verify Slice A against the Monday 2026-09-28 PREMARKET and OPEN_30M run
artifacts (re-render, screenshots at phone width), then judge the prompt from the next normal day's two
scheduled calls (no paid test call).

Carried-watch criteria and push CI: after merge, the next synthesis freezes the criteria (a page carried under
an interpretation frozen before the merge shows questions alone until then); confirm the merge push starts a
`push` Tests run on `main` and the next `Publish … brief` commit starts none.

Accepted continuity survives a failed publication (R1): after merge, the next red scheduler run whose failure
is in publication (a push rejected by a merge, a Pages failure) should be followed by a run whose log reads
`Continuity: restored artifact … from run <that run>`.

One paid synthesis per checkpoint (R2): after merge, each PREMARKET and OPEN_30M run's artifacts should include
`market-brief-attempt-<session>-<checkpoint>`, and any second wake of the same checkpoint should log
`SKIP / <checkpoint> / paid synthesis already attempted` (or `already completed`) with no provider request.

Evidence integrity (E1): after merge, a synthesis on a stale curve should cite Treasury levels only, and any
rejection reading `change cites evidence outside its comparison` names the stray reference.

Continuity restores only this repository's own runs (S1): after merge, the next scheduled run should still log
`Continuity: restored artifact … from run <the previous run>`.

Pre-freeze cleanup: after merge, each run's `market-brief-run-*` archive is uploaded after Pages; a red run whose
log reads `Continuity: restore failed (…); stopping before collection.` has no continuity artifact, and the run
after it restores the one before it.

Market Memory, Week Ahead, market clocks and Opus 5.5 (approved plan, revision 2 with the source-lineage
amendment: `docs/2026-09-27-market-memory-week-ahead.md`). Slice order D1 → C1 → A1 → one full week of session
records → B. D1 (branch `feat/opus-5-5-analyst`): the configured primary analyst becomes Opus 5.5 and a workflow
experiment runs the checkpoint it was dispatched with. Both non-publishing gates passed on 2026-09-27 (PREMARKET rich,
OPEN_30M light: HTTP 200, PASS, Opus 5.5 via Anthropic, $0.154 / $0.087); the owner merges.

Rates & Reading Pass (merged as PR #36): after deploy, watch the first live pages for the
curve module, the Prices clock tracking the tables' latest print, and the first analyst use of the curve label.
First live bond-holiday check: Tue Oct 13, 2026 reads Friday's curve as the latest official observation.

The merge (2026-09-15) redeployed the Cloudflare Worker with the hourly wake candidates.
Observe the first full day: two analyst calls in the run logs, refreshes publishing on the hour with
the opening-structure analysis clock, and the close snapshot handing off (PROVISIONAL
near-close prints; an extended-hours-only print means no session print, no page, and a cold-start close
continuity the next morning, which is the honest outcome). Then decide on the watch-resolution question the
deterministic close leaves open: the opening-structure watches are judged only by the next premarket.

**Treasury endpoint and source health (2026-12-03, MI-BRIEF-RELIABILITY-01).** Treasury retired its `pages/xml` query
endpoint (HTTP 404 from 2026-12-01 17:01Z; every later page read "the official curve is unavailable", with green
workflows). The collector now reads Treasury's static archive files for the nominal and real par curves; the parser and
rows are unchanged. A feed that is fetched but stale (more than five days) or lacks a required maturity degrades its
source. Each receipt now records the required sources' status (`receipts.REQUIRED_SOURCES`), and the receipt audit
fails with exit code 3 and a `SOURCE FAILURE` headline when one is unavailable or degraded at the last three or more
consecutive checkpoints of the session, so a green workflow cannot hide a source that stays down. Overnight funding
(NY Fed SOFR and EFFR) is untouched and is one of the required sources.

**Price-feed authentication (2026-12-04, INC-MB-01).** Alpaca answered HTTP 401 from 14:01Z: eight of twelve runs failed
with a generic message and the one synthesis checkpoint published "no print" and ended green. The repository secrets
were replaced (not a code change). `alpaca-daily` and `alpaca-iex` are now required sources, so a price outage that
persists for three checkpoints fails the receipt audit like any other required source (a single PREMARKET "no IEX trade
yet this session" reading of `alpaca-iex` is routine, about one session in ten, and never three in a row). Every
production checkpoint also runs `alpaca-probe` first: an HTTP 401/403 prints one `ALARM / alpaca_authentication` line and a
GitHub annotation naming the two secrets and the free re-check, and the run ends red after publication so GitHub's
failure email is sent even when a page was published. Any other probe failure is not an alarm. Not changed: the page's
policy on a price outage, the schedule, the paid-synthesis gate (a synthesis checkpoint still pays for an analysis when
prices are refused).

## Direction after v0.1

v0.1 freezes after merge except for defects found in live use. Future work favors reduction, clarity,
and signal amplification over feature growth.

- PREMARKET is the rich analytical edition and the opening-structure update (open +30 minutes) is the one
  interpretive update of the day. Everything later is a deterministic refresh under that interpretation.
- Prompt refinement should strengthen dominant supported drivers, relationships, contradictions, and
  changes from prior state, not manufacture more signals.
- Weekly continuity, later: Friday post-close weekly handoff → Sunday Week Ahead → Monday premarket.
- Compute experiment, later: intermediate editions may use deterministic delta artifacts and lightweight
  polishing, escalating to the frontier analyst only when warranted.

None of the future items is authorized for implementation now.

## Later

Provider caching under clear licenses, additional providers, charts from the typed tenor/yield rows,
quantitative evaluation of archived point-in-time states, Cuttingboard market_structure envelope adapter.
