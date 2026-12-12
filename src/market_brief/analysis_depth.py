"""Analytical continuity on the page, built deterministically from retained records (MI-CONVERGENCE-05 WP3b).

`view(edition, earlier)` reads one recorded edition and the admitted editions strictly before it and returns the
blocks of a reading treatment the records can support, or None. It makes no model call and no network call, and
it never states a verdict the record does not hold: where the record cannot support a block, the block is absent
or says so plainly.

The blocks (each may be absent):

    read          the standing interpretation: who made it and when, whether this edition carries it, and the
                  verdicts the analyst stored about the read before it
    changed       what changed since the preceding edition (and since the analysis, for a carried edition):
                  same-basis moves of the observations the read cites, a stated materiality rule
    rival         the analyst's stored alternative and uncertainty lines, and stored weakened/reversed verdicts
    scheduled     released since the preceding edition (and what was already on its calendar), with the plain
                  statement that market-implied expectations are not observed
    invalidation  the take's stored breaker and each live watch's contradiction, horizon clock, stored
                  evaluability and the next scheduled edition
    sessions      what the session inherited and what a close carries forward, with age in sessions
    earlier_calls watches and relationships that have ended in the retained window, counts and stored verdict
                  history (never a score)

Leakage: `earlier` is filtered here. An edition whose target time is not strictly before this edition's evidence
cutoff is dropped and counted; a stored assessment dated after the cutoff is dropped and counted. Nothing is read
from an edition that is not strictly earlier. The schedule's next checkpoint comes from `schedule`, never from
the list of editions.

Rules are versioned (`RULES`). Anything the module computes is arithmetic on two stored numbers at their own clocks
or a count of stored records; a prose criterion is never scored.
"""

import json
import re
import zipfile
from bisect import bisect_right
from datetime import datetime
from pathlib import Path

import exchange_calendars as xcals

from .continuity import _hash_ok
from .evidence import USABLE, timestamp
from .metrics import DEFAULT_MAGNITUDE_THRESHOLDS, magnitude
from .schedule import CHECKPOINT_KINDS, CHECKPOINT_TITLES, ET, next_checkpoint

RULES = "analysis-depth/1"
VERDICTS = ("strengthened", "weakened", "reversed")
NEGATIVE = ("weakened", "reversed")
COMPARED_UNITS = {"%": "pp", "pp": "pp", "bp": "bp", "% yield": "bp"}  # unit -> the unit its difference reads in
SIGNED_UNITS = ("%", "pp", "bp")  # a sign change means something only on a signed change, never on a level
NAMESPACE = re.compile(r"^(?:premarket|latest|previous_close):")
MAX_SHOWN = {"preceding": 3, "analysis": 4}  # material rows shown per window; the rest are named in `more`
MAX_ROUTINE = 2  # routine moves named inline when nothing material moved
MAX_PRINTS = 4  # cited prints shown for one watch
MAX_EARLIER = 5  # ended items listed on the page
EVALUABILITY_WORDS = {
    "assessable": "can be judged on the prints held",
    "missing_evidence": "no print yet to judge it with",
    "not_comparable": "the prints held are not comparable",
}
KIND_WORDS = {"synthesis": "analysis", "refresh": "refresh", "close": "close snapshot"}
BASIS = "Each on its own clock; two prints are two numbers, and nothing between them was observed."
RULE_TEXT = (
    "Each cited observation is compared with its own earlier print: same measure, unit, baseline and source, each on "
    "its own clock, an intraday print only against one from the same session. A change counts as material when a "
    "cited signed move turned, crossed one of the packet's magnitude classes, or moved at least 1 pp or 10 bp; a "
    "stored weakened or reversed verdict made in the edition, or a source or cited intraday print lost, also counts. "
    "Rows are shown for material changes only; the rest are named in one line."
)
NOT_OBSERVED = (
    "Market-implied expectations (futures, option-implied values, consensus forecasts) are not "
    "observed, so this page cannot say what was already priced in."
)


# --- reading the archive -----------------------------------------------------------------------------------


def members(path):
    """The edition-state and session-handoff records a run archive holds, each verified against its own content
    hash, or None for one that is absent or fails it. The reading desk does not load these today."""
    found = dict(state=None, handoff=None)
    names = {"edition_state.json": "state", "session_handoff.json": "handoff"}
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            key = names.get(Path(name).name)
            if key is None:
                continue
            record = json.loads(archive.read(name).decode("utf-8"))
            found[key] = record if _hash_ok(record) else None
    return found


def from_desk(edition, archive):
    """One edition as `view` reads it, from what `amon_replay.build` holds for it (`edition_inputs`, after the
    interpretation fix-ups) and the path of its run archive."""
    kwargs, packet = edition["kwargs"], edition["packet"]
    run = packet["run"]
    return dict(
        packet=packet,
        interpretation=kwargs.get("interpretation"),
        meta=edition["meta"],
        slug=f"{run['session']['date']}-{run['checkpoint'].lower().replace('_', '-')}",
        data_only=kwargs.get("data_only"),
        degraded=kwargs.get("degraded"),
        **members(archive),
    )


# --- small helpers -----------------------------------------------------------------------------------------


def _render():
    from . import render  # late: render may import this module

    return render


def _target(edition):
    return timestamp(edition["packet"]["run"]["target_time"])


def _session(edition):
    return edition["packet"]["run"]["session"]["date"]


def _checkpoint(edition):
    return edition["packet"]["run"]["checkpoint"]


def _run_id(edition):
    return edition["packet"]["run"].get("run_id")


def _clock(value):
    """An instant as the page reads it: Vancouver then New York; a date stays a date."""
    if not isinstance(value, str) or not value:
        return dict(vancouver="", new_york="", short="")
    r = _render()
    if "T" not in value:
        text = r.compact_clock(value)
        return dict(vancouver=text, new_york="", short=text)
    van = r.pacific_time(value)
    return dict(vancouver=van, new_york=r.new_york(value, False), short=van.replace(" Vancouver time", ""))


def _day(value):
    """A session date as the page writes a date: `Tue, Dec 8`."""
    return _render().short_date(value) if value else ""


def _et_date(value):
    return timestamp(value).astimezone(ET).date().isoformat()


def _catalog(packet):
    return {r["id"]: r for key in ("observations", "derived") for r in packet.get(key, []) if "id" in r}


def _ordered_unique(items):
    return list(dict.fromkeys(items))


