"""What one edition said, found and showed, as a small file beside the private record (`session-facts/1`).

`amon_replay --facts FOLDER` writes one file for each edition it draws, `<session>-<CHECKPOINT>.json`, taken from what
that page was drawn with. The session record (`session_record`) is made from these files alone. No reader sees one, and
no page changes when they are written.

A file holds percentages and official values, never a price, and nothing from after the edition's own evidence time. An
analysis may cite a level in its own words, and its page prints it; here it is `level not shown` (`_told`).
What cannot be taken costs only its own edition: its file then says why (`untaken`), and when not even that can be
written there is no file. `write` never raises, because the edition does not wait for its record.
"""

import json
import os
import re
from datetime import datetime, time
from pathlib import Path

import exchange_calendars as xcals

from . import beneath, experiments
from .amon_composition import standouts
from .amon_subjects import SYMBOLS
from .evidence import ET, FED_STATEMENT, SECTOR_ETFS, USABLE, evidence_catalog, timestamp
from .outcomes import answer
from .own_prints import previous, prints
from .payout_guard import Guard
from .schedule import CHECKPOINTS, checkpoint_session
from .synthesize import REJECTION_REASONS

SCHEMA = "session-facts/1"
RATES = ("treasury-2y", "treasury-10y", "treasury-real-10y", "nyfed-effr", "nyfed-sofr")
STATEMENTS = ("FOMC statement", "Minutes of the Federal Open Market")  # context items that are official in themselves

# The funds whose closes a question may be followed on (`developments`), over how many sessions, and how many completed
# sessions back an edition can still tell: a morning or two without an edition loses no reading.
FOLLOWED, WINDOW, BACK = ("SPY", "QQQ", "RSP", *sorted(SECTOR_ETFS)), 20, 5

# A price level, as `render.formatted` prints one, wherever it stands in a sentence.
LEVEL = re.compile(r"(?<![\d.,])[0-9][0-9,]*\.[0-9]+ USD\b(?!/)")


def _told(text):
    """Words that a page has printed, without the price levels in them."""
    return LEVEL.sub("level not shown", text)


def _head(session, checkpoint, run, known_at):
    """Which edition this is, and its session by the exchange calendar alone."""
    noon = datetime.combine(datetime.fromisoformat(session).date(), time(12), ET)
    hours = {name: checkpoint_session(noon, name) for name in CHECKPOINTS}
    day = hours[checkpoint]
    return dict(schema=SCHEMA, session=session, previous=previous(session), opens=day["exchange_open"],
                closes=day["exchange_close"], expected=[name for name, info in hours.items() if info["applicable"]],
                edition=f"{session}-{checkpoint}", checkpoint=checkpoint, run=run, known_at=known_at)


def untaken(edition, why):
    """The facts of an edition whose facts could not be taken: its name, its hour and `error`. `edition` needs only
    `session`, `checkpoint`, `run_id` and `observed`, as a row of the private manifest has them."""
    return dict(_head(edition["session"], edition["checkpoint"], edition["run_id"], edition["observed"]), error=why)


def _read(run, interpretation, view):
    """The analysis this edition itself made, in the words its page prints; None on a page that carries another's."""
    if interpretation is None or interpretation["origin"].get("run_id") != run:
        return None
    cites = [ref.removesuffix("-intraday") for ref in interpretation["narrative"]["banner"]["evidence_ids"]
             if ref.endswith("-intraday")]
    tests = [dict(id=f"watch-{run}-{number}", condition=_told(watch["condition"]), confirm=_told(watch["confirmation"]),
                  changes=_told(watch["contradiction"]), horizon=watch["horizon"], ends=horizon.get("expires_at"),
                  phrase=_told(watch["phrase"]))
             for number, (watch, horizon) in enumerate(zip(view["next"]["watches"], interpretation["horizons"]), 1)]
    return dict(headline=_told(view["banner"]["title"]), take=_told((view["take"] or {}).get("text", "")),
                cites=list(dict.fromkeys(cites)), tests=tests)


