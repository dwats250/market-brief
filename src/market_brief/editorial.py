"""Deterministic editorial lines computed from fields the run already holds (WP2-B C2, C3, and the C5 view).

Each builder is a pure function of the evidence packet (and, for C5, the frozen narrative). None calls a model, reads
the network or a clock. Each returns None when its inputs are absent, so the page renders nothing rather than a
guess. `view()` assembles the blocks the page's one partial (`templates/_synopsis.html.j2`) prints, and only for the
flags that are on (`experiments.py`); with every flag off it returns None and the page is byte for byte production.
"""

from datetime import datetime, time

import exchange_calendars as xcals

from . import experiments, session_timeline, synopsis
from .collect import RECOVERED_TRADE
from .evidence import ET, SECTOR_ETFS, USABLE, finite, timestamp
from .schedule import CHECKPOINT_TITLES, VANCOUVER, VANCOUVER_LABEL
from .state import SECTOR_FLOOR
from .state import snapshot as market_snapshot

PRINT_VENUE = "exchange"  # the Brief's intraday prints are IEX exchange trades
PREMARKET_OPENS = time(4, 0)   # ET: exchange extended hours begin; before it a print is overnight
PRINT_METRICS = {"premarket return", "intraday return"}
PRIOR_CLOSE = "prior close "
AFTER_HOURS_REASON = "after-hours trade, after the regular-session close"
STAGES = (("prior_close", "prior regular close"), ("overnight", "overnight"), ("premarket", "premarket"),
          ("regular", "regular session"), ("after_hours", "after-hours"))


def calendar():
    return xcals.get_calendar("XNYS")


def trade_date(observed, venue=None):
    """The exchange session a print belongs to, or None: the one rule of `session_timeline.trade_date`.

    Nasdaq 23/5 ('exchange') prints from 21:00 ET and BOATS ('ats') prints from 20:00 ET belong to the next trading day,
    and a print inside the exchange pause (20:00-21:00 ET) has no trade date. An unknown venue is treated like the
    exchange, the conservative choice: between 20:00 and 21:00 ET nothing is claimed for the next day. Outside that,
    a print belongs to the session of its Eastern date or the next one when the exchange is closed (so Friday 19:59 ET
    is Friday, every weekend hour is Monday and Sunday night is never a standalone Sunday)."""
    iso = session_timeline.trade_date(observed, venue or "exchange")
    return None if iso is None else datetime.fromisoformat(iso).date()


def phase(observed, venue=None):
    """`(trade date, stage)` of a print: overnight, premarket, regular or after_hours, by its own clock against its
    trading date's session; `(None, "pause")` inside the exchange pause. An after-hours print is refused as session
    evidence upstream; it is classified here only so the line can say it was seen."""
    day = trade_date(observed, venue)
    if day is None:
        return None, "pause"
    cal = calendar()
    opening = cal.session_open(day.isoformat()).to_pydatetime()
    closing = cal.session_close(day.isoformat()).to_pydatetime()
    if observed < opening:
        extended = datetime.combine(day, PREMARKET_OPENS, tzinfo=ET)
        return day, "overnight" if observed < extended else "premarket"
    return day, "regular" if observed <= closing else "after_hours"


def prior_close_date(row, day):
    """The prior regular close a print is measured against: the row's own statement, else the session before its
    trading date. `(date text, source)`."""
    reason = row.get("reason") or ""
    at = reason.find(PRIOR_CLOSE)
    if at >= 0:
        stated = reason[at + len(PRIOR_CLOSE):at + len(PRIOR_CLOSE) + 10]
        if len(stated) == 10 and stated[4] == "-" and stated[7] == "-":
            return stated, "row"
    return calendar().previous_session(day.isoformat()).date().isoformat(), "calendar"


def _usable_prints(packet):
    cutoff = timestamp(packet["run"]["target_time"])
    prints = []
    for row in packet.get("observations", []):
        if (row.get("frequency") != "intraday" or row.get("metric") not in PRINT_METRICS
                or row.get("status") not in USABLE or not finite(row.get("value"))):
            continue
        try:
            observed = timestamp(row["observed_at"])
        except (KeyError, TypeError, ValueError, AttributeError):
            continue  # an undated print proves nothing about a phase
        if observed <= cutoff:
            prints.append((observed, row))
    return prints


def _refused_after_hours(packet):
    return sum(1 for row in packet.get("observations", [])
               if row.get("frequency") == "intraday" and row.get("reason") == AFTER_HOURS_REASON)


def _day_label(day):
    return f"{day:%a} {day:%b} {day.day}"


def _clock(observed):
    return (f"{observed.astimezone(ET):%-I:%M %p} ET ({observed.astimezone(VANCOUVER):%-I:%M %p} "
            f"{VANCOUVER_LABEL})")


