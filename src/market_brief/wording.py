"""The switched edits of the analyst's instructions, put together in one place (MI-CHRISTMAS-04; every switch is off).

Four switches edit `prompts/synthesis.md` in place, each with its own `PATCHES`: `synopsis`, `measurable_watches`,
`validator_wording` and `cause_discipline`. Each was written to fit the owner's ceiling for that prompt alone. Together
they touch the same sentences and are up to 300 bytes too long, so one module applies them:

- `compose` gives the prompt for a set of parts, or refuses the set (`ValueError`). Where two parts take out the same
  sentence it goes once; where two rewrite the same one (the paragraph on watches) the second has a form for the first;
- while a set is over `CEILING`, sentences the prompt says twice go, in the order of `ROOM`, until it fits. Every set of
  the parts of today then fits, so none is refused; a later edit that does not fit is refused by the tests, and at run
  time the prompt is sent as committed, with none of the parts: wording must never cost an edition;
- `asked` reads the switches, and the attempt record names the parts that were used (`RECORDS`), so that a request is
  rebuilt from its own record and never from today's switches.

`depth_fields` is not one of them: its addendum is a file of its own behind the prompt and was never under this ceiling.
"""

from . import causes, experiments, measurable, synopsis, validator_wording

CEILING = 11_000  # bytes of the system prompt (owner's ruling D2, 2026-09-27)
# Each part and its key in the attempt record. `untestable_clause` is the sentence of `validator_wording` that offers
# what the rule `untestable-relationship.v1` admits; it goes in only while that rule is listed.
RECORDS = {"synopsis": "synopsis_wording", "measurable_watches": "measurable_watches",
           "validator_wording": "validator_wording", "untestable_clause": "untestable_clause",
           "cause_discipline": "cause_discipline"}
PARTS = tuple(RECORDS)

# (old, new), applied in this order and only as far as needed. Each repeats what the prompt says elsewhere, in order:
# "no caveat clause"; ONE HOME; "write no unit"; "from the previous business day"; INTERPRETATION and "No ...
# recommendations" under TABLES; the ban on literal digits; "too thin to commit, leave it empty"; "once, in the banner
# `limitation`"; ONE HOME.
ROOM = (
    (" Coverage caveats never belong in it.", ""),
    (" Do not repeat the headline.", ""),
    (" (a placeholder carries the unit)", ""),
    ("; prints are current, the curve prior-day.", "."),
    ("It is interpretation, not a prediction and not\ntrade advice, and its words", "Its words"),
    ("; the renderer shows the date.", "."),
    ("; never fill it just to have one.", "."),
    (" Do not repeat it in paragraphs,\nuncertainty fields, or watches.", ""),
    (" Keep continuity records to short assessments that do not repeat the\nsummary.", ""),
)
# Sentences more than one part takes out.
SHARED = frozenset(old for old, new in synopsis.PATCHES if not new)


def patches(part, parts):
    """The edits of one part, in the form it has beside the other `parts`."""
    if part == "validator_wording":
        return validator_wording.beside_measurable() if "measurable_watches" in parts else validator_wording.PATCHES
    return {"synopsis": synopsis.PATCHES, "measurable_watches": measurable.PATCHES,
            "untestable_clause": (validator_wording.UNTESTABLE,), "cause_discipline": causes.PATCHES}[part]


def compose(base, parts):
    """The system prompt `base` with `parts` applied; `base` itself for none. A set that cannot be made is refused."""
    parts = frozenset(parts)
    if not parts:
        return base
    if unknown := parts - set(PARTS):
        raise ValueError(f"unknown prompt wording: {', '.join(sorted(unknown))}")
    if "untestable_clause" in parts and "validator_wording" not in parts:
        raise ValueError("untestable_clause belongs to validator_wording")
    text = base
    for part in PARTS:
        for old, new in patches(part, parts) if part in parts else ():
            if old in SHARED and base.count(old) == 1 and old not in text:
                continue  # another part took it out
            if text.count(old) != 1:
                raise ValueError(f"{part} prompt patch does not apply exactly once: {old[:40]!r}")
            text = text.replace(old, new)
    for old, new in ROOM:
        if len(text.encode()) <= CEILING:
            break
        if text.count(old) == 1:
            text = text.replace(old, new)
    if len(text.encode()) > CEILING:
        raise ValueError(f"{' with '.join(sorted(parts))} does not fit the {CEILING:,} bytes of the system prompt")
    return text


def asked(rules):
    """The parts switched on now; `rules` are the listed rule names (`synthesize.enabled_repairs`)."""
    parts = {name for name in ("measurable_watches", "validator_wording", "cause_discipline")
             if experiments.analysis_enabled(name)}
    if experiments.enabled("synopsis"):
        parts.add("synopsis")
    if "validator_wording" in parts and "untestable-relationship.v1" in rules:
        parts.add("untestable_clause")
    return frozenset(parts)


def switched(base, parts):
    """`(prompt, parts used)` for a new request: a set that is refused leaves the prompt as committed."""
    try:
        return compose(base, parts), frozenset(parts)
    except ValueError as exc:
        print(f"Prompt wording refused, none of the switched wording is used: {exc}", flush=True)
        return base, frozenset()


def record(parts):
    """What an attempt record says of the wording: nothing at all without any."""
    return {RECORDS[part]: True for part in PARTS if part in parts}


def recorded(attempt):
    """The parts an attempt's request was built with, from its own record; an absent key means without."""
    parts = set()
    for part, key in RECORDS.items():
        said = attempt.get(key, False)
        if said is not True and said is not False:
            raise ValueError(f"the attempt records an unknown {key} setting ({said!r}); it cannot be rebuilt")
        if said:
            parts.add(part)
    return frozenset(parts)
