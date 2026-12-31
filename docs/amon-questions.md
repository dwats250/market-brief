# Followed questions and the pages of questions

`src/market_brief/developments.py`. Nothing here runs by itself: whoever keeps the session record asks for readings and
pages. No file of a rule or a question is shipped with this code, so nothing is counted and no page is drawn.

## `development-rule/1`

A committed file, named by its hash (`rule_hash`: what it says, not its spaces) in every line it makes.

| Field | Meaning |
| --- | --- |
| `key`, `slug`, `title` | its name in the record, of its page, and in every sentence |
| `fund`, `against`, `window` | what is read: one fund's change over 20 sessions minus the other's, in points, price alone; `window` is 20 |
| `side`, `limit` | where the fund stood when it was asked (`behind` or `ahead`), and how far on the other side a session counts |
| `in_a_row`, `at_most` | so many sessions in a row: changed. So many sessions without that: not changed |
| `from_session` | the first session that is read |

`reading(rule, facts, earlier)` gives one `development` line for the session it speaks of (`of`), or None, and
`file_of(line, days)` the session whose file it belongs in: `of`, when an edition has opened that session, else the
session of the edition that knows it. No file begins with a reading. The closes of a session are complete the next morning, so the first edition of the next session tells it. After mornings
that never came, ask again with each line added, until None; five sessions back can be told. Put the line in after the
lines of that edition, so that a session nobody closed is closed first.

- Read to one decimal, as printed. The change comes before the end when both fall on one day.
- A reading beyond the limit that a payout may have made is shown, neither counts nor resets, and says so. One that
  stays beyond the limit with the payout counted is counted.
- A session without closes ends the row: whether it stood in it is not known. It is named.
- A person's answer (a note with `as: outcome` about the question) closes a followed question too: its page takes no
  further reading and the week lists it no longer. Whoever keeps the files stops asking.
- An edited rule stops the count, once and for good, and the line says so. A new count is a new `key`.

## `question/1`

`key`, `slug`, `title`, `dek`, `asked` (a session), `due` (or `rule`, the key of a followed question's rule), `raised_by`
(the edition, or null), `counts` and `window` (the small words under both dates, or null), `sections`
(`[{heading, text: [..]}]`), `test` (`[{name, text}]`), `library` (`[{slug, text}]`). No price may stand in it.

`opening(question, facts)` gives the `question` line of the edition that raised it, for the day's "Still open".
`question(question, lines, served, rule)` gives the page in the fields of `amon_day.draft`. Hand it the lines about this
question only: its readings, its `question` line, and notes. A note with `as: outcome` is a person's answer. The page is
closed by the first line that ends it; what comes later stands below. Of the readings only those are lines on the page
that begin a row, break it, are not counted, or end it; the drawing has them all, and the count says the newest one only
when it is no line of its own.

On the page of a day a reading and a note stand below its seal. A reading of a day on which no edition came stands on
the page of the next session that had one, and begins with "After the close of" and that day.

## Before a rule gets its first day

- **Look at the payouts in its window.** Every reading looks back over 20 sessions. While a session in that window may
  hold a payout of the other fund that nobody has confirmed, each reading beyond the limit is "not counted": the row
  can neither grow nor break by it. A count that begins then is hollow for weeks. Let `from_session` be a day from
  which the payouts of the whole window are known, or can be known by the next morning. The dates that funds pay
  together, around the end of a quarter, are the usual case.
- **Look whether the closes of both funds are held.** `session_facts.FOLLOWED` names the funds that a rule may ask for,
  not those whose closes our runs keep. A rule on a fund without closes gives no reading at any time, and nothing says
  so. Try it on the facts of a few kept editions first.
