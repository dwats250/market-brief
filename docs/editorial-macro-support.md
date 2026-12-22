# Macro, rates and cross-asset support matrix

MI-CONVERGENCE-05 WP4. This decides what the Brief's Macro & rates section may show. Every row names the evidence a
treatment would draw on, its clock and basis, and what would be needed where the Brief does not hold it. Nothing here
authorises a collector change: those rows are for a later owner decision.

How this was established: the 2026-12-10 CLOSE_1M and OPEN_30M run archives were opened in memory (`zipfile`,
`/usr/bin/python3 -I`), then all 241 retained run archives in `~/mi-convergence-05/work/inputs/` were scanned for
observation, derived and history ids, source ids and `coverage.limitations`. The state of the evidence was the same
in every edition that holds rates at all. Top-level keys examined: `observations`, `derived`, `history`,
`rates_history`, `curve`, `rates`, `coverage`.

## What the retained evidence holds

| Block | Content | Clock and basis |
|---|---|---|
| `observations` | Treasury par nominal 2Y, 5Y, 10Y, 30Y and real 5Y, 10Y, 30Y with a daily change each; `nyfed-sofr`, `nyfed-effr` with a daily change; BLS releases; Alpaca IEX prints for SPY, QQQ, six large caps, eleven sector ETFs and GLD, SLV, GDX | Treasury and New York Fed rows are the prior business day's entry (`PRIOR_CLOSE`, each with its own `observed_at`). Alpaca prints are `observed_at` timestamps, `DELAYED` or `LIVE` |
| `derived` | 2s10s, 5s30s (all editions); 2s30s, 3m10y, 3M level, 5 and 20-entry changes, nominal minus real compensation and its changes, 10Y 20-day volatility and percentile (from 2026-11-23); `*-daily`, `*-r20`, `*-sma50`, `*-dma50`, `*-spread20` for every ETF | Same dates as the rows they derive from; ETF rows are daily-bar based (prior completed session) |
| `rates_history.treasury` | 300 daily rows `{date, values: {3M, 2Y, 5Y, 10Y, 30Y}}`; the 2026-12-10 edition runs 2025-09-26 to 2026-12-09 | Official daily entries, one per Treasury business day, last row = the edition's Treasury date |
| `rates_history.treasury-real` | 30 daily rows of real 5Y, 10Y, 30Y | Official daily entries |
| `rates_history.nyfed-sofr`, `nyfed-effr` | 30 daily rows each: rate, `revised`, volume; EFFR also the target range | Each rate's own business day |
| `rates`, `curve` | the Brief's own derivation: horizons (1 day, 5 and 20 entries) for 3M..30Y nominal, real 10Y and compensation 10Y; spreads; leadership; the 20-entry chart; volatility; funding | Treasury entry dates; `since` dates per horizon |

`rates_history` is present in 90 of the 241 archives (every run from 2026-11-23 except those where Treasury returned
HTTP 404: all of 2026-12-02 and 2026-12-03, and 2026-12-01 CLOSE_1M and HOURLY_1200 to HOURLY_1500). Editions before
2026-11-23 carry only the daily rows, not the history.

## Support matrix

