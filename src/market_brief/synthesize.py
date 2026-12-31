"""One Claude CLI route and bounded, mechanically grounded narrative validation."""

import http.client
import json
import os
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timezone
from itertools import combinations
from time import sleep
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from jsonschema import Draft202012Validator

from . import experiments, language, verdict_check, wording
from .context import CONTEXT_PROJECTIONS, analyst_context, edition_profile, project_context, supplied_ids
from .continuity import (
    ASSESSMENTS,
    CARRIED_ASSESSMENTS,
    UNTESTABLE_RELATIONSHIP,
    WITHHELD_REASONS,
    depth_records,
    prior_values,
    session_rows,
    validate_state,
)
from .evidence import (
    PLACEHOLDER,
    ROOT,
    canonical,
    compact_model_record,
    digest,
    evidence_catalog,
    model_packet,
    read_json,
)


def text_field(limit, optional=False):
    return {"type": "string", "minLength": 0 if optional else 1, "maxLength": limit}


TEXT = text_field(360)
IDENTIFIER = text_field(96)
# One claim of roughly eight to ten words; the character bound is a backstop, not the target, and the
# word target is editorial: a grounded eleven-word headline is kept and noted, never discarded.
HEADLINE = {"type": "string", "minLength": 1, "maxLength": 160}
HEADLINE_WORD_TARGET = 10
REFS = {"type": "array", "items": IDENTIFIER, "minItems": 1,
        "maxItems": 4, "uniqueItems": True}
HORIZONS = ["OPENING_HOUR", "SESSION", "NEXT_CLOSE", "NEXT_BRIEF"]
EVENT_HORIZON = re.compile(r"^EVENT\([a-zA-Z][\w-]{0,79}\)$")
# Bounded labels carry digits without stating a measurement: the Treasury tenors, the configured
# five/twenty/fifty-session windows in their grammatical forms ("20-session", "over 20 sessions",
# "50-day", "50DMAs", "SMA50"), and index names. Any other digit in prose is a literal numeric claim.
# Run 34554487893 was rejected on "over 20 sessions" and run 34556169474 on plural "50DMAs" while
# every placeholder was grounded; singular, plural and abbreviated forms of one label are one label. The two curve
# slopes the brief names are labels too, in exactly their desk forms (`2s10s`, `5s30s`, case-sensitive).
ALLOWED_LABELS = re.compile(
    r"\b(?:(?-i:2s10s|5s30s)|(?:2|5|10|30)[- ]?(?:Y|yr|year)s?"
    r"|(?:5|20|50)[- ]?(?:trading[- ])?(?:sessions?|days?|d)"
    r"|50[- ]?[SD]?MAs?|[SD]?MA[- ]?50s?"
    r"|S&P[ -]?500|Nasdaq[- ]100|Russell [12]000|Dow 30)\b", re.IGNORECASE)  # Title Case headlines
TRADE_LANGUAGE = re.compile(r"\b(entry|target|sizing|buy|sell|execute|execution|order)\b", re.I)
# The one exemption, for the take only: "sell-off" names a market move, not an instruction. Removed before the
# trade-language check runs, so "sell" as an action still rejects there.
SELL_OFF = re.compile(r"\bsell-?offs?\b", re.I)
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
OPENROUTER_MODEL = "anthropic/claude-opus-5.5"
OPENROUTER_FALLBACK_MODEL = "anthropic/claude-fable-5"
# The statuses that confirm a transient service failure: the request timed out (408) or was throttled (429), or the
# service failed to answer it (500, 502, 503, 504). MI-ULTRAREVIEW-02-R1 adds the outage statuses the provider path
# documents, by their published meaning: 529 is Anthropic's `overloaded_error` (the API is temporarily overloaded), and
# 520-524 are Cloudflare's edge reporting that the origin behind it gave an empty or unexpected response, refused or
# dropped the connection, was unreachable, or timed out (the same faults a cut or unreadable response is here). Every
# other status fails closed: 501 and 505 say the request will never be served, 525 and 526 a broken TLS set-up, and
# anything not listed has no confirmed meaning. None of these earns a retry: the exact Anthropic 503 alone does.
TRANSIENT_OPENROUTER_STATUS = frozenset({408, 429, 500, 502, 503, 504, 520, 521, 522, 523, 524, 529})
# The one 404 routing condition eligible for a bounded model failover: OpenRouter reports the
# requested model has no eligible endpoint (the observed production failure, run 35099346593). A
# bare or otherwise-classified 404 is not this condition and fails closed with no fallback.
NO_ENDPOINT_404 = re.compile(r"no endpoints found", re.I)
# The one 400 eligible for a single delayed retry: Anthropic's per-organization grammar-compilation rate limit,
# relayed by OpenRouter as "Provider returned error". Matched whole and exactly, the count included; any other
# 400, provider, message or limit fails closed as before. The retry waits out the stated one-minute window.
GRAMMAR_RATE_LIMIT = re.compile(
    r"Grammar compilation rate limit exceeded\. Organization "
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12} "
    r"exceeded limit: 50 compilations per minute\. You can try again later\.")
GRAMMAR_RETRY_DELAY_SECONDS = 60
# The one 5xx eligible for a single delayed retry: OpenRouter relaying Anthropic's own transient "Service temporarily
# unavailable" as HTTP 503 (2026-11-04 PREMARKET). Every field is compared whole and exactly, on the body as received
# (before the diagnostic sanitizer collapses whitespace or drops characters); any other 503 or 5xx, 429 or 408 stays
# a transient failure with no automatic paid retry.
ANTHROPIC_UNAVAILABLE_503 = dict(status=503, code=503, message="Provider returned error", provider_name="Anthropic",
                                 provider_message="Service temporarily unavailable")
UNAVAILABLE_RETRY_DELAY_SECONDS = 10
# Where an attempt records its one retry, if it made one; at most one of these per synthesis.
RETRY_RECORDS = ("grammar_retry", "unavailable_retry")


def obj(properties):
    return dict(type="object", properties=properties, required=list(properties),
                additionalProperties=False)


PARAGRAPH = obj({"text": TEXT, "class": {"enum": ["OBSERVED", "INTERPRETATION"]},
                 "evidence_ids": REFS, "uncertainty": text_field(80, optional=True),
                 "alternative": text_field(100, optional=True)})
SECTION_PARAGRAPH = obj(dict(PARAGRAPH["properties"], text=text_field(240)))
NARRATIVE_SCHEMA = obj({
    "schema_version": {"const": "market-brief.narrative.v2"},
    "mode": {"enum": ["LIVE", "SAMPLE"]},
    "banner": obj({"title": HEADLINE, "label": {"enum": ["RISK-ON", "RISK-OFF", "MIXED", "INDETERMINATE"]},
                   "class": {"const": "INTERPRETATION"}, "evidence_ids": REFS,
                   "limitation": text_field(200)}),
    "summary": {"type": "array", "items": PARAGRAPH, "minItems": 1, "maxItems": 2},
    # The take: the one interpretation this brief could turn out to be wrong about. Always present, and
    # empty (no text, no evidence) when the evidence is too thin to commit; never both one and the other.
    "take": obj({"text": text_field(160, optional=True), "class": {"const": "INTERPRETATION"},
                 "evidence_ids": {"type": "array", "items": IDENTIFIER, "maxItems": 4, "uniqueItems": True}}),
    "sections": obj({k: {"type": "array", "items": SECTION_PARAGRAPH,
                         "maxItems": 0 if k == "cuttingboard" else 1}
                     for k in ("macro", "equities", "attention", "cuttingboard", "events")}),
    # The one model-owned attention selection: admitted trigger IDs with a reason each. Deterministic
    # code derives the selected IDs from these items; a second ID list cannot contradict them.
    "attention": {"type": "array", "maxItems": 3, "items": obj({
        "id": IDENTIFIER, "why": text_field(120)})},
    "watches": {"type": "array", "minItems": 1, "maxItems": 3, "items": obj({
        "class": {"const": "WATCH"}, "condition": text_field(140), "confirmation": text_field(100),
        "contradiction": text_field(100), "horizon": {"oneOf": [{"enum": HORIZONS},
            {"type": "string", "maxLength": 87, "pattern": EVENT_HORIZON.pattern}]}, "evidence_ids": REFS})},
    # Continuity records. The analyst assesses; deterministic code owns every persistent ID.
    "character": obj({"text": text_field(180), "evidence_ids": REFS}),
    "relationships": {"type": "array", "maxItems": 3, "items": obj({
        "carried_id": dict(IDENTIFIER, type=["string", "null"]),
        "instruments": {"type": "array", "items": text_field(40), "minItems": 1, "maxItems": 4,
                        "uniqueItems": True},
        "statement": text_field(140), "assessment": {"enum": list(ASSESSMENTS)},
        "reason": text_field(100, optional=True), "evidence_ids": REFS})},
    "watch_updates": {"type": "array", "maxItems": 3, "items": obj({
        "carried_id": IDENTIFIER, "assessment": {"enum": list(CARRIED_ASSESSMENTS)},
        "reason": text_field(120), "evidence_ids": REFS})},
    "changes": {"type": "array", "maxItems": 3, "items": obj({
        "comparison_id": IDENTIFIER, "text": text_field(140), "evidence_ids": REFS})},
})
TOKEN = PLACEHOLDER

# Analytical depth (MI-CONVERGENCE-05 WP3a; docs/analytical-depth-schema.md). With the `depth_fields` analysis flag on,
# the narrative is `market-brief.narrative.v3`: the v2 contract plus one `depth` object. Every depth field may be
# empty, so the analyst is never forced to invent a rival, a counter-observation or an expectation; the flag off, the
# contract, the prompt and every stored record are exactly the v2 ones.
DEPTH_SCHEMA_VERSION = "market-brief.narrative.v3"
READ_STATUSES = ("new", "held", "weakened", "mixed", "not_testable")
VERDICTS = ("held", "weakened", "mixed", "not_testable")
EFFECTS = ("supports", "weakens", "neutral")
EXPECTATION_STATES = ("scheduled_known", "new_since_previous", "not_observed")
OPTIONAL_REFS = {"type": "array", "items": IDENTIFIER, "maxItems": 4, "uniqueItems": True}
DEPTH = obj({
    # The standing interpretation, with the carried read it continues (null for a new one) and its status against it.
    "read": obj({"carried_id": dict(IDENTIFIER, type=["string", "null"]), "status": {"enum": list(READ_STATUSES)},
                 "text": text_field(180, optional=True), "evidence_ids": OPTIONAL_REFS}),
    "rival": obj({"text": text_field(140, optional=True), "favored_by": text_field(100, optional=True),
                  "evidence_ids": OPTIONAL_REFS}),
    "counterevidence": {"type": "array", "maxItems": 3, "items": obj({"evidence_id": IDENTIFIER,
                                                                      "note": text_field(100)})},
    "changed_since": {"type": "array", "maxItems": 2, "items": obj({
        "comparison_id": IDENTIFIER, "effect": {"enum": list(EFFECTS)}, "text": text_field(140),
        "evidence_ids": REFS})},
    "expectation": obj({"state": {"enum": list(EXPECTATION_STATES)}, "text": text_field(140, optional=True),
                        "evidence_ids": OPTIONAL_REFS}),
    "breaks_if": obj({"condition": text_field(120, optional=True), "horizon": text_field(87, optional=True),
                      "evidence_ids": OPTIONAL_REFS}),
    "prior_calls": {"type": "array", "maxItems": 2, "items": obj({
        "carried_id": IDENTIFIER, "verdict": {"enum": list(VERDICTS)}, "reason": text_field(120),
        "evidence_ids": REFS})},
})


def depth_schema(schema):
    """`schema` (a v2 narrative contract) extended with the depth object: a copy, the argument is never changed."""
    extended = json.loads(json.dumps(schema))
    extended["properties"]["schema_version"] = {"const": DEPTH_SCHEMA_VERSION}
    extended["properties"]["depth"] = json.loads(json.dumps(DEPTH))
    extended["required"] = list(extended["properties"])
    return extended


def depth_enabled():
    return experiments.analysis_enabled("depth_fields")


