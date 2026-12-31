# Who moved with stocks, at the close (`with-stocks.v1`)

One new module, `src/market_brief/with_stocks.py`, read by no page, switch or analyst request. On a large day for
stocks it gives each other market it can read with its move and its own usual day. On every other day, and in every
edition before the close, it is silent.

| | |
| --- | --- |
| Large day | SPY's whole move is at least 1.5 times its usual day |
| Usual day | the standard deviation of the last 20 completed daily moves (`yardstick.for_day`) |
| Markets | long Treasuries (TLT), high-yield bonds (HYG), the dollar (UUP), gold (GLD), oil (USO), all as funds |
| Print | at most five minutes before the bell, never after it |
| Payouts | `payout_guard`; a fund on a payout day has no figure and is named; such a day is left out of its twenty and named |
| A date that is not held | the fund has no figure on any day the payout could fall on: the dollar fund, December 10 to 31 |
| Fewest | three other markets, or no answer |
| Always printed | what is not collected, and "This says nothing about tomorrow." |

**No word for the answer.** Whether a move stayed in stocks depends on the limit one picks for the others: in a
study of the same year, between 4 and 13 large days had no other market beyond it, by limit and yardstick. So no limit is applied to the others, none is counted,
and the two furthest from their own usual day are named with both figures, whether that is 4.2 times or 0.4 times.

**"Largest" only of those with a figure.** The market that moved most may be the one without a figure: on December 10
the dollar fund had moved 4.2 times, and its payout date was not held. So the sentence counts the markets it compares
and names each missing one: "Largest of four by that measure: high-yield fund −0.50% (2.4 times); unknown: dollar
(payout date)." Then only one is named, because the page takes 150 characters. If the reasons do not fit there, the
names stay in the sentence and the reasons stand in the line under it.

**Where 1.5 comes from.** It was chosen looking back at 273 sessions, November 18 2025 to December 18 2026: 44 were
large (59 at 1.25, 19 at 2.0), and 11 of 56 since October 1. It was not tested on later days. After a violent week the
usual day is itself larger, so falls of almost 2% on November 16 and 19 stayed under the limit. Silence does not mean
that stocks were quiet, and no page may say so.

**The examples are hindsight.** They were made with payout dates entered on December 22 2026. With the dates held at
the time, the rule would have been silent on all 11 of those days, because SPY's own dates were not held.

**The forward trial.** `docs/RULE-WITH-STOCKS-2026-12.json` states the rule as of December 23 2026, before that day's
close. The Brief's own closing runs from then on are read by `tools/with_stocks_trial.py`: if the thirteenth large day
comes within the first 60 sessions with a figure, more than one in five, the rule is dropped. The trial is private and
puts nothing on a page. The statement holds the hashes of the code it was written with. Since then, when the lanes were
joined, `payout_guard.py`, `own_prints.py` and `yardstick.py` and the trial's tool changed, and no definition, limit,
wording or mark: every answer on the 313 kept runs is the same (`payout_coverage` now says which dates are held, and an
answer names the feed its closes come from, which the statement asks to be noted beside the result).

**Why only the close.** In 28 days of hourly records the morning's answer matched the close on 2 of 7 large days.

**What it cannot say.** A fund's price is not a yield, a credit spread or an exchange rate. High-yield bonds as a fund
follow Treasuries as much as credit. Nothing is said about which market moved first, or why.

## Interface

`of(packet, extra=None, as_of=None)` returns the measures or `dict(silent, why)`; `extra` is the answer of
`beneath._held_rows`. `record(found)` returns `subject.v1` (docs/amon-subjects.md): `qualified` on a large day, `none`
on an ordinary one, `unavailable` when it could not be measured. It is always at the bar `ordinary`.

## Before it can be wired

1. `beneath_prices` on, so that the four extra funds are asked for. With today's collection only gold has a figure and
   the module is silent.
2. `beneath.CLOSE_LOOKUPS` gains HYG and UUP. At the close a fund's last trade can come after the bell; the closing
   trade is then looked up, today only for the symbols listed there. Without it both funds are often missing (tested).
3. Its measures are taken where the extra prices are held (`beneath.resolve`), and kept with the run.
4. The dollar fund's payout date, from its issuer, in `config/beneath.json`. Until then the fund is unknown from
   December 10 to 31, and the sentence says so. In January its twenty days lie before December 10, and its row says that
   too. No date is guessed, and the window is not narrowed on the strength of one past payout.
5. A switch of its own, off, with a start date; and `beneath.rights`.
6. The forward trial, read to its end or stopped by the owner.