def _cited(narrative):
    """Every evidence id the read cites, in the order the read cites them, namespace stripped."""
    ids = list(narrative["banner"].get("evidence_ids", []))
    ids += narrative["character"].get("evidence_ids", [])
    for p in narrative["summary"]:
        ids += p.get("evidence_ids", [])
    ids += narrative["take"].get("evidence_ids", [])
    for key in ("macro", "equities", "attention", "events"):
        for p in narrative["sections"].get(key, []):
            ids += p.get("evidence_ids", [])
    for key in ("watches", "relationships", "watch_updates", "changes"):
        for item in narrative.get(key, []):
            ids += item.get("evidence_ids", [])
    return _ordered_unique(NAMESPACE.sub("", i) for i in ids)


def _identity(row):
    return tuple(row.get(k) for k in ("topic", "metric", "unit", "baseline", "source_id", "frequency"))


def _word(edition):
    if edition.get("data_only"):
        return "update"
    return KIND_WORDS.get(CHECKPOINT_KINDS.get(_checkpoint(edition)), "update")


def _window_label(then, now):
    cross = _session(then) != _session(now)
    stamp = _render().pacific_time(then["packet"]["run"]["target_time"], cross).replace(" Vancouver time", "")
    return f"Since the {stamp} {_word(then)}"


def _sessions_between(first, last):
    """Exchange sessions from `first` to `last` inclusive, from the calendar, or None when it cannot say."""
    try:
        cal = xcals.get_calendar("XNYS")
        return len(cal.sessions_in_range(first, last))
    except Exception:  # noqa: BLE001 - outside the calendar's range: say nothing rather than guess
        return None


def _admit_earlier(edition, earlier):
    """(kept, dropped): the editions strictly before this one's evidence cutoff, newest first, each once."""
    cutoff, own = _target(edition), _run_id(edition)
    kept, dropped, seen = [], 0, set()
    for item in earlier or ():
        try:
            when, ident = _target(item), _run_id(item)
        except (KeyError, TypeError, ValueError):
            dropped += 1
            continue
        if not when < cutoff or ident == own or ident in seen:
            dropped += 1
            continue
        seen.add(ident)
        kept.append((when, ident, item))
    kept.sort(key=lambda t: (t[0], t[1] or ""), reverse=True)
    return [item for _, _, item in kept], dropped


# --- stored assessments ------------------------------------------------------------------------------------


def _state_items(state):
    """(watches, retired watches, relationships) a stored edition state holds; empty when it holds none."""
    assessment = (state or {}).get("assessment") or {}
    return (assessment.get("watches") or [], assessment.get("retired") or [], assessment.get("relationships") or [])


def _history(item, cutoff):
    """The item's stored assessments dated at or before the cutoff, and how many later ones were dropped."""
    kept, later = [], 0
    for a in item.get("assessments") or ():
        try:
            if timestamp(a["assessed_at"]) <= cutoff:
                kept.append(a)
            else:
                later += 1
        except (KeyError, TypeError, ValueError):
            later += 1
    return kept, later


def _item_text(item):
    return item.get("hypothesis") or item.get("statement") or ""


def _verdicts_by(state, run_id, cutoff):
    """The analyst verdicts one run stored about items that existed before it (never `new`)."""
    out = []
    watches, retired, relationships = _state_items(state)
    for kind, items in (("watch", [*watches, *retired]), ("relationship", relationships)):
        for item in items:
            history, _ = _history(item, cutoff)
            for a in history:
                if a.get("run_id") == run_id and a.get("origin") == "analyst" and a.get("status") != "new":
                    out.append(
                        dict(
                            kind=kind,
                            id=item["id"],
                            text=_item_text(item),
                            assessment=a["status"],
                            reason=a.get("reason") or "",
                            assessed_at=_clock(a.get("assessed_at")),
                            evaluability=item.get("evaluability"),
                            evidence_ids=list(a.get("current_refs", [])),
                        )
                    )
    return out


def status_from_verdicts(items):
    """Rule `stored-verdicts-v1`: the Director's vocabulary, only from verdicts the analyst stored.

    strengthened counts as held; weakened and reversed as weakened; both kinds present is mixed; verdicts that are
    all `unresolved` read not testable only when every item's stored evaluability was not `assessable`, otherwise
    not assessed (the analyst declined to judge). No stored verdict is not assessed."""
    kinds = [i["assessment"] for i in items]
    held, weak = sum(k == "strengthened" for k in kinds), sum(k in NEGATIVE for k in kinds)
    unresolved = sum(k == "unresolved" for k in kinds)
    counts = dict(held=held, weakened=weak, unresolved=unresolved)
    if held and weak:
        label = "mixed"
    elif held:
        label = "held"
    elif weak:
        label = "weakened"
    elif unresolved and all(i.get("evaluability") != "assessable" for i in items):
        label = "not testable"
    else:
        label = "not assessed"
    return dict(label=label, rule="stored-verdicts-v1", counts=counts)


# --- block 1: the read -------------------------------------------------------------------------------------


def _words(verdicts):
    """[{word, n}] for the verdict words present, in a fixed order."""
    return [dict(word=w, n=n) for w in VERDICTS if (n := sum(v["assessment"] == w for v in verdicts))]


def _prior(record, items):
    """The analyst's judgement of the read before this one. The watch verdicts (stored in the state or in the
    analysis's own watch updates, restricted to the earlier watches the analysis was handed) give the count and the
    summary label from the one set; relationship verdicts are counted and worded apart and never colour the watch
    label. `unresolved` is the analyst declining to judge, not a verdict, so it counts as not judged."""
    prior = record.get("prior_state") or {}
    watches = (prior.get("watches") or []) if prior.get("status") == "available" else []
    ids = [w["id"] for w in watches]
    stored = {v["id"]: v for v in items if v["kind"] == "watch" and v["id"] in ids and v["assessment"] in VERDICTS}
    for u in record["narrative"].get("watch_updates", []):
        if u.get("carried_id") in ids and u.get("assessment") in VERDICTS and u["carried_id"] not in stored:
            stored[u["carried_id"]] = dict(id=u["carried_id"], assessment=u["assessment"], evaluability=None)
    judged = [stored[i] for i in ids if i in stored]
    rels = {v["id"]: v for v in items if v["kind"] == "relationship" and v["assessment"] in VERDICTS}
    for r in record["narrative"].get("relationships", []):
        key = r.get("carried_id")
        if key and r.get("assessment") in VERDICTS and key not in rels:
            rels[key] = dict(id=key, assessment=r["assessment"])
    if not judged and not rels:
        return None
    return dict(
        **status_from_verdicts(judged),
        verdicts=items,
        watches_total=len(watches),
        watches_judged=len(judged),
        watches_not_judged=len(watches) - len(judged),
        watch_words=_words(judged),
        relationships_judged=len(rels),
        relationship_words=_words(list(rels.values())),
    )


