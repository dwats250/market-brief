# Data sources: bounded acquisition inventory

Research date: 2026-09-07. The links below are provider/agency documentation, not
proof that this project has working integrations or entitlements. No credentials
were acquired, no paid service was selected, and no provider market payload is
included. Implementers must verify the selected account's actual access and use
terms before integration. Free viewing, API access, local display, LLM processing,
caching, and redistribution are separate capabilities.

## Recommended first acquisition bundle

1. One documented equities/ETF feed. First candidate: Alpaca historical REST
   with explicit `feed=sip`, ending at least 16 minutes before the run cutoff,
   subject to the account's verified historical access. Use completed daily
   history and bounded premarket bars; verify session coverage rather than assume
   an IEX live quote represents the whole premarket. No trading API routes.
2. Keyless official Treasury daily XML, BLS calendar, BEA schedule, and Fed
   announcement feeds. These establish background and scheduled/reported context.
3. A small sourced local input file for issuer earnings or material news not
   covered by the official feeds. It must contain URLs, timestamps, source kind,
   short factual notes, and allowed-use status. This is an honest assisted v0,
   not a claim of comprehensive automated news coverage.
4. Optional published Cuttingboard contract, without source-provider substitution
   or implied rights to redistribute upstream data.

Alpaca needs a key/secret pair; none is assumed present. If no permitted account
is available at implementation time, support the same normalized equity inputs
through an explicitly supplied, permitted export. Demonstrate the real brief
with that input and disclose the manual collection step. Do not buy a service or
implement an undocumented Yahoo scraper to avoid this limitation. Automated
equity acquisition remains unverified until a real permitted source succeeds.

## Inventory

E = essential domain for first-live acceptance; O = optional enhancement; L = later.
An essential domain can be sourced through a permitted export if the API path is
unavailable. Optional failures are visible and do not invite invented facts.

| Domain | Cuttingboard reuse | Local derivation | Public/free candidate and access limits | Freshness and v0 need |
|---|---|---|---|---|
| SPY/QQQ and daily equity history | Some contract context, not a complete bar history | 5 daily returns, 20-session returns, SMA50 | Alpaca documented historical bars; account required [S1–S3]. Permitted local export fallback | Last completed exchange session required; E |
| Pre-market equity direction | Do not assume board generation time is a quote timestamp | Last eligible bar versus compatible prior regular close | Delayed historical SIP candidate; probe actual extended-hours coverage [S2–S3] | ≤20 min old and labeled delayed; O; absent means current direction unknown |
| Index futures / overnight global equities | Not a guaranteed public contract | No futures derivation from SPY/QQQ | CME delayed viewing [S8]; automated use not established here | Timestamp, delay, contract month/settlement; O, no v0 scraper |
| Eleven sector ETFs | Movement exists conceptually; no confirmed public sidecar endpoint | Same-horizon returns/spreads, count up/down with denominator | Same single equity feed [S1–S3] | Previous close adequate in premarket; O beyond SPY/QQQ |
| Actual market breadth | No confirmed current public breadth field | Requires defined constituent universe and usable prices | No unrestricted comprehensive free breadth API verified tonight | Intraday timestamp + universe/denominator; L |
| Participation/concentration proxies | Measurement membership mirrored | Sector ETF count; selected mega-cap return spread | Same equity feed | Never call 22 names market breadth or actual weighted index contribution; O |
| US 2Y/5Y/10Y yields | Optional macro drivers; mixed source/date semantics | Change in percentage-point yields ×100 gives bp | Treasury daily XML [S4]; FRED DGS2/DGS5/DGS10 with registered key [S5] | Daily observation date, not live yields; O; live yield reaction L |
| US 5Y/10Y/30Y real yields and inflation compensation | Splits a nominal move into real yield and inflation compensation | Real level and change from Treasury's real par curve; inflation compensation = nominal − real at one maturity, same date only, whole bp | Treasury daily real yield XML [S4], `data=daily_treasury_real_yield_curve` (W43) | Daily observation date, not live; no 2Y real exists; inflation compensation carries risk and liquidity premiums, not expected inflation |
| DXY / USD backdrop | Dollar driver may be present | Do not recreate DXY using a different basket | ICE identifies DXY [S9]; no free automated license verified. FRED broad dollar series is a separately named daily alternative [S5] | DXY current only with dated entitled observation; O |
| USDJPY | Optional driver | FX return with explicit base/quote and baseline | Twelve Data documents forex access [S10]; verify local display/processing terms | Intraday ≤20 min or explicitly dated daily background; O |
| VIX | Volatility driver may be present | Prior-close change, not a forecast | Cboe daily VIX history [S6]; intraday access separate | Daily history cannot describe current volatility reaction; O |
| Crude, gold, silver | Optional macro drivers use futures; metals ETFs in mirror | ETFs describe fund returns, not spot/continuous futures returns | CME delayed viewing [S8]; GLD/SLV/GDX from equity feed | Date, contract/roll, delay and benchmark explicit; O; no futures scraper |
| FRED / economic backdrop | Some daily yields available | Release-to-release comparisons with revision context | FRED API [S5], registered key; keyless Treasury for initial rates | Latest known published vintage; optional in v0, no realtime-market inference |
| Economic calendar | Some board event context | Order events, time-until event | BLS ICS, BEA schedule, Fed official calendar [S7] | Checked during run or dated cache ≤24h; E; calendar is bounded, not exhaustive |
| Earnings | No comprehensive confirmed surface | Match attention symbols to dated issuer items | Issuer investor-relations earnings notices; SEC for filed results [S12]. Wired: NVIDIA's official press-release RSS [S14] | Confirmed versus estimated date, BMO/AMC or unknown; O; no huge calendar engine |
| Macro news | Some limited context | Deduplicate titles/URLs/time; match events | Federal Reserve RSS; BLS/BEA releases [S7] | Published by cutoff, usually last 24h; E context attempt, emptiness is not no news |
| Geopolitics/global developments | No assumed comprehensive coverage | No deterministic causal inference | Official institutional/government statements and permitted publisher feeds or sourced manual notes | Publication vs event time; corroborate consequential contested reports; O |
| Higher-timeframe attention | Mirror relationships only | Two triggers specified in architecture | Same completed daily history | Date of last completed session; O |
| Cuttingboard state | Public `/contract.json` verified | Quote only; no decision computation | HTTPS GET, no repo auth required | Source generation/session and per-field age; O, offline must work |
| Exchange session calendar | Do not reuse runtime | Session open/close and last completed session | Maintained calendar package checked against NYSE [S13] | DST, holidays, early closes; E |

