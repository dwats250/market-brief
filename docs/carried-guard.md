# A carried headline whose own instruments have turned

Flag `carried_guard`, off and undated. Code: `src/market_brief/carried_guard.py`, `templates/_amon_carried_guard.html.j2`.

Refresh editions carry the 8:02 read unchanged. When an instrument that the stored analysis cites for its headline or
its take was on one side of its prior close then and is clearly on the other side now, the page says so directly above
the headline, with both prints linked to their evidence rows and SPY's beside them. The headline is muted, and the take's label carries its
hour. The analyst's words are never changed, and the notice names no cause and gives no verdict.

## The rule, `carried-guard.v1`

1. The instruments are the current-print rows in the record's `banner.evidence_ids` and `take.evidence_ids`. Prose is
   not read.
2. When it was written, the print was at least 0.10 percentage points from the prior close.
3. Now the same row (same unit, baseline, source and metric) is on the other side of the prior close by at least one
   third of that instrument's typical daily move: the median absolute daily change over the last 60 sessions.

## How the sizes were chosen

By replaying the 249 recorded editions, on 38 sessions from November 3 to December 30, 2026, that carry a read. For
102 editions of early November the carried record was linked by its run id, because its content hash no longer matches.
The first print's limit is held
at 0.10 points in this table.

| Share of a typical day | Editions | Sessions |
|---|---|---|
| one quarter | 62 | 15 |
| **one third** | **56** | **13** |
| two fifths | 53 | 12 |
| one half | 48 | 11 |

With the share held at one third, a first-print limit of 0, 0.05, 0.10 and 0.15 points gives 61, 56, 56 and 39
editions. The rule is sensitive to a limit above 0.10: many morning prints are that small.

There is no step in the counts that would pick a value by itself. One half misses the noon edition of December 30,
where QQQ stood at −0.50% against a typical day of 1.19%, under a headline saying the Nasdaq was lifted. One third was
chosen with that day known, so the replay is a description and not an independent test.

With the rule as shipped the notice appears on 56 of 249 carried editions, on 13 of 38 sessions: November 5, 10, 12,
17, 19 and 27; December 9, 11, 14, 15, 16, 18 and 30. It is weakest on November 12 (one edition, SPY from −0.44% to
+0.18%) and December 16 (XLB, one sector of a headline about most sectors). It never appeared on the 7:32 editions that
carry the premarket read.

## What it does not catch

A claim that fades without crossing the prior close, a claim about relative strength (one fund against another), and a
claim whose evidence is not a current print. Those stay with the Latest prints figure and What changed since then.

## SPY beside it, and the publisher's own line

When the notice speaks and SPY is not among the instruments it names, it also gives SPY's print the read saw and this
page's own, as "The broad market (SPY)" and never as something the headline cites. The read's print must have been live
and this page's must be live or delayed and observed later; otherwise the notice says only what it has. SPY alone never
makes the notice speak: the rule above is unchanged, and so are the counts.

The notice names the hour of the read and the minute of the latest print once. A print more than five minutes from them
gives its own clock, and "delayed" is said of all prints or of the ones that are.

`experiments/amon-hen/read_since.py` adds a SPY line under the kicker. When this notice already gives both SPY prints
the step leaves its line out and records why. When the notice is silent, or has no SPY, the line stands as before.
