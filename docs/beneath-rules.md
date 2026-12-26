# When something beneath or beside the index earns space: rules `beneath.v1`
Fixed Dec 22 2026, 14:27:02 MST, before any figure of the second half was run through them.

**What I had seen.** The opening records of Oct 7 to Nov 13 (24 sessions, with their midday and closing records), and the closing and 10:00 error of the weight file over all dates.
**Not clean:** the lane's reading list already told me whole-period counts for *other* thresholds (a RSP gap of 0.5 points fires on 24 of 49; TLT moves of 0.4% were right on 19 of 20; Dec 22, 18, 17 and 7 are known interesting days), and I had read another lane's selector with its limits (gap 0.75, size 2, link 0.5). So the second half is a fair test of these exact rules, not a blind one.

## Clock and scale
- Judged once a session, at the opening analysis (10:00 New York). Later editions only follow a record; they never start one.
- **Size** = today's move divided by the standard deviation of that instrument's last 20 completed daily moves (known payout days left out). Half an hour is compared with full days on purpose: it makes every limit hard to reach.
- An instrument is silent when its print is missing or older than 20 minutes, its previous close is not the last session's, it holds fewer than 20 completed moves, or a payout is due, possible or simply not known for that day.

## The rules
| Key | Fires when | Why it may take space |
|---|---|---|
| `P1` participation against the index | SPY moved 0.25% or more; the equal-weight fund RSP is at zero or on the other side; the gap between them is at least 1 typical daily gap (own 20 sessions) | contradicts the index figure printed at the top |
| `P2` a quiet index over a broad move | SPY moved less than 0.25%; RSP moved 0.50% or more; the gap is at least 1 typical daily gap | the printed index figure hides it |
| `M` a large company the page does not print | Broadcom, AMD, Micron or Tesla: size 3 or more **and** an estimated pull on SPY of 0.10 points or more | extreme on its own history, and absent from the page |
| `B1` long Treasuries, unusual | TLT size 2 or more | extreme on its own history |
| `B2` long Treasuries against the printed curve | the page's official 30-year change is 3 bp or more; TLT moved 0.40% or more **and** size 1 or more, in the direction that would undo it | limits the printed curve, which is the previous day's |
| `O` oil, unusual | USO size 2 or more | extreme, and no crude figure is on the page |

- Theory for the limits: one typical day in half an hour is a lot for a gap, and P also needs a disagreement in direction; two for a single market; three for a single company, because four are watched and companies report news one at a time.
- **A check on P:** where the Lab's count of about 500 stocks exists, P1 is withheld if the median stock moved 0.10% or more the *same* way as SPY, P2 if the median moved 0.10% or more against RSP.
- **Contribution never fires by itself.** "A few companies made most of the move" is the ordinary state (62% of sessions in the earlier study). It explains a P or M record, marked as an estimate.
- **Gold does not fire** (its unusual days are already printed and named by the analysis). **HYG, LQD, IEF, UUP, IWM do not fire:** no 10:00 history is held for the first four, so nothing could be replayed; IWM repeats RSP. They are measured rows only.
- Words never used: spreading, contagion, risk-off, rotation, because, yield (for a fund).

