# The ex-date morning: adding the issuer's payout amounts

For `analysis.payout_companion` (`market_brief.payouts`). Prepared, not scheduled: nothing runs by itself. Without this
step the pages are correct and stay on price; the step only decides from which run on the payouts are counted.

## When
The dates are the `scheduled` and `possible` ones in `config/ex_dates.json`: SPY, and one session later the eleven sector
funds, four times a year, and possibly the last session of the year. Aim to have the commit on `main` before the first run
of the day (09:02 New York). Later is safe: each run uses only what was on `main` and known when it began.

## Who does what
| Step | Who | Time |
|---|---|---|
| 1. Fetch the two files | an agent, or anyone | 1 minute |
| 2. Run the preparer, read its lines, write | the same | 1 minute |
| 3. Focused tests, commit on a branch | the same | 2 minutes |
| 4. Read the lines and the diff, merge | the owner | 2 minutes |

**1. Fetch**, into a new private folder outside every repository. The name must end in the time of the retrieval:

```bash
base=https://www.ssga.com/library-content/products/fund-data/etfs/us
curl -fsS -o d.xlsx "$base/spdr-etf-historical-distributions.xlsx" && curl -fsS -o f.xlsx "$base/spdr-product-data-us-en.xlsx"
at=$(date -u +%Y%m%dT%H%M%SZ); mv d.xlsx "distributions_$at.xlsx"; mv f.xlsx "fund-data_$at.xlsx"
```

The time is taken after the download, so it is never early.

**2. Prepare.** `python tools/payout_records.py --ex-date YYYY-MM-DD distributions_….xlsx fund-data_….xlsx`, then again with
`--write`. It types no number and refuses a changed layout. Exit 1 means the issuer has not listed every fund yet: write
nothing and fetch again before the next run, or write the ones that are there (comparisons then stay on price).

**3. Check** `python -m pytest -q tests/test_payouts.py tests/test_payout_records.py`, commit `config/payouts.json` alone.

**4. Review.** Four things: every line shows an amount and none says MISSING; no line says LOOK, or its reason is
understood; the percent column is near the usual size (0.15 to 1.0 percent in December 2026); the diff only adds lines.
The value a share must be the issuer's (`nav`), never a price from a vendor.

## How `known_at` is set
By the tool, from the file names: the later retrieval of the record's two files. Never earlier on the word of an issuer or
a vendor, and never by hand. It is not the time of the merge. A run between the two did not have the amount, and its saved
packet shows that, because it has no `payouts` key; such a run is never given one afterwards.

## When something is off
- **No row for the date.** Do nothing. The analyst and the page say the payout is not counted and name the fund.
- **A wrong amount was merged.** Do not edit it. Run the tool on the corrected file: it adds a later record, which
  replaces the first for later runs only.
- **A possible date that was not used.** Without a row nothing is known, and comparisons spanning the date stay on price.
  `--nothing-paid` writes zero for the listed funds without a row. It asks for proof: retrieved on a later New York day
  than the ex-date, and written by the issuer on a later date, by the time inside the distributions file. When it refuses,
  fetch again later; never rename a file. Name an older fund-data file as well if the new one holds no value from before the
  ex-date: for Dec 31, keep the one fetched that morning. Every zero has a LOOK line, which says where it comes from. Read
  it against the issuer's page before merging: the time shows when the file was written, not that its content is complete.
- **A share split.** There is no repair with the tool. The payouts made before the split are not counted, and every
  comparison spanning one stays on price for all funds, until the ex-date has left the window (twenty sessions). The issuer
  gives no value on the new share for a day before the ex-date, so do not work one out. Payouts after the split are added
  as usual.
- **A new year.** Add the issuer's new schedule to `config/ex_dates.json`, with a new entry in `covered` for its funds, and move `calendar.through` to its last day,
  before the first session. The daily receipt audit warns of the end of `covered` from ten sessions before it, and fails once on
  the last covered session (`audit.payout_dates_verdict`). `python tools/payout_tables.py` prints how long each table
  still holds, `config/payouts.json` and `config/beneath.json` among them, and exits 1 within 30 days of an end.
  State Street replaces its schedule at the same address: when the file's hash is no longer the one under `sources`, the
  new year is out.
