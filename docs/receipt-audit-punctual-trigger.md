# Punctual receipt-audit trigger (prepared, not active)

MI-FOUNDATION-02-R1. GitHub's own schedule started the 23:30 UTC receipt audit 3h53m to 17h24m late (December 14 to
16). This branch makes the existing Cloudflare clock start it on time. Nothing here is active until the owner merges
it to `main`.

## What changes

- `cloudflare/wrangler.toml` adds one cron, `30 23 * * MON-FRI`. It is not a wake.
- `cloudflare/src/index.js`: on that cron the Worker sends one `workflow_dispatch` to `receipt-audit.yml` on `main`,
  with `date` set to the scheduled time's UTC date (23:30 UTC is 18:30 or 19:30 the same day in New York, so that
  date is the exchange date) and `trigger: punctual`. It runs no liveness sweep and dispatches no wake. It logs
  `{"audit": "dispatched", "date": …, "scheduled": …}`. A refused dispatch fails the tick and is logged. The wake
  crons are unchanged. The same token and the same dispatch path are used.
- `.github/workflows/receipt-audit.yml`:
  - a `trigger` input;
  - a run name, `Receipt audit <date> (punctual)`, `(manual)`, or `(GitHub schedule backstop)`;
  - the GitHub cron moves from `30 23 * * MON-FRI` to a backstop at `30 2 * * TUE-SAT` (21:30 or 22:30 ET the same
    evening);
  - the punctual run and the backstop run `receipt-audit --once`;
  - a punctual run without a date is an error (exit 2);
  - the audit step gets `id: audit`, and a new step, `Audit verdict reached`, runs after it only when
    `!cancelled() && steps.audit.outputs.verdict != ''`.
- `receipt-audit` writes `verdict=<exit code>` to `$GITHUB_OUTPUT` only for a recognised verdict: exit code 0, 1, 3
  to 7 or 9 with a headline that is not `AUDIT ERROR /`, `NOT AUDITED /` or `AUDIT / nothing to audit`. That covers a
  pass, a missed wake, any other shortfall and "not a trading session". It writes nothing on an audit error (exit 2),
  when nothing was checked, or when `--once` stopped it.
- `receipt-audit --once` (`audit.already_audited`, `audit.earlier_punctual`): before auditing, it lists this
  workflow's dispatched runs created from the session date onwards and keeps the earlier punctual runs of the same
  session (same `display_title`, same `path`, `head_branch` `main`, lower `id`). For each, oldest first, it reads
  `GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs`.

### What suppresses a run, exactly

Only this: a job of an earlier punctual run of the same session on `main` (the ref the scheduler dispatches) has a
step whose `name` is `Audit verdict reached`, `status` is `completed` and `conclusion` is `success`. A run on any other
branch never suppresses, whatever its steps say. Then the run prints
`AUDIT ONCE / <date> / already audited by punctual run <id>` and exits 0 without auditing.

A run's own `status` and `conclusion` are never used: `failure` is both a genuine shortfall and an install failure.
So these do not suppress, and the session is audited again: a queued or running run; a cancelled or timed-out run; a
run that failed in checkout, Python setup or install before the audit command; an audit that exited 2 (could not
verify); a run older than this change (it has no verdict step); a jobs answer that cannot be read or is malformed;
and a run listing that cannot be read. A completed audit that reported a shortfall (exit 1, 3 to 7) failed its run
but did reach a verdict, so its verdict step succeeded and it suppresses. The audit is read-only: a second audit is
the safe direction, and a session left unaudited is not.

Reader delivery is untouched. It stays with its existing owner.

## One audit per session

- **Double-fired Cloudflare tick:** two dispatches with the same date. The `receipt-audit` concurrency group runs them
  one after the other. The second does nothing if the first reached a verdict, and audits again if it did not.
- **Old GitHub cron:** it stays, as an independent backstop, so an audit still happens if the Cloudflare clock is
  dead. It runs at 02:30 UTC, after the 23:30 dispatch, and GitHub never starts a schedule early. It derives the
  session the way it always did (`audit_target`), does nothing if a punctual run of that session reached a
  verdict, and otherwise audits, late as before.