## One record or two
1. P and M are one subject, always.
2. B joins P when TLT moved the same way as RSP (both on one side, the index not with them). Otherwise they are two.
3. If a first-rank scheduled release (consumer prices, jobs, a Fed statement) came out since the previous close, everything that fired is one record that names the release as the same morning, never as the cause.
4. Otherwise two findings are one only if their daily moves had a correlation of 0.5 or more (either sign, matching today's directions) over the last 60 sessions.
5. Everything else stays separate. Order: P, M, B, O. Choosing how many are shown is the page's rule, not this one.

## How the replay is judged (fixed now)
- **Held at the close (16:05 record):** P1, SPY and RSP still on opposite sides or one of them flat (within 0.05); P2, RSP on the same side with a gap of the same sign and 1 typical gap or more; M and O, same direction and size 2 or more; B, TLT same direction and the official 30-year change of that day agreeing (or zero).
- **Would have misled:** the part said to go its own way ended on the other side by more than 0.10%: P1, RSP ended in SPY's opening direction; P2, RSP reversed; M, O, B, the instrument reversed; B also when the official 30-year yield moved 2 bp or more the other way.
- **Budget:** all rules together on at most about a third of sessions. A rule that breaks the budget, or misleads as often as it holds, is reported and left out, not re-tuned.

## First half, for the record
8 of 24 sessions: P1 Oct 15, 19, 22, 29, Nov 6; P2 Oct 20; M Nov 5; B1 Oct 15; B2 Oct 20; O Nov 2.

## Addendum, Dec 22, 14:27:23 MST, still before the replay
Another lane's page specification appeared and asks each record for a bar, `ordinary` or `higher`. This does not change what fires. P1 and P2 are ordinary, higher at 2 typical gaps or more; M, B1 and O are higher (each is extreme on its own history); B2 is ordinary. A joined record takes its highest part.
Its own limits (gap 0.75 on the median stock, size 2, link 0.5) are not used here; both sets are compared in the report.

## Result, added after the replay (Dec 22, 14:36 MST; nothing above was changed)
The limits were run through the shipped code. One difference from the list above: P2 also fired on Oct 16, because the code leaves payout days out of a fund's history and the first exploration did not.

| rule | first half (24) | second half (25, run once) | at the close: held / faded / reversed |
|---|---|---|---|
| P1 | Oct 15, 19, 22, 29, Nov 6 | Nov 19, 24, Dec 4 | 6 / 2 / 0 |
| P2 | Oct 16, 20 | none | 1 / 0 / 1 |
| M | Nov 5 | Dec 7 | 2 / 0 / 0 |
| B1 | Oct 15 | none | 1 / 0 / 0 |
| B2 | Oct 20 | none | 1 / 0 / 0 |
| O | Nov 2 | Dec 11 | 2 / 0 / 0 |

- **P2 is left out** by the rule fixed above: it misled as often as it held. It fires nowhere; the code names it in `LEFT_OUT`.
- **What is left:** 8 of 24 sessions, then 5 of 25: 13 of 49 (27%), one record each. The first 24 are the sessions the limits were chosen on; the fair figure is 5 of 25.
- **The two that faded** (Oct 15, Nov 19): the index itself turned round. Each sentence was true at 10:00 and the average company kept its direction; a page that did not follow up would have left a wrong impression of the day. A later edition must draw `followed`.
- **What P1 misses:** the median stock went the other way from the index (0.25% and 0.10%) on 16 of the 49 mornings; P1 named 8 of them.
- **Too few to trust:** M, B1, B2 and O fired once or twice. Their counts say how rare they are, not how reliable.

## `beneath.v2`: repairs after an independent review (Dec 22, after 15:20 MST)
Everything above is `beneath.v1` as it stood. **No limit was changed.** Four conditions were tightened for faults the review stated. In the replayed sessions only one of them had occurred (the curve was a session behind on Nov 12, after a bond holiday), and nothing fired that day:

| what | the fault | now |
|---|---|---|
| `B2`, and the curve named in `B1` | a curve several sessions old was accepted, and named by its weekday alone | only the previous session's own curve counts |
| `M`, and every company in the estimate | a company's print could be 19 minutes from SPY's in one figure | the five minutes already asked of SPY and RSP |
| one record from two developments | the same mixed clocks, through the fund that joins | joined only when its print is within five minutes of SPY's (oil and long Treasuries: of each other) |
| a share split since the filing | hidden when the company had risen since; the old test was the weight between half and double | the filing's shares times that day's split-adjusted closes must give the filing's own weight, within 5% |

**The follow-up has a fourth state, `turned`:** the index itself is now on the other side of its opening reading by more than 0.10%, the distance already used for "reversed" above. It comes before the other three.

**The same 49 sessions through v2:** the same 13 records on the same mornings, with the same words and the same estimates. Only Oct 15 and Nov 19 read differently at the close: `turned` where v1 said `faded`, so P1 is now 6 held, 2 turned. This shows what the repairs do to known sessions; it is **not** a second test, and 5 of 25 stays the fair rate.

## `B2` is measured, never drawn (decided when the branches were put together, Dec 22)
The review would not draw it: one case, Oct 20, a move of ordinary size (1.1 typical), on the slot a stronger record needs. It is in `LEFT_OUT` beside P2: when its condition holds, the run's file says so under `withheld` and no page gets a record, alone or joined to another. No limit changed, so the version did not either. `B1` stands as it was: an unusual move of the fund, in a sentence that names yesterday's official curve when the move goes against it.

Of the 49 sessions, Oct 20 loses its record: 7 of 24, then 5 of 25, 12 of 49 (24%). The second half, and with it the fair rate, does not change.
