# One additional subject on the Brief

Drawn on the reading desk only with the flag `subject_blocks` and its `from_session`, both off; the analyst's request never
changes. `amon_replay` puts the pieces together. `amon_subjects.py` holds the
record and the selector, `amon_subject_figures.py` the drawings, `amon_subject_detail.py` the page behind a subject;
`_amon_subjects.html.j2`, `_amon_detail.html.j2` and `_amon_brief_subjects.css` draw them.

**Who decides.** A direction measures, applies its own accepted rule, and hands over a record that names that rule. The
selector never qualifies anything. It refuses a record that is not fit to print, groups what belongs together, orders,
and limits. One block is the ordinary budget, not a ceiling: records at the bar `higher` that nothing ties together are
all drawn, with a line above the take that names them. No record means no block and no sentence saying so.

## `subject.v1`

| Field | Meaning |
| --- | --- |
| `key`, `rule` | the direction, and the accepted rule that qualified it |
| `status` | `qualified`, `line` (a line in "Standing out"), `none`, `unavailable` |
| `bar` | `ordinary` or `higher` |
| `as_of`, `kind`, `baseline` | its clock, not before its figures'; `intraday`, `daily_official` or `release`; what it is measured from: "previous close", or an earlier day such as "2026-12-09 close" |
| `source.rights` | must be `cleared` |
| `links` | `instrument`, `sign` (-1, 0, 1), `contains` (a list of keys), `release_id`: used only to group |
| `title`, `sentence`, `limit` | at most 45, 150 and 120 characters; longer is refused, never cut |
| `figure`, `second_figure` | `signed_rows`, `split`, `strip`, `steps` or `order`; measured rows only |
| `estimate` | our estimate, apart from the chart, with a note on how it was made |
| `detail`, `library` | `slug`, `exists`; a link is drawn only to a page that exists |
| `followed` | on a later page: `state`, `sentence`, `rows`; drawn as one line, never as a block |

Every row carries `at`, `horizon` (`today`, `since_read`, `sessions` with `n`, `average_50`, `dated` with `on`), `basis`
(`measured` or `estimated`) and `unit` (`%`, `points`, `bp`). One figure holds one horizon and one unit.
A row the page may print too also carries `symbol`: without one, or a label of `beneath.NAMES`, it cannot be compared
with the page's own print.

**Refused:** a clock after the edition's; a figure under "today" from another day; rights not cleared; links that cannot
be read; a price or an index level in a field, a row or a text, whole numbers included; an estimate in the chart; no text
alternative, or one that leaves out a drawn value; a percentage in the title or sentence that no row holds; words that
judge a market move, in any text that could be printed; anything that cannot be drawn. A bad record costs itself only. The
reasons go to `why`, for the private record of the edition, never to a page.

The checks on words are patterns. They do not read: a price written without a word of level or a ticker, a level between
1900 and 2099 (it looks like a year), or a wrong count of points passes them.

## Two figures for one instrument

The page prints its own figure for an instrument; a record may have been read a minute earlier. `fit` settles it:

| The page's print | What is drawn |
| --- | --- |
| the same to two decimals, or none | the record as it is |
| same side of zero, and close | the direction writes its own sentence again from the page's print (`WRITERS`), and the row takes that figure and clock |
| same side of zero, but further away, or no direction can write it again | the record whole, on its own clock, with a line that names the page's figure and both minutes |
| the other side of zero | nothing: refused, as a block and as a line |

This is no second test of the direction's rule: a subject that qualified stays, unless the page contradicts it. A later
page's follow-up is compared in the same way; `opened` adds the figure its session's opening edition printed.

## What the headline already names

A subject whose word stands in the edition's headline (`NAMED`: energy, oil, bonds, gold, release, overnight rate) takes no
block by itself and becomes a line. This holds at the bar `higher` too. It is a match of words, not of meaning: "Payrolls
beat while metals idle" takes gold's block away although the headline says nothing of gold's move. `why` records it.

## Limits, and where they come from

All were chosen looking back at October to December 2026, with the pages in view. None has been tested on later days.

| Limit | Value |
| --- | --- |
| The page's own index print in place of the record's | at most 5 minutes and 0.15 points apart |
| A change, not a level | −100 to 500%, 100 points, 1,000 bp |
| Other instruments | 0.15 points, or a tenth of the move if that is more |
| "Usually move together" | `beneath.LINKED`, over the 60 sessions before, and today's signs must agree with it |
| Order on an ordinary day | release, overnight rate, beneath, energy, oil, bonds, gold; any other direction after these |
| Mornings before a page may compare | 40, all earlier than the session |

Grouping is not a cause. A connected block says why it is one story, shows the moments in order, and says that order is
not cause.

## `subject-detail.v1`

Sections in one fixed order: `measures`, `story`, `pull`, `width`, `compare`, `explain`, `limits`. Each says
whether it is measured or our estimate; an estimate says how far to trust it. A comparison draws every morning and says
that its limits look back. An explanation names its author and what would weaken it; no code writes one. A sentence
that gives a figure for the close refuses the page. `validate` returns the reasons and `render` returns no page when there
is one; the block then stands without its link. A direction hands the page over inside its subject, as `detail.page`.

**The page grows.** `render` draws it once, with its edition. What came later is one line of the session record, drawn by
`addition` and put into the part `added` of the published bytes, before the limits; it says when it became known, and with
its day when that is a later one. The frame holds the style, the heading "Added later" and "Nothing above was changed" from
the start, both unseen until a line stands there. Only the links at the end may be filled anew. The links to other days
stay empty: their one checked form is written for a day's own address.
