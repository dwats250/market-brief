"""The composed Brief (MI-BRIEF-COMPOSITION-01 and -02, flag `brief_composition`, native reading surface only).

This module decides nothing about markets. It reads the view the page already holds (and, for the latest prints, the
page's own evidence catalog) and answers composition questions, each by a fixed rule stated here and in
docs/brief-composition.md:

  standouts   which already-computed observations are extreme on their own stated scale, so they are named once
              near the top of the page (never more than three, never a new measurement, never a cause)
  promote     which rates relationship shows its full figure in the main read instead of a miniature
  equity      whether the sector and mega-cap tables share a measurement basis, so one key can state it
  continuity  the counts of stored outcomes for earlier watches, as marks to draw (counts only: no score)
  latest      on a page that carries an earlier read: the read's lead instruments at this page's latest print,
              beside their print at the read, so the page leads with the market as last observed (-02)
  ahead       what is still ahead at this page's clock (open watches, scheduled releases not yet due) and what has
              already passed (watches past their horizon, releases whose time passed), so they are never mixed (-02)

Everything returned is text and numbers that already exist on the page; nothing here reads an archive, calls a model
or changes a stored record. With the flag off `compose` is never called and the page is unchanged."""

import re

from .evidence import USABLE

MAX_STANDOUTS = 3
RANK_HIGH, RANK_LOW = 95.0, 5.0  # a percentile at or beyond these, on the scale the measure itself states
MAX_MARKS = 40  # continuity marks drawn on one page: two rows at a 390 px phone width; every count stays in the key
STATUS_MARKS = {"DELAYED": "delayed", "PROVISIONAL": "provisional"}  # a print's own status, as the tables mark it


def _measured(participation):
    return bool(participation) and participation.get("kind") != "carried_reference" \
        and participation.get("status") != "not_measured"


def _participation_standouts(participation, subjects=None):
    """An index whose own move and breadth disagree under the participation rule (its `divergent` class). Opening
    editions only: a carried edition keeps the opening reading as a dated reference, never as a current standout. None
    where the page draws the same fact as its subject (`subjects`, `beneath`)."""
    out = []
    if not _measured(participation) or "beneath" in (subjects or {}).get("drawn", ()):
        return out
    for index in participation.get("indexes") or []:
        verdict = index.get("verdict") or {}
        if index.get("status") != "measured" or verdict.get("key") != "divergent":
            continue
        move = index.get("move") or {}
        out.append(dict(
            group="Breadth", key=f'participation-{index["key"]}',
            text=f'{index["name"]}: {verdict["label"][:1].lower()}{verdict["label"][1:]}',
            detail=(f'{index["adv_display"]} of members rising while the Lab\'s {move.get("symbol", index["proxy"])} '
                    f'was {move.get("display", "not measured")}'),
            when=index.get("clock") or participation.get("clock") or ""))
    return out


def _rates_standouts(macro_view, panel):
    out = []
    rel = (macro_view or {}).get("rel") or {}
    history, gap = rel.get("history") or {}, (macro_view or {}).get("gap") or {}
    previews = (macro_view or {}).get("previews") or {}
    date = (previews.get("curve") or {}).get("date") or (macro_view or {}).get("basis") or ""
    if history.get("extreme") and gap.get("display") and history.get("note"):
        out.append(dict(group="Rates", key="curve", text=f'2s10s {gap["display"]}', detail=history["note"],
                        when=date))
    rank = (previews.get("history") or {}).get("rank")
    volatility = (panel or {}).get("volatility") or {}
    if rank is not None and (rank >= RANK_HIGH or rank <= RANK_LOW) and volatility.get("text"):
        out.append(dict(group="Rates", key="history", text="10-year yield volatility",
                        detail=_rank_first(volatility["text"]),
                        when=(previews.get("history") or {}).get("date") or date))
    contrib = rel.get("contrib") or {}
    rows = contrib.get("rows") or []
    if rows and rows[0].get("label") in (contrib.get("offsets") or []):
        parts = (macro_view or {}).get("parts") or {}
        if parts.get("sentence"):
            out.append(dict(group="Rates", key="parts", text="Real yield and inflation compensation offset",
                            detail=parts["sentence"], when=parts.get("date") or date))
    return out


