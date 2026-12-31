"""Offline local site replay of pinned Market Brief archives. Invoke with --help."""
import argparse
import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from zipfile import ZipFile

from . import experiments
from .amon_letters import letter_css, write_letters
from .amon_sections import NAVIGATION, environment, write_sections
from .amon_special import SPECIAL_ROUTE, render_special
from .continuity import admit_interpretation, interpretation_record
from .evidence import digest
from .render import EDITION_LABELS, LIBRARY_ROUTES, library_links, new_york, pacific_time, presentation, render

ROOT = Path(__file__).resolve().parents[2]


def checked(data, expected, label):
    if digest(data) != expected:
        raise ValueError(f"{label} hash mismatch")
    return data


def inputs(path, source):
    with ZipFile(path) as archive:
        metadata_entry, = [n for n in archive.namelist() if Path(n).name == "metadata.json"]
        folder = Path(metadata_entry).parent

        def read(name):
            try:
                return archive.read(str(folder / name)).decode("utf-8")
            except KeyError:  # a readable refusal, not a bare KeyError (MI-CONVERGENCE-03 WP2)
                raise ValueError(f"archive has no {name}") from None

        meta = json.loads(read("metadata.json"))
        packet = checked(json.loads(read("evidence.json")), meta.get("evidence_hash"), "evidence")
        historical = "published" not in meta and packet["schema_version"] == "market-brief.evidence.v0"
        data_only = meta.get("publication") == "DATA_ONLY"
        # The run's own state is checked before its page is read: a failed run has no page to read, and refuses
        # with this reason rather than with the missing member (MI-CONVERGENCE-03 WP2).
        if (meta.get("mode") != "LIVE" or meta.get("experiment") or
                (not historical and meta.get("published") is not True) or
                (not data_only and meta.get("validation") not in {"PASS", "DEGRADED"})):
            raise ValueError("archive has no accepted reading surface")
        legacy = checked(read("brief.html"), meta.get("html_hash"), "original page")
        run_id = packet["run"].get("run_id", folder.name)
        if not re.fullmatch(r"[a-zA-Z0-9_-]+", run_id) or folder.name != run_id:
            raise ValueError("invalid run identity")
        kwargs = {}
        if data_only:
            details = meta["data_only"]
            if details["evidence_hash"] != meta["evidence_hash"]:
                raise ValueError("data-only evidence mismatch")
            kwargs["data_only"] = details
        elif meta.get("interpretation"):
            kwargs["degraded"] = meta.get("degraded_from")
        else:
            narrative = json.loads(read("narrative.json"))
            context = None
            if historical:
                # The v0 schema predates session continuity and the separate character paragraph.
                # Only the on-disk identity and presentation shape are supplied for archival reading.
                packet["run"].update(run_id=run_id, checkpoint=packet["run"]["checkpoint"].upper())
                packet["coverage"].setdefault("bootstrap", "Not recorded")
                packet["coverage"].setdefault("missing_domains", [])  # v0 records gaps in limitations
                narrative.setdefault("character", {"text": "", "evidence_ids": []})
            else:
                checked(narrative, meta["narrative_hash"], "narrative")
                context = checked(json.loads(read("analyst_context.json")), meta["context_hash"], "context")
            kwargs["interpretation"] = interpretation_record(
                packet, narrative, context, meta["app_version"], meta.get("context_hash"),
                repairs=(meta.get("model") or {}).get("repairs"))
            kwargs["context"] = context
            kwargs["repairs"] = (meta.get("model") or {}).get("repairs")
        return dict(run_id=run_id, packet=packet, meta=meta, legacy=legacy, kwargs=kwargs, source=source)


def reader_clock(value):
    """An archive entry's evidence time as a reader reads it: Vancouver, then New York (never a raw UTC stamp)."""
    return f"{pacific_time(value)} · {new_york(value, False)}"


HOLDS = ROOT / "experiments" / "amon-hen" / "release-holds.json"