- **Limit of the backstop:** `audit_target` picks the most recent session whose close plus the 60-minute grace has
  passed. A backstop delayed past the next session's close plus grace therefore audits that newer session, and the
  earlier one is never audited if its punctual run did not reach a verdict. Measured from the 02:30 UTC slot, that
  happens from 19h31m late when the next session is a regular winter close, 18h31m for a regular summer close and
  16h31m for an early close (December 23 into December 24, 2026; checked against `audit_target`). GitHub started the
  old schedule up to 17h24m late, so this is reachable. A Friday session's backstop (Saturday 02:30) has
  until Monday's close. Nothing detects the skipped session automatically: when a punctual run did not reach a
  verdict and the backstop started that late, dispatch `receipt-audit.yml` manually with `date` set to the skipped
  session.
- **Holidays:** the cron fires Monday to Friday. On a holiday the audit answers "not a trading session" with exit 0.
- **Manual dispatches:** always audit. They are named `(manual)` and never count as a punctual audit.

## Activation (owner)

1. Release the Brief base first: `mi-foundation-02/integration` (6422406, the receipt, response-clock and audit
   correction) at a safe session boundary, after one session's audit and before the next session's first
   checkpoint. This branch already contains that base; its delta over 6422406 is the trigger alone.
2. Then merge `mi-foundation-02/audit-schedule-prepared` into `main` (a merge commit). The merge changes
   `cloudflare/**`, so `Deploy Cloudflare Scheduler` (`cloudflare-scheduler.yml`) runs on the push to `main` and
   deploys the Worker with `wrangler deploy --config cloudflare/wrangler.toml`, using the repository secrets already
   configured (`CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`, `GH_DISPATCH_TOKEN`). No secret or variable changes.
   If that run does not start or fails, dispatch the same workflow manually on `main`. The workflow file and the
   Worker land in the same commit, so the `trigger` input exists before the first punctual dispatch arrives. Until
   the Worker is deployed, nothing dispatches at 23:30 and the 02:30 backstop audits as before.
3. Check that the deploy run succeeded, that its `wrangler deploy` output lists the three schedules, and that the
   Worker shows the same three crons under Settings, Triggers in the Cloudflare dashboard.

## Verify five punctual starts

Over five successive sessions, list the punctual runs and their start times:

```
gh api 'repos/<owner>/<repo>/actions/workflows/receipt-audit.yml/runs?event=workflow_dispatch&per_page=30' \
  --jq '.workflow_runs[] | select(.display_title | endswith("(punctual)"))
        | [.display_title, .created_at, .run_started_at, .conclusion] | @tsv'
```

Each session needs exactly one punctual run, with `run_started_at` no later than 23:35:00Z on its date. A backstop run
on each of those sessions should print `AUDIT ONCE / … already audited`. Cross-check with the Worker's Workers Logs
line `{"audit": "dispatched", …}`. A start later than five minutes, a missing session or a second audit fails the
acceptance test. Count it, do not explain it away.

## Rollback

Revert the trigger's merge commit on `main` (`git revert -m 1 <merge>`); the Brief base stays released. The revert
changes `cloudflare/**` again, so the deploy workflow redeploys the Worker without the audit cron (if it does not run,
dispatch it manually on `main`), and the workflow returns to `30 23 * * MON-FRI` with no `--once` and no verdict
step. Without a redeploy, an old Worker that keeps the cron would dispatch a `trigger` input the reverted workflow
does not declare, and GitHub refuses it with 422. That fails only the tick; the restored GitHub schedule still
audits.

## What was not tested offline

- The Worker ran under Node against a scripted GitHub: dispatch body, date in both New York seasons, no wake, refusal
  and logs. Whether Cloudflare actually fires `30 23` on time, and its real `controller.cron` string, are not tested.
- The workflow's `run-name` expression and the shell step have not been run by GitHub. The YAML parses, and tests pin
  the text.
- The run listing's `created=>=` filter and `display_title` field, and the jobs endpoint's step `name`, `status` and
  `conclusion` for a real verdict, setup failure and timeout, have not been read from the live API.