def narrative_schema(profile=None, depth=None):
    """The one contract, with the edition's smaller bounds applied for light checkpoints.

    `depth` (default: the `depth_fields` flag) adds the analytical-depth object; off, the result is exactly the v2
    contract."""
    depth = depth_enabled() if depth is None else depth
    if depth:
        return depth_schema(narrative_schema(profile, depth=False))
    if not profile:
        return NARRATIVE_SCHEMA
    schema = json.loads(json.dumps(NARRATIVE_SCHEMA))
    schema["properties"]["summary"]["maxItems"] = profile["summary_paragraphs"]
    schema["properties"]["attention"]["maxItems"] = profile["attention_items"]
    schema["properties"]["watches"]["maxItems"] = profile["watches"]
    if profile["profile"] == "light":
        # All carried watches can still be assessed; select fewer relationships/changes.
        for key in ("relationships", "changes"):
            schema["properties"][key]["maxItems"] = 2
        schema["properties"]["summary"]["items"]["properties"]["text"] = text_field(300)
        watch = schema["properties"]["watches"]["items"]["properties"]
        watch.update(condition=text_field(130), confirmation=text_field(80), contradiction=text_field(80))
        schema["properties"]["watch_updates"]["items"]["properties"]["reason"] = text_field(100)
        schema["properties"]["character"]["properties"]["text"] = text_field(140)
    return schema


# Editorial targets (maxLength/maxItems) shape the brief; the model reads them as limits. Acceptance
# enforces them with fixed headroom so a grounded brief that runs modestly long is kept and noted,
# while structure, grounding, counts of zero, minimums and uniqueness stay exact. Run 34548270198
# discarded a complete, grounded generation for one paragraph past its 240-character target.
EDITORIAL_HEADROOM = 2
EDITORIAL_KEYWORDS = ("maxLength", "maxItems")


def acceptance_schema(schema):
    """The local contract with editorial bounds widened by EDITORIAL_HEADROOM; zero stays zero."""
    def visit(node):
        if isinstance(node, list):
            return [visit(item) for item in node]
        if not isinstance(node, dict):
            return node
        return {key: (value * EDITORIAL_HEADROOM if key in EDITORIAL_KEYWORDS else visit(value))
                for key, value in node.items()}
    return visit(schema)


def editorial_notes(narrative, schema):
    """Where an accepted narrative ran past an editorial target: recorded, never fatal."""
    notes = []
    for error in Draft202012Validator(schema).iter_errors(narrative):
        if error.validator in EDITORIAL_KEYWORDS:
            notes.append(dict(path=".".join(map(str, error.absolute_path)), keyword=error.validator,
                              limit=error.validator_value, actual=len(error.instance)))
    title = (narrative.get("banner") or {}).get("title") if isinstance(narrative, dict) else None
    if isinstance(title, str) and len(title.split()) > HEADLINE_WORD_TARGET:
        notes.append(dict(path="banner.title", keyword="words", limit=HEADLINE_WORD_TARGET, actual=len(title.split())))
    return sorted(notes, key=lambda note: note["path"])


# Voice telemetry: contract and filler words that read as machinery in reader prose. The prompt steers away
# from them; they are counted per accepted synthesis and never gate acceptance, publication or a retry.
AVOID_PHRASES = ("admitted", "packet", "notably", "evident", "suggesting", "rather than", "broad but not",
                 "character")
AVOID_PATTERNS = {phrase: re.compile(r"\b" + r"\s+".join(map(re.escape, phrase.split())) + r"\b", re.I)
                  for phrase in AVOID_PHRASES}


def reader_prose(narrative):
    """The analyst's reader-facing sentences. Identifiers, instruments, horizons, labels, classes, modes and the
    schema version are not prose; neither is anything the renderer writes."""
    banner, character = narrative["banner"], narrative["character"]
    paragraphs = [*narrative["summary"], *(p for section in narrative["sections"].values() for p in section)]
    texts = [banner["title"], banner["limitation"], character["text"]]
    texts += [p[key] for p in paragraphs for key in ("text", "uncertainty", "alternative")]
    texts.append((narrative.get("take") or {}).get("text", ""))  # absent from a v1 narrative
    texts += [item["why"] for item in narrative["attention"]]
    texts += [w[key] for w in narrative["watches"] for key in ("condition", "confirmation", "contradiction")]
    texts += [r[key] for r in narrative["relationships"] for key in ("statement", "reason")]
    texts += [u["reason"] for u in narrative["watch_updates"]] + [c["text"] for c in narrative["changes"]]
    return texts


def style_notes(narrative):
    """Advisory voice telemetry for one accepted synthesis: observation only, never fatal."""
    prose = reader_prose(narrative)
    plain = [TOKEN.sub("", text) for text in prose]
    counts = {phrase: sum(len(pattern.findall(text)) for text in plain) for phrase, pattern in AVOID_PATTERNS.items()}
    take = (narrative.get("take") or {}).get("text", "").strip()

    def normalized(text):
        return " ".join(re.sub(r"[^\w\s]", " ", text.lower()).split())
    return dict(avoid_phrases=counts, avoid_phrase_total=sum(counts.values()),
                numeric_placeholders=sum(len(TOKEN.findall(text)) for text in prose),
                take=dict(present=bool(take), characters=len(take),
                          repeats_headline=bool(take) and normalized(take) == normalized(narrative["banner"]["title"])))


class NarrativeRejected(ValueError):
    """A parsed narrative that failed acceptance; carried so the run can archive it for diagnosis."""

    def __init__(self, message, narrative):
        super().__init__(message)
        self.narrative = narrative


# What the public run log may say of a rejection: these openings of the validator's messages, which are ours, and the
# place. The rest of a message can quote what the analyst wrote, and a quoted line can be a command to GitHub Actions
# ("::error ...", or "##[" anywhere in a line). A reason that is not listed is stated in general.
REJECTION_REASONS = WITHHELD_REASONS + (
    "malformed narrative", "sample/live narrative mode mismatch", "headline must be one claim without a semicolon",
    "take text and evidence must be both present or both empty", "analyst context does not match the evidence record",
    "watch update names an unknown or repeated carried watch",
    "repeated carried relationship",
    "a new relationship must be assessed as new",
    "relationship names an unknown carried record or restarts it as new",
    "change names an unknown or repeated comparison",
    "only a deterministic changed comparison can be interpreted as a change",
    "change names a comparison that is not a move", "change cites evidence outside its comparison",
    "current-language claim in sample narrative", "Cuttingboard is quoted only by the deterministic renderer",
    "trade language in the take", language.STRAY_REASON, language.LEVEL_REASON)
# Our own path into the response's schema, as the validator writes it: `watch_updates[0]`, `watches.0.condition`.
REJECTION_PLACE = re.compile(r" at ([a-z_]+(?:\[\d{1,3}\]|\.[a-z_]+|\.\d{1,3})*)(?=:|;|$)")


def log_reason(exc):
    """One line of the public run log for a failed run. A rejected analysis is described in fixed words and by place,
    never by the validator's message; the run's metadata keeps that message whole. Any other failure keeps its message,
    or the shorter `public` one it carries, on one line that cannot start a workflow command."""
    if not isinstance(exc, NarrativeRejected):
        return " ".join(str(getattr(exc, "public", exc)).split()).replace("##[", "# [")
    message = str(exc)
    reason = next((known for known in REJECTION_REASONS if message.startswith(known)), None)
    place = REJECTION_PLACE.match(message, len(reason)) if reason else None
    return (f"analysis rejected: {reason or 'a rule of the evidence contract'}"
            + (f" at {place[1]}" if place else "") + "; the full message is in the run's metadata.json")


def compact_json(value):
    """Wire serialization only; do not change canonical evidence/continuity hashes."""
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


# Anthropic's structured-output subset (documented 2026-09-10) rejects string length, array
# length beyond minItems 0/1, uniqueItems, pattern and oneOf with HTTP 400. Whether OpenRouter
# strips them before Azure is not documented; three production requests carrying them returned
# 200, but nothing shows they were enforced. So the wire contract carries only documented
# keywords, every bound becomes a description the model can read, and `validate_narrative`
# enforces the full local contract after generation. Cost exposure is bounded by max_tokens alone.
UNSUPPORTED_WIRE_KEYWORDS = ("minLength", "maxLength", "maxItems", "uniqueItems", "pattern")


