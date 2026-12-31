"""The analyst reads exactly one saved, bounded projection of the admitted evidence.

`model_packet` remains the authority filter (permitted sources, usable rows) for both this
projection and the validator; this module only changes the shape the model reads and records
which facts were supplied so that references can be checked against the exact context used.
"""

import json
import re

from . import ex_dates, experiments, payout_coverage, payouts
from .evidence import (
    ISSUER_FIELDS,
    MODEL_CONTEXT_FIELDS,
    MODEL_EVENT_FIELDS,
    RELEASE_FIELDS,
    ROOT,
    canonical,
    digest,
    evidence_catalog,
    model_packet,
    read_json,
)

CONTEXT_SCHEMA = "market-brief.analyst-context.v1"
ANCHOR_TOPICS = ("SPY", "QQQ", "GLD", "US 2Y", "US 5Y", "US 10Y", "US 30Y", "US 2s10s", "US 5s30s")
# The curve record the analyst reads beside the rows it cites: read-only, never evidence (`curve.py`).
CURVE_FIELDS = ("label", "sentence", "note", "pair", "inputs", "observed_at", "prior_observed_at", "freshness",
                "reason", "release_note")
# Metrics that describe the current window; large dated background (20-session returns, 50DMA
# distances, spreads) is kept only when an anchor, a carried record, a trigger, or leadership cites it.
CURRENT_METRICS = {"daily return", "premarket return", "intraday return", "daily yield change",
                   "daily real yield change", "daily inflation compensation change"}


def editions_config():
    return read_json(ROOT / "config/editions.json")


def edition_profile(checkpoint, config=None):
    """The edition's budget profile plus its editorial guidance, from one small configuration.

    Only synthesis checkpoints have a profile; a deterministic refresh never reaches the analyst.
    """
    config = config or editions_config()
    edition = config["editions"].get(checkpoint)
    if edition is None:
        raise ValueError(f"{checkpoint} is a deterministic checkpoint without a synthesis profile")
    profile = config["profiles"][edition["profile"]]
    return dict(checkpoint=checkpoint, profile=edition["profile"], words=edition["words"],
                guidance=edition["guidance"], **profile)
HISTORY_ERROR = re.compile(r"^(?P<symbol>[A-Z][\w.-]*): invalid/incomplete historical context \((?P<reason>.*)\)$")
# A release value adds the month it measures (and a revision its month and estimates); no other row has those fields.
FACT_FIELDS = ("id", "metric", "value", "unit", "magnitude", "status", "observed_at", "window_start",
               *RELEASE_FIELDS, *ISSUER_FIELDS)
# A dated context item reaches the analyst whole: identity, title, bounded summary, attribution, its publication instant
# (or date alone), source and exact URL. Its status is always AVAILABLE once admitted, so it is not repeated.
CONTEXT_ITEM_FIELDS = tuple(key for key in MODEL_CONTEXT_FIELDS if key != "status")


def history_error_summary(packet, errors):
    """Twenty-two near-identical strings become one structured statement of the gap."""
    symbols, reasons = [], []
    for text in errors:
        match = HISTORY_ERROR.match(text)
        if match:
            symbols.append(match["symbol"])
            if match["reason"] not in reasons:
                reasons.append(match["reason"])
        elif text not in reasons:
            reasons.append(text)
    affected = set(symbols)
    latest = [h["dates"][-1] for h in packet.get("history", [])
              if h.get("symbol") in affected and h.get("dates")]
    return dict(affected_count=len(errors), affected_symbols=sorted(affected),
                expected_session=packet["run"]["session"]["previous_session"],
                latest_provider_session=max(latest) if latest else None, reasons=reasons)


def compact_fact(row):
    return {key: row[key] for key in FACT_FIELDS if key in row}