def handoff_line(packet):
    """The session handoff line (C2), or None without a timestamped usable print to place.

    Trading date, the stage the newest print belongs to along prior regular close, overnight, premarket, regular
    session and after-hours (a stage with no print says `not observed`; overnight is never claimed without one), the
    print's own time and basis, and the named anchor its return is measured against. The return basis is always the
    previous regular close; a within-session move is a different measurement and is not on this line. A near-close
    PROVISIONAL print is "provisional, not an official close"; a print recovered afterwards from trade history is
    "retrospective"; an after-hours trade was refused upstream and is only counted, never a stage this line stands on.
    """
    # A print inside the exchange pause has no trading date, so it places nothing.
    prints = [(when, row) for when, row in _usable_prints(packet) if trade_date(when, PRINT_VENUE) is not None]
    if not prints:
        return None
    observed, latest = max(prints, key=lambda pair: pair[0])
    day, current = phase(observed, PRINT_VENUE)
    # Only prints of the newest print's trading date place the stages; an earlier date's belong to another session.
    seen = {stage for when, row in prints for date_, stage in [phase(when, PRINT_VENUE)] if date_ == day}
    anchor, anchor_source = prior_close_date(latest, day)
    anchor_label = f"prior regular close {_day_label(datetime.fromisoformat(anchor).date())}"
    stages = []
    for key, label in STAGES:
        if key == "prior_close":
            state = "anchor"
        elif key == current:
            state = "current"
        elif key in seen:
            state = "observed"
        else:
            state = "not observed"
        stages.append(dict(key=key, label=anchor_label if key == "prior_close" else label, state=state))
    reason = latest.get("reason") or ""
    qualifiers = []
    if latest.get("status") == "PROVISIONAL":
        qualifiers.append("provisional, near the close, not an official close")
    if RECOVERED_TRADE in reason:
        qualifiers.append("recovered afterwards from trade history (retrospective), not a timely observation")
    if latest.get("status") == "DELAYED":
        qualifiers.append("delayed")
    refused = _refused_after_hours(packet)
    notes = []
    if refused:
        notes.append(f"{refused} after-hours trade{'s' if refused != 1 else ''} refused as session evidence; "
                     "after-hours is never a close")
    if anchor_source == "calendar":
        notes.append("the print states no prior close; the anchor is the session before its trading date")
    return dict(
        date=day.isoformat(), date_label=_day_label(day), stages=stages, current=current,
        observed=_clock(observed), basis=("; ".join(qualifiers) or "latest IEX trade"),
        anchor=anchor_label,
        return_basis=f"Returns here are against the {anchor_label}, not within-session moves.",
        notes=[note[0].upper() + note[1:] for note in notes], refs=[latest["id"]])


BASIS_WORDS = {"overnight": "overnight return", "premarket": "premarket return", "regular": "session return",
               "after_hours": "after-hours return"}


def return_basis(row):
    """The session-relative basis of one intraday print (C4), or None when it cannot be placed.

    The metric string `premarket return` is the measurement's identity (comparison keys, the market-state and render
    filters); it is the same for a 9:00 AM print and a 3:59 PM one, so a record that quotes it alone mislabels every
    in-session print (finding F11). This names what the print is: its stage against its own trading date, the prior
    regular close it is measured against, and whether it is provisional or recovered. The metric is not touched."""
    if row.get("frequency") != "intraday" or row.get("metric") not in PRINT_METRICS:
        return None
    try:
        day, stage = phase(timestamp(row["observed_at"]), PRINT_VENUE)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    if day is None:
        return None
    anchor, _ = prior_close_date(row, day)
    text = f"{BASIS_WORDS[stage]} vs prior regular close {anchor}"
    if stage == "after_hours":
        text += "; an after-hours trade, not a regular-session close"
    if row.get("status") == "PROVISIONAL":
        text += "; provisional near the close, not an official close"
    if RECOVERED_TRADE in (row.get("reason") or ""):
        text += "; recovered afterwards from trade history (retrospective)"
    return text


def basis_word(row):
    """The session-relative name of one intraday print's measure (`BASIS_WORDS`: overnight, premarket, session or
    after-hours return), or None when the row is not a placeable intraday print. The analyst's context uses it
    (flag `analysis.session_basis_labels`) because the metric string `premarket return` is the measurement's identity
    for every intraday print, whatever session stage it was taken in (B-3). Nothing else is derived from the row."""
    if row.get("frequency") != "intraday" or row.get("metric") not in PRINT_METRICS:
        return None
    try:
        day, stage = phase(timestamp(row["observed_at"]), PRINT_VENUE)
    except (KeyError, TypeError, ValueError, AttributeError):
        return None
    return None if day is None else BASIS_WORDS[stage]