def _read(edition, kept, cutoff):
    record = edition.get("interpretation")
    if not record or edition.get("data_only"):
        return None
    origin, narrative = record["origin"], record["narrative"]
    packet_run = edition["packet"]["run"]
    carried = origin.get("run_id") != packet_run.get("run_id") or origin.get("target_time") != packet_run["target_time"]
    made = timestamp(origin["target_time"])
    since = 1 + sum(1 for k in kept if made < _target(k) < cutoff)  # editions since it was made, this one included
    items = _verdicts_by(edition.get("state"), origin.get("run_id"), cutoff)
    word = KIND_WORDS.get(CHECKPOINT_KINDS.get(origin.get("checkpoint")), "analysis")
    take = narrative.get("take") or {}
    return dict(
        made=dict(
            checkpoint=origin.get("checkpoint"),
            title=CHECKPOINT_TITLES.get(origin.get("checkpoint"), ""),
            word=word,
            clock=_clock(origin["target_time"]),
        ),
        carried=carried,
        editions_since=since if carried else 0,
        degraded=bool(edition.get("degraded")),
        headline=_expand(narrative["banner"].get("title", ""), _frozen(record)),
        label=narrative["banner"].get("label", ""),
        character=_expand(narrative["character"].get("text", ""), _frozen(record)),
        take=dict(text=take.get("text", ""), evidence_ids=list(take.get("evidence_ids", []))),
        status=dict(
            label="not assessed",
            rule="stored-verdicts-v1",
            reason=(
                "No analyst has judged this read yet; the next analysis edition does."
                if carried or not items
                else "Judged at the next analysis edition."
            ),
        ),
        prior=_prior(record, items),
        basis=(
            "The read is the stored interpretation of the edition that made it. Its status is a verdict the "
            "analyst stored, never one computed here."
        ),
    )


# --- block 2: what changed ---------------------------------------------------------------------------------


def _one_step(row):
    """A measure that is one session's (or one print's) own change, where a full notable step is a real move. A
    20-session return or a distance from an average drifts by a point whenever a new daily bar arrives; that is
    measurement, so only a sign change or a class crossing can make it material."""
    metric = row.get("metric", "")
    return (
        row.get("frequency") == "intraday"
        or row.get("unit") == "% yield"
        or metric == "daily return"
        or (metric.startswith("daily") and metric.endswith("change"))
    )


def _pair(then, now, session, keep_zero=False):
    """(row, gap): the same measurement at two clocks, or why the two are not comparable. Same topic, metric,
    unit, baseline, source and frequency; usable values; an intraday print only against one from the same
    session; the later clock strictly later. Two prints are two numbers: nothing between them was observed."""
    r = _render()
    if (
        now.get("status") not in USABLE
        or then.get("status") not in USABLE
        or now.get("unit") not in COMPARED_UNITS
        or not isinstance(now.get("value"), (int, float))
        or not isinstance(then.get("value"), (int, float))
    ):
        return None, "no usable pair of prints"
    if _identity(then) != _identity(now):
        return None, "measured on a different basis"
    a, b = then.get("observed_at") or "", now.get("observed_at") or ""
    if now.get("frequency") == "intraday" and (not a or not b or _et_date(a) != _et_date(b)):
        return None, "intraday prints from different sessions"
    if not a or not b:
        return None, "no clock"
    try:
        later = (timestamp(b) if "T" in b else datetime.fromisoformat(b).replace(tzinfo=ET)) > (
            timestamp(a) if "T" in a else datetime.fromisoformat(a).replace(tzinfo=ET)
        )
    except ValueError:
        return None, "clocks cannot be ordered"
    if not later:
        return None, "unchanged"  # no new observation of this measurement
    unit = COMPARED_UNITS[now["unit"]]
    delta = round(now["value"], 2) - round(then["value"], 2)
    if now["unit"] == "% yield":
        delta *= 100
    delta = round(delta, 2)
    if delta == 0 and not keep_zero:
        return None, "unchanged"  # the same value at a later clock: nothing new to interpret
    reasons, limits = [], DEFAULT_MAGNITUDE_THRESHOLDS[unit]
    step = abs(delta) / limits["NOTABLE"]
    if abs(delta) >= limits["NOTABLE"] and _one_step(now):
        reasons.append(f"moved at least {limits['NOTABLE']:g} {unit}")
    if now["unit"] in SIGNED_UNITS and abs(delta) >= limits["SMALL"]:  # a move below the smallest class is noise
        x, y = round(then["value"], 2), round(now["value"], 2)
        if x * y < 0:
            reasons.insert(0, "turned")
        if magnitude(then["value"], now["unit"]) != magnitude(now["value"], now["unit"]) and not any(
            r.startswith("moved") for r in reasons
        ):
            reasons.append("crossed a magnitude class")
    return dict(
        id=now["id"],
        topic=r.instrument_label(now.get("topic") or now["id"]),
        symbol=now.get("topic"),
        measure=r.reader_metric_label(now, session),
        basis=now.get("baseline") or "",
        before=dict(
            display=r.formatted(then),
            when=_clock(a)["short"],
            observed_at=a,
            delayed=then.get("status") == "DELAYED",
        ),
        after=dict(
            display=r.formatted(now),
            when=_clock(b)["short"],
            observed_at=b,
            delayed=now.get("status") == "DELAYED",
            anchor_id=f"evidence-{now['id']}",
        ),
        delta=r.formatted(dict(value=delta, unit=unit)),
        delta_value=delta,
        direction="positive" if delta > 0 else "negative" if delta < 0 else "neutral",
        material=bool(reasons),
        material_reasons=reasons,
        step=round(step, 3),
        evidence_ids=[now["id"]],
    ), None


def _compare(cited, then_rows, now_rows, session):
    """Compare each cited id's row at the earlier clock with the row now."""
    moved, unchanged, gaps = [], [], []
    for ident in cited:
        then, now = then_rows.get(ident), now_rows.get(ident)
        if now is None or now.get("unit") not in COMPARED_UNITS:
            continue
        if then is None:
            gaps.append(
                dict(
                    id=ident,
                    topic=_render().instrument_label(now.get("topic") or ident),
                    reason="no print of it in the earlier edition",
                )
            )
            continue
        row, why = _pair(then, now, session)
        if row:
            moved.append(row)
        elif why == "unchanged":
            unchanged.append(ident)
        else:
            gaps.append(dict(id=ident, topic=_render().instrument_label(now.get("topic") or ident), reason=why))
    moved.sort(key=lambda r: (not r["material"], -r["step"] if r["material"] else 0))  # then citation order
    return dict(moved=moved, unchanged=unchanged, gaps=gaps)