## Source findings and primary references

- **[S1] Alpaca coverage:** Basic is free and its live equities coverage is IEX,
  not all exchanges. Market-data endpoints other than historical crypto require
  authentication. Do not turn this into a dependency on brokerage actions.
  [About Market Data API](https://docs.alpaca.markets/us/docs/about-market-data-api)
- **[S2] Alpaca historical entitlement:** the FAQ documents unsubscribed SIP
  historical requests with an end time at least 15 minutes old; latest/snapshot
  SIP endpoints have different subscription requirements. Verify the actual
  account and never silently change the feed.
  [Market Data FAQ](https://docs.alpaca.markets/us/docs/market-data-faq)
  **Which close the pages use (MI-CHRISTMAS-04).** Daily bars are asked for with `feed=iex`, so a "previous regular
  close" is the last trade on IEX before 4:00 PM, not the closing auction. Against the consolidated close the daily
  change of a fund differed by a median 0.02 points and at most 0.20 (November 3 to December 21, 2026), of a large
  company by 0.04 and at most 0.41; the gaps gather on days of large closing auctions (November 20 and 30). Built and
  off: `analysis.official_prior_close` in `config/experiments.json` asks for the same bars with `feed=sip`, ending
  sixteen minutes before the run. The FAQ's table lets a closing trade (condition 6) set a daily bar's close. A refused
  or short answer falls back to IEX for every symbol and marks the source degraded. The closing page's own print stays
  the last IEX trade: the auction cannot be read until fifteen minutes after it. Turn the switch on between sessions.
  Rows of the two feeds are never compared: each daily row and each print measured from the closes of all exchanges
  carries `close_feed`, which is part of its identity. So on the first session after the switch, and after every
  refused request, the lines that compare with an earlier edition are absent until both sides come from one feed again:
  a refusal in mid-session costs the prints their "since the earlier edition" for that edition and for the next one.
  The private records that outlive a run say it too (`own_prints`, the closing reference of `halves`: `close_feed`,
  `iex` or `sip`), and are held to the same rule: a morning's yardstick is silent for twenty sessions after a change.
- **[S3] Bar semantics:** the API exposes feed, adjustment, timeframe, and
  pagination. Results are ordered by symbol first, so one page is not necessarily
  all requested symbols. Fetch all pages within a bounded budget, then report
  omissions. Confirm session-close semantics in the first integration probe.
  [Historical bars](https://docs.alpaca.markets/us/reference/stockbars)
- **[S4] Treasury:** the documented XML feed supplies daily interest rates. It is
  a concrete small background collector, not a source of intraday 2Y reactions.
  [Treasury Daily Interest Rate XML Feed](https://home.treasury.gov/treasury-daily-interest-rate-xml-feed)
  Treasury retired the `pages/xml?data=...&field_tdr_date_value=<year>` query endpoint (HTTP 404 from 2026-12-01).
  The collector reads its static archive files instead, one per curve and year, with the same Atom/OData fields:
  `.../interest-rates/daily-treasury-rate-archives/par-yield-curve-rates-<year>.xml` and
  `.../par-real-yield-curve-rates-<year>.xml`. During the first ten days of January (New York time) a 404 for the new year's file
  means no entry yet: the previous year supplies the level and the source reason says so. A 404 at any other time is
  a failure and stays visible.
- **Alpaca credential:** `APCA_API_KEY_ID` and `APCA_API_SECRET_KEY` repository secrets. HTTP 401 means the pair is
  refused; replace both and re-check without spending or publishing by dispatching *Scheduled Market Brief* with
  checkpoint `HOURLY_1400` and *experiment* on (a refresh checkpoint: no model call; experiments never publish), then read
  the two Alpaca probe steps. Both Alpaca sources are required sources of the receipt audit.
- **[S5] FRED:** observations require a registered API key. Its "real-time
  periods" concern information vintages/revisions, not tick freshness. Series
  usage rights must still be checked individually.
  [Observations](https://fred.stlouisfed.org/docs/api/fred/series_observations.html),
  [Real-time periods](https://fred.stlouisfed.org/docs/api/fred/realtime_period.html)
- **[S6] Cboe:** the VIX historical page offers daily closing data. It does not
  establish an intraday quote feed or blanket redistribution permission.
  [VIX historical data](https://www.cboe.com/tradable_products/vix/vix_historical_data)
- **[S7] Official context:** BLS offers an ICS schedule and the same schedule as
  a monthly List View page; BEA publishes release
  dates; the Fed offers press-release and speech feeds. These cover official
  sources, not every economic event or market-moving headline. No surveyed
  consensus forecast was verified; omit "beat/miss expectations" without one.
  BLS may block robots that carry no way to contact their owner, so BLS
  requests identify the owner's contact (the `BLS_CONTACT` secret).
  Release values come from BLS's fixed current-edition pages for the
  Employment Situation and the CPI (`news.release/empsit.nr0.htm`,
  `news.release/cpi.nr0.htm`), read once the calendar's release time passes.
  Built and off (MI-CHRISTMAS-02), each with its own switch: the Producer Price
  Index page (`news.release/ppi.nr0.htm`; add `"ppi"` to `enabled_families` in
  `config/economic_actuals.json`), and in `config/sources.json`
  `release_page_encoding` (reads a BLS release page that is not valid UTF-8 as
  Windows-1252 and says so) and `cpi_prior_month` (the previous month beside
  the CPI's monthly changes).
  Built and on: `fed_target_range` in the same file (the range the FOMC
  statement sets, from the statement page the press feed names, for two days).
  Built and off (MI-CHRISTMAS-04): `bea_values` in `config/sources.json` reads
  GDP, Personal Income and Outlays (with PCE prices) and International Trade
  from the release's own page, found through BEA's list of current releases
  (`bea.gov/news/current-releases`). Off, neither address is even allowed.
  The PPI's monthly headline is required; a 12-month change, narrower measure or
  prior month that does not read is left out and named. December's release gives
  the 12-month change as the calendar year's ("rose 3.0 percent in 2025"), read
  only for a December and its own year. A prior month is always the figure as the
  new release restates it, and is labelled so on the page and to the analyst.
  [BLS iCal](https://www.bls.gov/help/hlpiCAL.htm),
  [BLS robot policy](https://www.bls.gov/bls/pss.htm),
  [BEA schedule](https://www.bea.gov/news/schedule),
  [Fed feeds](https://www.federalreserve.gov/feeds/feeds.htm),
  [Fed calendar](https://www.federalreserve.gov/newsevents/calendar.htm)
- **[S8] CME:** public quotes are delayed at least 10 minutes. The displayed
  change uses prior settlement, which differs from an equity prior-close return.
  Public viewing is not evidence of permission for programmatic scraping.
  [Delayed quotes](https://www.cmegroup.com/market-data/browse-data/delayed-quotes.html),
  [Quote explanation](https://www.cmegroup.com/trading/about-all-delayed-quotes.html)
- **[S9] ICE:** DXY identifies the ICE U.S. Dollar Index. A Fed broad dollar
  index or currency ETF must keep its own name and cannot silently replace it.
  [Currency indices](https://www.ice.com/fixed-income-data-services/index-solutions/currency-indices)
- **[S10] Twelve Data:** Basic advertises limited free access, including forex,
  but describes internal non-display usage. Live US extended-hours data is
  documented for Pro or higher. Do not select it as a proven free displayable
  premarket solution or assume model processing rights.
  [Pricing](https://twelvedata.com/pricing),
  [Pre/post-market data](https://support.twelvedata.com/en/articles/5195429-pre-post-market-data)
- **[S11] Yahoo/Google:** Yahoo's help page explicitly prohibits redistribution;
  Google's finance disclaimer restricts copying, storage, and redistribution
  without consent. Neither is selected as the default scraper or shareable-data
  foundation. Stooq terms/API stability were not verified; defer it too.
  [Yahoo data providers](https://help.yahoo.com/kb/yahoo-finance-plus/exchanges-data-providers-yahoo-finance-sln2310.html),
  [Google Finance disclaimer](https://www.google.com/intl/en-US_US/googlefinance/disclaimer/)
- **[S12] SEC:** official EDGAR APIs are candidates for filed company information,
  not a substitute for a forward earnings schedule. Use issuer notices for
  announced timing. The first build need not implement an EDGAR collector.
  [SEC APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
  Deferred: no SEC request is made. SEC asks automated clients to identify
  themselves, and the repository's only contact (`BLS_CONTACT`) identifies BLS
  requests alone, so an EDGAR source waits for a separate SEC-specific contact.
- **[S13] Session truth:** validate the chosen calendar's holidays and early closes
  against the exchange. Do not implement a weekday-only clock.
  [NYSE hours and calendars](https://www.nyse.com/trade/hours-calendars)
- **[S14] NVIDIA Investor Relations:** the official press-release RSS, linked
  from NVIDIA's Investor Resources, is read with one GET of the exact feed URL
  (`https://nvidianews.nvidia.com/cats/press_release.xml`; nothing else on the
  host, no crawl of release pages). Entries published within the two-day context
  window become dated items: title, the feed's own short description, the
  publication time (or the date alone when the feed gives no clock) and the
  exact release URL, attributed as NVIDIA's statement. A results release also
  yields the revenue and diluted EPS (GAAP and non-GAAP) its summary tables
  report for its fiscal quarter; a table that does not read unambiguously
  yields no figures. No consensus, surprise, price reaction or causal claim
  comes from this source, and an announced results date is a disclosure, not
  a result. General news coverage remains not automated.

## Provenance without a bibliography wall

Every displayed factual row carries a short source ID and observation age/date.
Paragraphs link to supporting IDs; a compact end-of-brief source strip exposes
publisher, title, URL, observation/publication time, and checked time. Store only
small factual extracts where permitted. No full articles, proprietary bulk
payloads, account identifiers, secrets, or signed URLs in reports or commits.

Keep local display, retention, LLM processing, and sharing status separately per
source: permitted, restricted, or unverified, with the documentation link and
checked date. Do not send restricted/unverified data to a remote model merely
because a quote can be fetched. Such a source is disabled for synthesis until a
permitted route is established; use other sources or report missing coverage.
Future share export must omit unsupported content and private personal-list /
Cuttingboard sections by default. A static HTML file is easy to send technically;
this design does not claim all its future contents will be redistributable.

## Verification limits

Documentation and Cuttingboard's public JSON shape were checked tonight. No
authenticated equities, FX, FRED, news subscription, or model call was tested.
The initial implementation begins with a short source-access probe, not an
assumption that documented access is already configured. These limitations do
not block committing this design package and require no owner product ruling now.