def desk_views(editions, input_dir, participation_dir=None, breadth_dir=None):
    """What the desk hands each edition's native page beyond the edition itself (MI-CONVERGENCE-05), newest first
    like `editions`: one mapping per edition, or None when no desk flag is on. Each view is built only from that
    edition's own archive and from editions strictly before it; the view's builder enforces the cutoff itself, so
    a later edition offered here by mistake is dropped, never read."""
    views = [{} for _ in editions]
    if experiments.enabled("analysis_depth"):
        from . import analysis_depth
        members = [analysis_depth.from_desk(e, input_dir / e["entry"]["file"]) for e in editions]
        for index, member in enumerate(members):
            views[index]["analysis_depth"] = analysis_depth.view(member, members[index + 1:])
    if experiments.enabled("participation_section"):
        # A recorded edition reads the digest retained for its own session (`<session>-OPEN30.json`), never the
        # live path. The reader's gates decide; an absent or refused digest is stated as not measured.
        from . import participation
        for index, edition in enumerate(editions):
            packet = edition["packet"]
            if edition["kwargs"].get("data_only") or participation_dir is None:
                continue
            retained = Path(participation_dir) / f'{packet["run"]["session"]["date"]}-OPEN30.json'
            digest, reason = participation.read(retained)
            view = participation.section(digest, packet, reason=reason)
            origin = (edition["kwargs"].get("interpretation") or {}).get("origin")
            if view is None and origin:  # a later edition carrying the opening analysis: a dated reference only,
                # gated at the analysis's own instant so a later Lab file is never admitted through a later edition
                view = participation.carried_reference(digest, packet, origin, reason=reason)
            views[index]["participation_view"] = view
    if experiments.enabled("breadth_line") and breadth_dir is not None:
        # The figures kept for each session when its edition was first published (`<session>.json`), and nothing else.
        from . import breadth_line
        for index, edition in enumerate(editions):
            if breadth_line.applies(edition["packet"]):
                kept = Path(breadth_dir) / f'{edition["packet"]["run"]["session"]["date"]}.json'
                views[index]["breadth_line"] = breadth_line.view(
                    breadth_line.reading(kept), edition["packet"], read="interpretation" in edition["kwargs"])
    if experiments.enabled("official_background"):
        # The record the run kept beside its own evidence, read from that edition's own archive and nothing else.
        from . import official_background
        for index, edition in enumerate(editions):
            views[index]["official_background"] = official_background.view(
                official_background.from_archive(input_dir / edition["entry"]["file"]), edition["packet"])
    if experiments.enabled("beneath_records"):
        # Read from the edition's own archive; a later page also reads its session's opening edition, never another's.
        from . import beneath, breadth_line
        stored = [beneath.read(input_dir / e["entry"]["file"]) for e in editions]
        opened = {s["session"]: s for s in stored if s and s["checkpoint"] == "OPEN_30M"}
        for index, found in enumerate(stored):
            failed = []  # for the session record alone: no page reads it
            if found and not editions[index]["kwargs"].get("data_only"):
                kept = Path(breadth_dir) / f'{found["session"]}.json' if breadth_dir is not None else None
                view = beneath.desk(found, opened.get(found["session"]), kept and breadth_line.reading(kept), failed)
                if view:
                    views[index]["beneath"] = view
            elif not found and (editions[index].get("meta") or {}).get("beneath", {}).get("status") == "measured":
                failed.append("the measures kept with the run could not be read")
            if failed:
                views[index]["beneath_failed"] = failed[0]
    if experiments.enabled("subject_blocks"):
        # What the rules above found, as this page may draw it. A later page also asks what its session's opening
        # edition printed: from that edition itself, never from the session record.
        opening = {run["session"]["date"]: e["packet"] for e in editions
                   if (run := e["packet"]["run"])["checkpoint"] == "OPEN_30M"}
        for index, edition in enumerate(editions):
            session = edition["packet"]["run"]["session"]["date"]
            if not (found := views[index].get("beneath")) or not experiments.dated("subject_blocks", session):
                continue
            try:
                from .amon_subjects import from_beneath
                views[index]["subject_choice"] = subject_choice(
                    edition["packet"], _headline(edition["kwargs"]), from_beneath(found),
                    opening.get(session) if found["followed"] else None)
            except Exception as exc:  # noqa: BLE001 - a fault costs the subject, never the edition
                views[index]["subjects_failed"] = type(exc).__name__
    if experiments.enabled("edition_close"):
        # How the page ends: its hour and the way to its day, both from this edition alone.
        from . import amon_day
        for index, edition in enumerate(editions):
            run = edition["packet"]["run"]
            day = run["session"]["date"]
            if run["session"].get("trading_day") is True and experiments.dated("edition_close", day):
                views[index]["day"] = dict(clock=amon_day.clock(run["target_time"]), name=amon_day.day_name(day),
                                           href=amon_day.day_page(day))
    if experiments.enabled("event_day"):
        # The page's own packet and those of editions before it (newest first); the view enforces that cutoff itself.
        from . import event_day
        for index, edition in enumerate(editions):
            view = event_day.view(edition["packet"], [e["packet"] for e in editions[index + 1:]])
            if view:
                views[index]["event_day"] = view
    return [view or None for view in views]


