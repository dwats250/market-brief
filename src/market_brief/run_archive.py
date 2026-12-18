"""Run archive v2: each run folder is a complete record of the edition it produced (MI-CONVERGENCE-03 WP1).

A v1 archive (every production run up to this change) holds the evidence, context, narrative, page and metadata,
but not the interpretation record a page carries (that lived only in the 30-day continuity artifact) nor the
glance observations shown on the page (those lived only inside the HTML). v2 adds two members and one key:

- ``interpretation_record.json``: the interpretation record of an accepted edition, the same object production
  stores in the continuity bundle and ``continuity.admit_interpretation`` accepts. Written only when the run was
  accepted (validation PASS or DEGRADED) and it carried or produced a record; a data-only page has none.
- ``glance.json``: the Global Equity Proxies observations with units and as-of, plus the exact view the template
  received, so a replay can render the page byte for byte.
- ``metadata.json`` gains ``"archive_schema": "mb-run-archive/2"`` and ``archive_members`` (what this run wrote).
  The key is set only after both members are on disk: an archive without it is v1, whatever files it holds.

Nothing here enters the evidence packet, continuity or the analyst's context, and nothing here can fail a run.

A failed write is visible where operators look (MI-CONVERGENCE-05 WP1), still without failing the run or changing
anything a reader sees: ``metadata.archive_error`` (as before), one log line and a warning annotation
(`announce_error`), a versioned ``archive_write`` record in the run's receipt (receipts.py), and a report-only line in
the daily receipt audit. A successful write adds nothing to any of them.
"""

import json
import os
from contextlib import suppress
from pathlib import Path

ARCHIVE_SCHEMA = "mb-run-archive/2"
INTERPRETATION_FILE = "interpretation_record.json"
GLANCE_FILE = "glance.json"
GLANCE_SCHEMA = "mb-glance/1"
ACCEPTED = frozenset({"PASS", "DEGRADED"})
GLANCE_MEASURE = "latest trade against the fund's previous US regular-session close"
ADJUSTED_MEASURE = GLANCE_MEASURE + ", " \
    "less any cash distribution going ex that session on which the price provider and an admitted issuer record agree"
# A record from the provider-only code (17e32f1 and before): what it measured, never the issuer-checked wording (B8).
LEGACY_MEASURE = GLANCE_MEASURE + ", less any cash distribution going ex that session as the price provider alone " \
    "listed it, not checked against the issuer"
GLANCE_BASIS = "US-listed country ETF, last trade in US dollars (Alpaca IEX snapshot)"
SHOWN_MARK = '<details class="proof glance">'


def _write(path, value):
    # The run folder's own serialisation (cli.write_json): indented, UTF-8, no NaN.
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False, allow_nan=False) + "\n")


def glance_snapshot(record, view, shown, target_time=None):
    """The glance block as data: per-fund observations with unit and as-of, and the view the template rendered.

    `record` is `glance.resolve()` output (None when nothing was collected: no credentials, or a SAMPLE or
    experiment run, which never asks), `view` is `glance.view(record)`, `shown` whether the page carries
    the block (the renderer drops it on a template failure)."""
    from .evidence import timestamp
    from .glance import MARKETS  # local import: glance imports the collector, which this module does not need

    if record is None:
        return dict(schema=GLANCE_SCHEMA, status="not_collected", shown=bool(shown), target_time=target_time,
                    unit="%", measure=GLANCE_MEASURE, price_basis=GLANCE_BASIS, as_of=None, observations=[],
                    record=None, view=view)
    markets = record.get("markets") or {}
    # A fund the record holds no row for takes the record's own reason (an unavailable glance names why: the
    # exception that ended collection), not a generic "not collected" (MI-CONVERGENCE-03 B-13).
    absent = str(record.get("reason") or "") or "not collected"
    observations = []
    for code, label in MARKETS:
        row = markets.get(code) or {}
        observations.append(dict(code=code, label=label, change_pct=row.get("change_pct"), unit="%",
                                 observed_at=row.get("observed_at"),
                                 reason=row.get("reason", "" if code in markets else absent)))
    seen = [row["observed_at"] for row in observations if row["observed_at"]]
    as_of = max(seen, key=timestamp) if seen else None
    return dict(schema=GLANCE_SCHEMA, status=record.get("status"), shown=bool(shown), target_time=target_time,
                unit="%", measure={"issuer-checked": ADJUSTED_MEASURE, "checked": LEGACY_MEASURE}.get(
                    record.get("distributions"), GLANCE_MEASURE),
                price_basis=GLANCE_BASIS, as_of=as_of,
                observations=observations, record=record, view=view)


def complete(folder, metadata, interpretation, glance_record, glance_view):
    """Write the v2 members into `folder` and mark `metadata` v2. Never raises: on any failure the archive stays v1
    and `metadata["archive_error"]` says why. Call it last, immediately before metadata.json is written."""
    try:
        members = []
        accepted = metadata.get("validation") in ACCEPTED
        if accepted and interpretation is not None:
            _write(folder / INTERPRETATION_FILE, interpretation)
            members.append(INTERPRETATION_FILE)
        else:
            (folder / INTERPRETATION_FILE).unlink(missing_ok=True)
        page = folder / "brief.html"
        shown = glance_view is not None and page.is_file() and SHOWN_MARK in page.read_text()
        _write(folder / GLANCE_FILE, glance_snapshot(glance_record, glance_view, shown, metadata.get("target_time")))
        members.append(GLANCE_FILE)
        metadata.pop("archive_error", None)
        metadata.update(archive_schema=ARCHIVE_SCHEMA, archive_members=sorted(members))
    except Exception as exc:  # noqa: BLE001 - the archive is a record of the run, never a gate on it
        metadata.pop("archive_schema", None)
        metadata.pop("archive_members", None)
        metadata["archive_error"] = f"{type(exc).__name__}: {exc}"
        for name in (INTERPRETATION_FILE, GLANCE_FILE):
            # A half-written v2 member must not sit beside a v1 archive; failing to remove it changes nothing else.
            with suppress(OSError):
                (folder / name).unlink(missing_ok=True)
        announce_error(metadata["archive_error"])
    return metadata


def announce_error(reason):
    """One log line (same shape as the Brief's other operational alarms, so one grep finds them) and, on Actions, a
    warning annotation: never an error, never an exception. The run's page and continuity are unaffected."""
    with suppress(Exception):
        # One line, bounded: an exception's text never starts another log line or a workflow command.
        reason = " ".join(str(reason).split())[:160]
        action = (f"the run's v2 archive members could not be written ({reason}); the run folder stays a v1 archive "
                  "and this run's page, evidence and continuity are unaffected")
        print(f"ALARM / archive-write / {action}", flush=True)
        if os.environ.get("GITHUB_ACTIONS") == "true":
            print(f"::warning title=Market Brief run archive stayed v1::{action}", flush=True)


def read(folder):
    """(schema, interpretation record or None, glance snapshot or None) of an archived run folder; v1 gives
    ("mb-run-archive/1", None, None)."""
    folder = Path(folder)
    metadata = json.loads((folder / "metadata.json").read_text())
    if metadata.get("archive_schema") != ARCHIVE_SCHEMA:
        return "mb-run-archive/1", None, None
    members = set(metadata.get("archive_members") or ())
    record = json.loads((folder / INTERPRETATION_FILE).read_text()) if INTERPRETATION_FILE in members else None
    snapshot = json.loads((folder / GLANCE_FILE).read_text()) if GLANCE_FILE in members else None
    return ARCHIVE_SCHEMA, record, snapshot