def _rank_first(text):
    """The stored volatility statement with its rank clause first and its parenthesis dropped: the same words."""
    head, sep, tail = text.partition("; ")
    return f'{tail.split(" (")[0]}; {head}' if sep and tail else text


def history_preview(view):
    """The history miniature's numbers, with the rank written as the stored volatility statement writes it, so the
    head never prints two roundings of one percentile. None when the statement holds no such figure."""
    preview = ((view.get("macro_view") or {}).get("previews") or {}).get("history")
    text = (((view.get("macro") or {}).get("panel") or {}).get("volatility") or {}).get("text") or ""
    match = re.search(r"(\d+(?:\.\d+)?(?:st|nd|rd|th)) percentile", text)
    if not (preview and match and preview.get("rank_display")):
        return None
    return dict(preview, rank_display=match.group(1))


def standouts(view):
    """At most MAX_STANDOUTS, breadth before rates, each `{group, key, text, detail, when}`. First come the subjects
    that an accepted rule found and that have no block of their own (`amon_subjects.compose`)."""
    subjects = view.get("subjects")
    found = [*(subjects or {}).get("lines", ())]
    found += _participation_standouts(view.get("participation_view"), subjects)
    found += _rates_standouts(view.get("macro_view"), (view.get("macro") or {}).get("panel"))
    return found[:MAX_STANDOUTS]


def promote(found):
    """At most one rates relationship shows its full figure in the main read: the first rates standout the page
    holds a figure of (the 2s10s path, the contribution bars). Volatility has no figure of its own, so it never
    promotes one. The others keep their miniature, their numbers and one sentence on the page, and the full
    figure one disclosure away."""
    first = next((item["key"] for item in found if item["key"] in ("curve", "parts")), None)
    return dict(curve=first == "curve", history=False, parts=first == "parts")


def equity(view):
    """One footer for the sector and mega-cap tables only when both state the same change basis and clock and both
    spreads are 20-session return spreads; each table keeps its own benchmark beside its header either way."""
    sectors, equities = view.get("sectors") or {}, view.get("equities") or {}
    if not (sectors.get("rows") and equities.get("rows")):
        return dict(shared=None)
    lead = "20-session return spread vs "
    same = (sectors.get("change_label") == equities.get("change_label") and sectors.get("asof") == equities.get("asof")
            and (sectors.get("notes") or []) == (equities.get("notes") or [])
            and str(sectors.get("spread_label", "")).startswith(lead)
            and str(equities.get("spread_label", "")).startswith(lead))
    if not same:
        return dict(shared=None)
    parts = ["Both tables: 20-session return spread against the benchmark named in the column head",
             sectors["change_label"][:1].lower() + sectors["change_label"][1:]]
    if sectors.get("asof"):
        parts.append(sectors["asof"])
    return dict(shared=" · ".join(parts) + ".", notes=list(sectors.get("notes") or []))