def _selected_ids(packet, catalog, profile, comparisons, prior):
    """Deterministic ranking for a light edition: anchors, cited dependencies, changed facts,
    leadership extremes, and material current-window evidence stay; the rest is an explicit gap."""
    keep = {ident for ident, row in catalog.items() if row.get("topic") in ANCHOR_TOPICS}
    for trigger in packet.get("attention", []):
        keep |= set(trigger.get("evidence_ids", []))
    for record in [*(prior or {}).get("watches", []), *(prior or {}).get("relationships", [])]:
        keep |= set(record.get("evidence_refs", []))
    for comparison in comparisons or []:
        if comparison["status"] == "changed" and comparison.get("current_ref"):
            keep.add(comparison["current_ref"])
    leaders = {row["id"] for rows in packet.get("sector_leadership", {}).values() for row in rows}
    leader_topics = {row["topic"] for rows in packet.get("sector_leadership", {}).values() for row in rows}
    keep |= leaders | {ident for ident, row in catalog.items() if row.get("topic") in leader_topics
                       and row.get("metric") in {"daily return", "premarket return", "intraday return"}}
    keep |= {ident for ident, row in catalog.items()
             if row.get("magnitude") == "LARGE" and row.get("metric") in CURRENT_METRICS}
    # Today's official release values are never background: every edition that synthesizes reads them all.
    keep |= {ident for ident, row in catalog.items() if row.get("frequency") == "release"}
    return keep


def catalog_group(topic, rows):
    """One topic's rows. An official release states its publication time and reference month once, for the group."""
    shared = {(row.get("observed_at"), row.get("reference_period")) for row in rows}
    if not all(row.get("reference_period") for row in rows) or len(shared) != 1:
        return dict(topic=topic, rows=rows)
    released_at, period = shared.pop()
    return dict(topic=topic, released_at=released_at, reference_period=period,
                rows=[{key: value for key, value in row.items() if key not in ("observed_at", "reference_period")}
                      for row in rows])


def basis_names(rows):
    """`{id: session-relative metric name}` for the intraday prints among `rows` (flag `session_basis_labels`): an
    overnight, premarket, regular-session or after-hours print says which it is, where the metric string alone reads
    `premarket return` for all of them. The id, value, unit, clock and every other field are untouched."""
    from .editorial import basis_word  # editorial reads the packet's calendar helpers; imported only when asked
    return {ident: word for ident, row in rows.items() if (word := basis_word(row))}


