"""The opening synopsis and 'What changed our read?' (flag `synopsis`), built from output the analyst already writes.

The first WP2-B design added two optional schema blocks and 1.3 KB of prompt. That cannot fit the owner's D2 system
prompt ceiling (11,000 B, with 6 B to spare) or Anthropic's measured structured-output compile envelope (5,295 B
accepted, 5,497 B rejected; the wire schema was 5,197 B), and it asked the model for sentences nobody had asked for.
This design asks for nothing new:

- the synopsis is the analyst's own `character` sentence (how the tape is trading) followed by its own `take` (the
  stance and what would break it), printed together under the headline and held to 45 words;
- 'What changed our read?' is the carried questions the analyst already judged in `watch_updates` (plus the computed
  pending and unresolved states), in the watch's own words, with the verdict's own label;
- the per-section interpretation is the section paragraphs the page already prints beside Macro & rates and Equity
  structure.

So the contract (schema) is identical with the flag on or off, the response is one paid call, and the prompt changes
only by in-place edits to wording that already exists, applied while the flag is on (`PATCHES`), which together are
shorter than what they replace. Grounding is not relaxed: every sentence keeps the existing validator (a cited id
exists, a quoted number resolves, trade and current-language rules) and, on top, the deterministic semantic check
(`semantic.py`: direction, comparison, superlative, scope, absence words against the cited rows) runs on each
synopsis sentence at render time. A sentence that fails is left out of the synopsis and recorded on the page; the
analysis, the headline, the read and the take stay exactly as the baseline prints them.
"""

from . import experiments, semantic

WORD_LIMIT = 45

# (old, new) edits to prompts/synthesis.md, applied only while the flag is on. Each `old` must occur exactly once.
PATCHES = (
    # ONE HOME: say what the page does with `character` and the take.
    ("ONE HOME. Each idea once: the headline names the condition, `character` the\n"
     "latest tape, the summary the why, the take the stance and its breaker, one\n"
     "watch its test.",
     "ONE HOME. Each idea once: the headline names the condition, `character` the\n"
     "latest tape, the summary the why, the take the stance and its breaker, one\n"
     "watch its test. `character` and the take print together as the opening\n"
     "synopsis, under 45 words: write each as one sentence that stands alone."),
    # Said twice already (RECORDS and the schema's own maximum).
    ("- `watches`: new watches for questions not already carried; keep the total small.\n", ""),
    # Said in COVERAGE CAVEAT.
    ("Empty uncertainty and alternative strings are correct without a specific new\npoint. ", ""),
    # Said in BUDGET ("zero is a valid answer for every optional array").
    ("On a cold start these arrays stay empty except new relationships and watches.\n", ""),
)


def instructions(base):
    """The system prompt: `base` unchanged with the flag off, else with `PATCHES` applied."""
    if not experiments.enabled("synopsis"):
        return base
    for old, new in PATCHES:
        if base.count(old) != 1:
            raise ValueError(f"synopsis prompt patch does not apply exactly once: {old[:40]!r}")
        base = base.replace(old, new)
    return base


def sentences(text):
    return [part for part in semantic.SENTENCE_END.split(semantic.TOKEN.sub("", text).strip()) if part]


def problems(record, values):
    """What the semantic check finds in one record (`character` or `take`): its single claim sentence against the
    rows it cites. Empty when it holds."""
    plain = semantic.TOKEN.sub("", record.get("text") or "").strip()
    return semantic.claim_violations(plain, record.get("evidence_ids") or [], values)