def continuity(depth, results=False):
    """Marks for the stored outcomes of earlier watches: one mark per ended watch, grouped by what the record
    holds. These are counts of stored records. No hit rate, score or verdict is derived from them. `results`: the page
    also prints our own results (`outcomes`), so a watch without a verdict is one no read judged."""
    calls = (depth or {}).get("earlier_calls")
    sessions = (depth or {}).get("sessions") or {}
    if not calls and not (sessions.get("inherited") or sessions.get("carries_forward")):
        return None
    out = dict(groups=[], window=None, awaiting=0, open=0, total=0,
               inherited=sessions.get("inherited"), carries_forward=sessions.get("carries_forward"))
    if calls:
        counts = calls["counts"]
        words = [dict(key=f'verdict-{w["word"]}', label=w["word"], n=w["n"], judged=True)
                 for w in calls.get("verdict_words") or [] if w["n"]]
        if not words and counts.get("with_verdict"):
            words = [dict(key="verdict", label="with a stored verdict", n=counts["with_verdict"], judged=True)]
        groups = words + [dict(key="none", label="judged by no later read" if results else "ended without a verdict",
                               n=counts["without_verdict"], judged=False)]
        out.update(groups=[g for g in groups if g["n"]], total=counts["ended"],
                   judged=counts["with_verdict"], awaiting=counts.get("awaiting_judgement", 0),
                   open=counts.get("still_open", 0), window=calls["window"], score=calls["score"],
                   reason=(calls.get("deterministic") or {}).get("reason", ""))
    out.update(scaled=_draw(out["groups"]), cap=MAX_MARKS)
    return out


def _draw(groups):
    """How many marks each group draws (MI-ULTRAREVIEW-01-R1). The record grows with the archive and the page must
    not: up to MAX_MARKS ended watches draw one mark each; beyond it the marks are drawn in proportion, MAX_MARKS in
    all (largest remainder), and every group with a stored outcome keeps at least one. The counts themselves are
    never changed: the key and the text alternative state every one. True when the marks are in proportion."""
    total = sum(g["n"] for g in groups)
    if total <= MAX_MARKS:
        for g in groups:
            g["drawn"] = g["n"]
        return False
    shares = [g["n"] * MAX_MARKS / total for g in groups]
    for g, share in zip(groups, shares):
        g["drawn"] = max(1, int(share))
    # largest remainder first; a group raised to its one mark already holds more than its share and takes no more
    by_remainder = sorted((i for i in range(len(groups)) if shares[i] >= 1), key=lambda i: int(shares[i]) - shares[i])
    for i in by_remainder[:max(0, MAX_MARKS - sum(g["drawn"] for g in groups))]:
        groups[i]["drawn"] += 1
    while sum(g["drawn"] for g in groups) > MAX_MARKS:  # raised groups are paid for by the largest; a tie: smaller n
        max(groups, key=lambda g: (g["drawn"], -g["n"]))["drawn"] -= 1
    return True


def latest(view, catalog):
    """For a page that carries an earlier read: each instrument of the read's lead figure at this page's latest print,
    beside its print at the read, on one signed scale with a common zero. Both prints are already on the page (the
    read's figure and the evidence ledger); a row is comparable only when the current print is the same evidence row
    (same instrument and measure) on the same unit, baseline and source, as `since_analysis` requires. All or nothing:
    when any lead instrument has no comparable current print, None, and the page keeps its standard opening.

    The band states its own rows' time (MI-ULTRAREVIEW-01-R1), never the page's market-data clock: the lead may be a
    group the equity tables do not print (a Treasury daily change). `clock` is the latest row's, `basis` the rows'
    own baseline, `delayed` (`provisional`) true when every row is delayed (a near-close print); a row's `note` names
    its own clock when it is older than the tables' shared-clock tolerance, and its status when only some rows have
    it. The text alternative carries each note."""
    lead = view.get("opening_comparison") or {}
    if not (view.get("carried") and catalog and lead.get("rows")):
        return None
    from .render import formatted  # the page's own formatting; imported late (render imports us late)
    rows = []
    for row in lead["rows"]:
        now = catalog.get(row.get("id"))
        if not isinstance(row.get("value"), (int, float)):
            return None
        if (not now or not isinstance(now.get("value"), (int, float)) or now.get("status") not in USABLE
                or now.get("unit") != lead.get("unit") or now.get("baseline") != lead.get("baseline")
                or now.get("source_id") != lead.get("source") or not now.get("observed_at")):
            return None
        rows.append(dict(topic=row["topic"], then=row["value"], then_display=row["display"], now=now["value"],
                         now_display=formatted(now), at=now["observed_at"], status=now.get("status"),
                         anchor_id=f'evidence-{row["id"]}'))
    values = [v for r in rows for v in (r["then"], r["now"])]
    low, high = min(0, *values), max(0, *values)
    span = (high - low) or 1
    zero = 100 * -low / span
    for r in rows:
        r.update(start=zero + 100 * min(r["now"], 0) / span, length=100 * abs(r["now"]) / span,
                 tick=zero + 100 * r["then"] / span, tone="below" if r["now"] < 0 else "above",
                 direction=("negative" if round(r["now"], 2) < 0 else "positive" if round(r["now"], 2) > 0
                            else "neutral"))
    clock = _own_clocks(rows, (view.get("session") or {}).get("date"))
    every = {word: all(r["status"] == status for r in rows) for status, word in STATUS_MARKS.items()}
    for r in rows:
        marks = [word for status, word in STATUS_MARKS.items() if r["status"] == status and not every[word]]
        r["note"] = " · ".join(filter(None, (r.pop("own"), *marks)))
        del r["at"], r["status"]
    return dict(rows=rows, zero=zero, clock=clock, basis=_basis(lead.get("baseline") or ""), **every,
                summary="; ".join(f'{r["topic"]} {r["now_display"]} now'
                                  + (f' ({r["note"].replace(" · ", ", ")})' if r["note"] else "")
                                  + f', {r["then_display"]} at the read' for r in rows))