def _coverage_loss(then, now, cited):
    """Coverage that existed at the earlier edition and is gone now: a source that stopped answering, or a cited
    intraday print the earlier edition of the same session had and this one has none of. A change in how the
    edition labels its data (the close edition's provisional near-close status) is not a loss: the prints are
    still timestamped and compared."""
    lost = []
    earlier = {s["id"]: s.get("status") for s in then["packet"].get("sources", [])}
    for s in now["packet"].get("sources", []):
        if earlier.get(s["id"]) in ("AVAILABLE", "DEGRADED") and s.get("status") not in ("AVAILABLE", "DEGRADED"):
            lost.append(f"{s.get('name') or s['id']}: {s.get('status', 'unavailable').lower()}")
    if _session(then) == _session(now):
        before, after = _catalog(then["packet"]), _catalog(now["packet"])
        gone = [
            _render().instrument_label(before[i].get("topic") or i)
            for i in cited
            if i in before
            and before[i].get("frequency") == "intraday"
            and before[i].get("status") in USABLE
            and (i not in after or after[i].get("status") not in USABLE)
        ]
        if gone:
            more = f" and {len(gone) - 3} more" if len(gone) > 3 else ""
            lost.append(f"no print now of {', '.join(gone[:3])}{more}")
    return lost


def _window(kind, label, comparison, extra_material, loss, basis):
    moved = comparison["moved"]
    material = [m for m in moved if m["material"]]
    routine = [m for m in moved if not m["material"]]
    compared = len(moved) + len(comparison["unchanged"])
    cap = MAX_SHOWN[kind]
    _label_duplicates(moved)
    notes = (
        [
            f"{m['topic']} {m['before']['display']} → {m['after']['display']} ({' and '.join(m['material_reasons'])})"
            for m in material
        ]
        + list(extra_material)
        + [f"coverage lost: {x}" for x in loss]
    )
    parts = (
        ([f"{len(material)} of {compared} compared cited observations moved past a stated test"] if material else [])
        + list(extra_material)
        + [f"coverage lost: {x}" for x in loss]
    )
    shown = material[:cap]
    rest = [*material[cap:], *routine]
    rest.sort(key=lambda m: -m["step"])
    if parts:
        statement = "Material: " + "; ".join(parts) + "."
    elif compared == 0:
        statement = "No cited observation could be compared on the same basis, so nothing is said about change."
    else:
        statement = "Nothing cited moved past its test."
    return dict(
        kind=kind,
        label=label,
        basis=basis,
        statement=statement,
        material=bool(notes),
        material_items=notes,
        compared=compared,
        rows=shown,
        more=[dict(topic=m["topic"], label=m["label"], display=m["after"]["display"], delta=m["delta"]) for m in rest],
        routine=[
            dict(topic=m["topic"], label=m["label"], delta=m["delta"])
            for m in sorted(routine, key=lambda m: -m["step"])[:MAX_ROUTINE]
        ],
        unchanged=len(comparison["unchanged"]),
        gaps=comparison["gaps"],
        verdict_changes=[],
    )


def _negative_summary(verdicts):
    bad = [v for v in verdicts if v["assessment"] in NEGATIVE]
    if not bad:
        return []
    watches = sum(v["kind"] == "watch" for v in bad)
    parts = ([f"{watches} earlier watch{'es' if watches != 1 else ''}"] if watches else []) + (
        [f"{len(bad) - watches} earlier relationship{'s' if len(bad) - watches != 1 else ''}"]
        if len(bad) > watches
        else []
    )
    return [f"the analyst stored weakened or reversed verdicts on {' and '.join(parts)}"]


def _changed(edition, kept, cutoff):
    record = edition.get("interpretation")
    if not record or edition.get("data_only") or not kept:
        return None
    session = edition["packet"]["run"]["session"]
    cited = _cited(record["narrative"])
    now_rows = _catalog(edition["packet"])
    prior = kept[0]
    origin = record["origin"]
    carried = origin.get("run_id") != _run_id(edition)
    basis = BASIS
    windows = []
    state = edition.get("state")
    verdicts = [] if carried else _verdicts_by(state, _run_id(edition), cutoff)
    comparison = _compare(cited, _catalog(prior["packet"]), now_rows, session)
    window = _window(
        "preceding",
        _window_label(prior, edition),
        comparison,
        _negative_summary(verdicts),
        _coverage_loss(prior, edition, cited),
        basis,
    )
    window["verdict_changes"] = [
        dict(
            kind=v["kind"],
            text=v["text"],
            assessment=v["assessment"],
            reason=v["reason"],
            evidence_ids=v["evidence_ids"],
        )
        for v in verdicts
    ]
    windows.append(window)
    if carried and origin.get("run_id") != _run_id(prior):
        frozen = {k: v for k, v in record.get("evidence", {}).items() if not NAMESPACE.match(k)}
        again = _compare(cited, frozen, now_rows, session)
        label = (
            f"Since the {_clock(origin['target_time'])['short']} "
            f"{KIND_WORDS.get(CHECKPOINT_KINDS.get(origin.get('checkpoint')), 'analysis')}"
        )
        windows.append(_window("analysis", label, again, [], [], basis))
    return dict(
        windows=windows,
        rule=RULE_TEXT,
        analyst_changes=_analyst_changes(edition, record),
        first_of_session=_first(edition, kept),
    )


def _analyst_changes(edition, record):
    """What the analysis itself said changed, each tied to the stored comparison it cites."""
    state = edition.get("state") or {}
    by_id = {c["id"]: c for c in (state.get("observed") or {}).get("comparisons", [])}
    out = []
    for change in record["narrative"].get("changes", []):
        c = by_id.get(change.get("comparison_id"))
        out.append(
            dict(
                text=change["text"],
                comparison_id=change.get("comparison_id"),
                evidence_ids=list(change.get("evidence_ids", [])),
                comparison=None
                if c is None
                else dict(
                    status=c["status"],
                    prior_value=c["prior_value"],
                    current_value=c["current_value"],
                    prior_observed_at=c["prior_observed_at"],
                    current_observed_at=c["current_observed_at"],
                    unit=c["unit"],
                ),
            )
        )
    return out


def _first(edition, kept):
    return not any(_session(k) == _session(edition) for k in kept)


# --- block 3: rival and counterevidence ------------------------------------------------------------------


