# The seven page switches of 2027

Seven switches change the native Brief. They are off in Market Brief; Amon Hen's own profile says from which session they are
on. Four come from MI-EDITORIAL-04 (`policy_funding_scale`, `opening_measures`, `figures_drawer`, `event_day`) and three from
MI-FOUNDATION-03. Each is presentation only: no request to the analyst, evidence row or stored record changes. With all off
the page is byte for byte the published one.

`fed_target_range` in `config/sources.json` is not a page switch. It is a collector switch and is listed last.

| Switch | What the reader sees | Needs | Without the others |
|---|---|---|---|
| `policy_funding_scale` | Policy and funding as one figure; two closed sentences that never give the 2-year gap without its term premium; every target range dated | stylesheet `_amon_brief_funding.css` listed first | works alone |
| `event_day` | Fed decision ahead, prints either side of the statement, minutes date | nothing | works alone. The publisher then builds every edition, because a page reads its own archive |
| `carried_guard` | Above a carried headline whose own instruments have turned: when it was written, both prints, and SPY's beside them | nothing | works alone. It gives SPY whenever it speaks and SPY has two comparable prints, and the publisher's own SPY line is then left out |
| `economic_events` | What matters next by consequence; the next two weeks; a line on release days | nothing | works alone. With `event_day` on, that switch shows the Fed decision on its day and the evening before, and this one before that |
| `compact_reading` | 50-day distance as a column on a phone; question before verdict; each then-and-now pair once; 2s10s with its range; one meaning of "little changed" | nothing | works alone |
| `opening_measures` | First-screen captions name the right clock and measure | stylesheet `_amon_brief_measures.css` listed first | works alone |
| `figures_drawer` | One "Figures on this page" drawer in place of several | stylesheet `_amon_brief_figures.css` listed first | works alone |

The `beneath_*` switches are documented apart, in `beneath.md`. `beneath_prices` changes what is collected.

All of them need `brief_composition`, which the publisher's profile already has on. "Listed first" means in
`experiments/amon-hen/supporting.json` of Amon Hen, from a session no later than the switch's own date. When it was
forgotten, the publisher holds the edition and names the stylesheet and the command; the site keeps what is out.

## Dating them

The seven were rehearsed together and are meant to come together, from one session, with the three stylesheets listed from
that session too. Each can still be dated, moved or taken off alone, as long as no page drawn with it is public.
`compact_reading` without `figures_drawer` leaves the exact 20-day returns in the drawer under each table, because the one
drawer that would hold them is missing. `event_day` belongs before a Fed decision (January 27, 2027) and `economic_events` before
an employment report (January 8).

Each date goes in `experiments/amon-hen/treatment-05.json` (`"flags": {"NAME": true}` and `"NAME": {"from_session":
"YYYY-MM-DD"}`), which is the file the publisher reads. `config/experiments.json` stays false.

## With all of them on

The page opens with the clocks, the headline and its deck. Above a carried headline that its own instruments no longer support stands
one notice. A release day or a Fed day has one line under the deck. Then the take, the latest prints, what changed,
what matters next, the equity tables, Macro & rates with its curve, 10-year and funding figures, the record, and one
drawer of figures with the evidence ledger.

## The collector switch

`fed_target_range` reads the target range from the Fed's own statement page for two days after a decision. It adds
three evidence rows and one source record to the run, so it also reaches the analyst's request (about 1,050 bytes more, on
those days only) and the stored record. See `DATA_SOURCES.md`.
