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
  - a punctual run without a date is an error (exit 2).
- `receipt-audit --once` (`audit.already_audited`, `audit.earlier_punctual`): before auditing, it lists this
  workflow's dispatched runs created from the session date onwards. If an earlier punctual run of the same session
  completed (any conclusion except cancelled or skipped) or is still queued or running, the run prints
  `AUDIT ONCE / <date> / already audited by punctual run <id>` and exits 0 without auditing. If the listing cannot be
  read, it audits anyway: a second read-only audit is harmless, and a session left unaudited is not.

Reader delivery is untouched. It stays with its existing owner.

## One audit per session

- **Double-fired Cloudflare tick:** two dispatches with the same date. The `receipt-audit` concurrency group runs them
  one after the other. The second finds the first and does nothing.
- **Old GitHub cron:** it stays, as an independent backstop, so an audit still happens if the Cloudflare clock is
  dead. It runs at 02:30 UTC, after the 23:30 dispatch, and GitHub never starts a schedule early. It derives the
  session the way it always did (`audit_target`), finds the punctual run of that session and does nothing. If none
  ran, it audits, late as before. A backstop delayed by up to a day still targets the same session (tested).
- **Holidays:** the cron fires Monday to Friday. On a holiday the audit answers "not a trading session" with exit 0.
- **Manual dispatches:** always audit. They are named `(manual)` and never count as a punctual audit.

## Activation (owner)

1. Merge `mi-foundation-02/audit-schedule-prepared` into `main`. Its first commit is the audit correction
   (`mi-foundation-02/audit-r1`). Astra's release decision is to release the receipt and the audit together at a
   known session boundary: merge after one session's audit and before the next session's first checkpoint.
2. The merge changes `cloudflare/**`, so `Deploy Cloudflare Scheduler` (`cloudflare-scheduler.yml`) runs on `main` and
   deploys the Worker with the secrets already configured. No secret changes. The workflow file and the Worker
   change in the same commit, so the new `trigger` input exists when the first punctual dispatch arrives.
3. Check that the deploy run succeeded, and that the Worker lists three crons in the Cloudflare dashboard.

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

Revert the merge commit on `main`. The revert changes `cloudflare/**` again, so the deploy workflow redeploys the
Worker without the audit cron, and the workflow returns to `30 23 * * MON-FRI` with no `--once`. Without a redeploy,
an old Worker that keeps the cron would dispatch a `trigger` input the reverted workflow does not declare, and GitHub
refuses it with 422. That fails only the tick. To revert only the trigger while keeping the audit correction, revert
just this branch's top commit.

## What was not tested offline

- The Worker ran under Node against a scripted GitHub: dispatch body, date in both New York seasons, no wake, refusal
  and logs. Whether Cloudflare actually fires `30 23` on time, and its real `controller.cron` string, are not tested.
- The workflow's `run-name` expression and the shell step have not been run by GitHub. The YAML parses, and tests pin
  the text.
- The run listing's `created=>=` filter and `display_title` field against the live API have not been tested.
