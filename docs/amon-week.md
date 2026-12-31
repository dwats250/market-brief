# The page of a week

`src/market_brief/amon_week.py` draws `weeks/<its last session>/index.html` from the session record alone. Nothing asks for
it yet, and a page goes out only after a person has read it: that gate belongs to the publisher, not to this module.

- `ready(days, friday)`: the week's last session is closed, by its closing edition or by the next session's first one.
- `draft(days, friday, served)`: the page in the fields of `amon_day.draft`, closed from the start. `days` is
  `{session: lines}`; hand over earlier days too, or their open questions are not seen. ValueError before `ready`.

What the record held when that session was closed is in the frame, by the hour a line became known and by the hour it was
published (`out_at`). Later answers and notes stand below, with their day, and change no count.

The counts are of the tests our reads set, by the state that the record keeps of each answer (`outcomes.answer`), never by
its words: met, true when written and at the end, not met, met in part or with hours unchecked, not decided. The second
and the fourth stand only when there is one. "Not true at the close" of a test about any moment of the day is of the
fourth: the hours before were not checked. The drawing chains the changes at the closing editions: delayed prices, payouts
not counted. Without one of them there is neither a figure for the week nor a drawing, and the page says which day is
missing.

Left out, since no rule can say it: a headline of the week, which morning headlines lasted, the calendar of next week.