def transport_schema(schema):
    """The provider-compatible shape of the same contract, fully inlined: types, required, enums.

    The isolated CLI enforces this inlined form directly. The OpenRouter route sends
    `factored_transport_schema` instead, both as the user-message copy and as `response_format` — an
    isomorphic `$defs`/`$ref` factoring of this same output — because Anthropic's strict-grammar compiler
    rejects the fully inlined form as too large and the inlined copy cost the light edition its input
    budget; the two are proven identical by expanding every local ref back to this schema."""

    def describe(node):
        notes = []
        if "maxLength" in node:
            notes.append(f"At most {node['maxLength']} characters"
                         + (", non-empty" if node.get("minLength") else "") + ".")
        if "maxItems" in node:
            least = node.get("minItems", 0)
            notes.append(f"At most {node['maxItems']} items" + (f", at least {least}" if least > 1 else "")
                         + (", no duplicates" if node.get("uniqueItems") else "") + ".")
        if "pattern" in node:
            notes.append(f"Must match {node['pattern']}.")
        return " ".join(notes)

    def visit(node):
        if isinstance(node, list):
            return [visit(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "oneOf" in node:
            # The watch horizon: fixed names or EVENT(<admitted id>); the local validator checks both.
            names = [name for branch in node["oneOf"] for name in branch.get("enum", [])]
            event = any("pattern" in branch for branch in node["oneOf"])
            return {"type": "string", "description": "Exactly one of " + ", ".join(names)
                    + (", or EVENT(<admitted event id>)" if event else "") + "."}
        result = {}
        for key, value in node.items():
            if key in UNSUPPORTED_WIRE_KEYWORDS or (key == "minItems" and value > 1):
                continue
            if key == "type" and isinstance(value, list):
                continue
            result[key] = visit(value) if key not in ("enum", "const", "required") else value
        note = describe(node)
        if note:
            result["description"] = (result.get("description", "") + " " + note).strip()
        if isinstance(node.get("type"), list):
            description = result.pop("description", None)
            result = {"anyOf": [dict(result, type=name) if name != "null" else {"type": "null"}
                                for name in node["type"]]}
            if description:
                result["description"] = description
        return result

    wire = visit(schema)
    # A paragraph array states its items' text bound once, on the array, so the summary and section paragraphs are
    # one identical node that the provider's grammar compiles once. The take made the two separate nodes cross
    # Anthropic's grammar limit (G2.5, 2026-09-25: HTTP 400 at 5,497 bytes); the bound is still described.
    properties = wire.get("properties", {})
    if "summary" in properties and "sections" in properties:
        for array in [properties["summary"], *properties["sections"]["properties"].values()]:
            text = array["items"]["properties"]["text"]
            array["description"] = f"{array.get('description', '')} Each text: {text['description']}".strip()
            text["description"] = "Non-empty."
    return wire


def factored_transport_schema(schema):
    """`transport_schema` refactored so Anthropic's strict-grammar compiler accepts it.

    An isomorphic transport representation of `transport_schema`: no field, type, requirement, enum,
    or validation rule changes. Only genuine schema-valued positions (property values, `items`, and
    `anyOf`/`allOf`/`oneOf` members) may become local `$ref`s; a `properties` map is never itself
    replaced. Repeated schema nodes are hoisted into local `$defs` and referenced by
    `#/$defs/...`, which shrinks the fully inlined form the compiler reported as "too large" while
    preserving exact validation semantics (expanding every local ref reconstructs `transport_schema`).
    The OpenRouter route uses this form for both the user-message copy and `response_format` (owner
    ruling 2026-09-25: the inlined prompt copy put the 2026-09-24 light context 26 bytes over budget).
    """
    wire = transport_schema(schema)
    schema_list_keys = ("anyOf", "allOf", "oneOf")
    counts = {}

    def children(node):
        properties = node.get("properties")
        if isinstance(properties, dict):
            yield from (value for value in properties.values() if isinstance(value, dict))
        items = node.get("items")
        if isinstance(items, dict):
            yield items
        for key in schema_list_keys:
            values = node.get(key)
            if isinstance(values, list):
                yield from (value for value in values if isinstance(value, dict))

    def count(node):
        encoded = compact_json(node)
        if len(encoded) >= 100:  # tiny nodes cost more as a ref than inlined; leave them in place
            counts[encoded] = counts.get(encoded, 0) + 1
        for child in children(node):
            count(child)

    count(wire)
    # Larger repeated nodes first, so a definition can reference a smaller definition nested inside
    # it; a node can never contain an identical copy of itself, so the reference graph is acyclic.
    repeated = sorted((encoded for encoded, occurrences in counts.items() if occurrences >= 2),
                      key=lambda encoded: (-len(encoded), encoded))
    names = {encoded: f"d{index}" for index, encoded in enumerate(repeated, 1)}

    def rewrite(node, current=None, root=False):
        encoded = compact_json(node)
        # `current` guards a definition's own body from being replaced by a ref to itself.
        if not root and encoded in names and encoded != current:
            return {"$ref": f"#/$defs/{names[encoded]}"}
        result = dict(node)
        properties = node.get("properties")
        if isinstance(properties, dict):
            result["properties"] = {key: rewrite(value, current=current)
                                    for key, value in properties.items()}
        items = node.get("items")
        if isinstance(items, dict):
            result["items"] = rewrite(items, current=current)
        for key in schema_list_keys:
            values = node.get(key)
            if isinstance(values, list):
                result[key] = [rewrite(value, current=current) for value in values]
        return result

    factored = rewrite(wire, root=True)
    if names:
        factored["$defs"] = {names[encoded]: rewrite(json.loads(encoded), current=encoded)
                             for encoded in repeated}
    return factored


def analyst_model(config=None, environ=None):
    """Configured analyst identity: one model for every edition, overridable by environment.

    An environment override (`MARKET_BRIEF_MODEL`) is honored exactly and carries no fallback of its
    own; the configured `fallback_model` applies only to the configured primary."""
    environ = os.environ if environ is None else environ
    config = config or read_json(ROOT / "config/editions.json")
    configured = config["analyst"]["model"]
    override = environ.get("MARKET_BRIEF_MODEL")
    return dict(model=override or configured, source="environment" if override else "config/editions.json",
                fallback_model=None if override else config["analyst"].get("fallback_model"),
                cli_model=config["analyst"].get("cli_model", "sonnet"))


COMPARISON_ALIAS = "comparison-alias.v1"
# Records whose evidence may include prior refs (`continuity.validate_state`); a new relationship may not.
PRIOR_ADMITTING = ("watch_updates", "relationships", "changes")


def enabled_repairs(config=None):
    """Deterministic citation repairs the owner has enabled (`analyst.repairs`); none unless listed as strings."""
    config = config or read_json(ROOT / "config/editions.json")
    listed = config["analyst"].get("repairs", [])
    if not isinstance(listed, list) or not all(isinstance(rule, str) for rule in listed):
        raise ValueError("analyst.repairs must be a list of rule names")
    return set(listed)


def canonicalize_comparison_aliases(narrative, context):
    """Rewrite a comparison id cited as evidence to the two observations it compares (OD-1, 2026-10-17).

    A comparison is defined as its `current_ref` and `prior_ref`, so citing one is citing the other two; this
    canonicalizes the alias against the same frozen context, it adds nothing. Only in records that admit prior refs,
    only for comparisons whose two operands were both supplied, by table lookup, and only in a citation list of
    distinct strings: anything malformed or repeated is left exactly as returned for the validator, which then runs in
    full on the result. Each alias is replaced in place by its operands; an operand the list already cites is not
    repeated. Returns a rewritten copy and one repair per rewritten list (its original and rewritten citations); the
    analyst's response object is never modified."""
    prior = (context or {}).get("prior_state") or {}
    if prior.get("status") != "available" or not isinstance(narrative, dict):
        return narrative, []
    shown, earlier = supplied_ids(context), set(prior_values(context))
    operands = {c["id"]: [c["current_ref"], c["prior_ref"]] for c in context.get("comparisons", [])
                if c.get("current_ref") in shown and c.get("prior_ref") in earlier}
    repaired, repairs = json.loads(json.dumps(narrative)), []
    for key in PRIOR_ADMITTING:
        records = repaired.get(key)
        for index, record in enumerate(records if isinstance(records, list) else []):
            refs = record.get("evidence_ids") if isinstance(record, dict) else None
            if (not isinstance(refs, list) or not all(isinstance(ref, str) for ref in refs)
                    or len(set(refs)) != len(refs) or not any(ref in operands for ref in refs)
                    or (key == "relationships" and record.get("carried_id") is None)):
                continue
            aliases = {ref: operands[ref] for ref in refs if ref in operands}
            rewritten = []
            for ref in refs:
                for item in operands.get(ref, [ref]):
                    if item not in rewritten and (item == ref or item not in refs):
                        rewritten.append(item)
            record["evidence_ids"] = rewritten
            repairs.append({"path": f"{key}[{index}].evidence_ids", "aliases": aliases, "from": refs,
                            "to": rewritten, "rule": COMPARISON_ALIAS})
    return (repaired, repairs) if repairs else (narrative, [])


def as_returned(narrative, repairs):
    """The analyst's response as returned, rebuilt from an accepted narrative and its repairs, last repair first."""
    original = json.loads(json.dumps(narrative))
    for repair in reversed(repairs or []):
        if repair.get("rule") in ACCEPTANCE_RULES:
            continue  # nothing was changed
        if repair.get("rule") == EVIDENCE_ID_ORDER:
            dict(prose_records(original))[repair["path"].removesuffix(".evidence_ids")]["evidence_ids"] = list(
                repair["from"])
            continue
        if repair.get("rule") == ATTENTION_ROW_NAME:
            index = int(re.fullmatch(r"attention\[(\d+)\]\.id", repair["path"])[1])
            original["attention"][index]["id"] = repair["from"]
            continue
        if repair.get("rule") in WITHHOLDING_RULES:
            key, index = record_place(repair["path"])
            records_at(original, key).insert(index, json.loads(json.dumps(repair["record"])))
            continue
        if repair.get("rule") in language.RULES:
            language.restore(original, repair)
            continue
        key, index = re.fullmatch(r"(\w+)\[(\d+)\]\.evidence_ids", repair["path"]).groups()
        original[key][int(index)]["evidence_ids"] = list(repair["from"])
    return original


# Two names written almost right (MI-CHRISTMAS-02 and -04), each off unless listed. Both correct a name against what
# was supplied, by exact lookup, and prove nothing about the sentence, which every check then judges as before.
# 2026-11-09 PREMARKET cited treasury-10y-real-change for the supplied treasury-real-10y-change.
EVIDENCE_ID_ORDER = "evidence-id-order.v1"
# 2026-11-25 PREMARKET chose the trigger attention-SLV-spread by the name of its one row: attention-SLV-spread20.
ATTENTION_ROW_NAME = "attention-row-name.v1"
# A part of an evidence id that names a maturity, a window written like one, or an overnight rate.
TWO_MEASURED = re.compile(r"\d+[ys]|[a-z]*(?:effr|obfr|sofr|iorb|rrp|tgcr|bgcr)")


def prose_records(narrative):
    """`(path, record)` of the paragraphs that describe current conditions and cite only current evidence. Not the
    watches, verdicts, relationships or changes: what those cite also decides how they are judged."""
    found = [(key, narrative[key]) for key in ("banner", "character", "take")]
    found += [(f"summary[{i}]", record) for i, record in enumerate(narrative["summary"])]
    return found + [(f"sections.{name}[{i}]", record) for name, records in narrative["sections"].items()
                    for i, record in enumerate(records)]


def reorder_evidence_ids(narrative, context):
    """Correct an evidence id written with its own hyphenated parts in another order.

    Only an id that names nothing supplied, whose parts are exactly those of one supplied id and no other, and only in
    the citation list: an id misnamed inside the text itself is left for the validator to refuse. Nor an id with two
    parts that each name a rate or a maturity (`TWO_MEASURED`): there the order is part of the meaning, and
    "treasury-5s-30y-change" may be meant for the 5s30s curve, not for the 30-year's five sessions."""
    shown, parts = supplied_ids(context), {}
    for ident in shown:
        parts.setdefault(tuple(sorted(ident.split("-"))), []).append(ident)
    repaired, repairs = json.loads(json.dumps(narrative)), []
    for path, record in prose_records(repaired):
        refs = record["evidence_ids"]
        meant = {ref: [] if sum(bool(TWO_MEASURED.fullmatch(part)) for part in ref.split("-")) > 1
                 else parts.get(tuple(sorted(ref.split("-"))), []) for ref in refs if ref not in shown}
        rewritten = [meant[ref][0] if meant.get(ref) else ref for ref in refs]
        if not meant or any(len(found) != 1 for found in meant.values()) or len(set(rewritten)) != len(refs):
            continue
        record["evidence_ids"] = rewritten
        repairs.append({"path": f"{path}.evidence_ids", "aliases": meant, "from": refs, "to": rewritten,
                        "rule": EVIDENCE_ID_ORDER})
    return (repaired, repairs) if repairs else (narrative, [])


def name_attention_triggers(narrative, context):
    """Correct an attention id that is `attention-` and the id of the one row a supplied trigger rests on.

    Only triggers resting on one row are looked up: that row is all they say. A trigger that rests on two (a cross) is
    never meant by the name of one, also where it shares its row with another. A row that two one-row triggers rest on
    and a trigger already chosen are left for the validator."""
    triggers = {trigger["id"] for trigger in context["attention"]}
    by_row = {}
    for trigger in context["attention"]:
        if len(trigger["evidence_ids"]) == 1:
            by_row.setdefault(f"attention-{trigger['evidence_ids'][0]}", []).append(trigger["id"])
    repaired, repairs = json.loads(json.dumps(narrative)), []
    for index, item in enumerate(repaired["attention"]):
        meant = by_row.get(item["id"], [])
        if item["id"] in triggers or len(meant) != 1 or any(other["id"] == meant[0] for other in repaired["attention"]):
            continue
        repairs.append({"path": f"attention[{index}].id", "aliases": {item["id"]: meant}, "from": item["id"],
                        "to": meant[0], "rule": ATTENTION_ROW_NAME})
        item["id"] = meant[0]
    return (repaired, repairs) if repairs else (narrative, [])


NAME_REPAIRS = ((COMPARISON_ALIAS, canonicalize_comparison_aliases), (EVIDENCE_ID_ORDER, reorder_evidence_ids),
                (ATTENTION_ROW_NAME, name_attention_triggers))


def repair_citations(narrative, context, rules):
    """The enabled deterministic repairs (`rules`, read before the request), applied to a copy before validation;
    each is printed and recorded. Never raises on malformed output: it is returned unchanged for the validator."""
    repairs = []
    for rule, repair_with in NAME_REPAIRS if context is not None else ():
        if rule not in rules:
            continue
        try:
            narrative, made = repair_with(narrative, context)
        except (TypeError, AttributeError, KeyError, ValueError):
            continue
        repairs += made
    for repair in repairs:
        print(f"Citation repaired ({repair['rule']}): {repair['path']} "
              + "; ".join(f"{alias} -> {', '.join(pair)}" for alias, pair in repair["aliases"].items()), flush=True)
    return narrative, repairs


def mend_language(narrative, packet, context, rules):
    """The listed rules of `language` on a copy, before validation. What they cannot mend the validator refuses."""
    if not any(rule in rules for rule in language.RULES):
        return narrative, []
    narrative, repairs = language.repair(narrative, known_rows(packet, context), rules)
    for repair in repairs:  # the run log is public: the place only
        print(f"Text repaired ({repair['rule']}): {repair['path']}", flush=True)
    return narrative, repairs


def known_rows(packet, context):
    """Every row an answer may quote, by the id it quotes it with."""
    return dict(evidence_catalog(model_packet(packet)), **prior_values(context))


# Not a repair: nothing is rewritten. While listed, a verdict on an expired watch may cite, beside its horizon print,
# the daily row of the horizon's own session for its own test (`continuity.session_rows`). Listed nowhere: off.
HORIZON_DAILY_ROW = "horizon-daily-row.v1"
# The same row, admitted only when it does not contradict the verdict that cites it. v1 leaves that to a line on the
# page (flag `verdict_check`): on 2026-12-22 it would have let "weakened" stand on a test the cited row shows was met.
# v2 asks the same judge before acceptance and refuses that verdict, so it needs no other switch.
HORIZON_DAILY_ROW_CHECKED = "horizon-daily-row.v2"
HORIZON_ROWS = frozenset({HORIZON_DAILY_ROW, HORIZON_DAILY_ROW_CHECKED})
OPTIONAL_RECORD = "optional-record.v1"
# A verdict on something carried, left out alone, with the carried record kept open and the reader told.
CARRIED_VERDICT = "carried-verdict.v1"
# A paragraph of one section. The schema lets every section be empty; the headline, summary, take and character are
# the core read and are never withheld.
SECTION_PARAGRAPH = "section-paragraph.v1"
WITHHOLDING_RULES = (OPTIONAL_RECORD, CARRIED_VERDICT, SECTION_PARAGRAPH)
# The ceiling, over all three rules together: one more fault and the analysis is refused whole, as without them. At
# most one of the records may be something other than a verdict on a carried record.
MAX_WITHHELD = 2
# The rule that accepts what would be refused, in the response's own words; an analysis that needed it records it.
ACCEPTANCE_RULES = (UNTESTABLE_RELATIONSHIP,)
# What `OPTIONAL_RECORD` may withhold, by list: a new watch, an attention item, a new relationship. A verdict on
# something carried (`watch_updates`, a relationship with a `carried_id`) needs its own rule, because the reader would
# otherwise lose the news that an earlier call failed: `CARRIED_VERDICT` withholds one only with a sentence on the page
# that names the question and says that its verdict is missing, and with the record kept open for the next analysis.
# A `changes` item (What changed, the page's account of the earlier read) is never withheld.
WITHHOLDABLE = {
    "watches": lambda record: True,
    "attention": lambda record: True,
    "relationships": lambda record: "carried_id" in record and record["carried_id"] is None
    and record.get("assessment") == "new",
}
# Words by which the rest of a response points at a record of each kind. One of them left behind may refer to the
# record that is gone, so the response is rejected whole, as it is today. A screen, not understanding: a paraphrase
# passes. "Test" is not listed, because the analyst uses it of prices ("a test of the 50DMA").
POINTERS = {
    "watches": re.compile(r"\b(?:watch(?:es|list)?|conditions?)\b", re.I),
    "attention": re.compile(r"\b(?:attention|flag(?:s|ged)?|triggers?)\b", re.I),
    "relationships": re.compile(r"\brelationships?\b", re.I),
    "watch_updates": re.compile(r"\b(?:watch(?:es|list)?|verdicts?)\b", re.I),
}
NOTHING = re.compile(r"(?!)")  # a section paragraph has no word of its own: the screen by place alone
_LISTED = r"(?:conditions?|tests?|points?|items?|signals?|checks?|questions?|entr(?:y|ies)|calls?|setups?)"
PLACE_POINTER = re.compile(
    r"\b(?:see|named|listed|noted|described|flagged|set out|shown|tested)\s+(?:above|below)\b"
    # By place or by number: leaving a record out moves every later one up, so "the first test" would name another.
    rf"|\b{_LISTED}\s+(?:above|below)\b"
    r"|\b(?:first|second|third|fourth|former|latter|both|either|two|three)\s+(?:[a-z-]+\s+)?"
    rf"{_LISTED}\b"
    r"|\b(?:the\s+(?:former|latter)|(?:first|second|third)\s+(?:one|above|below))\b", re.I)
# In a verdict's own reason these name the carried record it judges ("this watch has expired"), not a new one, and
# "no verdict" is what it says of itself (2026-12-15).
CARRIED_POINTER = re.compile(r"\b(?:this|the|that|carried|earlier|prior)\s+(?:watch|relationship)\b|\bno verdict\b",
                             re.I)


def points_at(narrative, key):
    """Whether any remaining sentence of `narrative` may refer to a withheld record of the list `key`."""
    verdicts = [r["reason"] for r in narrative["watch_updates"]]
    verdicts += [r["reason"] for r in narrative["relationships"] if r["carried_id"] is not None]
    texts = reader_prose(dict(narrative, watch_updates=[], relationships=[
        dict(r, reason="") if r["carried_id"] is not None else r for r in narrative["relationships"]]))
    texts += [value for record in depth_records(narrative) for value in record.values() if isinstance(value, str)] \
        if narrative.get("depth") else []
    texts += [CARRIED_POINTER.sub("", text) for text in verdicts]
    named = POINTERS.get(key, NOTHING)
    return any(named.search(text) or PLACE_POINTER.search(text) for text in texts)


def rows_to_name(packet, context):
    """The evidence `continuity_context` names a watch's `session_rows` from, or None. Only while the flag
    `horizon_row_names` is on and the rule that admits those rows is listed: the analyst is never offered a row the
    validator would refuse."""
    if not experiments.analysis_enabled("horizon_row_names") or not HORIZON_ROWS & enabled_repairs():
        return None
    shown = supplied_ids(context)
    return {ident: row for ident, row in evidence_catalog(model_packet(packet)).items() if ident in shown}


def record_place(path):
    """`(list name, index)` of a withheld record: `watches[0]`, `sections.events[0]`."""
    key, index = re.fullmatch(r"((?:sections\.)?\w+)\[(\d+)\]", path).groups()
    return key, int(index)


def records_at(narrative, key):
    """The list named `key` in `narrative`; None when there is none."""
    section = key.removeprefix("sections.")
    holder = narrative if section == key else narrative.get("sections")
    return holder.get(section) if isinstance(holder, dict) else None


def withholdable(narrative, context, rules):
    """`(rule, list name, index)` of every record of a response that an enabled rule may leave out. A verdict qualifies
    only on a record the analyst was in fact handed: the page must be able to say which question it was about."""
    prior = (context or {}).get("prior_state") or {}
    handed = {key: {record["id"] for record in prior.get(key, [])} for key in ("watches", "relationships")}

    def carries(key):
        return lambda record: isinstance(record.get("carried_id"), str) and record["carried_id"] in handed[key]
    kinds = [(OPTIONAL_RECORD, key, optional) for key, optional in WITHHOLDABLE.items()]
    kinds += [(CARRIED_VERDICT, "watch_updates", carries("watches")),
              (CARRIED_VERDICT, "relationships", carries("relationships"))]
    kinds += [(SECTION_PARAGRAPH, f"sections.{name}", lambda record: True)
              for name in ("macro", "equities", "attention", "events")]
    found = []
    for rule, key, optional in kinds:
        records = records_at(narrative, key) if rule in rules else None
        found += [(rule, key, index) for index, record in enumerate(records if isinstance(records, list) else [])
                  if isinstance(record, dict) and optional(record)]
    return found


def withhold_records(narrative, reason, check, context, rules):
    """Withhold the few records that hold a rejected response's whole fault, or None when it is not confined to them.

    `check` is the unchanged validator, run in full on each copy with exactly the candidate records left out. The fault
    is confined to a record only when leaving that record out, and no other, makes the rest valid: a fault in the core
    fails every copy, and a fault two records share (a repeated trigger, too many watches) passes two. Where no single
    record is enough, two are tried the same way, one of them a verdict on a carried record (`CARRIED_VERDICT`); never
    more (`MAX_WITHHELD`), and the list minimums are the validator's own. Returns the remainder, otherwise exactly as
    the analyst wrote it, and one repair per record, which keeps the record and the validator's reason for it."""
    if not isinstance(narrative, dict):
        return None
    candidates = withholdable(narrative, context, rules)

    def fault(left_out):
        """`(the rest, why the validator refuses it or None)`."""
        rest = json.loads(json.dumps(narrative))
        for _, key, index in sorted(left_out, key=lambda place: -place[2]):
            del records_at(rest, key)[index]
        try:
            check(rest)
        except (ValueError, TypeError, AttributeError, KeyError) as exc:
            return rest, str(exc)
        return rest, None

    for size in range(1, MAX_WITHHELD + 1):
        found = []
        for left_out in combinations(candidates, size):
            if sum(rule != CARRIED_VERDICT for rule, _, _ in left_out) > 1 or (
                    size > 1 and not any(rule == CARRIED_VERDICT for rule, _, _ in left_out)):
                continue
            rest, refused = fault(left_out)
            if refused is None:
                found.append((left_out, rest))
        if found:
            break
    if len(found) != 1:
        return None
    (left_out, rest), = found
    if any(points_at(rest, key) for _, key, _ in left_out):
        return None
    repairs = []
    # Last place first, so that `as_returned`, which reads the repairs backwards, puts each record back where it was.
    for place in sorted(left_out, key=lambda place: (place[1], place[2]), reverse=True):
        rule, key, index = place
        others = [other for other in left_out if other != place]
        record = records_at(narrative, key)[index]
        repairs.append(dict(rule=rule, path=f"{key}[{index}]", record=record,
                            reason=fault(others)[1] if others else reason))
    for repair in repairs:
        # The run log is public and `reason` can quote the analyst, line breaks included: the place only. The run's
        # warning gives the reason in fixed words (`continuity.withheld_records`), and `repairs` keeps it whole.
        print(f"Record withheld ({repair['rule']}): {repair['path']}", flush=True)
    return rest, repairs


def admit_narrative(narrative, packet, context, schema, rules, depth=None):
    """`validate_narrative`, and with a withholding rule enabled one contained second chance (`withhold_records`).
    Returns the accepted narrative and what its acceptance rests on: the withheld records (few or none) and each of
    `ACCEPTANCE_RULES` without which it would have been refused, with that reason. A rejection raises the original
    error."""
    def check(value, rules=rules):
        return validate_narrative(value, packet, context, schema, depth=depth, rules=rules)

    def rests_on(value):
        needed = []
        for rule in ACCEPTANCE_RULES:
            if rule not in rules:
                continue
            try:
                check(value, set(rules) - {rule})
            except ValueError as exc:
                print(f"Accepted under {rule}", flush=True)  # the log is public: the reason can quote the analyst
                needed.append(dict(rule=rule, path="relationships", reason=str(exc)))
        return needed
    try:
        return check(narrative), rests_on(narrative)
    except ValueError as exc:
        contained = (withhold_records(narrative, str(exc), check, context, rules)
                     if context and set(WITHHOLDING_RULES) & set(rules) else None)
        if contained is None:
            raise
        return contained[0], [*contained[1], *rests_on(contained[0])]


# Depth fields speak in the Director's labels (docs/analytical-depth-schema.md). A claim that rests on one observation
# carries no causal wording (R16: "the 2-year rose after the statement" is an observation, "the dots drove it" a
# hypothesis); and the Brief holds no market-implied pricing, so none may be claimed.
# Lexical screens, not understanding: they catch the common wordings and cannot be complete (a paraphrase passes), and
# they have never been run against model output. Everything below applies to the depth fields only; the v2 validator
# does not use these names.
CAUSAL_LANGUAGE = re.compile(
    r"\b(because|caused?|causes|causing|due to|driven by|driv(?:es|ing)|drove|led to|leads? to|as a result|"
    r"result of|owing to|thanks to|on account of|on the back of|in response to|in reaction to|reaction to|"
    r"responded? to|stemm?(?:ed|ing) from|stems from|attributable to|trigger(?:ed|s|ing)?|spark(?:ed|s|ing)?|"
    r"fuel(?:l?ed|s|l?ing)|weigh(?:ed|s|ing) on|weighed down|lift(?:ed|s|ing)|"
    r"push(?:ed|es|ing) (?:up|down|higher|lower)|dragg?(?:ed|ing) (?:down|lower|on))\b", re.I)
MARKET_ACTORS = (r"(?:the |a )?(?:markets?|traders?|investors?|participants|the street|wall street|dealers|"
                 r"analysts|economists|the crowd|positioning)")
PRICING_CLAIMS = re.compile(
    r"\b(pric(?:e|es|ed|ing)[- ]in\b|priced (?:for|to|as)\b|already (?:in the price|priced|discounted|reflected in)|"
    r"in the price\b|market[- ]implied|implied (?:by|probabilit|odds)\w*|futures|fed ?watch|consensus|whisper|odds\b|"
    + MARKET_ACTORS + r" (?:(?:is|are|was|were|has|have|had|to|will|would|may|might|now|already|still)\s+)*"
    r"(?:expect\w*|anticipat\w*|bett?(?:ing|s)?\b|position(?:ed|ing)? for|discount\w*|looks? for|looking for|"
    r"pric\w+|wager\w*|reckon\w*)|discounting\b)", re.I)
# Advice, in the forms a recommendation takes. "sell-off" is removed first (SELL_OFF); "short-dated", "long end" and
# similar descriptive uses carry none of these shapes.
DEPTH_TRADE_ADVICE = re.compile(
    r"\b(adding|trimming|trimmed|overweight|underweight|take profits?|stop[- ]loss|reduce exposure|"
    r"(?:go|going|get|getting|stay|staying|be|being|remain|remaining)\s+(?:long|short)\b|"
    r"shorting|(?:long|short) (?:position|positions|trade|trades|exposure)|"
    r"(?:worth|consider|considering|time to|reason to|should|could)\s+(?:add|adding|trim|trimming|buy|buying|sell|"
    r"selling|hold|holding|own|owning|reduc\w+|increas\w+|rotat\w+|hedg\w+|lighten\w*|accumulat\w+|cutting|"
    r"raising|fad\w+))", re.I)


def depth_language_problem(text, refs):
    """Why a depth text may not be accepted, or None. Every depth text, whichever field: no pricing claim (the Brief
    holds no market-implied data), no trade advice, no causal wording on fewer than two distinct cited observations
    (R16). A lexical screen: it cannot be complete."""
    if PRICING_CLAIMS.search(text):
        return "claims market pricing or expectations the Brief does not hold"
    plain = SELL_OFF.sub("", text)
    if TRADE_LANGUAGE.search(plain) or DEPTH_TRADE_ADVICE.search(plain):
        return "trade language"
    if CAUSAL_LANGUAGE.search(text) and len(set(refs)) < 2:
        return "causal wording on a single observation"
    return None


def validate_depth(narrative, packet, catalog, context):
    """The analytical-depth rules, on a narrative whose schema already holds (`narrative["depth"]`).

    Every claim cites evidence the context supplied (`catalog` is the supplied current evidence); `expectation` cites
    only scheduled events and releases the packet holds, or says `not_observed`; `prior_calls` name the carried read and
    are `not_testable` when it cannot be assessed; no claim on one observation uses causal wording; nothing claims
    market-implied pricing, which the Brief does not hold."""
    depth = narrative["depth"]
    prior = (context or {}).get("prior_state") or {}
    carried = prior.get("read") if prior.get("status") == "available" else None
    prior_refs = set(prior_values(context)) if carried else set()
    shown = set(catalog)
    events = {row["id"] for row in model_packet(packet)["events"]}
    releases = {ident for ident, row in catalog.items() if row.get("frequency") == "release"}

    def current(refs, where, minimum=0):
        refs = list(refs)
        if len(refs) < minimum:
            raise ValueError(f"{where} needs at least {minimum} cited observation")
        missing = [ref for ref in refs if ref not in shown]
        if missing:
            raise ValueError(f"unknown, unavailable, or unsupplied evidence reference at {where}: "
                             + ", ".join(sorted(missing)))

    def language(text, refs, where):
        problem = depth_language_problem(text, refs)
        if problem:
            raise ValueError(f"{where}: {problem}")

    read, rival, expectation, breaks = depth["read"], depth["rival"], depth["expectation"], depth["breaks_if"]
    # read
    if bool(read["text"].strip()) != bool(read["evidence_ids"]):
        raise ValueError("depth.read text and evidence must be both present or both empty")
    if read["carried_id"] is None:
        if read["status"] not in ("new", "not_testable"):
            raise ValueError("a read that continues no carried read can only be new or not_testable")
    else:
        if carried is None or read["carried_id"] != carried["id"]:
            raise ValueError("depth.read names an unknown carried read")
        if read["status"] == "new":
            raise ValueError("a carried read cannot be restarted as new")
    current(read["evidence_ids"], "depth.read")
    if read["text"]:
        language(read["text"], read["evidence_ids"], "depth.read")
    # rival
    if bool(rival["text"].strip()) != bool(rival["favored_by"].strip()):
        raise ValueError("depth.rival needs both the explanation and the observation that would favour it")
    if bool(rival["text"].strip()) != bool(rival["evidence_ids"]):
        raise ValueError("depth.rival text and evidence must be both present or both empty")
    if rival["text"]:
        if not read["text"]:
            raise ValueError("depth.rival competes with a read; there is none")
        current(rival["evidence_ids"], "depth.rival")
        for key in ("text", "favored_by"):
            language(rival[key], rival["evidence_ids"], f"depth.rival.{key}")
    # counterevidence: held observations that cut against the read, never the read's own support
    seen = set()
    for index, item in enumerate(depth["counterevidence"]):
        where = f"depth.counterevidence[{index}]"
        if not read["text"]:
            raise ValueError("depth.counterevidence cuts against a read; there is none")
        current([item["evidence_id"]], where)
        if item["evidence_id"] in read["evidence_ids"] or item["evidence_id"] in seen:
            raise ValueError(f"{where} cites the read's own support or repeats an observation")
        seen.add(item["evidence_id"])
        language(item["note"], [item["evidence_id"]], where)
    # changed_since: tied to deterministic comparisons exactly as `changes` is
    comparisons = ({c["id"]: c for c in (context or {}).get("comparisons", [])}
                   if prior.get("status") == "available" else {})
    seen = set()
    for index, change in enumerate(depth["changed_since"]):
        where = f"depth.changed_since[{index}]"
        comparison = comparisons.get(change["comparison_id"])
        if comparison is None or change["comparison_id"] in seen:
            raise ValueError("depth.changed_since names an unknown or repeated comparison")
        seen.add(change["comparison_id"])
        if comparison["status"] != "changed":
            raise ValueError("only a deterministic changed comparison can be interpreted as a change")
        foreign = set(change["evidence_ids"]) - {comparison.get("current_ref"), comparison.get("prior_ref")}
        if foreign:
            raise ValueError(f"{where} cites evidence outside its comparison: " + ", ".join(sorted(foreign)))
        for ref in change["evidence_ids"]:
            if ":" in ref and ref not in prior_values(context):
                raise ValueError(f"prior evidence reference not admitted at {where}: {ref}")
            if ":" not in ref and ref not in shown:
                raise ValueError(f"unknown, unavailable, or unsupplied evidence reference at {where}: {ref}")
        language(change["text"], change["evidence_ids"], where)
    # expectation: only what was scheduled or released and is held; otherwise "not observed"
    if expectation["state"] == "not_observed":
        if expectation["text"] or expectation["evidence_ids"]:
            raise ValueError("an expectation that is not observed carries no text and no evidence")
    else:
        if not expectation["text"].strip():
            raise ValueError("depth.expectation needs its text")
        current(expectation["evidence_ids"], "depth.expectation", 1)
        if not all(ref in events or ref in releases for ref in expectation["evidence_ids"]):
            raise ValueError("depth.expectation may cite only scheduled events and releases the packet holds")
        language(expectation["text"], expectation["evidence_ids"], "depth.expectation")
    if PRICING_CLAIMS.search(expectation["text"]):
        raise ValueError("depth.expectation claims market pricing or expectations the Brief does not hold")
    # breaks_if: the invalidation condition of the read itself, with a horizon
    if read["text"]:
        if not breaks["condition"].strip():
            raise ValueError("a read needs the condition that would break it")
        horizon = breaks["horizon"]
        if horizon not in HORIZONS and not EVENT_HORIZON.fullmatch(horizon):
            raise ValueError("depth.breaks_if needs a valid horizon")
        if horizon.startswith("EVENT(") and horizon[6:-1] not in events:
            raise ValueError("depth.breaks_if references unknown event horizon")
        current(breaks["evidence_ids"], "depth.breaks_if", 1)
        language(breaks["condition"], breaks["evidence_ids"], "depth.breaks_if")
    elif breaks["condition"] or breaks["horizon"] or breaks["evidence_ids"]:
        raise ValueError("depth.breaks_if breaks a read; there is none")
    # prior_calls: the verdict on the carried read, restricted exactly as a watch update is
    seen = set()
    for index, call in enumerate(depth["prior_calls"]):
        where = f"depth.prior_calls[{index}]"
        if carried is None or call["carried_id"] != carried["id"] or call["carried_id"] in seen:
            raise ValueError("depth.prior_calls names an unknown or repeated carried read")
        seen.add(call["carried_id"])
        if carried["evaluability"] != "assessable" and call["verdict"] != "not_testable":
            raise ValueError("a read without comparable current evidence can only be not_testable")
        for ref in call["evidence_ids"]:
            if ":" in ref and ref not in prior_refs:
                raise ValueError(f"prior evidence reference not admitted at {where}: {ref}")
            if ":" not in ref and ref not in shown:
                raise ValueError(f"unknown, unavailable, or unsupplied evidence reference at {where}: {ref}")
        if call["verdict"] != "not_testable" and not any(":" not in ref for ref in call["evidence_ids"]):
            raise ValueError("a verdict on a carried read must cite current evidence")
        language(call["reason"], call["evidence_ids"], where)
        if read["carried_id"] == call["carried_id"] and read["status"] != call["verdict"]:
            raise ValueError("the read's status must equal the verdict given on the read it continues")
    if carried is not None and read["carried_id"] is not None and not seen:
        raise ValueError("a carried read needs a prior_calls verdict")
    return narrative


def refuse_contradicted(narrative, packet, context, catalog):
    """Refuse a verdict that rests on a daily row admitted by `HORIZON_DAILY_ROW_CHECKED` when the closing prices say
    the opposite of it, by the judge of `verdict_check`. Only such a verdict: every other one is accepted or refused as
    without the rule. Where the judge cannot decide (its words, or a close within the SMALL magnitude) it is silent."""
    watches = {watch["id"]: watch for watch in ((context or {}).get("prior_state") or {}).get("watches", [])}
    resting = {f"watch_updates[{index}]" for index, update in enumerate(narrative["watch_updates"])
               if update["assessment"] != "unresolved" and watches[update["carried_id"]].get("horizon_refs")
               and set(update["evidence_ids"]) & set(session_rows(watches[update["carried_id"]], catalog))}
    if not resting:
        return
    for finding in verdict_check.findings(packet, narrative, context, enabled=True):
        if finding["path"] in resting:
            raise ValueError(f"a verdict on an expired watch contradicts the daily row it cites at {finding['path']}: "
                             f"{finding['status']}")


def validate_narrative(narrative, packet, context=None, schema=None, depth=None, rules=()):
    """Mechanical grounding: schema, mode, references that exist in admitted evidence and were
    actually supplied in the analyst context, numeric placeholders, and trade/current-language rules.

    `schema` is the contract actually advertised to the model; by default the edition's profile-bounded one, with the
    analytical-depth object when `depth` (default: the `depth_fields` flag) is on. The depth rules apply exactly when
    the contract holds a `depth` object. `rules` are the enabled rule names (`enabled_repairs`); only
    `HORIZON_ROWS`, `ACCEPTANCE_RULES` and the two of `language` are read here.
    """
    profile = (context or {}).get("edition") or edition_profile(packet["run"]["checkpoint"])
    schema = schema or narrative_schema(profile, depth=depth)
    with_depth = "depth" in schema.get("properties", {})
    errors = list(Draft202012Validator(acceptance_schema(schema)).iter_errors(narrative))
    if errors:
        raise ValueError("malformed narrative at " + ".".join(map(str, errors[0].absolute_path)))
    if narrative["mode"] != packet["run"]["mode"]:
        raise ValueError("sample/live narrative mode mismatch")
    if ";" in narrative["banner"]["title"]:
        raise ValueError("headline must be one claim without a semicolon")
    take = narrative["take"]
    if bool(take["text"].strip()) != bool(take["evidence_ids"]):
        raise ValueError("take text and evidence must be both present or both empty")
    catalog = evidence_catalog(model_packet(packet))
    if context is not None:
        if context.get("evidence_hash") != digest(packet):
            raise ValueError("analyst context does not match the evidence record")
        shown = supplied_ids(context)
        catalog = {ident: row for ident, row in catalog.items() if ident in shown}
    # Current-condition records cite current evidence only; continuity records may add prior refs.
    records = [narrative["banner"], *narrative["summary"], take, *narrative["watches"], narrative["character"]]
    records += [p for section in narrative["sections"].values() for p in section]
    for record in records:
        refs = set(record["evidence_ids"])
        if not refs <= catalog.keys():
            # The analyst's own identifiers: naming them costs nothing and explains the rejection.
            raise ValueError("unknown, unavailable, or unsupplied evidence reference: "
                             + ", ".join(sorted(refs - catalog.keys())))
    validate_state(narrative, context, set(catalog), {row["topic"] for row in catalog.values() if "topic" in row},
                   rules, dated=catalog if HORIZON_ROWS & set(rules) else None)
    if HORIZON_DAILY_ROW_CHECKED in rules and HORIZON_DAILY_ROW not in rules:
        refuse_contradicted(narrative, packet, context, catalog)
    if with_depth:
        validate_depth(narrative, packet, catalog, context)
    values = {ident: row for ident, row in catalog.items()}
    values.update(prior_values(context))
    records += [*narrative["relationships"], *narrative["watch_updates"], *narrative["changes"]]
    if with_depth:
        records += depth_records(narrative)
    for record in records:
        refs = set(record["evidence_ids"])
        for key in ("title", "text", "limitation", "uncertainty", "alternative", "condition",
                    "confirmation", "contradiction", "horizon", "statement", "reason", "favored_by", "note"):
            text = record.get(key, "")
            if key == "horizon" and EVENT_HORIZON.fullmatch(text):
                continue  # a reference to an admitted event (checked below), not a numeric claim: bls-event-0
            for ident in TOKEN.findall(text):
                if ident not in refs or not isinstance(values.get(ident, {}).get("value"), (int, float)):
                    raise ValueError("numeric placeholder not grounded in cited observation")
            plain = TOKEN.sub("", text)
            plain = ALLOWED_LABELS.sub("", plain)
            if re.search(r"\d|[{}]", plain):
                raise ValueError("literal numeric claim or malformed evidence placeholder")
            if packet["run"]["mode"] == "SAMPLE" and re.search(
                    r"\b(today|now|currently|this morning|live market)\b", plain, re.I):
                raise ValueError("current-language claim in sample narrative")
    if narrative["sections"]["cuttingboard"]:
        raise ValueError("Cuttingboard is quoted only by the deterministic renderer")
    admitted = {a["id"] for a in model_packet(packet)["attention"]}
    attention = narrative["attention"]
    selected = [item["id"] for item in attention]
    if not set(selected) <= admitted:
        raise ValueError("unknown attention trigger: " + ", ".join(sorted(set(selected) - admitted)))
    if len(set(selected)) != len(selected):
        raise ValueError("repeated attention trigger")
    for item in attention:
        if re.search(r"\d", ALLOWED_LABELS.sub("", item["why"])):
            raise ValueError("literal numeric claim in attention reason")
        if TRADE_LANGUAGE.search(item["why"]):
            raise ValueError("trade language in attention reason")
    if TRADE_LANGUAGE.search(SELL_OFF.sub("", take["text"])):
        raise ValueError("trade language in the take")
    for watch in narrative["watches"]:
        if watch["horizon"].startswith("EVENT("):
            event_id = watch["horizon"][6:-1]
            if event_id not in {row["id"] for row in model_packet(packet)["events"]}:
                raise ValueError("watch references unknown event horizon")
        records = [catalog[ident] for ident in watch["evidence_ids"] if ident in catalog]
        if records and all(row.get("magnitude") == "SMALL" for row in records):
            raise ValueError("SMALL observations cannot anchor a watch: " + ", ".join(watch["evidence_ids"]))
    if any(rule in rules for rule in language.RULES):
        language.check(narrative, known_rows(packet, context), rules)
    return narrative


def synthesis_packet(packet):
    """Compatibility name: the bounded projection now lives in `context.analyst_context`."""
    return analyst_context(packet)


def wire_projection():
    """The context layout the analyst reads: the exact "tabular" layout when the `context_projection` flag is on, else
    "canonical". "compact" (rounded numbers and clocks) is never what the flag selects: it is an explicit
    `construct_prompt(projection="compact")`, used by the evaluation harness."""
    return "tabular" if experiments.analysis_enabled("context_projection") else "canonical"


def projection_record(wire):
    """What the request was built under that differs from the default, for the attempt record: `context_projection`
    when the layout actually sent is not the canonical one, `depth_fields` when the analytical-depth contract was sent,
    and the switched edits its system prompt carried (`wording.RECORDS`).
    Flags off, `{}`: every attempt record is exactly what it was before either existed, and an absent key means the
    default (canonical layout, v2 contract)."""
    applied = wire.get("context_projection", "canonical")
    record = {} if applied == "canonical" else dict(context_projection=applied)
    return dict(record, **depth_record(wire.get("depth_fields")), **wording.record(wording.recorded(wire)))


def recorded_projection(attempt):
    """The layout an attempt's request was built with, read from the attempt's own record (never from today's flag).

    An attempt records `context_projection` only when the layout was not the canonical one, so an attempt without the
    key is canonical by definition: every attempt written before the layout existed, and every one written with the
    flag off. A value that is not a known layout is refused with a readable reason rather than guessed."""
    if not isinstance(attempt, dict):
        raise ValueError("the attempt record is not on file, so the layout it was sent under is unknown")
    if "context_projection" not in attempt:
        return "canonical"
    recorded = attempt["context_projection"]
    if not isinstance(recorded, str) or recorded not in CONTEXT_PROJECTIONS:
        raise ValueError(f"the attempt records an unknown context layout ({recorded!r}); it cannot be rebuilt")
    return recorded


def depth_instructions():
    """The analytical-depth addendum to the system prompt (`prompts/synthesis-depth.md`), read only when asked for."""
    return (ROOT / "prompts/synthesis-depth.md").read_text()


def recorded_depth(attempt):
    """Whether an attempt's request carried the analytical-depth addendum and schema, from its own record. An
    attempt without `depth_fields` is a v2 request by definition (every record written before the flag existed, and
    every one written with it off)."""
    if not isinstance(attempt, dict):
        raise ValueError("the attempt record is not on file, so the contract it was sent under is unknown")
    recorded = attempt.get("depth_fields", False)
    if recorded is not True and recorded is not False:
        raise ValueError(f"the attempt records an unknown depth setting ({recorded!r}); it cannot be rebuilt")
    return recorded


def depth_record(depth):
    return dict(depth_fields=True) if depth else {}


def recorded_wording(attempt):
    """The switched edits of the system prompt an attempt was sent with (`wording.PARTS`), from its own record."""
    return wording.recorded(attempt)


def construct_prompt(packet, full=False, context=None, include_schema=True, projection=None, report=None,
                     depth=None, wording_parts=None):
    """Default payload is the saved analyst context (bounded projection accepted on 2026-09-08).

    `context` is the exact saved artifact when the caller persisted one; otherwise it is built here.
    `full` reproduces the original evidence-plus-catalog payload for diagnostics.
    OpenRouter retains a schema copy, in the same factored form `response_format` enforces: run
    34278983083 failed banner schema validation with strict response_format but no copy. The
    isolated CLI supplies its contract through --json-schema and opts out of the duplicate copy.
    `projection` (default: `wire_projection()`) changes only the layout of the user message, never the saved
    context; the layout actually applied is written to `report["context_projection"]` when a dict is supplied.
    `depth` (default: the `depth_fields` flag) appends the analytical-depth addendum to the system prompt and extends
    the schema copy with the depth object; `report["depth_fields"]` is set to True when it was used. Off,
    the request is byte for byte the v2 request. The `full` diagnostic payload never carries it.
    `wording_parts` (default: what is switched on, `wording.asked`) edit the system prompt in place, nothing else; the
    report names each one used (`wording.RECORDS`). A set that cannot be made leaves the prompt as committed, unless it
    was given here: a request that cannot be rebuilt as recorded is an error. `full` carries only the synopsis edits.
    """
    depth = (depth_enabled() if depth is None else depth) and not full
    base = (ROOT / "prompts/synthesis.md").read_text()
    if wording_parts is None:
        listed = enabled_repairs() if experiments.analysis_enabled("validator_wording") else ()
        parts = wording.asked(listed)
        instructions, used = wording.switched(base, parts & {"synopsis"} if full else parts)
    else:
        instructions, used = wording.compose(base, wording_parts), wording_parts
    if depth:
        instructions = instructions.rstrip("\n") + "\n\n" + depth_instructions()
    if report is not None and depth:
        report["depth_fields"] = True
    if report is not None:
        report.update(wording.record(used))
    profile = edition_profile(packet["run"]["checkpoint"])
    if full:
        model_view = model_packet(packet)
        catalog = {ident: compact_model_record(row) for ident, row in evidence_catalog(model_view).items()}
        projected = dict(evidence=model_view, catalog=catalog)
        limit = 120_000
    else:
        context = context if context is not None else analyst_context(packet, profile)
        projected, applied = project_context(context, projection or wire_projection())
        if report is not None:
            report["context_projection"] = applied
        raised = profile.get("input_limit_raised_bytes") if experiments.analysis_enabled("raised_input_limit") else None
        limit = min(120_000, max(profile["input_limit_bytes"], raised or 0))
    if include_schema:
        schema = NARRATIVE_SCHEMA if full else narrative_schema(context.get("edition") or profile, depth=depth)
        projected["output_schema"] = factored_transport_schema(schema)
    user = compact_json(projected)
    size = len(user.encode())
    sections = {key: len(compact_json(value).encode()) for key, value in projected.items()}
    largest = ", ".join(f"{key}={value}" for key, value in
                         sorted(sections.items(), key=lambda item: item[1], reverse=True)[:3])
    print(f"Synthesis packet: {size} bytes; largest sections: {largest}", flush=True)
    if size > limit:
        # Never truncate: a context that cannot fit its edition budget fails with diagnostics.
        raise ValueError(f"bounded synthesis packet exceeds the {profile['profile']} edition budget: "
                         f"{size} bytes > {limit}; largest sections: {largest}")
    return instructions, user


class ProviderFailure(ValueError):
    """A failure of the provider exchange, classified where it arose (MI-BRIEF-HARDENING-03).

    `kind` is the one class the exchange assigns, never inferred from the message afterwards:
    `transient` (a status in `TRANSIENT_OPENROUTER_STATUS`: 408, 429, 500, 502, 503, 504, the edge outages 520-524 and
    the provider's overload 529; a refused, cut or timed-out connection), `unusable` (a response that arrived but holds
    no usable synthesis), `credit` (HTTP 402, the allowance is spent), `authentication` (HTTP 401/403) and
    `configuration` (any other 4xx, a retired model endpoint). A failure with no kind, including any other status such
    as a 501, 505, 525 or 599, is unclassified. Whether a class may publish an evidence-only page is decided by the
    caller from an explicit list, so an unclassified failure fails closed."""
    kind = None

    def __init__(self, message, kind=None):
        super().__init__(message)
        if kind is not None:
            self.kind = kind


def failure_kind(exc):
    """The class the provider exchange assigned to `exc`, or None (unclassified, including every plain ValueError)."""
    return exc.kind if isinstance(exc, ProviderFailure) else None


def _carried(exc, message=None):
    """`exc` re-raised under a new message with the class it was assigned."""
    return ProviderFailure(message if message is not None else str(exc), failure_kind(exc))


class _TransientOpenRouterError(ProviderFailure):
    kind = "transient"


class _GrammarRateLimitError(ProviderFailure):
    """The exact Anthropic grammar-compilation rate-limit 400 (`GRAMMAR_RATE_LIMIT`): the one provider error that
    earns one delayed retry of the identical request. Carries the sanitized status and error for provenance."""
    kind = "transient"

    def __init__(self, status, error):
        self.status = status
        self.error = error
        super().__init__(f"OpenRouter HTTP {status}; "
                         f"diagnostic={canonical({'http_status': status, 'error': error})}")


class _AnthropicUnavailableError(_TransientOpenRouterError):
    """The exact OpenRouter 503 relay of Anthropic's "Service temporarily unavailable" (`ANTHROPIC_UNAVAILABLE_503`).
    A transient failure like any other — same message, same handling — except as the first request of a hooked
    synthesis, where it earns one delayed retry of the identical request. Carries the sanitized status and error."""

    def __init__(self, status, error):
        self.status = status
        self.error = error
        super().__init__(f"OpenRouter transient HTTP {status}; "
                         f"diagnostic={canonical({'http_status': status, 'error': error})}")


class _ModelUnavailableError(ProviderFailure):
    """OpenRouter reports the requested model has no eligible endpoint: the explicit "no endpoints
    found" 404 (never a bare or unrelated 404), a routing failure that precedes any billable
    generation, and the one condition eligible for a bounded model failover. OpenRouter's own `models`
    array does not recover from it — a "no endpoints" 404 halts that chain — so failover is made
    explicitly. Carries the sanitized status and error for truthful provenance. With no fallback left it is a
    configuration fault (the pinned model has no endpoint), not an outage."""
    kind = "configuration"

    def __init__(self, status, error):
        self.status = status
        self.error = error
        super().__init__(f"OpenRouter HTTP {status}; "
                         f"diagnostic={canonical({'http_status': status, 'error': error})}")


def _openrouter_post(payload, api_key, timeout=180):
    request = Request(OPENROUTER_URL, data=compact_json(payload).encode("utf-8"), headers={
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://dwats250.github.io/market-brief/",
        "X-Title": "Market Brief",
        "X-OpenRouter-Metadata": "enabled",
    }, method="POST")
    try:
        with urlopen(request, timeout=timeout) as response:
            body = response.read(2_000_001)
            result = json.loads(body.decode("utf-8"))
            if isinstance(result, dict):
                result["_market_brief_transport"] = {
                    "http_status": response.status,
                    "response_bytes": len(body),
                }
            return result
    except HTTPError as exc:
        if exc.code in {401, 403}:
            raise ProviderFailure("OpenRouter authentication failed", "authentication") from None
        received = []
        error = _safe_error(exc, received=received)  # reads the body once; reused for every diagnostic below
        diagnostic = canonical({"http_status": exc.code, "error": error})
        if exc.code == ANTHROPIC_UNAVAILABLE_503["status"] and _is_anthropic_unavailable(received):
            raise _AnthropicUnavailableError(exc.code, error) from None
        if exc.code in TRANSIENT_OPENROUTER_STATUS:
            raise _TransientOpenRouterError(f"OpenRouter transient HTTP {exc.code}; "
                                            f"diagnostic={diagnostic}") from None
        if exc.code == 404 and _is_model_unavailable(error):
            # "No endpoints found for <model>": model unavailable before any generation is billed. A
            # bare or unrelated 404 is not this condition and falls through to fail closed with no fallback.
            raise _ModelUnavailableError(exc.code, error) from None
        if exc.code == 400 and _is_grammar_rate_limit(error):
            raise _GrammarRateLimitError(exc.code, error) from None
        # 402: the allowance is spent (every later request fails alike until it is topped up). Any other 4xx is a
        # request the provider will not accept as sent: a fault to fix, not an outage. Anything else is unclassified.
        kind = "credit" if exc.code == 402 else "configuration" if 400 <= exc.code < 500 else None
        raise ProviderFailure(f"OpenRouter HTTP {exc.code}; diagnostic={diagnostic}", kind) from None
    except (URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError, RecursionError,
            http.client.HTTPException):
        # HTTPException covers a body cut off mid-read (IncompleteRead) and an unparseable status line: faults after
        # the request left, handled like any transport failure (no automatic paid retry).
        raise _TransientOpenRouterError("OpenRouter network or response failure") from None


def _printable(text, limit):
    """The provider's message made safe to log and save: whitespace becomes one space, other non-printables go, then
    bounded."""
    text = "".join(ch if ch.isprintable() else " " if ch.isspace() else "" for ch in text)
    return " ".join(text.split())[:limit]


def _provider_message(raw):
    """The provider's own error message inside OpenRouter's `metadata.raw` (for example Anthropic's "The compiled
    grammar is too large…"), bounded and printable. Nothing else from the provider body is kept, and a raw that is
    not the provider's JSON error, or cannot be read at all, yields nothing."""
    message = _raw_provider_message(raw)
    return _printable(message, 300) if message is not None else None


def _raw_provider_message(raw):
    """The provider's own error message inside `metadata.raw`, exactly as sent, or None."""
    try:
        raw = json.loads(raw) if isinstance(raw, str) else raw
    except (ValueError, RecursionError):
        return None
    error = raw.get("error") if isinstance(raw, dict) else None
    message = error.get("message") if isinstance(error, dict) else None
    return message if isinstance(message, str) else None


def _safe_error(exc, limit=20_000, received=None):
    """Run 34486249474 recorded only `OpenRouter HTTP 400`, and G2.5 (2026-09-25) only "Provider returned error".
    Keep the documented error code, a bounded message, provider labels and the provider's own bounded error
    message; never the rest of the raw provider body, headers or IDs. `received`, when given, collects the parsed
    body for an exact classifier; it is never saved or logged."""
    try:
        body = json.loads(exc.read(limit).decode("utf-8"))
        if received is not None:
            received.append(body)
        error = body["error"]
        code, message, metadata = error.get("code"), error.get("message"), error.get("metadata")
    except (AttributeError, OSError, UnicodeError, ValueError, KeyError, TypeError, RecursionError,
            http.client.HTTPException):
        # An error body cut off mid-read is unreadable, not a crash: the status alone classifies the failure.
        return "unknown"
    result = {}
    if type(code) in (int, float):
        result["code"] = code
    # OpenRouter's own message and labels keep their original truncation (the no-endpoint classifier reads them);
    # only lone surrogates, which cannot be saved, are dropped.
    if isinstance(message, str):
        result["message"] = message[:300].encode("utf-8", "ignore").decode("utf-8")
    if isinstance(metadata, dict):
        result["metadata"] = {key: metadata[key][:80].encode("utf-8", "ignore").decode("utf-8")
                              for key in ("provider_name", "error_type", "provider_code")
                              if isinstance(metadata.get(key), str)}
        detail = _provider_message(metadata.get("raw"))
        if detail:
            result["metadata"]["provider_message"] = detail
    return result or "unknown"


def _is_model_unavailable(error):
    """Classify a 404 as model-unavailable only from the explicit 'no endpoints found' message on the
    sanitized error; a bare, unreadable, or unrelated 404 is not this condition. Reads the already
    length-bounded `_safe_error` output (which keeps at most the provider's own bounded message) — never the raw
    response body."""
    message = error.get("message") if isinstance(error, dict) else None
    return isinstance(message, str) and bool(NO_ENDPOINT_404.search(message))


def _is_grammar_rate_limit(error):
    """The exact OpenRouter relay of Anthropic's grammar-compilation rate limit, read from the sanitized error: code
    400, OpenRouter's "Provider returned error", provider Anthropic, and the provider's message matching
    `GRAMMAR_RATE_LIMIT` in full. Anything else, a near match included, is not this condition."""
    if not isinstance(error, dict):
        return False
    metadata = error.get("metadata")
    message = metadata.get("provider_message") if isinstance(metadata, dict) else None
    return (type(error.get("code")) is int and error["code"] == 400
            and error.get("message") == "Provider returned error"
            and metadata.get("provider_name") == "Anthropic"
            and isinstance(message, str) and bool(GRAMMAR_RATE_LIMIT.fullmatch(message)))


def _is_anthropic_unavailable(received):
    """The exact OpenRouter 503 relay of Anthropic's "Service temporarily unavailable", read from the body as received
    (never the sanitized copy, which normalizes whitespace and drops characters): integer code 503, OpenRouter's
    "Provider returned error", provider Anthropic, and the provider's own message, each equal in full. A missing,
    unreadable or near-matching field is not this condition."""
    body = received[0] if len(received) == 1 else None
    error = body.get("error") if isinstance(body, dict) else None
    metadata = error.get("metadata") if isinstance(error, dict) else None
    if not isinstance(metadata, dict):
        return False
    expected = ANTHROPIC_UNAVAILABLE_503
    return (type(error.get("code")) is int and error["code"] == expected["code"]
            and error.get("message") == expected["message"]
            and metadata.get("provider_name") == expected["provider_name"]
            and _raw_provider_message(metadata.get("raw")) == expected["provider_message"])


def _safe_usage(response):
    """Keep accounting, including reasoning counts; never infer missing detail as zero."""
    usage = response.get("usage") or {}
    if not isinstance(usage, dict):
        return {}
    result = {key: usage[key] for key in ("prompt_tokens", "completion_tokens", "total_tokens", "cost")
              if type(usage.get(key)) in (int, float)}
    for group, keys in {
        "completion_tokens_details": ("reasoning_tokens", "text_tokens",
                                      "accepted_prediction_tokens", "rejected_prediction_tokens"),
        "prompt_tokens_details": ("cached_tokens", "cache_write_tokens"),
        "cost_details": ("upstream_inference_cost", "upstream_inference_prompt_cost",
                         "upstream_inference_completions_cost"),
    }.items():
        details = usage.get(group)
        if isinstance(details, dict):
            result[group] = {key: details[key] for key in keys if type(details.get(key)) in (int, float)}
    total = result.get("completion_tokens")
    reasoning = result.get("completion_tokens_details", {}).get("reasoning_tokens")
    if total is not None and reasoning is not None and 0 <= reasoning <= total:
        # An accounting residual, not a tokenizer measurement of message.content.
        result["non_reasoning_completion_tokens"] = total - reasoning
    return result


def _healing_diagnostic(response):
    metadata = response.get("openrouter_metadata") or {}
    pipeline = metadata.get("pipeline") if isinstance(metadata, dict) else None
    if not isinstance(pipeline, list):
        return None
    return [{"type": "response_healing", "data": {
        key: value for key, value in (stage.get("data") or {}).items()
        if key in {"healed", "improved", "original_length", "healed_length", "input_length", "output_length",
                   "original_content_length", "healed_content_length"} and type(value) in (int, float, bool)}}
        for stage in pipeline if isinstance(stage, dict) and stage.get("type") == "response_healing"
        and isinstance(stage.get("data"), dict)]


def _text_parts(content):
    """The text of a list-form message content; parts that are not text objects contribute nothing."""
    return "".join(part["text"] for part in content if isinstance(part, dict) and isinstance(part.get("text"), str))


def _openrouter_diagnostic(response, message=None, content=None):
    choices = response.get("choices") if isinstance(response, dict) else None
    choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
    message = message if isinstance(message, dict) else (choice.get("message") or {})
    if content is None and isinstance(message, dict):
        content = message.get("content")
        if isinstance(content, list):
            content = _text_parts(content)
    transport = response.get("_market_brief_transport", {}) if isinstance(response, dict) else {}
    return canonical({
        "http_status": transport.get("http_status", "unknown"),
        "response_bytes": transport.get("response_bytes", "unknown"),
        "response_keys": sorted(key for key in response if not key.startswith("_"))
        if isinstance(response, dict) else [],
        "choice_keys": sorted(choice) if isinstance(choice, dict) else [],
        "message_keys": sorted(message) if isinstance(message, dict) else [],
        "finish_reason": choice.get("finish_reason", "unknown") if isinstance(choice, dict) else "unknown",
        "content_type": type(content).__name__ if content is not None else "missing",
        "content_bytes": len(content.encode("utf-8")) if isinstance(content, str) else 0,
        "usage": _safe_usage(response) if isinstance(response, dict) else {},
        "response_id": response.get("id"),
        "resolved_model": response.get("model", "unknown"),
        "native_finish_reason": choice.get("native_finish_reason", "unknown"),
        "response_healing": _healing_diagnostic(response),
        "provider": response.get("provider", "unknown") if isinstance(response, dict) else "unknown",
        "metadata_keys": sorted(response.get("openrouter_metadata", {}))
        if isinstance(response, dict) and isinstance(response.get("openrouter_metadata"), dict) else [],
    })


def _openrouter_narrative(response):
    # Every shape is checked before it is read: a malformed 200 is a rejection of the paid attempt, never a crash.
    if not isinstance(response, dict):
        raise ValueError(f"OpenRouter returned a malformed response ({type(response).__name__} body)")
    if response.get("error"):
        raise ValueError("OpenRouter returned an error")
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("OpenRouter returned no synthesis choice")
    if not isinstance(choices[0], dict):
        raise ValueError(f"OpenRouter returned a malformed synthesis choice ({type(choices[0]).__name__}); "
                         f"diagnostic={_openrouter_diagnostic(response)}")
    if choices[0].get("finish_reason") == "length":
        diagnostic = _openrouter_diagnostic(response)
        raise ValueError("OpenRouter synthesis output budget exhausted (finish_reason=length); "
                         f"structured output rejected before validation; diagnostic={diagnostic}")
    message = choices[0].get("message") or {}
    if not isinstance(message, dict):
        raise ValueError(f"OpenRouter returned a malformed synthesis message ({type(message).__name__}); "
                         f"diagnostic={_openrouter_diagnostic(response)}")
    if message.get("refusal"):
        raise ValueError("OpenRouter refused synthesis")
    content = message.get("content")
    if isinstance(content, list):
        content = _text_parts(content)
    if not isinstance(content, str) or not content:
        diagnostic = _openrouter_diagnostic(response, message)
        raise ValueError("OpenRouter returned no structured synthesis; "
                         f"diagnostic={diagnostic}")
    content = content.strip()
    if content.startswith("```") and content.endswith("```"):
        content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content, flags=re.I)
    try:
        return json.loads(content)
    except json.JSONDecodeError:
        diagnostic = _openrouter_diagnostic(response, message, content)
        raise ValueError("OpenRouter returned malformed structured synthesis; "
                         f"diagnostic={diagnostic}") from None


def synthesize_openrouter(packet, api_key=None, requester=_openrouter_post, sleeper=None, full=False,
                          context=None, on_request=None):
    """One structured synthesis through OpenRouter.

    `on_request(attempt)` runs once, immediately before the first provider request is sent; if it raises, nothing
    is sent. It runs once more only before the one retry (the grammar rate limit or Anthropic's exact 503),
    describing that second request; if it raises then, the retry is not sent. A failure after a request was sent
    carries `attempt` on the exception: what was requested and, when a response arrived, its usage and cost, so a
    paid rejection is accounted as truthfully as an acceptance. `sleeper` takes the retry's one wait (`time.sleep`
    unless injected).
    """
    attempt = {}
    try:
        return _synthesize_openrouter(packet, api_key, requester, sleeper or sleep, full, context, on_request,
                                      attempt)
    except ValueError as exc:
        if attempt.get("attempts"):
            exc.attempt = attempt
        raise


def _synthesize_openrouter(packet, api_key, requester, sleeper, full, context, on_request, attempt):
    api_key = api_key or os.environ.get("OPENROUTER_API_KEY")
    if not api_key:
        raise ValueError("OpenRouter credentials are not configured")
    wire = {}
    system, user = construct_prompt(packet, full=full, context=context, report=wire)
    profile = edition_profile(packet["run"]["checkpoint"])
    analyst = analyst_model()
    rules = enabled_repairs()  # a configuration fault fails here, before anything is paid for
    # The provider-enforced schema is the same factored form the prompt copy carries: the inlined contract,
    # small enough for Anthropic's strict-grammar compiler. `schema_hash` below records exactly this wire form.
    schema = factored_transport_schema(
        NARRATIVE_SCHEMA if full else narrative_schema((context or {}).get("edition") or profile))
    requested_at = datetime.now(timezone.utc).isoformat()
    # No sampling parameters: the Anthropic endpoints advertise none, and require_parameters would
    # otherwise leave no eligible provider. Bounds are enforced locally, not by the wire schema. The
    # provider is a hard allowlist of exactly one approved endpoint, Anthropic direct: it is the endpoint
    # whose strict-grammar acceptance of this schema is on record, `require_parameters` treats
    # `response_format` as a soft preference and cannot hold a strict request on a structured-output
    # endpoint by itself, and a base slug in `order` never selects the `anthropic/fast` service tier.
    # `order:["anthropic"]` with allow_fallbacks disabled cannot silently escape to an unverified
    # provider — the 2026-09-17 "Claude Platform on AWS" 400 was such an escape, on Fable 5, under PR
    # #27's since-removed `models` array. Every attempt shares this payload; only `model` changes
    # between the primary and any one fallback, so the bounded Fable 5 fallback is pinned identically.
    base_payload = dict(max_tokens=profile["max_output_tokens"],
                        messages=[{"role": "system", "content": system},
                                  {"role": "user", "content": user}],
                        plugins=[{"id": "response-healing"}],
                        provider={"order": ["anthropic"], "allow_fallbacks": False,
                                  "require_parameters": True},
                        response_format={"type": "json_schema", "json_schema": {
                            "name": "market_brief_narrative", "strict": True, "schema": schema}},
                        reasoning={"effort": profile["reasoning_effort"], "exclude": True})
    fallback_model = analyst["fallback_model"]
    # One paid generation per checkpoint. Attempt the configured primary; if and only if OpenRouter
    # reports it has no eligible endpoint (the explicit "no endpoints found" 404 — a routing failure
    # before any billing), make one bounded fallback attempt with the configured Fable 5 endpoint. A
    # bare or unrelated 404, transient 5xx/429, malformed 400, auth, and our own grounding/continuity
    # rejection downstream all fail closed with no second call —
    # a billable generation is never retried automatically. Model failover is kept semantically separate
    # from that transient handling and admits at most one narrative. The only other second request is one
    # retry of the first, for the exact grammar-rate-limit 400 (after a minute) or Anthropic's exact
    # "Service temporarily unavailable" 503 (after ten seconds): the identical payload, same model, once, and
    # only once that request is accounted through `on_request`. Never both: there is no third request.
    attempt.update(route="openrouter", provider="OpenRouter", model=analyst["model"], model_source=analyst["source"],
                   fallback_model=fallback_model, requested_model=analyst["model"], profile=profile["profile"],
                   requested_at=requested_at, attempts=0, input_bytes=len(user.encode()), schema_hash=digest(schema),
                   prompt_hash=digest(dict(system=system, user=user)), evidence_hash=digest(packet))
    # Recorded only when the request differs from the default (flags off: the record is unchanged).
    attempt.update(projection_record(wire))

    def send(model):
        attempt.update(requested_model=model, attempts=attempt["attempts"] + 1)
        return requester(dict(base_payload, model=model), api_key)

    if on_request is not None:
        # The paid-attempt boundary: before the first request is sent, described as that request.
        on_request(dict(attempt, attempts=1))
    primary_failure = None
    requested_model = analyst["model"]

    def retried(key, exc, delay):
        # The one second request after a recognized first failure: the identical payload and model, recorded under
        # `key`. It is the last request whatever it returns: no third request, no fallback, no other retry.
        attempt[key] = dict(first=dict(model=requested_model, status=exc.status, error=exc.error),
                            delay_seconds=delay, model=requested_model, outcome="pending")
        # Accounted durably before the wait and the request: if this raises, the retry is never sent.
        try:
            on_request(dict(attempt, attempts=2, **{key: dict(attempt[key])}))
        except ValueError:
            attempt[key]["outcome"] = "not sent"
            raise
        sleeper(delay)
        try:
            served = send(requested_model)
        except ValueError as exc2:
            attempt[key]["outcome"] = "failed"
            if isinstance(exc2, _TransientOpenRouterError):
                raise
            raise _carried(exc2) from None  # a rate limit or 404 the second time: no third request
        attempt[key]["outcome"] = "response"
        return served

    try:
        try:
            response = send(requested_model)
        except _GrammarRateLimitError as exc:
            # Anthropic refused to compile the grammar before generating anything. Without an accounting hook the
            # second request could not be recorded first, so it fails closed as any other 400.
            if on_request is None:
                raise _carried(exc) from None
            response = retried("grammar_retry", exc, GRAMMAR_RETRY_DELAY_SECONDS)
        except _AnthropicUnavailableError as exc:
            # Anthropic's own transient unavailability, relayed exactly. Without an accounting hook it stays the
            # transient failure it always was (the outer handler below).
            if on_request is None:
                raise
            response = retried("unavailable_retry", exc, UNAVAILABLE_RETRY_DELAY_SECONDS)
    except _TransientOpenRouterError as exc:
        raise ProviderFailure(f"OpenRouter transport failure; no automatic paid retry; cause={exc}",
                              "transient") from None
    except _ModelUnavailableError as exc:
        if not fallback_model:
            raise _carried(exc) from None
        primary_failure = dict(model=requested_model, status=exc.status, error=exc.error)
        attempt.update(primary_failure=primary_failure)
        requested_model = fallback_model
        try:
            response = send(requested_model)
        except _TransientOpenRouterError as exc2:
            raise ProviderFailure(f"OpenRouter transport failure; no automatic paid retry; cause={exc2}",
                                  "transient") from None
        except _ModelUnavailableError as exc2:
            raise _carried(exc2) from None
    fallback_used = primary_failure is not None
    if isinstance(response, dict):
        # A generation came back: what it cost is known whatever the local validation says about it.
        choices = response.get("choices")
        served = choices[0] if isinstance(choices, list) and choices else {}
        attempt.update(fallback_used=fallback_used, resolved_model=response.get("model", requested_model),
                       provider_route=response.get("provider", "unknown"), response_id=response.get("id"),
                       finish_reason=served.get("finish_reason", "unknown") if isinstance(served, dict) else "unknown",
                       usage=_safe_usage(response))
    try:
        returned = _openrouter_narrative(response)
    except ValueError as exc:
        # A response arrived and holds no usable synthesis: a failed paid attempt, classed as such.
        raise ProviderFailure(str(exc), "unusable") from None
    narrative, repairs = repair_citations(returned, None if full else context, rules)
    narrative, mended = mend_language(narrative, packet, None if full else context, rules)
    repairs = repairs + mended
    attempt.update(repairs=repairs)
    try:
        narrative, withheld = admit_narrative(narrative, packet, None if full else context,
                                              NARRATIVE_SCHEMA if full else None, rules)
        repairs = repairs + withheld
    except ValueError as exc:
        diagnostic = _openrouter_diagnostic(response)
        # The archived diagnostic is the response as returned, never the rewritten copy.
        raise NarrativeRejected(f"{exc}; diagnostic={diagnostic}", returned) from None
    safe_usage = _safe_usage(response)
    choice = (response.get("choices") or [{}])[0]
    finish_reason = choice.get("finish_reason", "unknown") if isinstance(choice, dict) else "unknown"
    provider_route = response.get("provider", "unknown")
    resolved_model = response.get("model", requested_model)
    fallback_suffix = f" fallback<-{primary_failure['model']}" if fallback_used else ""
    if safe_usage:
        print("Synthesis usage: " + " ".join(f"{key}={value}" for key, value in safe_usage.items())
              + f" finish={finish_reason} provider={provider_route} model={resolved_model}{fallback_suffix}",
              flush=True)
    else:
        print(f"Synthesis usage: unavailable finish={finish_reason} provider={provider_route}{fallback_suffix}",
              flush=True)
    return narrative, dict(route="openrouter", provider="OpenRouter", model=analyst["model"],
                           model_source=analyst["source"], fallback_model=fallback_model,
                           fallback_used=fallback_used, primary_failure=primary_failure,
                           requested_model=requested_model, profile=profile["profile"],
                           max_output_tokens=profile["max_output_tokens"],
                           reasoning_effort=profile["reasoning_effort"], attempts=attempt["attempts"],
                           input_bytes=len(user.encode()), output_bytes=len(canonical(narrative).encode()),
                           resolved_model=resolved_model, provider_route=provider_route,
                           finish_reason=finish_reason,
                           diagnostic=json.loads(_openrouter_diagnostic(response)),
                           requested_at=requested_at, response_id=response.get("id"), usage=safe_usage,
                           repairs=repairs,
                           schema_hash=digest(schema),
                           prompt_hash=digest(dict(system=system, user=user)), evidence_hash=digest(packet),
                           **{key: attempt[key] for key in RETRY_RECORDS if key in attempt},
                           **{key: attempt[key] for key in ("context_projection", "depth_fields",
                                                            *wording.RECORDS.values())
                              if key in attempt})


def synthesize(packet, runner=subprocess.run, full=False, context=None, on_request=None):
    """One synthesis from the configured analyst; `on_request` as in `synthesize_openrouter`."""
    if os.environ.get("OPENROUTER_API_KEY"):
        return synthesize_openrouter(packet, full=full, context=context, on_request=on_request)
    executable = shutil.which("claude")
    if not executable:
        raise ValueError("Claude CLI is not installed")
    wire = {}
    system, user = construct_prompt(packet, full=full, context=context, include_schema=False, report=wire)
    analyst = analyst_model()
    rules = enabled_repairs()
    profile = edition_profile(packet["run"]["checkpoint"])
    schema = NARRATIVE_SCHEMA if full else narrative_schema((context or {}).get("edition") or profile)
    argv = [executable, "--print", "--safe-mode", "--tools", "", "--strict-mcp-config",
            "--mcp-config", '{"mcpServers":{}}', "--disable-slash-commands",
            "--no-session-persistence", "--setting-sources", "", "--output-format", "json",
            "--model", analyst["cli_model"], "--system-prompt", system,
            "--json-schema", compact_json(transport_schema(schema))]
    # Retain existing auth location, not unrelated provider credentials or project environment.
    env = {k: v for k, v in os.environ.items() if k in
           {"HOME", "PATH", "LANG", "USER", "SHELL", "XDG_CONFIG_HOME", "SSL_CERT_FILE"}}
    with tempfile.TemporaryDirectory(prefix="market-brief-model-") as isolated:
        if on_request is not None:
            # The layout actually sent is on the attempt record whichever route sends it (absent: canonical).
            on_request(dict(route="claude-cli", requested_model=analyst["cli_model"], profile=profile["profile"],
                            attempts=1, **projection_record(wire)))
        try:
            result = runner(argv, input=user, text=True, capture_output=True,
                            timeout=180, cwd=isolated, env=env, check=False)
        except (subprocess.TimeoutExpired, OSError):
            raise ValueError("Claude invocation unavailable or timed out") from None
    if result.returncode != 0 or len(result.stdout) > 2_000_000:
        raise ValueError("Claude invocation failed; check existing login/network outside the report")
    try:
        envelope = json.loads(result.stdout)
        if envelope.get("is_error"):
            raise ValueError("Claude returned an error")
        narrative = envelope.get("structured_output")
        if narrative is None:
            narrative = json.loads(envelope.get("result", ""))
    except (json.JSONDecodeError, TypeError, AttributeError):
        raise ValueError("Claude did not return a structured narrative") from None
    models = list(envelope.get("modelUsage", {}).keys())
    provenance = projection_record(wire)
    try:
        repaired, repairs = repair_citations(narrative, None if full else context, rules)
        repaired, mended = mend_language(repaired, packet, None if full else context, rules)
        repairs = repairs + mended
        validated, withheld = admit_narrative(repaired, packet, None if full else context, schema, rules)
        repairs = repairs + withheld
    except (TypeError, AttributeError):
        raise ValueError("Claude did not return a structured narrative") from None
    except ValueError as exc:
        rejection = NarrativeRejected(str(exc), narrative)
        if provenance:
            # Only when a flag recorded something: a paid rejection keeps the layout it was sent under.
            rejection.attempt = dict(route="claude-cli", requested_model=analyst["cli_model"],
                                     profile=profile["profile"], attempts=1, **provenance)
        raise rejection from None
    return validated, dict(route="claude-cli", requested_model=analyst["cli_model"], profile=profile["profile"],
                           resolved_models=models or ["not exposed"], repairs=repairs,
                           schema_hash=digest(transport_schema(schema)),
                           prompt_hash=digest(dict(system=system, user=user)),
                           evidence_hash=digest(packet), **provenance)