def _own_clocks(rows, session):
    """The band's clock, stated as the equity tables state theirs: the latest print's clock once (dated when it is
    from another session than the page's, as a release clock is), and a row whose print is older than the
    shared-clock tolerance carries its own (with its date when it is another day). Dated rows (a daily
    observation): the latest date once, and a row of another date carries its own."""
    from .render import PACIFIC, SHARED_CLOCK_TOLERANCE, pacific_time, release_clock, short_date, timestamp
    if not all("T" in r["at"] for r in rows):
        latest = max(r["at"] for r in rows)
        for r in rows:
            r["own"] = "" if r["at"] == latest else short_date(r["at"])
        return short_date(latest)
    latest = max(rows, key=lambda r: timestamp(r["at"]))
    newest, day = timestamp(latest["at"]), timestamp(latest["at"]).astimezone(PACIFIC).date()
    for r in rows:
        at = timestamp(r["at"])
        own = "" if newest - at <= SHARED_CLOCK_TOLERANCE else pacific_time(r["at"]).removesuffix(" Vancouver time")
        other_day = own and at.astimezone(PACIFIC).date() != day
        r["own"] = f'{at.astimezone(PACIFIC):%a, %b %-d} · {own}' if other_day else own
    return release_clock(dict(observed_at=latest["at"]), dict(date=session)) if session else pacific_time(latest["at"])


def _basis(baseline):
    """The rows' own baseline in the band's words: the regular close for a latest trade, the prior date for a daily
    observation, otherwise the stored baseline as written (it may not be a change, so no "change vs" is added)."""
    from .render import short_date
    if baseline.endswith("versus previous regular close"):
        return "change vs the previous regular close"
    daily = re.fullmatch(r"daily observation (\d{4}-\d{2}-\d{2})", baseline)
    if daily:
        return f"daily change vs {short_date(daily.group(1))}"
    return baseline


LATEST_TRADE = "latest trade, not a closing price"  # the price kind, stated only when every row is a current print


def lead_caption(lead, frozen):
    """The standard opening figure's basis words (MI-TECHNICAL-DEBT-01 TD-1), from its rows' own metadata as the
    band's: `basis` by `_basis` from the group's stored baseline, and `kind` "latest trade, not a closing price" only
    when every row is a current print. The figure's clock stays the first row's own stored clock, as before (TD-1
    corrects the basis; a lead whose rows carry different clocks is recorded in the TD-1 disposition)."""
    from .render import current_print
    kind = LATEST_TRADE if all(current_print(frozen.get(r.get("id"), {})) for r in lead["rows"]) else ""
    return dict(basis=_basis(lead.get("baseline") or ""), kind=kind)