def _no_read(meta, kwargs):
    """Why this edition has no analysis of its own, or None: the page's own `basis` where it has none at all. A page
    that carries the morning's analysis says "not accepted" of a refused one and of a failed call alike; its run says
    more, and where that is not a reason we know, neither do we claim one."""
    if details := kwargs.get("data_only"):
        return details.get("basis")
    if not (degraded := kwargs.get("degraded")):
        return None
    if (meta.get("synthesis") or {}).get("skipped"):
        return "price_sources_unavailable"
    reason = str(degraded.get("reason"))
    return ("synthesis_rejected" if reason.startswith(REJECTION_REASONS) else
            "synthesis_unavailable" if reason.startswith("OpenRouter ") else "synthesis_not_accepted")


def _verdicts(interpretation, catalog):
    """What this edition's own analysis said of earlier watches, with its figures as the page prints them."""
    from .render import NOT_APPLICABLE, PLACEHOLDER, formatted
    frozen = interpretation["evidence"]

    def value(match):
        row = frozen.get(match[1]) or catalog.get(match[1])
        return formatted(row) if row else NOT_APPLICABLE
    return [dict(test=update["carried_id"], verdict=update["assessment"],
                 text=_told(PLACEHOLDER.sub(value, update["reason"])))
            for update in interpretation["narrative"].get("watch_updates", [])]


def _official(packet, view, catalog):
    """The releases this page has a card of, and the statements and minutes it lists, by title alone. A statement whose
    decision was read has its card, and is not named a second time."""
    found, known = {}, timestamp(packet["run"]["target_time"])
    for card in view["macro"]["releases"]:
        rows = [catalog[ident] for ident in card["ids"]]
        source, published = rows[0]["source_id"], rows[0]["observed_at"]
        if timestamp(published) > known:
            continue  # it came out while this edition was made: the next one names it
        key = f"{source}/{published}"
        key = f"{key}/{card['period']}" if key in found else key  # two months published at once
        found[key] = dict(key=key, name=card["title"], source=source, published=published, period=card["period"], rows=[
            dict(measure=row["metric"], value=row["value"], unit=row["unit"],
                 **({"period": of} if (of := row.get("revised_month") or row.get("revised_period")) else {}))
            for row in rows])
    decided = {timestamp(row["published"]) for row in found.values() if row["source"] == FED_STATEMENT}
    for item in packet.get("context_items", []):
        published = item.get("published_at")
        if (published and any(name in item["title"] for name in STATEMENTS) and timestamp(published) <= known
                and timestamp(published) not in decided):
            key = f"{item['source_id']}/{published}/{item['title']}"
            found[key] = dict(key=key, name=item["title"], source=item["source_id"], published=published, period=None,
                              rows=[])
    return list(found.values())