def analyst_context(packet, profile=None, comparisons=None, prior=None):
    """One canonical copy of each admitted fact, a small legend, and caller-owned identity.

    `profile` is the edition budget profile; a "changed" context keeps anchors, cited watch
    dependencies, changed facts, leadership extremes, and material opposing evidence, and names
    what it omitted. Nothing is truncated: a fact is either supplied whole or listed as omitted.
    """
    projected = model_packet(packet)
    catalog = evidence_catalog(projected)
    valued = {ident: row for ident, row in catalog.items() if "value" in row}
    selection = None
    if profile and profile.get("context") == "changed":
        keep = _selected_ids(packet, valued, profile, comparisons, prior)
        omitted = sorted(ident for ident in valued if ident not in keep)
        selection = dict(profile=profile["profile"], mode="changed", omitted_count=len(omitted),
                         omitted_topics=sorted({valued[i]["topic"] for i in omitted}),
                         note="Omitted rows are uncited non-anchor background; they remain in the full "
                              "evidence record and the rendered tables but cannot be cited here.")
        valued = {ident: row for ident, row in valued.items() if ident in keep}
    groups, baselines = {}, {}
    events, context_items = [], []
    names = basis_names(valued) if experiments.analysis_enabled("session_basis_labels") else {}
    for ident, row in valued.items():
        baselines.setdefault(names.get(ident, row["metric"]), set()).add(row.get("baseline"))
    for ident, row in valued.items():
        fact = compact_fact(row)
        name = names.get(ident, row["metric"])
        if name != row["metric"]:
            fact["metric"] = name
        if len(baselines[name]) > 1:
            # One legend entry would misstate some of these rows (2s10s is 10Y minus 2Y, 5s30s is 30Y minus 5Y).
            fact["baseline"] = row.get("baseline")
        groups.setdefault(row["topic"], []).append(fact)
    baselines = {metric: next(iter(values)) for metric, values in baselines.items() if len(values) == 1}
    for row in projected["events"]:
        events.append({key: row[key] for key in MODEL_EVENT_FIELDS if row.get(key) is not None})
    for row in projected["context_items"]:
        context_items.append({key: row[key] for key in CONTEXT_ITEM_FIELDS if row.get(key) is not None})
    session = projected["run"].get("session", {})
    run = dict(mode=projected["run"]["mode"], checkpoint=projected["run"]["checkpoint"],
               target_time=projected["run"]["target_time"],
               session={key: session[key] for key in
                        ("date", "trading_day", "previous_session", "open", "close", "meaningful_premarket")
                        if key in session})
    if packet["run"].get("run_id"):
        run["run_id"] = packet["run"]["run_id"]
    result = dict(
        schema_version=CONTEXT_SCHEMA,
        evidence_hash=digest(packet),
        run=run,
        edition=({key: profile[key] for key in ("checkpoint", "profile", "words", "guidance",
                                                "summary_paragraphs", "attention_items", "watches")}
                 if profile else None),
        selection=selection,
        coverage=projected["coverage"],
        baselines=baselines,
        catalog=[catalog_group(topic, rows) for topic, rows in groups.items()],
        sector_leadership={key: [row["id"] for row in rows if row["id"] in valued]
                           for key, rows in projected.get("sector_leadership", {}).items()},
        attention=projected["attention"],
        events=events, context_items=context_items,
        sources=[{key: value for key, value in source.items()
                  if key in ("id", "name", "kind", "status", "feed", "data_delay", "coverage_date")
                  and value is not None
                  or (key == "reason" and value and source.get("status") != "AVAILABLE")}
                 for source in projected["sources"]],
        cuttingboard=projected["cuttingboard"],
    )
    curve = packet.get("curve") or {}
    permitted = set(evidence_catalog(projected)) | {row["id"] for row in [*projected["events"],
                                                                        *projected["context_items"]]}
    if curve and set(curve.get("inputs", [])) <= permitted:
        # The authority filter holds for the curve record too: it reaches the analyst only when every row it read is
        # permitted, and its release note only when every release it names is.
        releases_permitted = {item["id"] for item in curve.get("releases", [])} <= permitted
        result["curve"] = {key: curve[key] for key in CURVE_FIELDS if curve.get(key) not in (None, "", [])
                           and (key != "release_note" or releases_permitted)}
    if packet.get("history_lag"):
        result["history_lag"] = packet["history_lag"]
    if packet.get("history_errors"):
        result["history_errors"] = history_error_summary(packet, packet["history_errors"])
    counted = payouts.analyst(packet, valued)  # None unless the packet carries returns with payouts counted
    distributions = ex_dates.analyst(packet, groups, prior, counted=counted)  # switch `distribution_context`, off: None
    held = payout_coverage.analyst(packet, groups)  # switch `payout_coverage`, off: None
    distributions, held = payout_coverage.agree(distributions, held, counted)
    if distributions:
        result["distributions"] = distributions
    if held:
        result["payout_dates"] = held
    if counted:
        result["payouts"] = counted
    return result


def supplied_ids(context):
    """Every current evidence ID the analyst was actually shown."""
    ids = {row["id"] for group in context.get("catalog", []) for row in group["rows"]}
    ids |= {row["id"] for row in context.get("events", [])}
    ids |= {row["id"] for row in context.get("context_items", [])}
    return ids


# Wire-only layout of the saved context (MI-CONVERGENCE-03 WP4, proof P4). The saved `analyst_context.json`, its hash,
# `supplied_ids` and the validator keep the canonical form; only the user message the analyst reads changes, and only
# when the `context_projection` experiment flag is on. The flag selects "tabular", which is exact: every list of three
# or more records sharing one key set is sent as one header plus value rows, and the layout is checked, value by value
# and type by type, to give the same canonical record back before it is used. "compact" first applies number and clock
# hygiene (floats to four decimals, sub-second clock digits dropped; the page prints two) and then the tabular layout;
# it changes what the analyst reads, so it is an explicit opt-in (`construct_prompt(projection="compact")`, the
# evaluation harness) and never what a flag selects. Ids, statuses, text and structure are never touched.
CONTEXT_PROJECTIONS = ("canonical", "tabular", "compact")
TABULAR_LAYOUT = ("Lists of records that share the same fields are sent as {\"cols\": [field names], "
                  "\"rows\": [[values in cols order], ...]}; each row is one record. Every value is exactly as "
                  "recorded.")
CONTEXT_LAYOUT = ("Lists of records that share the same fields are sent as {\"cols\": [field names], "
                  "\"rows\": [[values in cols order], ...]}; each row is one record. Numbers carry at most four "
                  "decimals and clocks are to the second; the rendered page reads the full-precision record.")