def _rival(edition, cutoff):
    record = edition.get("interpretation")
    if not record or edition.get("data_only"):
        return None
    narrative = record["narrative"]
    alternatives = []
    for source, paragraphs in [
        ("The read", narrative["summary"]),
        *((k.title(), narrative["sections"].get(k, [])) for k in ("macro", "equities", "events")),
    ]:
        for p in paragraphs:
            if p.get("alternative") or p.get("uncertainty"):
                first = _expand(re.split(r"(?<=[.!?])\s", p["text"], maxsplit=1)[0], _frozen(record))
                alternatives.append(
                    dict(
                        about=first,
                        source=source,
                        alternative=_expand(p.get("alternative") or "", _frozen(record)),
                        uncertainty=_expand(p.get("uncertainty") or "", _frozen(record)),
                        evidence_ids=list(p.get("evidence_ids", [])),
                    )
                )
    against = []
    watches, retired, relationships = _state_items(edition.get("state"))
    for kind, items in (("watch", [*watches, *retired]), ("relationship", relationships)):
        for item in items:
            history, _ = _history(item, cutoff)
            analyst = [a for a in history if a.get("origin") == "analyst"]
            if analyst and analyst[-1]["status"] in NEGATIVE:
                last = analyst[-1]
                if last.get("run_id") in (_run_id(edition), record["origin"].get("run_id")):
                    continue  # the page's own What changed already prints the verdicts of the analysis it carries
                against.append(
                    dict(
                        kind=kind,
                        text=_item_text(item),
                        assessment=last["status"],
                        reason=last.get("reason") or "",
                        assessed_at=_clock(last.get("assessed_at")),
                        evidence_ids=list(last.get("current_refs", [])),
                    )
                )
    if not alternatives and not against:
        return None
    return dict(
        alternatives=alternatives,
        against=against,
        basis=(
            "The analyst's own stored alternative and uncertainty lines, and verdicts the analyst stored "
            "as weakened or reversed. The Brief writes no rival of its own, and a prose criterion is "
            "never scored here."
        ),
    )


# --- block 4: scheduled versus new -----------------------------------------------------------------------


def _event_key(event):
    return (event.get("title"), event.get("scheduled_at"))


def _context_key(item):
    return (item.get("source_id"), item.get("title"), item.get("published_at") or item.get("published_on"))


def _release_key(row):
    return (
        row.get("source_id"),
        (row.get("identity") or {}).get("key") or row.get("metric"),
        row.get("reference_period"),
    )


def _scheduled(edition, kept, cutoff):
    packet, r = edition["packet"], _render()
    prior = kept[0] if kept else None
    before = {_event_key(e): e for e in (prior["packet"].get("events", []) if prior else [])}
    before_ctx = {_context_key(c) for c in (prior["packet"].get("context_items", []) if prior else [])}
    before_rel = {
        _release_key(o)
        for o in (prior["packet"].get("observations", []) if prior else [])
        if o.get("frequency") == "release"
    }
    released, waiting, upcoming = [], [], []
    since_cut = _target(prior) if prior is not None else None
    for e in packet.get("events", []):
        known = _event_key(e) in before
        if e.get("status") == "RELEASED":
            stamp = e.get("published_at")
            if prior is not None and not known and stamp and timestamp(stamp) <= since_cut:
                continue  # published before the preceding edition's cutoff, first collected here: not new since it
            if prior is None or (known and before[_event_key(e)].get("status") != "RELEASED") or not known:
                released.append(
                    dict(
                        title=e["title"],
                        scheduled=_clock(e.get("scheduled_at")),
                        published=_clock(e.get("published_at")),
                        known_before=known and prior is not None,
                        event_id=e["id"],
                    )
                )
        elif e.get("scheduled_at") and timestamp(e["scheduled_at"]) <= cutoff:
            waiting.append(dict(title=e["title"], scheduled=_clock(e["scheduled_at"]), known_before=known))
        elif e.get("scheduled_at"):
            upcoming.append(
                dict(
                    title=e["title"],
                    scheduled=_clock(e["scheduled_at"]),
                    relation=e.get("session_relation") or "",
                    known_before=known,
                )
            )
    new_context, first_collected = [], []
    for c in packet.get("context_items", []):
        stamp = c.get("published_at")
        if prior is not None and _context_key(c) not in before_ctx and stamp and timestamp(stamp) <= cutoff:
            item = dict(title=c["title"], source_id=c.get("source_id"), published=_clock(stamp))
            # published at or before the preceding edition's cutoff: not new since it, first collected here
            (new_context if timestamp(stamp) > since_cut else first_collected).append(item)
    values = []
    for o in packet.get("observations", []):
        if o.get("frequency") == "release" and prior is not None and _release_key(o) not in before_rel:
            extra = {k: o[k] for k in ("consensus", "prior", "previous", "forecast") if k in o}
            values.append(
                dict(
                    id=o["id"],
                    topic=o.get("topic"),
                    measure=o.get("metric"),
                    display=r.formatted(o),
                    reference_period=o.get("reference_period"),
                    published=_clock(o.get("observed_at")),
                    stored_expectation=extra or None,
                )
            )
    if not (released or waiting or new_context or values):
        return (
            None
            if not upcoming
            else dict(
                released=[],
                waiting=[],
                new_context=[],
                release_values=[],
                upcoming=upcoming,
                note=NOT_OBSERVED,
                since=None,
                since_day="",
                first_collected=[],
                basis=_sched_basis(prior),
            )
        )
    since = None if prior is None else _clock(prior["packet"]["run"]["target_time"])
    return dict(
        released=released,
        waiting=waiting,
        new_context=new_context,
        release_values=values,
        upcoming=upcoming,
        note=NOT_OBSERVED + " No surprise is stated: no consensus value is stored.",
        since=since,
        since_day=_day(_session(prior)) if prior is not None and _session(prior) != _session(edition) else "",
        first_collected=first_collected,
        basis=_sched_basis(prior),
    )


def _sched_basis(prior):
    return (
        "Calendar and release rows in this edition's evidence, set against the preceding edition's"
        if prior
        else "Calendar and release rows in this edition's evidence; there is no earlier edition to set them against"
    )


# --- block 5: what would change this read ------------------------------------------------------------------


def _live_watches(edition, cutoff):
    """Watches the standing read holds open at this edition's cutoff, from the stored state (else the record)."""
    state = edition.get("state")
    out = []
    if state:
        watches, _, _ = _state_items(state)
        for w in watches:
            ends = (w.get("horizon") or {}).get("expires_at")
            if w.get("lifecycle") == "active" and ends and timestamp(ends) > cutoff:
                out.append(w)
    return out


