# The yearly step: entering the issuers' next payout schedules

`config/ex_dates.json` says how far each instrument's payout dates are held (`covered`). After that day the instrument is
**unknown**: watch outcomes leave its tests open, and a missing payout note says nothing. Nothing fails, but the pages
know less. From fifteen sessions before the end the receipt audit prints a `PAYOUT DATES` line, and on the first session
of each week its job `upkeep` fails on purpose, so that GitHub sends an email. It stops once the next year is entered.

## Who ends when
| Instruments | Held until | Source of the next dates | When it appears |
|---|---|---|---|
| Eleven sector funds, SPY | Dec 31, 2026 (SPY: Mar 18, 2027, by its prospectus' rule) | State Street's schedule PDF, one address that is overwritten | On Dec 26, 2026 it still showed 2026. Of the copies the Web Archive holds, the first for 2025 was written on Jan 7, 2025 and the first for 2026 on Dec 29, 2025 |
| GDX | Dec 31, 2027 | VanEck's schedule PDF, a new address each year | The 2027 file was written on Dec 23, 2026: ex Dec 20 (scheduled) and Dec 28 (possible). Entered |
| EWY, EWJ, EWT, EWH, EWG, IWM, TLT, IEF, HYG, LQD | Jun 30, 2028 | iShares' schedule PDF, 2026 to 2028 | Held |
| AAPL, GOOG, META, MSFT, NVDA | Dec 31, 2026 (MSFT's Feb 18, 2027 is listed; its other days are not known) | Each company's own announcement, one quarter at a time | About a month before each date |
| QQQ | Never held | Invesco publishes no schedule that we found, only the list of what it has paid | The owner decides (below) |
| RSP, UUP | What Invesco paid, to Dec 30, 2026 | The same list. It names no date ahead | Read again when a day after it matters. Beyond it RSP may pay from the 18th of March, June, September and December, UUP from December 10 |
| AMZN, AVGO, AMD, MU, TSLA | Never held | | Unknown on every page |
| GLD, SLV, USO | No regular payouts | | |

## The step (State Street, then VanEck)
**1. Fetch** into a new private folder outside every repository. The name ends in the time of the retrieval.

```bash
curl -fsS -o s.pdf https://www.ssga.com/library-content/products/fund-data/etfs/us/distribution/SPDR_Dividend_Distribution_Schedule.pdf
mv s.pdf "ssga_$(date -u +%Y%m%dT%H%M%SZ).pdf"
curl -fsS -o v.pdf https://www.vaneck.com/us/en/vaneck-etfs-distributions-schedule-2027.pdf
mv v.pdf "vaneck_$(date -u +%Y%m%dT%H%M%SZ).pdf"
```

**2. Read it once yourself.** Open the PDF and type what it says for our funds, one date a line, without looking at the
tool's output: `SPY 2027-03-19 scheduled`; several funds may share a line. "Potential Excise Distribution" is `possible`.
For GDX use the annual dates and their footnotes. Another person or agent may do this; it must come from the page.

**3. Compare, then write.**

```bash
python tools/payout_schedule.py --issuer ssga --year 2027 --typed ssga.txt ssga_<time>.pdf          # prints, writes nothing
python tools/payout_schedule.py --issuer ssga --year 2027 --typed ssga.txt ssga_<time>.pdf --write
python tools/payout_schedule.py --issuer vaneck --year 2027 --typed gdx.txt vaneck_<time>.pdf --write
```

It refuses, and leaves every file as it was, when: the document is for another year; the two readings differ in one date,
fund or status; a fund is missing or stands in two blocks; a quarter is missing; a date is no trading day; an ex-date and
its record date differ; SPY is not on the third Friday (or the business day before), as its prospectus says; a sector fund
does not follow SPY by one session; the year is already entered; or two of our calendars would disagree. A refusal is a
reason to read the page again, never to edit the file by hand. If the issuer really changed a rule, change the tool, with
a test.

**4. Test and commit on a branch:** `python -m pytest -q tests/test_payout_schedule.py tests/test_payout_coverage.py
tests/test_ex_dates.py tests/test_beneath.py tests/test_payouts.py tests/test_payout_dates_end.py`. The diff only adds lines in
`config/ex_dates.json`; `config/beneath.json` and `config/payouts.json` move their ends. All of them passed in a rehearsal
with an invented 2027. `admitted_at` is the time of the write: merge before the next run, or write again. A run that began
before it never uses the new dates.

**5. Amon Hen** takes the three files byte for byte.

## Between the years
- **The last days of December.** Dec 29 (GDX) and Dec 31 (SPY and the sector funds) are only `possible`. Whether one was
  used is settled afterwards from the issuer's file: `docs/payout-morning.md`, `--nothing-paid`.
- **The five companies.** By hand, from the company's own announcement: a record for the date and a new `covered` entry
  that ends the day before the next quarter's date could fall. Microsoft's Feb 18, 2027 is entered as a date alone,
  without a period: what it does on other days of 2027 is unknown.
- **SPY** is held until Mar 18, 2027 by its prospectus' rule, so it does not go unknown on Jan 4 like the sector funds.
- **If a schedule is late.** Do nothing. Unknown is the correct answer; do not enter a vendor's or a computed date, nor the
  years before as if they were a schedule. Of 1,068 ex-dates of the eleven sector funds since 1999 none fell before
  March 15, but no rule forbids one, so that is history and not a date.

## For the owner
Invesco's pages refused our request on Dec 22, 2026 and answered it on Dec 30. We found no schedule for the year ahead
there. QQQ's list of what was paid was read too and is not entered: it would settle past days only. QQQ's next dates can
be held only if a schedule is found or another source is accepted. Until then every comparison with QQQ may include a
payout and says so where it is judged.
