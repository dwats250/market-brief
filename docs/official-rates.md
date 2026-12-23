# Official rates: four page-only additions

Four switches in `config/experiments.json`, all off. Each has a section with the first session it applies to
(`from_session`, and optionally `through_session`); a switch without a valid date stays off, and no earlier session's
page changes. None of them touches the evidence, the analyst's context, the request, the schema or a stored record.
One of the first three that fails is left out of the page, with a line in the log; it never costs the page.
Code: `official_rates.py`, `official_background.py`. Tests: `tests/test_official_rates.py`.

| Switch | What the reader sees |
|---|---|
| `target_range_line` | A change of the Fed's target range, when both sides of the step lie inside the dates the funding text describes: the two ranges, the two days, and what EFFR, the 2-year and their gap did from the one day to the other |
| `nyfed_notice` | The notice the New York Fed's terms ask for, under the list of sources, on a page that shows SOFR or EFFR |
| `absent_credit_liquidity` | "issuer credit spreads" and "market liquidity" at the end of the standing not-collected list |
| `official_background` | Four dated rows at the end of "Overnight funding" (reading-desk page only): reserve rate, cleared repo, tri-party repo, stress index |

## The New York Fed notice

`https://www.newyorkfed.org/privacy/termsofuse`, read 2026-12-22 21:04 UTC (SHA-256 `339d9328…`):

> If you use or distribute reference rate data or related information posted to the website, you must include the
> following notice and disclaimer with your presentation of that data or information: "The [NAME OF DATA or CONTENT]* is
> subject to the Terms of Use posted at newyorkfed.org. The New York Fed is not responsible for publication of the [DATA
> NAME] by [NAME OF PUBLISHER], does not [sanction] or [endorse] any particular republication, and has no liability for
> your use."

The page uses that form, filled in. The terms can change; read them again before switching the notice on.

## The background record

Flag on, a live run that made a page, with an analysis or without (data-only), ends by asking three fixed addresses and
writes `official_background.json` beside its other files. This is the last thing the run does: the page is written and
the run's record is on disk. It is bounded (6 seconds a request, 15 for all three), never raises, and a failure is
recorded as `UNAVAILABLE` with its reason. It is not free: the page goes out after the program ends, so it can be up to
15 seconds later. The reading desk
reads the record from the run's own archive, checks the run id and target time, and draws what it can. An item that is
absent, older than seven days or inconsistent with the page is named as not available; nothing older is substituted.

| Item | Address (`collect.py`) | Published | Standing |
|---|---|---|---|
| Reserve rate (IORB) | `IORB`, the Federal Reserve Board's `PRATES.json` | each business day 4:30 p.m. New York, for the next business day | **Not a documented interface**: it is the file the Board's own page reads. On 2026-12-22 its rate and effective date equalled the documented download (`releases/prates/data/FRB_PRATES_xml.zip`, series `RESBM_N.D`). If its form changes the row disappears |
| Repo, cleared (DVP) and tri-party, overnight and open | `OFR_REPO`, the Office of Financial Research's documented, keyless interface (`/v1/series/multifull`) | business days 3 p.m. New York; cleared one business day late, tri-party two | "We have provided this open interface for public use." Preliminary; days can be blank for confidentiality. OFR says the rates do not compare directly with SOFR |
| Financial Stress Index | `OFR_FSI`, the CSV linked from the index's page | after each US trading day, two business days late | OFR's own index of 33 market series; past values can be revised. Credit requested |

The Board's site states its content is in the public domain unless marked otherwise and asks to be cited. The OFR claims
no copyright in its own material and asks for credit. Both are linked under the rows.

A reader accepts the published form and nothing else: exact fields, the named units, dates in order and not in the
future, plausible bounds, and for the stress index parts that sum to the whole.

Fixtures, all read 2026-12-22 between 21:04 and 21:16 UTC: `tests/fixtures/official-iorb.2026-12-22.json` and
`official-ofr-repo.2026-12-22.json` (SHA-256 `f3903c80…`) are the answers as received; `official-ofr-fsi.2026-12-22.csv`
is the header and the last twelve rows of the 6,827-row file.

## What stays absent

No issuer credit spread and no measure of market liquidity is collected. The stress index's credit part mixes bond
spreads from several regions and is not a substitute; the rows say so.
