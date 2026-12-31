# Economic releases by consequence (`market_brief.release_calendar`)

Flag `economic_events`, off and undated. Native composed page only. It changes no request, evidence or stored record.

## What the reader gets

- **What matters next** lists the headline releases first, then other national releases, Treasury refunding and the 2-,
  10- and 30-year auctions. Everything else on the BLS and BEA calendars is one line, "Also scheduled", after them.
- **Coming up** names the headline releases and Fed decisions of the next 14 days, at most three dates.
- **On a release day** one line under the deck gives the release, its time and the values this run read; or that the
  scheduled time has passed and the values are not collected here. A time that has passed is not called a release.
  No expectation or surprise is given: neither is observed.
- The curve's note "Curve predates …" names a Fed statement or a tier 1 or 2 release only.

## The rule

| Tier | What | Where |
|---|---|---|
| 1 | Employment Situation, CPI, Personal Income and Outlays (PCE prices), GDP; a Fed decision | first; named up to 14 days ahead; the line under the deck |
| 2 | Retail sales, PPI, JOLTS, Employment Cost Index, Productivity and Costs, goods and services trade; Treasury refunding; 2-, 10- and 30-year auctions; an event from another source, such as an issuer's call | after tier 1, on its day and the evening before |
| 3 | Everything else BLS or BEA schedules | one line |

The tier belongs to the release, by its name. It is not raised or lowered by the market or by the season.

## The dates (`releases` in `config/event_calendar.json`)

Read by hand on December 30, 2026. The run's own calendar row always stands for its release and carries the evidence
mark; a reviewed date is used only for what the run does not hold, with its official page named.

| Source | Address | What the page says of its dates |
|---|---|---|
| BLS | `https://www.bls.gov/schedule/2027/home.htm`, checked against each release's own schedule page except Productivity and Costs | updated as needed; not called tentative |
| BEA | `https://www.bea.gov/news/schedule` and its calendar file | not called tentative |
| Census | `https://www.census.gov/economic-indicators/calendar-listview.html`, checked against the retail release schedule | not called tentative; after December 2027 to be announced |
| Treasury auctions | `https://home.treasury.gov/system/files/221/Tentative-Auction-Schedule.pdf` | titled tentative; no times; runs to April 2027 |
| Treasury refunding | the most recent quarterly refunding documents page | next releases February 1 and 3, 2027; no time |

ISM is not here: it is not an official government release and no official schedule was read for it.

The section is parsed strictly and apart from the Fed's meetings. A defect in one never costs the other.

Upkeep: add auction dates from the new Treasury schedule before the end of April 2027; add refunding dates after each
refunding; read the BLS and BEA pages again each quarter; add 2028 before December 2027.