def label_return_bases(packet):
    """Add `basis_label` to every placeable intraday print in the packet (flag `session_relative_label`). Additive:
    no existing field changes, so identity, comparisons and every filter on the metric string behave as before."""
    for row in packet.get("observations", []):
        label = return_basis(row)
        if label:
            row["basis_label"] = label
    return packet


ANCHOR_ORDER = ("latest", "premarket", "previous_close")
RATE_TOPICS = ("US 2Y", "US 10Y")
CREDIT_WORDS = ("oas", "credit")
MINUS = "\u2212"


def _signed_bp(delta):
    bp = round(delta * 100)
    return f"{'+' if bp > 0 else MINUS if bp < 0 else ''}{abs(bp)} bp"


def _anchor_words(anchor, summary, session=None):
    """An edition of a session other than the page's own (`session`) is dated, as the page's caption is: it stands in
    for a close that was never recorded (`continuity._previous_state`)."""
    if anchor == "previous_close":
        return f"since the last close ({_day_label(datetime.fromisoformat(summary['session_date']).date())})"
    title = CHECKPOINT_TITLES.get(summary.get("checkpoint"), "last")
    cutoff = timestamp(summary["evidence_cutoff"]).astimezone(ET)
    of = summary.get("session_date")
    dated = f"{_day_label(datetime.fromisoformat(of).date())}, " if session and of not in (None, session) else ""
    return f"since the {title} page ({dated}{cutoff:%-I:%M %p} ET)"


def _rates_part(rows):
    """`(text, ref ids)` for the Treasury comparisons of one anchor: changed, unchanged or not observed.

    Only the yield levels are compared (unit `% yield`, delta in percentage points). The same topics also carry derived
    rows in other units (bp changes, bp/day volatility, percentile points); read as yields they printed a 3 bp change
    as "+300 bp" under the 10Y's name (AH-BRIEF-05)."""
    rows = [r for r in rows if r.get("topic") in RATE_TOPICS and r.get("unit") == "% yield"]
    if not rows:
        return "rates not observed", []
    changed = sorted((r for r in rows if r["status"] == "changed"), key=lambda r: r["topic"])
    if changed:
        text = ", ".join(f"{r['topic']} {_signed_bp(r['delta'])}" for r in changed)
        return f"rates changed ({text})", [r["current_ref"] for r in changed]
    statuses = {r["status"] for r in rows}
    refs = [r["current_ref"] for r in rows if r.get("current_ref")]
    if statuses == {"no_new_observation"}:
        return "rates unchanged (same Treasury curve)", refs
    if statuses == {"unavailable"}:
        return "rates not observed", []
    return "rates not comparable", refs


def _breadth_part(packet):
    """`(text, ref ids)`: sector ETFs above their prior close at the earlier snapshot and now, on the cohort held at
    both, only when both are regular-session snapshots of one session against one prior close."""
    before = (packet.get("continuity") or {}).get("market_state")
    now = market_snapshot(packet)
    if not before or before.get("session_date") != now["session_date"]:
        return "breadth not compared (no earlier same-session snapshot)", []
    cohort = sorted(SECTOR_ETFS & set(before.get("rows", {})) & set(now["rows"]))
    priors = {(side["rows"][s]["prior_close"], side["rows"][s].get("close_feed"))
              for side in (before, now) for s in cohort}
    if len(cohort) < SECTOR_FLOOR or len(priors) != 1:
        return "breadth not comparable", []
    up_before = sum(before["rows"][s]["value"] > 0 for s in cohort)
    up_now = sum(now["rows"][s]["value"] > 0 for s in cohort)
    verb = "unchanged" if up_now == up_before else "more" if up_now > up_before else "fewer"
    text = (f"sector breadth {verb}: {up_before} of {len(cohort)} sector ETFs above their prior close, "
            f"now {up_now} of {len(cohort)}")
    return text, [now["rows"][s]["id"] for s in cohort]


def _credit_part(packet):
    for field in ("observations", "derived"):
        for row in packet.get(field, []):
            haystack = " ".join(str(row.get(k, "")) for k in ("id", "topic", "source_id")).lower()
            if row.get("status") in USABLE and any(word in haystack for word in CREDIT_WORDS):
                return None  # a credit measure exists; this line has no rule for it, so it says nothing
    return "credit not observed", []


