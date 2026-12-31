# Credentials: what lapses, what stops, and how it is heard

Names and roles only. A value is never written here, in a log, a receipt or a page.

| Name | Used by | When it lapses | How it is heard |
|---|---|---|---|
| `GH_DISPATCH_TOKEN` | The Cloudflare clock: starts every scheduled run and the evening audit | **Every scheduled edition stops.** The publishing workflow has no other clock | Ahead of time by the expiry watch below. Afterwards only by the outside watch and GitHub's own late audit |
| `MB_ARCHIVE_TOKEN` | The archive step | Runs are no longer kept beyond 30 days; pages go on. With `MB_RUN_CUSTODY` on, **no new edition reaches amonhen.ca** until it is renewed: the publisher needs the full run from the archive | Expiry watch below. Afterwards the audit fails with code 6 every evening |
| `OPENROUTER_API_KEY` | The analyst's request | No analysis; pages carry data only | The run ends red at once and names the key (`ALARM /`); the audit fails with code 4 |
| `APCA_API_KEY_ID`, `APCA_API_SECRET_KEY` | Market prices | Pages without prices | The run ends red at once ("price credential refused") |
| `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID` | Deploying the clock when `cloudflare/**` changes | The running clock goes on; the next change of it cannot be deployed | That deployment run ends red |
| `BLS_CONTACT` | A contact address, not a credential | - | - |

GitHub's own token for a workflow run (`github.token`) is made for each run and does not lapse between runs.

## The expiry watch (off)

GitHub answers every request made with an expiring token with the day it ends, in the header
`github-authentication-token-expiration`. The two pieces that use such a token note that day; nothing else reads it.

- **The clock.** With `CREDENTIAL_WATCH = "on"` in `cloudflare/wrangler.toml`, the audit tick asks GitHub one more
  question before it starts the audit and passes the answer on (`dispatch_token_ends`: a day or a word, never the token). The full day goes to the Worker's
  private log only. This repository's logs are public: they see the day when it is 30 days away or nearer, else `later`.
- **The archive step.** With the repository variable `MB_ARCHIVE_WATCH` set to `on`, the check that the archive is
  private also notes the day, and the run's receipt carries it by the same rule.
- **The audit** prints a `CREDENTIALS /` line, and fails with exit code 9 (`CREDENTIAL EXPIRY /`) at the first session
  within 14 days and at every session of the last 7. Every worse finding keeps its own code; the line is printed anyway.

What it cannot see: a token revoked by hand, a token whose end GitHub does not name (`none`), and every service in the
table that is not GitHub. For those the row says how a lapse is heard, after the fact.

Switching on: merge (the merge changes `cloudflare/**`, so it deploys the clock), then set the two switches. Switching
off: set them back; without a note the audit and the receipt are what they were.

## Renewing

1. Make the new token on GitHub's page with the same single repository and the same permission as the old one
   (`GH_DISPATCH_TOKEN`: this repository, Actions read and write. `MB_ARCHIVE_TOKEN`: the archive repository, Contents
   read and write).
2. Paste it into the repository's secret form. Never into a chat, a file, a command line or a workflow's "Run workflow" form:
   GitHub prints what is typed there in this repository's public log.
3. For `GH_DISPATCH_TOKEN` start the workflow "Deploy Cloudflare Scheduler" by hand: the clock uses its own copy, and only
   that run replaces it.
4. After the next run has worked, delete the old token on GitHub's page.