def _subjects(session, checkpoint, meta, desk, data_only):
    """`(subjects, state of the rules, why)`: what the rules chose on this page, and whether they ran at all. Only the
    opening analysis chooses, and `amon_replay.desk_views` does not ask for a page without one (`data_only`). Where
    pages draw subjects (`subject_blocks`), `drawn` says which of them had a block on this page, and `why` holds what
    the selector made of each; one that no page showed is in the record all the same."""
    start = beneath.starts()
    if start is None or session < start:
        return [], "off", None
    measured, desk = meta.get("beneath") or {}, desk or {}
    if desk.get("beneath_failed"):
        return [], "failed", desk["beneath_failed"]
    if measured.get("status") == "not_measured":
        return [], "ran", "nothing was measured at this hour"
    if measured.get("status") != "measured":
        return [], "failed", measured.get("reason") or "no measures were kept with the run"
    if data_only and checkpoint == "OPEN_30M":
        return [], "failed", "the rules are not asked on a page without an analysis"
    if desk.get("subjects_failed"):
        return [], "failed", desk["subjects_failed"]
    chosen, choice = [], (desk.get("subject_choice") or {}).get("choice")
    drawn = {record["key"]: record for group in (choice or {}).get("blocks", ()) for record in group["records"]}
    for record in (desk.get("beneath") or {}).get("records") or []:
        rows, shown = {}, drawn.get(record["key"])
        for row in (row for part in record["parts"] for row in part["rows"]):
            rows.setdefault(row["symbol"], dict(symbol=row["symbol"], value=row["value"], unit=row["unit"],
                                                baseline=record["baseline"], source=record["source"]["id"],
                                                at=row["at"]))
        if shown:  # in the words and with the figures of the page, which may be its own print
            for row in shown["figure"]["rows"]:
                if (symbol := row.get("symbol") or SYMBOLS.get(row.get("label"))) in rows:
                    rows[symbol].update(value=row["value"], at=row["at"])
        chosen.append(dict(key=record["key"], said=(shown or record)["sentence"], limit=(shown or record)["limit"],
                           rule=f"{record['rule']}/" + "+".join(part["rule"] for part in record["parts"]),
                           rights=record["source"]["rights"], rows=list(rows.values()), held=bool(rows),
                           bar=record["bar"], **({} if choice is None else dict(drawn=bool(shown)))))
    if choice is not None:
        return chosen, "ran", "; ".join(
            f"{row['key']}: {row['outcome']}{': ' * bool(row['reasons'])}{', '.join(row['reasons'])}"
            for row in choice["why"]) or None
    return chosen, "ran", None if chosen or checkpoint != "OPEN_30M" else "no rule was met"


def _results(packet):
    """`(rows, note)`: our own results of watches as this page prints them, and what it says of the prices used."""
    record = (packet.get("continuity") or {}).get("watch_outcomes") or {}
    rows = []
    for item in [*((record.get("previous") or {}).get("items") or []), *(record.get("today") or [])]:
        shown = {}
        for row in (row for side in ("confirmation", "contradiction") for row in item[side]["evidence"]):
            if row["measure"] == "return":
                shown.setdefault(row["symbol"], dict(symbol=row["symbol"], value=round(row["value"], 2), unit="%",
                                                     at=row["observed_at"]))
        rows.append(dict(test=item["id"], label=item["reader"]["label"], text=_told(item["reader"]["text"]),
                         state=answer(item), rows=list(shown.values())))
    notes = [part for group in record.get("groups") or [] for part in group["note"].removesuffix(".").split(". ")]
    once = list(dict.fromkeys(reversed(notes)))[::-1]  # both groups end with the same sentence: it stays the last
    return rows, ". ".join(once) + "." if once else None


def _followed(packet, guard, last):
    """`({fund: [[session, percent over the 20 sessions to its close]]}, {fund: [[session, percent paid out in them, or
    None where that is not known]]})` for the last completed sessions, the price alone. A fund without every close that
    this takes is left out."""
    calendar = xcals.get_calendar("XNYS")
    days = [day.date().isoformat() for day in calendar.sessions_window(last, -(WINDOW + BACK))]
    changes, paid = {}, {}
    for row in packet.get("history", []):
        symbol = row.get("symbol")
        try:
            held = dict(zip(row["dates"], row["closes"], strict=True))
            if symbol not in FOLLOWED or not all(held[day] > 0 for day in days):
                continue
            pairs = list(zip(days, days[WINDOW:]))
            told = [[on, round((held[on] / held[start] - 1) * 100, 4)] for start, on in pairs]
            out = [[on, guard.payout(symbol, start, on).get("payout_pct")] for start, on in pairs]
        except (KeyError, TypeError, ValueError):
            continue
        changes[symbol], paid[symbol] = told, out
    return changes, paid


def _prints(packet):
    """The packet's own prints (`own_prints`), so that a page prints of each what its edition printed. Four places are
    kept, and a page rounds them to two: +3.20495, which an edition prints as +3.20%, would be kept as 3.205 and come
    out as +3.21%. The last place gives way then."""
    whole = {row["id"]: row["value"] for row in packet.get("observations", []) if row.get("id")}
    held = {}
    for symbol, (value, at) in prints(packet)[0].items():
        shown = round(whole[f"{symbol}-intraday"], 2)
        near = (value, round(value - 0.0001, 4), round(value + 0.0001, 4))
        held[symbol] = [next((kept for kept in near if round(kept, 2) == shown), value), at]
    return held


