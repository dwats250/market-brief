"""The analyst's instructions say what the validator asks (analysis flag `validator_wording`, off; MI-CHRISTMAS-04).

Nine paid analyses were refused between 2026-11-03 and 2026-12-22, most of them on a point the instructions left
unsaid, said elsewhere, or said differently from the validator. While the flag is on, `PATCHES` edit those places in
`prompts/synthesis.md`; what makes room is said twice there or describes the light edition, which no checkpoint uses.
No rule of the validator changes. The effect on the analyst is unmeasured until a paid evaluation is run.
"""

# (old, new), applied by `wording`; each `old` must occur exactly once.
PATCHES = (
    # 2026-12-10: a quoted row left out of the list. An attention item has no list, so nothing it quotes can be checked.
    ("To quote a numeric fact write {{evidence-id}} and\ninclude that ID in the same record's evidence_ids; the",
     "To quote a numeric fact write {{evidence-id}} and\n"
     "list that same ID in the record's evidence_ids; an attention `why` quotes none. The"),
    ("usually two IDs, at most\nfour; narrow", "usually two IDs, at most\nfour, quoted ones included; narrow"),
    # A supplied topic (US 2s30s) whose name the number check refuses.
    ("2s10s, 5s30s, 5-session", "2s10s, 5s30s (not 2s30s), 5-session"),
    # 2026-11-09: an id with its parts in another order.
    ("the supplied catalog; never cite a source ID as evidence.",
     "the supplied catalog, copied exactly; never cite a source ID."),
    # 2026-11-25: a trigger chosen by its row's name.
    ("with its exact trigger `id` and",
     "with its trigger's own `id`\n(`attention-SLV-spread`, not the row's `SLV-spread20`) and"),
    # 2026-11-25 (10:02) and 2026-12-21: the size rule was stated far from the watches it refuses.
    ("Criteria must be observable by the horizon:",
     "A watch cites the rows its tests\nname, at least one not SMALL; a 50DMA test, its `sma50` row.\n"
     "Criteria must be observable by the horizon:"),
    # A new relationship may not cite an earlier session's row; the sentence admitted it.
    ("Cite them only in `changes`, `relationships`, and\n",
     "Cite them only in `changes`, carried `relationships`, and\n"),
    ("`character`, and new watches cite current IDs only.",
     "`character`, new relationships and new watches cite current IDs only."),
    # 2026-11-30, 2026-12-15, 2026-12-22: what a verdict may cite was said only beside the data.
    ("repeated data is not a survived test. Reversed watches retire.",
     "repeated data is not a survived test. With `horizon_refs`, a verdict cites\n"
     "  at least one and otherwise only `comparator_refs` or `session_rows`;\n"
     "  an assessable watch without them needs a current ID."),
    # Room: said twice, or about an edition that does not exist.
    (" Never invent or rename identifiers.", ""),
    (" Never present\nsample data as live.", ""),
    (" A light edition (`selection.mode` = changed) receives\nanchors, changed facts, leadership extremes, and carried "
     "dependencies;\n`selection` names what was omitted, and omitted facts cannot be cited.",
     " Facts that\n`selection` names as omitted cannot be cited."),
    ("The input may carry `prior_state` and `comparisons`. Prior state is", "`prior_state` is"),
    ("earlier analysis (relationships, watches with their criteria, a\nclosing read): hypotheses",
     "earlier analysis: hypotheses"),
    (" At most three watches carry, new first.", ""),
    ("; an empty list selects none.", "."),
    ("stays empty; the renderer shows availability.", "stays empty."),
)
# Only while the rule that admits it is listed: the analyst is never told to write what the validator refuses.
UNTESTABLE = ("Name instruments as they\n  appear in the catalog.",
              "Name instruments as they\n  appear in the catalog; a carried one without rows stays `unresolved`.")


def beside_measurable():
    """`PATCHES` where the paragraph on watches is `measurable`'s, which has already said how many watches there are and
    which rows they cite: what is left to add is the size rule."""
    rows = "Cite each symbol's `-intraday` row, else its daily row"
    return tuple((f"{rows}.", f"{rows},\nat least one not SMALL; a 50DMA test, its `sma50` row.")
                 if old.startswith("Criteria must be") else (old, new)
                 for old, new in PATCHES if not old.startswith(" At most three watches"))