def since_basis(baselines):
    """The clock-and-basis words of the standard "Since the … analysis" line (TD-1), from the compared rows' stored
    baselines: one shared baseline in the band's words; rows on different baselines say so; with no row, or rows
    whose baseline was not recorded, no basis is stated (none is invented)."""
    found = set(baselines)
    if len(found) > 1:
        return "each on its own clock and basis"
    if found and all(found):
        return f"each on its own clock · {_basis(found.pop())}"
    return "each on its own clock"


def ahead(view):
    """What matters next, split at this page's own clock. Still ahead: the read's watches whose horizon has not passed,
    earlier watches still open, and releases not yet due. Already past: watches past their horizon or already judged,
    and releases whose scheduled time passed. The read's own paragraphs travel with its watches: ahead on the page
    that made the read, or while any of its watches is open; otherwise with the past ones. Nothing is re-worded."""
    nxt = view.get("next") or {}
    watches, earlier, events = nxt.get("watches") or [], nxt.get("carried") or [], nxt.get("events") or []
    open_watches = [w for w in watches if not w.get("expired")]
    def still_open(c):
        return not c.get("expired") and c.get("state") not in ("judged", "completed")
    open_earlier = [c for c in earlier if still_open(c)]
    paragraphs = list(nxt.get("paragraphs") or [])
    forward = not view.get("carried") or bool(open_watches)
    return dict(
        watches=open_watches, earlier=open_earlier, events=[e for e in events if not e.get("passed")],
        paragraphs=paragraphs if forward else [],
        past=dict(watches=[w for w in watches if w.get("expired")],
                  earlier=[c for c in earlier if not still_open(c)], retired=list(nxt.get("retired") or []),
                  retired_groups=list(nxt.get("retired_groups") or []),
                  events=[e for e in events if e.get("passed")], paragraphs=[] if forward else paragraphs))


def since_note(view):
    """The page's note on what its read could compare against, placed with the record, or None. A note that nothing
    was carried forward is dropped when the record below says what the read inherited (it would contradict it), and
    on a page that carries the read it is dated to the read: it describes the read, not this later page."""
    since = view.get("since") or {}
    note = since.get("note") or ""
    if not note or since.get("label"):
        return None
    nothing_carried = "carry forward" in note or "carried forward" in note
    if nothing_carried and (((view.get("analysis_depth") or {}).get("sessions") or {}).get("inherited")):
        return None
    if nothing_carried and view.get("carried"):
        clock = str(view.get("interpretation_clock") or "").removesuffix(" Vancouver time")
        return f"The {clock} read had no earlier edition of this session to carry forward."
    return note


def equity_key(view, shared):
    """The shared footer as a short key, one entry per column: the spread, the change and the daily-history columns.
    Each stored note is kept word for word after its column name; a note that names no column stays a sentence."""
    if not shared:
        return None
    sectors = view.get("sectors") or {}
    label = sectors.get("change_label") or "Change"
    change = label[:1].lower() + label[1:]
    if sectors.get("asof"):
        change += f', {sectors["asof"]}'
    rows = [dict(term="vs SPY · vs QQQ", text="20-session return spread against the benchmark in the column head"),
            dict(term="Change", text=change)]
    loose = []
    for note in sectors.get("notes") or []:
        if note.startswith("Each Change is "):
            rows[1]["text"] += "; " + note.removeprefix("Each Change is ").removesuffix(".")
        elif note.startswith("The 20-session and 50DMA columns use "):
            rows.append(dict(term="20D · 50DMA", text=note.removeprefix("The 20-session and 50DMA columns use ")
                             .removesuffix(".")))
        else:
            loose.append(note)
    for r in rows:
        r["text"] = r["text"][:1].upper() + r["text"][1:] + "."
    return dict(rows=rows, loose=loose)