def facts(packet, meta, kwargs, view, desk):
    """The facts of one edition: `packet`, `meta`, `kwargs` and `desk` as `amon_replay` drew it with, `view` its native
    presentation."""
    run, interpretation, catalog = packet["run"], kwargs.get("interpretation"), evidence_catalog(packet)
    session, checkpoint, known = run["session"]["date"], run["checkpoint"], timestamp(run["target_time"])
    head = _head(session, checkpoint, run["run_id"], run["target_time"])
    held = {symbol: row for symbol, row in sorted(_prints(packet).items()) if timestamp(row[1]) <= known}
    guard = Guard.of(packet)
    read = _read(run["run_id"], interpretation, view)
    subjects, rules, why = _subjects(session, checkpoint, meta, desk, bool(kwargs.get("data_only")))
    results, note = _results(packet)
    followed, paid = _followed(packet, guard, head["previous"])
    # Only a composed page prints what stands out.
    out = standouts(dict(view, participation_view=(desk or {}).get("participation_view"),
                         subjects=(desk or {}).get("subjects"))) if experiments.enabled(
        "brief_composition") else []
    return dict(
        head, code=meta.get("code_revision"),
        carries=interpretation["origin"].get("run_id") if interpretation and not read else None,
        prints=held,
        rates={ident: dict(value=row["value"], day=row["observed_at"]) for ident in RATES
               if (row := catalog.get(ident)) and row["status"] in USABLE and row["value"] is not None},
        followed=followed, followed_payouts=paid,
        read=read, no_read=None if read else _no_read(meta, kwargs), official=_official(packet, view, catalog),
        subjects=subjects, subject_rules=rules, subject_why=why,
        standouts=[dict(key=f"{row['group']}/{row['key']}", text=row["text"], detail=row["detail"]) for row in out],
        results=results, results_note=note, verdicts=_verdicts(interpretation, catalog) if read else [])


def _save(path, found):
    """The whole file or none: a half-written one would not be known for what it is."""
    new = path.with_name(path.name + ".new")
    try:
        new.write_text(json.dumps(found, ensure_ascii=False, sort_keys=True, indent=1, allow_nan=False) + "\n",
                       encoding="utf-8")
        os.replace(new, path)
    except BaseException:
        new.unlink(missing_ok=True)
        raise


def _say(text):
    """One line for whoever runs the replay. A standard output that is full, closed or gone takes none, and that is no
    reason to end it."""
    try:
        print(text, flush=True)
    except Exception:  # noqa: BLE001, S110 - there is nowhere left to say it
        pass


def write(editions, views, desks, folder):
    """One file for each edition `amon_replay` drew on a trading day; another day is no session and has no record. Never
    raises, whatever happens: what is not on the disk afterwards is facts that were not taken."""
    try:
        folder = Path(folder)
        folder.mkdir(parents=True, exist_ok=True)
        for edition, view, desk in zip(editions, views, desks):
            try:
                run = edition["packet"]["run"]
                if not run["session"].get("trading_day", True):
                    continue
                path = folder / f"{run['session']['date']}-{run['checkpoint']}.json"
                try:
                    _save(path, facts(edition["packet"], edition["meta"], edition["kwargs"], view, desk))
                except Exception as exc:  # noqa: BLE001 - the edition is named all the same, with the reason
                    row = dict(session=run["session"]["date"], checkpoint=run["checkpoint"], run_id=run["run_id"],
                               observed=run["target_time"])
                    _save(path, untaken(row, f"{type(exc).__name__}: {exc}"[:200]))
            except Exception as exc:  # noqa: BLE001 - one edition's facts, never the others'
                _say(f"The facts of one edition are not written: {type(exc).__name__}")
    except Exception as exc:  # noqa: BLE001 - the record costs the record, never the edition
        _say(f"No facts are written: {type(exc).__name__}")