def _invalidation(edition, cutoff):
    record = edition.get("interpretation")
    if not record or edition.get("data_only"):
        return None
    run = edition["packet"]["run"]
    upcoming = next_checkpoint(cutoff, current=run["checkpoint"])
    next_edition = dict(
        checkpoint=upcoming["checkpoint"],
        title=CHECKPOINT_TITLES.get(upcoming["checkpoint"], ""),
        clock=_clock(upcoming["scheduled_at"]),
        scheduled_at=upcoming["scheduled_at"],
    )
    items = []
    for w in _live_watches(edition, cutoff):
        h = w["horizon"]
        items.append(
            dict(
                id=w["id"],
                question=w["hypothesis"],
                confirmation=w.get("confirmation") or "",
                contradiction=w.get("contradiction") or "",
                horizon=dict(phrase=h.get("phrase", ""), ends=_clock(h["expires_at"]), expires_at=h["expires_at"]),
                evaluability=w.get("evaluability"),
                evaluability_words=EVALUABILITY_WORDS.get(w.get("evaluability"), ""),
                next_before_horizon=timestamp(upcoming["scheduled_at"]) <= timestamp(h["expires_at"]),
            )
        )
    take = record["narrative"].get("take") or {}
    if not items and not take.get("text"):
        return None
    return dict(
        take=dict(text=take.get("text", ""), evidence_ids=list(take.get("evidence_ids", [])))
        if take.get("text")
        else None,
        watches=items,
        next_edition=next_edition,
        recorded=bool(edition.get("recorded", True)),
        basis=(
            "The take's own breaker and each live watch's own wording, as the analyst stored them. "
            "Evaluability is as stored with the watch. The next edition is the scheduled one; "
            "a recorded edition reports what was scheduled, not a countdown."
        ),
    )


# --- block 6: across sessions ----------------------------------------------------------------------------


def _carried_row(item, edition_session, kind, cutoff):
    first = item.get("first_observed_at")
    if not first:
        return None
    day = _et_date(first)
    history = _history(item, cutoff)[0]
    return dict(
        kind=kind,
        id=item["id"],
        text=_item_text(item),
        first_observed=_clock(first)["short"],
        first_session=day,
        first_day=_day(day),
        age_sessions=_sessions_between(day, edition_session),
        assessments=[
            dict(status=a["status"], reason=a.get("reason") or "", when=_clock(a.get("assessed_at"))["short"])
            for a in history
            if a.get("status") != "new"
        ],
        checkpoint=item.get("checkpoint"),
    )


def _handoff_view(handoff, rows):
    a = (handoff or {}).get("assessment") or {}
    closing = a.get("closing_character") or {}
    watches = [
        dict(text=_expand(w["hypothesis"], rows), horizon=(w.get("horizon") or {}).get("phrase", ""))
        for w in a.get("watches", [])
        if w.get("lifecycle") == "active"
    ]
    session = handoff.get("session") or {}
    return dict(
        session=session.get("date"),
        day=_day(session.get("date")),
        next_session=session.get("next_session"),
        next_day=_day(session.get("next_session")),
        closing=dict(
            text=_expand(closing.get("text", ""), rows),
            label=closing.get("label", ""),
            provisional=bool(closing.get("provisional")),
            made=_clock(closing.get("interpreted_at")),
            checkpoint=closing.get("checkpoint"),
            title=CHECKPOINT_TITLES.get(closing.get("checkpoint"), ""),
        )
        if closing
        else None,
        watches=watches,
        relationships=[_expand(x["statement"], rows).rstrip(".") for x in a.get("relationships", [])],
    )


def _frozen_for(handoff, editions):
    """The rows the closing read's own analysis saw: the frozen evidence of the stored interpretation made at the
    clock the handoff records. When no retained edition holds it, nothing is filled in (a placeholder reads as a
    dash)."""
    made = ((handoff.get("assessment") or {}).get("closing_character") or {}).get("interpreted_at")
    for e in editions:
        record = e.get("interpretation")
        if made and record and timestamp(record["origin"]["target_time"]) == timestamp(made):
            return {k: v for k, v in record.get("evidence", {}).items() if not NAMESPACE.match(k)}
    return {}


def _sessions(edition, kept, cutoff):
    record = edition.get("interpretation")
    if not record or edition.get("data_only"):
        return None
    session = _session(edition)
    state = edition.get("state")
    watches, _, relationships = _state_items(state)
    carried = []
    for kind, items in (
        ("watch", [w for w in watches if w.get("lifecycle") == "active"]),
        ("relationship", relationships),
    ):
        for item in items:
            row = _carried_row(item, session, kind, cutoff)
            if row and row["first_session"] < session:
                carried.append(row)
    inherited = None
    for k in kept:  # newest first: the latest earlier session's close handoff
        if k.get("handoff") and _session(k) < session:
            inherited = _handoff_view(k["handoff"], _frozen_for(k["handoff"], [edition, *kept]))
            break
    forward = (
        _handoff_view(edition["handoff"], _frozen_for(edition["handoff"], [edition, *kept]))
        if edition.get("handoff")
        else None
    )
    if not (carried or inherited or forward):
        return None
    return dict(
        carried=carried,
        inherited=inherited,
        carries_forward=forward,
        basis=(
            "Stored handoffs and the first-observed clocks on stored watches and relationships. Age is "
            "counted in exchange sessions from the calendar, first session included."
        ),
    )


# --- cited prints of a watch whose horizon has passed --------------------------------------------------------


def _label_duplicates(rows):
    """Name the measure on every row whose instrument appears more than once, so two moves of one instrument are
    never two bare names."""
    seen = {}
    for r in rows:
        seen[r["topic"]] = seen.get(r["topic"], 0) + 1
    for r in rows:
        r["label"] = f"{r['topic']} ({r['measure']})" if seen[r["topic"]] > 1 and r.get("measure") else r["topic"]
    return rows


def _slim(row):
    return dict(
        topic=row["topic"],
        measure=row["measure"],
        before=dict(display=row["before"]["display"], when=row["before"]["when"], delayed=row["before"]["delayed"]),
        after=dict(display=row["after"]["display"], when=row["after"]["when"], delayed=row["after"]["delayed"]),
        delta=row["delta"],
        direction=row["direction"],
    )


def _prints(ids, then_rows, now_rows, session):
    """The cited observations of one watch as two prints each, same comparison rules as the windows: (shown, more).
    A measure with no earlier print, no later print or no common basis is left out, never filled in."""
    rows = []
    for ident in _ordered_unique(NAMESPACE.sub("", i) for i in ids):
        then, now = then_rows.get(ident), now_rows.get(ident)
        if then is None or now is None:
            continue
        row, _ = _pair(then, now, session, keep_zero=True)
        if row:
            rows.append(_slim(row))
    _label_duplicates(rows)
    return rows[:MAX_PRINTS], max(0, len(rows) - MAX_PRINTS)


