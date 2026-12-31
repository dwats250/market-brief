# One link from the rates panel to the Library (`library_link`, off)

On the native page, under the date line of "Macro & rates", at most one line: "In the Reference Library:" and the title of the
entry that explains what the figures show. Four rules, in this order; the first that holds gives the link, and when
none holds there is none. They read official rows only, never a word of the analysis, and only rows of the weekday a
reader expects. The titles explain; none names a cause.

| Rule | Holds when | Entry |
|---|---|---|
| `policy` | The Fed raised its target range at one of the last two EFFR entries. A cut shows nothing: the entry explains a raise. | Overnight money, "since then" |
| `funding` | SOFR is 8 bp or more above EFFR. | Overnight money, SOFR and the rate on reserves |
| `parts` | The ten-year real yield and inflation compensation moved in opposite directions, each by 10 bp or more over 20 sessions, or by 3 bp or more in a day. | Real yields and breakevens, "opposite" |
| `curve` | The page's own curve rule is a twist, a steepening or a flattening (`twist`, `steepness`), on a current curve. | The yield curve, "four shapes" |

The limits were chosen looking back at the 35 sessions from November 3 to December 22, 2026 (313 editions), so that no link
stands on more than half of them:

| Rule | Holds | Shown |
|---|---|---|
| `policy` | 2 | 2 |
| `funding` | 4 | 4 |
| `parts` | 10 | 8 |
| `curve` | 11 | 8 |

No link on 13. A session's editions all showed the same one. The run archives held a 20-session change only from
November 23. Worked out later from Treasury's published days, the 20-session part of `parts` holds on 15 of the 31
sessions that have 20 sessions before them; at 5 bp it would hold on 18. That is close to half: count again after a quarter.

## Turning it on

`flags.library_link: true` and `library_link.from_session`, both in `config/experiments.json`. The first session must be after the
day on which the site carries the second editions of "Overnight money" and "Real yields and breakevens": two of the four
anchors exist only there. No request, evidence, analysis or stored record changes. A fault leaves the link out and
is logged. To stop it, set the flag to false, or `through_session` to keep the pages that had it.