Status: **supported** (as is, no limit worth stating), **limited** (supported with the limit shown), **not observed**
(the Brief's evidence holds nothing for it; the page says so only where its absence changes a reading).

| Treatment | Status | Evidence ids | Clock and basis | Limit, or what an owner decision would need |
|---|---|---|---|---|
| Curve and 2s10s today | supported | `treasury-2y`, `treasury-10y`, `treasury-2s10s`, `treasury-2s10s-change` | Treasury daily entry, prior business day | Existing gap figure. Never an intraday reaction |
| 2s10s history (dated path) | limited | `rates_history.treasury.series[].values.{2Y,10Y}` | Official daily entries, same date for both legs | 300 entries (about 14 months) when `rates_history` is present; none in editions before 2026-11-23 and none on days Treasury returned 404. The retained 2s10s never went below 14 bp or above 74 bp and never crossed zero. A single series value is not an observation id: the page names the series and the date |
| 5s30s and other spreads | limited | `treasury-5s30s(-change)`, `treasury-2s30s`, `treasury-3m10y` | Same entry | Level and daily change only; 2s30s and 3m10y from 2026-11-23. The 5s30s path exists in `rates_history` but is not drawn unless it earns space (see below) |
| Nominal = real + compensation, today | supported | `treasury-{5,10,30}y`, `treasury-real-*`, `treasury-*-inflation-comp(-change)` | Treasury nominal and real par curves, same maturity and date | Compensation includes inflation-risk and liquidity effects; not an inflation forecast |
| Nominal = real + compensation over 1, 5 and 20 entries | limited | `treasury-10y-change(-5s,-20s)`, `treasury-real-10y-change(-5s,-20s)`, `treasury-10y-inflation-comp-change(-5s,-20s)` | Same `since` date for all three legs | 10-year only. 5Y and 30Y have a daily change but no 5 or 20-entry real or compensation changes. From 2026-11-23 |
| Real and compensation history (path) | limited | `rates_history.treasury-real` | Official daily entries | 30 entries; compensation would be derived from two series. Not drawn: it adds no relationship the three horizons do not show |
| Historical comparison at 1, 5, 20 entries | supported | `treasury-<tenor>-change(-5s,-20s)`, `rates.horizons` | Entry counts, with `since` dates | From 2026-11-23 |
| Longer than 20 entries | limited | `rates_history.treasury` (300 rows), `treasury-10y-vol20(-pct)` | Official entries; volatility baseline 252 | Nominal only. A one-year change is derivable (the entry about 252 back) but is not an evidence id; not built. Real, compensation and funding history stop at 30 entries |
| Policy expectations (futures-implied path, FOMC probabilities) | not observed | none. `coverage.limitations` lists live yields and futures as "Not automated" | n/a | Needs a licensed futures or probability source (for example CME FedWatch, or SOFR and fed funds futures prices) and a collector. The nearest held proxy is the 2-year against the overnight rates, below. Alternatively keep the 6-month and 1-year Treasury tenors: the collector reads only 3M, 2Y, 5Y, 10Y and 30Y from the Treasury file (`NOMINAL_FIELDS`). The Treasury CSV is published with more maturity columns (not verified against a retained file here); keeping 6M and 1Y would need a collector and schema change |
| 2-year against overnight rates | supported | `treasury-2y`, `nyfed-effr`, `nyfed-sofr`, `rates_history` (both) | Treasury entry date and each NY Fed rate's business day; compared only when they are the same date, otherwise both dates are named | Two observed rates, not a market-implied path. 30 shared entries |
| Funding (SOFR, EFFR, spread, range) | supported | `nyfed-sofr`, `nyfed-effr`, `nyfed-sofr-effr`, `rates.funding` | Each rate's business day, published the next | Reverse repo and reserve balances are not observed. The reserve rate and two repo averages: `docs/official-rates.md` (off) |
| Credit (HY and IG spreads, OAS, HYG, LQD) | not observed | none (zero hits in 241 archives) | n/a | A source and collector: FRED publishes ICE BofA option-adjusted spreads (daily, lagged a day) or the HYG and LQD ETFs could join the existing Alpaca symbol list (`config/universe.json`, mirror of the cuttingboard registry). Rights for the ICE series would need an owner decision |
| Currencies (DXY, EURUSD, USDJPY) | not observed | none; only the "Not automated" limitation text | n/a | FRED trade-weighted dollar and Federal Reserve H.10 pairs (daily, noon New York, lagged), or UUP through Alpaca. Collector and universe change |
| Gold, silver, miners | limited | `GLD`, `SLV`, `GDX` `-intraday`, `-daily`, `-r20`, `-sma50`, `-dma50`, `-spread20` | Intraday prints (Alpaca IEX, delayed) and prior-session daily bars; each with its own `observed_at` | ETF proxies, not spot or futures. Daily bars lag one session when the completed bar is unpublished (`history_lag`). The ETF `metric` label says "premarket return" for any time of day: the clock comes from `observed_at` and `freshness` |
| Copper | not observed | none | n/a | A source and collector: for example the CPER ETF through Alpaca, or COMEX futures through a licensed feed. FRED carries only monthly copper |
| Energy | limited | `XLE-*` (energy-sector ETF) only | As the ETFs | The sector fund, not crude. No WTI, Brent, natural gas. USO or a FRED daily WTI series would need a collector |
| Bitcoin | not observed | none | n/a | A spot ETF (IBIT) through Alpaca, or a public spot-price endpoint; collector and rights decision |
| Equities against rates | limited | `SPY-daily`, `QQQ-daily` with `treasury-real-10y-change`, same date | Daily bars (prior completed session) with the Treasury entry for the same date | Only an aligned same-date comparison is honest. The Alpaca print is intraday on a later clock; it never shares a clock with the Treasury entry |

## Cross-asset alignment rule used by the build

The only cells drawn together are those with the same daily date and each with its own unit: a 10-year real yield
change in bp (Treasury entry for date D) beside the daily return of GLD, SLV, GDX, SPY and QQQ (completed session D).
The intraday metals print stays in the metals table under its own clock. The strip appears only when the edition's
analysis cites rates and metals. Where credit or dollar evidence is missing and would change the reading, the page
carries one "not observed" line, and only when the strip is drawn.

## Treatments evaluated and not built

- A drawn 5s30s path: the 2026-12-10 level (53 bp) is neither the extreme of the retained 300 entries (41 to 114) nor
  cited; it stays in the "other spreads" rows.
- A 2-year minus EFFR path: on 2026-12-09 the gap is 89 bp inside a 58 to 100 bp range over 30 shared entries. One
  number and its range reads in one sentence; a figure would add nothing the sentence does not.
- A real or compensation level path: 30 entries, adds no relationship beyond the three-horizon contribution view.
- A dual-axis rates-versus-gold chart: the grammar forbids it; the aligned same-date strip replaces it.