def _headline(kwargs):
    return ((kwargs.get("interpretation") or {}).get("narrative") or {}).get("banner", {}).get("title", "")


def subject_choice(packet, headline, records, opening=None):
    """What one page draws of these records (`amon_subjects.select`), and apart from it `behind`, the records of the
    pages behind them (`subject-detail.v1`, handed over as a record's `detail.page`): a page that is refused must not
    cost its subject. `opening`: on a later page, the packet of the session's opening edition."""
    from . import amon_subjects
    given, behind = [], {}
    for record in records:
        detail = dict(record.get("detail") or {})
        if (page := detail.pop("page", None)) is not None:
            behind[record["key"]] = page
        given.append(dict(record, detail=detail))
    choice = amon_subjects.select(given, clock=packet["run"]["target_time"], headline=headline,
                                  prints=amon_subjects.page_prints(packet),
                                  opened=amon_subjects.page_prints(opening) if opening else None)
    return dict(choice=choice, behind=behind)


def _pages_behind(chosen, day):
    """`{slug: html}` of the pages behind the drawn blocks. One that is refused, or fails, is none; why is noted for
    the private record."""
    from . import amon_subject_detail
    library = {stable: f"../../../{library_links()[key]}" for key, (stable, _) in LIBRARY_ROUTES.items()}
    out, why = {}, chosen["choice"]["why"]
    for record in (r for group in chosen["choice"]["blocks"] for r in group["records"]):
        page = chosen["behind"].get(record["key"])
        if page is None:
            continue
        slug = (record.get("detail") or {}).get("slug")
        try:
            reasons = amon_subject_detail.validate(page)
            if not reasons and (page["slug"] != slug or slug in out):
                reasons = ["its address is not the subject's own"]
            if not reasons:
                out[slug] = amon_subject_detail.render(page, library=library, day=day)
        except Exception as exc:  # noqa: BLE001 - the block then stands without its link
            reasons = [f"unreadable ({type(exc).__name__})"]
        if reasons:
            why.append(dict(key=record["key"], rule=record["rule"], outcome="its page", reasons=reasons))
    return out


def with_subjects(desk, packet, folder):
    """`(the edition's desk view, the root page's, {path: page behind a subject})`. `folder` is where the edition
    stands. The same subject is drawn on both pages, and each names the page behind it from where it stands itself."""
    chosen = (desk or {}).get("subject_choice")
    if not chosen:
        return desk, desk, {}
    from . import amon_subjects
    try:
        behind = _pages_behind(chosen, desk.get("day"))
        blocks = [dict(group, records=[dict(r, detail=dict(r["detail"], exists=r["detail"].get("slug") in behind))
                                       for r in group["records"]]) for group in chosen["choice"]["blocks"]]

        def seen_from(root, near):
            return dict(desk, subjects=amon_subjects.compose(
                dict(chosen["choice"], blocks=blocks), clock=packet["run"]["target_time"], hrefs=dict(
                    detail={slug: f"{near}{slug}/index.html" for slug in behind},
                    library={stable: f"{root}/{library_links()[key]}"
                             for key, (stable, _) in LIBRARY_ROUTES.items()})))
        return seen_from("../..", ""), seen_from(".", folder), {
            f"{folder}{slug}/index.html": html for slug, html in behind.items()}
    except Exception as exc:  # noqa: BLE001 - a fault costs the subject, never the edition
        bare = {key: value for key, value in desk.items() if key != "subject_choice"}
        return *[dict(bare, subjects_failed=type(exc).__name__)] * 2, {}