def metals_same_basis(view, shared):
    """True when the metals table states the same change basis, clock and notes as the equity tables, so its notes
    can point to the equity key instead of repeating it."""
    metals, sectors = view.get("cross_asset") or {}, view.get("sectors") or {}
    return bool(shared and metals.get("rows") and metals.get("notes") and metals.get("notes") == sectors.get("notes")
                and metals.get("change_label") == sectors.get("change_label")
                and metals.get("asof") == sectors.get("asof"))


def heads(view, history):
    """The rates relationship heads' miniatures, without the date when it is the section's own dated basis (the
    section states it once). The funding miniature keeps its date: it is the New York Fed's business day."""
    mv = view.get("macro_view") or {}
    basis, previews = mv.get("basis"), mv.get("previews") or {}
    out = {}
    for kind in ("curve", "parts", "history"):
        pv = history if kind == "history" and history else previews.get(kind)
        out[kind] = dict(pv, date=None) if pv and basis and pv.get("date") == basis else pv
    return out


def curve_note(view):
    """The par-curve table note without its first sentence when that sentence only restates the column head
    ("Daily change versus Tue, Dec 8." under a head that reads "Daily change vs Tue, Dec 8")."""
    mv = view.get("macro_view") or {}
    note = mv.get("table_note") or ""
    head, sep, rest = note.partition(". ")
    if sep and head.startswith("Daily change versus ") and rest:
        return rest
    return note


def breadth_note(participation):
    """The dated opening reading on a later page: its clock and when its capture began. Its sub-heading already says
    it is a dated reading, not a current one, so that sentence is not repeated."""
    if not participation or participation.get("kind") != "carried_reference":
        return None
    capture = next(iter(participation.get("reader_limitations") or []), None) or {}
    return (f'Market Lab, {participation["clock"]}'
            + (f'; capture began {capture["clock"]}' if capture.get("clock") else "") + "."
            + (f' {participation["payout_note"]}' if participation.get("payout_note") else ""))


MARK = ' <details class="cite">'


def keep_marks(page):
    """The composed page with each evidence mark bound to the word before it by a no-break space, so the mark never
    wraps onto a line by itself. Only the space directly before a mark changes; no text or mark is altered."""
    return page.replace(MARK, "\u00a0" + MARK[1:])


def compose(view, catalog=None):
    """The composition view for one native page. `view` is the page's own template view and `catalog` its evidence
    catalog (the rows the evidence ledger prints); neither is changed."""
    found = standouts(view)
    participation = view.get("participation_view")
    shared = equity(view)
    history = history_preview(view)
    return dict(standouts=found, promote=promote(found), equity=shared,
                history_preview=history,
                continuity=continuity(view.get("analysis_depth"), view.get("results_apart", False)),
                participation_role=("evidence" if _measured(participation) else
                                    "reference" if participation and participation.get("kind") == "carried_reference"
                                    else "none" if not participation else "not_measured"),
                latest=latest(view, catalog), ahead=ahead(view), since_note=since_note(view),
                equity_key=equity_key(view, shared.get("shared")),
                metals_same_basis=metals_same_basis(view, shared.get("shared")),
                heads=heads(view, history), curve_note=curve_note(view), breadth_note=breadth_note(participation),
                changed=_analysis_first(view.get("analysis_depth")))


def _analysis_first(depth):
    """The change windows with the read's own window first (since the analysis, then since the preceding edition):
    the larger frame before the latest step. The same windows and words; None when there is nothing to reorder."""
    changed = (depth or {}).get("changed")
    windows = (changed or {}).get("windows") or []
    if len(windows) < 2 or windows[0].get("kind") == "analysis":
        return None
    ordered = sorted(windows, key=lambda w: w.get("kind") != "analysis")
    return dict(depth, changed=dict(changed, windows=ordered))