def continuity_line(packet):
    """'Since the last page: ...' (C3), computed from the stored previous block, or None.

    The block is the prior state continuity admitted (`packet['continuity']`): its newest anchor (the last accepted
    edition, else the premarket, else the previous close), the deterministic comparisons against it, and the
    same-session market snapshot a refresh keeps. Three domains are always named, each as computed: rates (changed in
    whole bp, unchanged, not observed), equity breadth (sector ETFs above their prior close, then and now) and credit
    (nothing collects it, so 'not observed'). Nothing is narrated and no domain is inferred from another."""
    continuity = packet.get("continuity") or {}
    if continuity.get("status") != "available":
        return None
    anchors = continuity.get("anchors") or {}
    anchor = next((name for name in ANCHOR_ORDER if name in anchors), None)
    if anchor is None:
        return None
    rows = [c for c in continuity.get("comparisons", []) if c.get("anchor") == anchor]
    parts = []
    refs = []
    for builder in (lambda: _rates_part(rows), lambda: _breadth_part(packet), lambda: _credit_part(packet)):
        part = builder()
        if part:
            parts.append(part[0])
            refs += [ident for ident in part[1] if ident not in refs]
    label = _anchor_words(anchor, anchors[anchor], ((packet.get("run") or {}).get("session") or {}).get("date"))
    return dict(label=label[0].upper() + label[1:], parts=parts, refs=refs)


STATE_LABELS = dict(strengthened="strengthened", weakened="weakened", reversed="reversed", pending="pending",
                    unresolved="unresolved")
READ_LIMIT = 2
VERDICT_STATES = ("strengthened", "weakened", "reversed")


def synopsis_view(narrative, tools):
    """The opening synopsis, composed from the analyst's own `character` sentence and `take`, or None.

    Nothing is generated. `character` (how the tape is trading) opens it and the take (the stance and its breaker)
    follows when the two together stay within WORD_LIMIT words. Each sentence has passed the existing validator when the
    analysis was accepted; here each also passes the deterministic semantic check (direction, comparison, superlative,
    scope and absence words against the rows it cites, at the values the analyst saw). A `character` that fails leaves
    the page as the baseline prints it; a take that fails or does not fit stays in the read, where it already is.
    Returns `dict(parts, take_included, words, omitted)`; `omitted` names what was left out and why, for the page."""
    if not narrative or not tools:
        return None
    values, omitted, parts, words = tools.get("values") or {}, [], [], 0
    for name in ("character", "take"):
        record = narrative.get(name) or {}
        if not (record.get("text") or "").strip():
            continue
        found = synopsis.problems(record, values)
        if found:
            omitted.append(dict(record=name, problem=found[0]))
            if name == "character":
                break
            continue
        text = tools["expand"](record["text"])
        count = len(text.split())
        if words + count > synopsis.WORD_LIMIT:
            omitted.append(dict(record=name, problem=f"does not fit {synopsis.WORD_LIMIT} words ({words + count})"))
            if name == "character":
                break  # the synopsis opens with the character sentence; without it the page keeps the baseline dek
            continue
        parts.append(dict(name=name, text=text, markers=tools["frozen"](record["evidence_ids"])))
        words += count
    if not parts:
        return dict(parts=[], take_included=False, words=0, omitted=omitted) if omitted else None
    return dict(parts=parts, take_included=len(parts) > 1, words=words, omitted=omitted)


def read_changes_view(carried):
    """'What changed our read?': up to two carried questions, in the watch's own words, each with its state.

    A question the analyst judged carries that verdict (strengthened, weakened, reversed: already validated against the
    question's evidence by continuity); one whose horizon has not passed is `pending`, and one that lapsed with no
    judgement is `unresolved`, both computed. The question text is the carried watch's, never rewritten. The reasons
    stay where they already are, under What changed."""
    rows = []
    for watch in carried or []:
        verdict = watch.get("assessment")
        if verdict in VERDICT_STATES:
            state = verdict
        elif verdict == "unresolved" or (not verdict and (watch.get("expired") or watch.get("lifecycle") != "active")):
            state = "unresolved"
        else:
            state = "pending"
        rows.append(dict(question=watch["hypothesis"], state=state, label=STATE_LABELS[state],
                         markers=watch.get("refs") or []))
    order = {name: rank for rank, name in enumerate((*VERDICT_STATES, "pending", "unresolved"))}
    rows.sort(key=lambda row: order[row["state"]])  # stable: the carry order within a state
    return rows[:READ_LIMIT] or None


def view(packet, narrative=None, tools=None, interpretation=None):
    """The blocks the page's partial prints, for the flags that are on; None when there are none (production).

    `tools` carries the presenter's own `expand` (placeholders to values), `current` and `frozen` (evidence markers
    for this run's rows and for the rows the analysis was frozen with)."""
    refs = tools["current"] if tools else None
    blocks = {}
    if experiments.enabled("session_handoff_line"):
        line = handoff_line(packet)
        if line:
            blocks["handoff"] = dict(line, markers=refs(line["refs"]) if refs else [])
    if experiments.enabled("continuity_line"):
        line = continuity_line(packet)
        if line:
            blocks["since"] = dict(line, markers=refs(line["refs"]) if refs else [])
    if experiments.enabled("synopsis") and tools:
        for name, built in (("synopsis", synopsis_view(narrative, tools)),
                            ("read", read_changes_view(tools.get("carried")))):
            if built:
                blocks[name] = built
    return blocks or None