LAYOUT_NOTES = {"tabular": TABULAR_LAYOUT, "compact": CONTEXT_LAYOUT}
_STAMP = re.compile(r"^(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)\.\d+(Z|[+-]\d\d:\d\d)$")


def wire_hygiene(value):
    """Floats to four decimals (an integral result becomes an int), sub-second clock digits dropped; all else kept."""
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        rounded = round(value, 4)
        return int(rounded) if rounded == int(rounded) and abs(rounded) < 1e15 else rounded
    if isinstance(value, str):
        match = _STAMP.match(value)
        return f"{match.group(1)}{match.group(2)}" if match else value
    if isinstance(value, list):
        return [wire_hygiene(item) for item in value]
    if isinstance(value, dict):
        return {key: wire_hygiene(item) for key, item in value.items()}
    return value


def tabular_rows(value):
    """A list of >= 3 dicts sharing one key set in one order becomes {"cols": keys, "rows": [[...], ...]}; recursive."""
    if isinstance(value, dict):
        return {key: tabular_rows(item) for key, item in value.items()}
    if isinstance(value, list):
        items = [tabular_rows(item) for item in value]
        if len(items) >= 3 and all(isinstance(item, dict) for item in items):
            keys = list(items[0])
            # One key set in one order: the header is that order, so decoding restores every record's key order too.
            if keys and all(list(item) == keys for item in items):
                return {"cols": keys, "rows": [[item[key] for key in keys] for item in items]}
        return items
    return value


def untabular_rows(value):
    """The inverse of `tabular_rows`: every {"cols", "rows"} table back to its list of records.

    A table that is not well formed (a row that is not a list of the header's width, a header that is not a list of
    distinct strings) is not decoded: `tabular_rows` never writes one, so it can only be a record that already looked
    like a table, and the caller's exactness check then refuses the layout."""
    if isinstance(value, dict):
        if set(value) == {"cols", "rows"} and _is_table(value):
            return [dict(zip(value["cols"], (untabular_rows(cell) for cell in row), strict=True))
                    for row in value["rows"]]
        return {key: untabular_rows(item) for key, item in value.items()}
    if isinstance(value, list):
        return [untabular_rows(item) for item in value]
    return value


def _is_table(value):
    cols, rows = value["cols"], value["rows"]
    return (isinstance(cols, list) and isinstance(rows, list) and cols and len(set(cols)) == len(cols)
            and all(isinstance(col, str) for col in cols)
            and all(isinstance(row, list) and len(row) == len(cols) for row in rows))


def _exact(left, right):
    """True when two values serialize to the same bytes, sorted or in insertion order: same keys and key order, same
    list order, same types (so `1`, `1.0` and `true` differ), same number formatting. Anything that cannot be
    serialized strictly is not exact."""
    try:
        # Sorted keys (the wire and the hash) and insertion order (the saved file) must both agree.
        return canonical(left) == canonical(right) and _ordered(left) == _ordered(right)
    except (TypeError, ValueError):
        return False


def _ordered(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def lossless(context, projected):
    """True when `projected` (a `tabular_rows` result, wire keys removed) decodes to exactly `context`."""
    try:
        return _exact(untabular_rows(projected), context)
    except (TypeError, ValueError, KeyError):
        return False


def project_context(context, mode):
    """`(wire_context, applied_mode)`: the context as the analyst reads it under `mode`.

    The layout must give the (hygiene-applied, for "compact") context back exactly; if it does not (a record that
    already looks like a table, or a key the wire layer adds), the canonical context is sent unchanged and
    "canonical" is reported.
    """
    if mode not in CONTEXT_PROJECTIONS:
        raise ValueError(f"unknown context projection: {mode}")
    if mode == "canonical":
        return dict(context), "canonical"
    target = wire_hygiene(context) if mode == "compact" else context
    if "context_layout" in context:
        # The key the layout note is written under: a context that already uses it cannot be laid out without loss.
        return dict(context), "canonical"
    projected = tabular_rows(target)
    if not lossless(target, projected):
        return dict(context), "canonical"
    return dict(projected, context_layout=LAYOUT_NOTES[mode]), mode