def build(input_dir, output, manifest, letters=None, flags=None, private=None, release=False, special=None,
          records=None, participation=None, breadth=None, facts=None):
    """Write the served reading desk to `output` and the private record to `private` (AH-BRIEF-06).

    The served tree holds reader pages only. The byte-exact original pages and the internal manifest (run ids,
    checkpoints, evidence and validation hashes, sources, the served-file pin) are written to the private record,
    which is never inside the served directory. A `release` build also applies the release holds: material whose
    distribution rights are undecided is left out of the served tree (the pinned originals keep it).

    `manifest` is the hand-written edition list or a generated edition ledger (`amon_ledger`, MI-CONVERGENCE-03 WP2);
    `records` are the interpretation records production stored that day, keyed by content hash. An origin edition
    renders its stored record, so the refreshes that carried it find it under the unchanged strict check.

    `facts` is a folder outside the served tree for what each page was drawn with (`session_facts`); nothing else
    changes with it, and no fault there ends the build."""
    if special is not None and (release or letters is None):
        raise ValueError("the frozen special requires an owner preview with letters")
    holds = json.loads(HOLDS.read_text())["holds"] if release else []
    private = Path(private) if private is not None else output.parent / f"{output.name}-private"
    if private.resolve() == output.resolve() or output.resolve() in private.resolve().parents:
        raise ValueError("the private record must sit outside the served directory")
    if facts is not None and output.resolve() in (facts.resolve(), *facts.resolve().parents):
        raise ValueError("the facts are private: they must sit outside the served directory")
    # A build never reuses an earlier one's files: a page an earlier (review) build wrote, such as a held issue,
    # must not survive into this one (Codex review of f647d98). Remove the old tree first.
    for target in (output, private):
        if target.exists() and any(target.iterdir()):
            raise ValueError(f"{target} is not empty: remove it before building")
    if flags is not None:  # a labelled local review of candidate flags; the repository's flag file is never edited
        experiments.CONFIG = Path(flags)
    from .amon_ledger import bind_edition, edition_inputs, manifest_entries, own_record  # the ledger hook (WP2)
    entries = manifest_entries(manifest)
    editions = []
    for entry in entries:
        path = input_dir / entry["file"]
        if hashlib.sha256(path.read_bytes()).hexdigest() != entry["sha256"]:
            raise ValueError(f"archive hash mismatch for {entry['file']}")
        edition = edition_inputs(path, entry)
        edition["entry"] = entry  # the ledger row (or hand-list entry) this edition was read for
        editions.append(edition)
    for edition in editions if records else ():
        stored = own_record(edition, records)
        if stored is not None:
            edition["kwargs"]["interpretation"] = stored
    editions.sort(key=lambda item: datetime.fromisoformat(item["packet"]["run"]["target_time"]), reverse=True)
    interpretations = {i["content_hash"]: i for e in editions if (i := e["kwargs"].get("interpretation"))}
    pages = {}
    originals = {}
    records = []
    listing = []
    drawn = []
    for edition in editions:  # every edition is admitted and bound before any page is rendered
        packet, meta, kwargs = (edition[k] for k in ("packet", "meta", "kwargs"))
        carried = meta.get("interpretation")
        if carried:
            record, reason = admit_interpretation(
                {"interpretation": interpretations.get(carried["content_hash"])}, packet)
            if not record or any(record["origin"][k] != carried[k] for k in ("run_id", "checkpoint", "target_time")):
                raise ValueError(reason or "carried interpretation identity mismatch")
            kwargs["interpretation"] = record
        bind_edition(edition["entry"], edition)  # a ledger row must bind exactly the edition built from it
    desks = desk_views(editions, input_dir, participation, breadth)
    for index, edition in enumerate(editions):
        packet, meta, kwargs = (edition[k] for k in ("packet", "meta", "kwargs"))
        desk = desks[index]
        run_id = edition["run_id"]
        # a reader route (session date and checkpoint), not the internal run id, which stays in the private record
        slug = f'{packet["run"]["session"]["date"]}-{packet["run"]["checkpoint"].lower().replace("_", "-")}'
        prefix = f"editions/{slug}/"
        if prefix + "index.html" in pages:
            raise ValueError("duplicate edition")
        desk, at_root, behind = with_subjects(desk, packet, prefix)
        desks[index] = desk
        pages.update(behind)
        pages[prefix + "index.html"] = render(packet, target="amon_hen", site_root="../..", recorded=True, route=slug,
                                              desk=desk, **kwargs)[1]
        if edition["legacy"] is not None:  # a data-only ledger edition had no page that day
            originals[prefix + "legacy.html"] = edition["legacy"]
        if index == 0:
            pages["index.html"] = render(packet, target="amon_hen", site_root=".", recorded=True, route=slug,
                                         desk=at_root, **kwargs)[1]
        origin = kwargs.get("interpretation", {}).get("origin", {})
        view = presentation(packet, native=facts is not None, **kwargs)  # the listing reads the same words of either
        if facts is not None:
            drawn.append(view)
        carried_from = EDITION_LABELS.get(origin.get("checkpoint"), "an earlier edition")
        listing.append(dict(native=prefix + "index.html",
                            reconstructed=(kwargs.get("data_only") or {}).get("published_that_day") is False,
                            headline=view["banner"]["title"],
                            session_label=view["masthead_date"], checkpoint_label=view["edition_label"],
                            publication=meta.get("publication"), carried=bool(view["carried"]),
                            sample=(view["status_line"] or "").startswith("SAMPLE"),
                            carried_from=carried_from[:1].lower() + carried_from[1:],
                            observed=reader_clock(packet["run"]["target_time"])))
        records.append(dict(run_id=run_id, session=packet["run"]["session"]["date"],
                            checkpoint=packet["run"]["checkpoint"], observed=packet["run"]["target_time"],
                            interpretation=origin.get("run_id"), source=edition["source"],
                            evidence_hash=meta["evidence_hash"], original_html_hash=meta.get("html_hash"),
                            original_sha256=None if edition["legacy"] is None else
                            hashlib.sha256(edition["legacy"].encode("utf-8")).hexdigest(),
                            validation=meta["validation"], publication=meta.get("publication"),
                            native=prefix + "index.html",
                            original=None if edition["legacy"] is None else prefix + "legacy.html"))
    if not records:
        raise ValueError("no recorded editions")
    # Render the complete set before touching the review site. Only local review files are written.
    output.mkdir(parents=True, exist_ok=True)
    write_sections(output, holds)
    if letters is not None:  # The Second Read from its frozen issues replaces the interim composition (AH-BRIEF-02)
        catalog = json.loads((ROOT / "experiments" / "amon-hen" / "letters.json").read_text())["issues"]
        withheld = {route: notice for hold in holds for route, notice in hold.get("issues", {}).items()}
        issues = write_letters(output, letters, catalog, NAVIGATION, withheld)
        if special is not None:
            directory = output / "second-read" / SPECIAL_ROUTE
            directory.mkdir(parents=True, exist_ok=True)
            (directory / "index.html").write_text(
                render_special(special / "the-price-of-money-r1.html"), encoding="utf-8",
            )
            issues.insert(0, dict(label="Special edition · December 9, 2026", headline="The price of money",
                                  route=SPECIAL_ROUTE,
                                  deck="Both central banks raised rates. Stocks shook off a selloff and longer "
                                       "Treasury yields fell. The question is how much tightening was already "
                                       "priced in, and how much the economy can absorb from here."))
        (output / "second-read" / "index.html").write_text(
            environment().get_template("letter-archive.html").render(issues=issues, navigation=NAVIGATION,
                                                                     css=letter_css()), encoding="utf-8")
    for root, files in ((output, pages), (private, originals)):
        for name, body in files.items():
            file = root / name
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(body, encoding="utf-8")
    archive = output / "editions" / "index.html"
    archive.write_text(environment().get_template("amon-editions.html").render(records=listing), encoding="utf-8")
    assets = {p.relative_to(output).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(output.rglob("*")) if p.is_file()}
    private.mkdir(parents=True, exist_ok=True)  # a ledger of data-only editions writes no originals
    # the internal manifest: never served. `served` pins every served file; `originals` sit in this record
    (private / "manifest.json").write_text(json.dumps(dict(audience="release" if release else "review",
                                                           holds=[h["id"] for h in holds], editions=records,
                                                           served=assets), indent=2) + "\n")
    if facts is not None:
        from . import session_facts
        session_facts.write(editions, drawn, desks, facts)
    return records


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--manifest", type=Path, required=True,
                        help="the hand-written edition list (JSON) or a generated edition ledger (.jsonl)")
    parser.add_argument("--letters", type=Path, help="folder holding the pinned Second Read issues (local only)")
    parser.add_argument("--flags", type=Path, help="local review only: a flag file to read instead of config/")
    parser.add_argument("--private", type=Path,
                        help="the private record (originals, internal manifest); default <output>-private")
    parser.add_argument("--release", action="store_true",
                        help="a release build: apply experiments/amon-hen/release-holds.json")
    parser.add_argument("--special", type=Path, help="folder holding the frozen R1 HTML for owner preview")
    parser.add_argument("--records", type=Path,
                        help="interpretation records stored that day (written by market_brief.amon_ledger)")
    parser.add_argument("--desk-flags", type=Path, help="local review only: a desk flag file (amon_ledger)")
    parser.add_argument("--participation", type=Path,
                        help="folder of retained participation digests, <session>-OPEN30.json")
    parser.add_argument("--breadth", type=Path, help="folder of kept breadth figures, <session>.json (`breadth_line`)")
    parser.add_argument("--facts", type=Path,
                        help="a private folder for the facts each page was drawn with (`session_facts`)")
    args = parser.parse_args()
    if args.desk_flags is not None:
        from . import amon_ledger
        amon_ledger.DESK_FLAGS = args.desk_flags
    if args.records is None:
        records = None
    elif args.manifest.suffix == ".jsonl":  # a ledger pins its records file: a mismatched pair refuses
        from .amon_ledger import load_records
        records = load_records(args.manifest, args.records)
    else:
        records = json.loads(args.records.read_text())["records"]
    build(args.inputs, args.output, args.manifest, args.letters, args.flags, args.private, args.release, args.special,
          records, args.participation, args.breadth, args.facts)