def _timeline(editions):
    """(evidence times, first position of each run id) for `editions`, oldest first. Read once per page so that
    `_ended_prints` finds an edition by bisection instead of re-reading every edition for every ended watch
    (MI-TECHNICAL-DEBT-01 TD-4: that re-reading made one page quadratic in the archive)."""
    first = {}
    for i, e in enumerate(editions):
        first.setdefault(_run_id(e), i)
    return [_target(e) for e in editions], first


def _ended_prints(item, editions, history, timeline=None):
    """Prints for a watch that ended in an earlier edition: the edition that set it, against the last edition
    inside its horizon (or before it was set aside). `editions` is oldest first and none is later than the cutoff;
    `timeline` is `_timeline(editions)`, computed here when not given."""
    times, first = timeline or _timeline(editions)
    refs = item.get("evidence_refs") or []
    at = first.get(item.get("origin_run_id"))
    made = editions[at] if at is not None else None
    ends = [(item.get("horizon") or {}).get("expires_at")] + [
        a["assessed_at"] for a in history if a.get("origin") == "deterministic" and a.get("assessed_at")
    ]
    ends = [timestamp(x) for x in ends if x]
    if not made or not refs or not ends:
        return [], 0
    # the editions after the one that set it and at or before its end: one contiguous run, as the times ascend
    start, stop = bisect_right(times, times[at]), bisect_right(times, min(ends))
    if stop <= start:
        return [], 0
    last = editions[stop - 1]
    return _prints(refs, _catalog(made["packet"]), _catalog(last["packet"]), last["packet"]["run"]["session"])


def _frozen(record):
    return {k: v for k, v in record.get("evidence", {}).items() if not NAMESPACE.match(k)}


def _expand(text, rows):
    """The page's own placeholder resolution (`render.presentation.expand`), so a watch's text here is the text the
    page prints and the two can be matched."""
    r = _render()

    def value(match):
        row = rows.get(match[1])
        return r.formatted(row) if row else r.NOT_APPLICABLE

    return r.PLACEHOLDER.sub(value, text)


def _watch_prints(edition, kept, cutoff):
    """For each watch on this page whose horizon has passed and that has no stored verdict: the prints of what it
    cites, as the analysis (or the edition that set it) saw them and as this edition has them. Nothing here judges
    the watch: its criteria are prose."""
    record = edition.get("interpretation")
    if not record or edition.get("data_only"):
        return None
    narrative = record["narrative"]
    frozen = _frozen(record)
    now_rows = _catalog(edition["packet"])
    session = edition["packet"]["run"]["session"]
    state = edition.get("state")
    live, retired, _ = _state_items(state)
    by_id = {w["id"]: w for w in [*live, *retired]}
    by_text = {w.get("hypothesis"): w for w in [*live, *retired]}
    updates = {u["carried_id"]: u.get("assessment") for u in narrative.get("watch_updates", [])}
    candidates = []
    for index, (w, h) in enumerate(zip(narrative.get("watches", []), record.get("horizons", []))):
        candidates.append(
            dict(
                source="analysis",
                index=index,
                raw=w["condition"],
                id=None,
                ids=w.get("evidence_ids", []),
                expires=h.get("expires_at"),
                lifecycle=None,
            )
        )
    prior = record.get("prior_state") or {}
    for index, w in enumerate(prior.get("watches") or [] if prior.get("status") == "available" else []):
        candidates.append(
            dict(
                source="carried",
                index=index,
                raw=w["hypothesis"],
                id=w["id"],
                ids=w.get("evidence_refs", []),
                expires=(w.get("horizon") or {}).get("expires_at"),
                lifecycle=w.get("lifecycle"),
            )
        )
    items = []
    for c in candidates:
        ended = bool(c["expires"]) and timestamp(c["expires"]) <= cutoff or c["lifecycle"] == "expired"
        if not ended:
            continue
        item = by_id.get(c["id"]) or by_text.get(c["raw"])
        stored = bool(item) and any(
            a.get("origin") == "analyst" and a["status"] in VERDICTS for a in _history(item, cutoff)[0]
        )
        if stored or updates.get(c["id"]) in VERDICTS:
            continue
        made = next((e for e in kept if item and _run_id(e) == item.get("origin_run_id")), None)
        from_edition = made is not None and c["source"] == "carried"
        then_rows = _catalog(made["packet"]) if from_edition else frozen
        set_at = _target(made) if from_edition else timestamp(record["origin"]["target_time"])
        # the later print: the last retained edition inside the horizon when there is one (the same rule as the
        # Earlier calls rows), otherwise this edition's print, labelled as the latest print after the horizon ended
        inside = [
            e for e in [*reversed(kept), edition] if c["expires"] and set_at < _target(e) <= timestamp(c["expires"])
        ]
        last = inside[-1] if inside else None
        shown, more = _prints(
            c["ids"],
            then_rows,
            _catalog(last["packet"]) if last else now_rows,
            last["packet"]["run"]["session"] if last else session,
        )
        if not shown:
            continue
        items.append(
            dict(
                source=c["source"],
                index=c["index"],
                raw=c["raw"],
                text=_expand(c["raw"], {**now_rows, **frozen}),
                horizon_ended=_clock(c["expires"]) if c["expires"] else None,
                later="inside" if last else "after",
                prints=shown,
                more=more,
                judged=False,
            )
        )
    if not items:
        return None
    return dict(
        entries=items,
        note="The page does not judge this: the stored criteria are prose, not values.",
        basis=(
            "Watches on this page whose horizon has passed and that have no stored verdict. Each cited observation is "
            "shown at the print the analysis (or the edition that set the watch) saw and at this edition's print, "
            "under the same rules and clocks as What changed."
        ),
    )


# --- block 7: how earlier calls fared --------------------------------------------------------------------


