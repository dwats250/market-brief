# Beneath and beside the index (`market_brief.beneath`)

Display only. Twelve more funds and companies on the run's own two price requests, three measures of them, and the rules that decide when one earns space on the page. The rules and their replay are in [beneath-rules.md](beneath-rules.md).

## Switches (`config/experiments.json`, all off)

| switch | what it does |
|---|---|
| `beneath_prices` | adds RSP, IWM, AVGO, AMD, MU, TSLA, TLT, IEF, HYG, LQD, USO, UUP to the bars and snapshots requests; writes `beneath.json` in the run's archive. Nothing below works without it. |
| `beneath_participation` | SPY beside RSP |
| `beneath_contribution` | estimated points of SPY's move by company |
| `beneath_markets` | unusual moves of the held markets; the long-Treasury fund beside the dated official curve |
| `beneath_records` | on the opening analysis, records for the page. The desk also needs `beneath.from_session`, a date. |

`beneath.rights` is copied to each record's `source.rights`; a page that draws only cleared sources refuses `private`.

## What cannot happen
- **The analyst's request cannot change.** The extras never enter the packet, the evidence file or the context.
- **The page cannot lose its prices to the extras.** The wider request has ten seconds; any refusal, odd shape, second page, or answer that lacks one of the page's own symbols is followed by the plain request. A page symbol that is present but wrong is judged by the page's own checks, as before.
- **One bad extra cannot silence the others.** A null or damaged row makes that symbol silent and no other.
- **A defect cannot cost an edition.** `resolve`, `write`, `read` and `desk` catch everything and record a quiet state.

## When a measure is silent
No print within the page's own freshness limit; fewer than 20 completed moves; prints of SPY and RSP more than five minutes apart; weights more than 190 days old; or a payout day. **Payouts:** the provider's prices are not reduced on a fund's ex-date, so the payout looks like a fall. `config/beneath.json` lists each fund's dates; the fund is silent on them and those days leave its history. Where dates are not known (RSP and UUP after Dec 30 2026, for which Invesco publishes no schedule) it is silent on every possible day. A single company's payout is at most 0.3% and is not guarded.

## What it can cost in time
- **The two wider requests:** up to ten seconds each before the plain one is made.
- **At the close there is a second lookup.** At 4:01 PM many latest trades are after-hours, which a page may not use, so the last regular trade is asked for: at most seven requests (RSP, TLT, USO, Broadcom, AMD, Micron, Tesla: what a rule can name), 8 seconds in all, before the closing page is built. It is kept because the closing page is where a turned index must be told. The other five funds stay silent there. `close_lookups` in `beneath.json` says how many were asked, how many answered and how long it took.
- **With the estimate on,** daily bars are asked for from a week before the weight filing's day when that is earlier than the page's own 120 days; the added days are taken off again before the page reads its part.

## Weights (`config/index_weights.json`)
Shares behind one SPY unit, from the trust's own SEC filing (Form N-PORT). Weight today = those shares, times the company's previous close, over SPY's. Always marked `estimated`, with the filing's date and the share of the index covered. Rebuild when a new quarter is public (late February, May, August, November):

    python tools/index_weights.py --nport FILING.xml --nav NET_ASSET_VALUE --filed DATE --accession NUMBER --report-document NAME --out config/index_weights.json --compare OLD.json

## A record
`beneath.desk()` returns `{records, followed}` or None; `amon_replay.desk_views` hands it to a page as `beneath`. Fields follow the page's `subject.v1`, plus:

| field | meaning |
|---|---|
| `parts` | each development in the record, with its own sentence and rows |
| `links.why` | why they are one record |
| `estimate` | our estimate, kept out of `figure` so measured and estimated never share one drawing |
| `count` | about 500 stocks, from the desk's kept Lab figures, only when they name the same previous close |
| `history`, `history_line` | how often the rule fired in a test on past mornings, frozen with the run and called a test. What stood at the close is not given to a page: on so few mornings it would read as a hit rate. |
| `followed[].now` | on a later page: `state` (`turned`, `reversed`, `faded`, `holds`), its `sentence`, one sentence per part in `parts`, and `rows` with the numbers then and now. The opening record is not rewritten. |

**A page that draws `records` must draw `followed` on the session's later pages**, with `now.sentence` in view: `turned` means the index has gone the other way since the opening reading. It is given even when the other print is missing. A test refuses a template that draws the one without the other.

## Upkeep
- Weights stop on Apr 8 2027 unless rebuilt. A share split since the filing takes that company out of the estimate, however much it has risen, and stays out until a rebuild; new shares or a changed index enter only with a rebuild.
- The iShares dates run to June 2028. GDX's run to Dec 31 2027, SPY's to Mar 18 2027 by its prospectus. RSP's and UUP's come from Invesco's own list of what it has paid, which gives no date ahead: outside the days it covers both are silent on every possible day (March, June, September and December from the 18th for RSP, December from the 10th for UUP). `python tools/payout_tables.py` prints how long each fund's dates still hold.