def _earlier_calls(edition, kept, cutoff, skip=()):
    if not edition.get("interpretation") or edition.get("data_only"):
        return None
    editions = [*reversed(kept), edition]  # oldest first; the edition's own state is the newest
    timeline = _timeline(editions)
    watches, relationships, seen_ended = {}, {}, set()
    structured = total = later_dropped = 0
    words = dict.fromkeys(VERDICTS, 0)  # the last stored analyst verdict of each ended watch, counted by its word
    for e in editions:
        live, retired, rels = _state_items(e.get("state"))
        for item in [*live, *retired]:
            watches[item["id"]] = item
            if item.get("lifecycle") in ("expired", "retired"):
                seen_ended.add(item["id"])
        for item in rels:
            relationships[item["id"]] = item
    present = {r["id"] for r in _state_items(edition.get("state"))[2]}
    rows, counts = (
        [],
        dict(
            ended=0,
            with_verdict=0,
            without_verdict=0,
            without_verdict_prints_on_hand=0,
            dropped_by_limit=0,
            relationships_reversed=0,
            relationships_no_longer_carried=0,
            awaiting_judgement=0,
            still_open=0,
        ),
    )
    for ident, item in watches.items():
        structured += bool(item.get("values"))
        total += 1
        history, later = _history(item, cutoff)
        later_dropped += later
        if ident in seen_ended:
            analyst = [a for a in history if a.get("origin") == "analyst"]
            verdict = any(a["status"] in VERDICTS for a in analyst)
            dropped = any(a.get("origin") == "deterministic" for a in history)
            if verdict:
                words[next(a["status"] for a in reversed(analyst) if a["status"] in VERDICTS)] += 1
            counts["ended"] += 1
            counts["with_verdict" if verdict else "without_verdict"] += 1
            if not verdict and item.get("evaluability") == "assessable" and not dropped:
                counts["without_verdict_prints_on_hand"] += 1
            counts["dropped_by_limit"] += dropped and not verdict
            shown, extra = _ended_prints(item, editions, history, timeline)
            rows.append(
                dict(
                    kind="watch",
                    prints=shown,
                    prints_more=extra,
                    text=_item_text(item),
                    first_observed=_clock(item.get("first_observed_at"))["short"],
                    first_session=_et_date(item["first_observed_at"]),
                    first_day=_day(_et_date(item["first_observed_at"])),
                    outcome="verdict" if verdict else "no verdict",
                    detail=(
                        "dropped: at most three watches are carried"
                        if dropped and not verdict
                        else "ended with comparable prints on hand and no verdict stored"
                        if not verdict and item.get("evaluability") == "assessable"
                        else "ended without a verdict"
                        if not verdict
                        else ""
                    ),
                    history=[
                        dict(
                            status=a["status"],
                            origin=a.get("origin"),
                            reason=a.get("reason") or "",
                            when=_clock(a.get("assessed_at"))["short"],
                        )
                        for a in history
                    ],
                )
            )
        elif (item.get("horizon") or {}).get("expires_at") and timestamp(item["horizon"]["expires_at"]) <= cutoff:
            counts["awaiting_judgement"] += 1
        else:
            counts["still_open"] += 1
    for ident, item in relationships.items():
        history, later = _history(item, cutoff)
        later_dropped += later
        analyst = [a for a in history if a.get("origin") == "analyst"]
        reversed_ = bool(analyst) and analyst[-1]["status"] == "reversed"
        gone = ident not in present
        if reversed_ or gone:
            counts["relationships_reversed" if reversed_ else "relationships_no_longer_carried"] += 1
            rows.append(
                dict(
                    kind="relationship",
                    prints=[],
                    prints_more=0,
                    text=_item_text(item),
                    first_observed=_clock(item.get("first_observed_at"))["short"],
                    first_session=_et_date(item["first_observed_at"]),
                    first_day=_day(_et_date(item["first_observed_at"])),
                    outcome="verdict" if reversed_ else "no verdict",
                    detail="reversed" if reversed_ else "no longer carried; no reversal stored",
                    history=[
                        dict(
                            status=a["status"],
                            origin=a.get("origin"),
                            reason=a.get("reason") or "",
                            when=_clock(a.get("assessed_at"))["short"],
                        )
                        for a in history
                    ],
                )
            )
    ended = counts["ended"] + counts["relationships_reversed"] + counts["relationships_no_longer_carried"]
    if not ended:
        return None
    rows = [r for r in rows if r["text"] not in skip]  # a watch on this page has its own line there
    rows.sort(key=lambda r: r["first_session"], reverse=True)
    dates = sorted(_session(e) for e in editions)
    sessions = _sessions_between(dates[0], dates[-1])
    return dict(
        window=dict(
            first=dates[0],
            last=dates[-1],
            first_day=_day(dates[0]),
            last_day=_day(dates[-1]),
            editions=len(editions),
            sessions=sessions,
        ),
        counts=counts,
        verdict_words=[dict(word=word, n=n) for word, n in words.items() if n],
        rows=rows[:MAX_EARLIER],
        more=max(0, len(rows) - MAX_EARLIER),
        score=(
            "No score or hit rate is given. "
            + ("Fewer than 20 sessions are retained here." if sessions is not None and sessions < 20 else "")
            + " These are counts of stored records."
        ).replace("  ", " "),
        deterministic=dict(
            available=bool(structured),
            watches_with_structured_criteria=structured,
            watches_seen=total,
            reason=(
                "The stored criteria are prose; none is scored."
                if not structured
                else "Some watches store criterion values, but no scoring rule is declared."
            ),
        ),
        later_assessments_dropped=later_dropped,
        basis=(
            "Watches and relationships that have ended in the retained editions, with the verdicts the analyst "
            "stored. `Ended without a verdict` is a stored fact, not a failure rate."
        ),
    )


# --- the entry point -----------------------------------------------------------------------------------------


def view(edition, earlier):
    """The analytical-continuity blocks for one recorded edition, or None when the record supports none.

    `edition`: dict(packet, interpretation, state, handoff, meta, slug, data_only[, degraded, recorded]).
    `earlier`: editions of the same shape; anything not strictly before this edition's evidence cutoff is dropped
    and counted here, whatever the caller passed."""
    cutoff = _target(edition)
    kept, dropped = _admit_earlier(edition, earlier)
    data_only = bool(edition.get("data_only"))
    # a stored assessment dated after the cutoff is dropped from this edition's own state too
    watch_prints = _watch_prints(edition, kept, cutoff)
    on_page = {i["raw"] for i in (watch_prints or {}).get("entries", [])}
    blocks = dict(
        read=_read(edition, kept, cutoff),
        changed=_changed(edition, kept, cutoff),
        rival=_rival(edition, cutoff),
        scheduled=_scheduled(edition, kept, cutoff),
        invalidation=_invalidation(edition, cutoff),
        sessions=_sessions(edition, kept, cutoff),
        earlier_calls=_earlier_calls(edition, kept, cutoff, on_page),
        watch_prints=watch_prints,
    )
    if not any(blocks.values()):
        return None
    kind = (
        "data_only"
        if data_only
        else "degraded"
        if edition.get("degraded")
        else "carried"
        if blocks["read"] and blocks["read"]["carried"]
        else "analysis"
    )
    return dict(
        rules=RULES,
        kind=kind,
        checkpoint=_checkpoint(edition),
        session=_session(edition),
        first_of_session=_first(edition, kept),
        earlier_used=len(kept),
        earlier_dropped=dropped,
        cutoff=edition["packet"]["run"]["target_time"],
        not_observed=NOT_OBSERVED,
        **blocks,
    )
