"""DB-01 switches-off identity: re-render retained Brief runs under the code at argv[1], one hash line per output.

    python -I tools/eval/distribution_off_identity.py <code root> <out.txt> <run archive zip or run dir>...

Run it once with an extracted base revision and once with this tree; `cmp` of the two outputs proves that, with both
distribution switches as committed (asserted off), these outputs are byte-identical to the base:

- per accepted run: the legacy page, its Markdown and the Amon Hen page, rendered from the archive's own evidence and
  interpretation (a carried interpretation is resolved from the set, as `amon_replay.build` does), with the archive's
  own glance record passed through `glance.view`, and the archived glance block rebuilt by `glance_snapshot`;
- collection drives (`alpaca_collect`, `glance.resolve`) on Dec 15 prices with a stubbed provider: one in session
  (11:02 AM ET) and one after the close (4:01 PM ET) in which an after-hours trade is replaced by the last
  regular-session trade from a historical lookup. Every value, status, reason, baseline and source field is compared;
  every `retrieved_at` is removed before hashing.

What is NOT identical, and is excluded on purpose: `retrieved_at` in evidence. Between two runs of one tree it is wall
clock; and since MI-FOUNDATION-02-R1 (Astra "Clocks", no switch) a new run stamps each response when it arrives: the
daily history and the daily source by the bars response (the base stamped them before the request, or at the run's
start), a recovered close trade by its own lookup (the base reused the earlier snapshot time), and the intraday source
by the last input it needed. Retained artifacts are never rewritten; only new runs carry the new stamps.

What it does NOT compare: a live collection, the synthesis request (`wire_identity.py` does), or runs the reader
refuses (listed by name). It cannot reach the network: socket connections raise.

It proves identity for those outputs only, not for the whole tree. Receipts and the receipt audit change with no
switch (MI-FOUNDATION-02 DB-02: a `benchmarks` object in every receipt, a `SESSION /` line, and exit 7 for an
incomplete session), so with both distribution switches off this tree still differs from the base there
(`docs/activation-dependencies.md`).
"""
import hashlib
import io
import json
import socket
import sys
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

root = Path(sys.argv[1])
sys.path.insert(0, str(root / "src"))


def _no_network(*_args, **_kwargs):
    raise AssertionError("distribution_off_identity must never reach the network")


socket.socket.connect = _no_network
from market_brief import amon_replay, collect, experiments, glance, run_archive  # noqa: E402
from market_brief.continuity import admit_interpretation  # noqa: E402
from market_brief.render import render  # noqa: E402

assert Path(collect.__file__).resolve().is_relative_to(root.resolve())
assert not experiments.enabled("distribution_adjusted_proxies")
assert not experiments.analysis_enabled("distribution_adjusted_prints")
NOW = datetime(2026, 12, 15, 16, 2, 12, tzinfo=timezone.utc)


def digest(value):
    data = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, default=str).encode()
    return hashlib.sha256(data).hexdigest()[:16]


def as_zip(path):
    """A run archive zip as it is, or a retained run directory packed in memory (the original is only read)."""
    if path.is_file():
        return path, zipfile.ZipFile(path)
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as packed:
        for member in sorted(path.rglob("*")):
            if member.is_file():
                packed.write(member, member.relative_to(path))
    buffer.seek(0)
    return buffer, zipfile.ZipFile(buffer)


def strip(value):
    if isinstance(value, dict):
        return {k: strip(v) for k, v in value.items() if k != "retrieved_at"}
    return [strip(v) for v in value] if isinstance(value, list) else value


def main():
    lines, counts, editions = [], dict(runs=0, with_glance=0, skipped=0, rendered=0, refused=0), []
    for arg in sys.argv[3:]:
        source, archive = as_zip(Path(arg))
        try:
            edition = amon_replay.inputs(source, "retained")
        except Exception as exc:  # noqa: BLE001 - a run with no accepted reading surface is listed, by name
            lines.append(f"{Path(arg).name} SKIP {type(exc).__name__}: {exc}")
            counts["skipped"] += 1
            continue
        held = [n for n in archive.namelist() if n.endswith("/glance.json")]
        edition.update(name=Path(arg).name, glance=json.loads(archive.read(held[0]))["record"] if held else None)
        editions.append(edition)
    records = {i["content_hash"]: i for e in editions if (i := e["kwargs"].get("interpretation"))}
    for edition in editions:
        counts["runs"] += 1
        kwargs = dict(edition["kwargs"])
        carried = edition["meta"].get("interpretation")
        if carried:
            record, _ = admit_interpretation({"interpretation": records.get(carried["content_hash"])},
                                             edition["packet"])
            if record:
                kwargs["interpretation"] = record
        view = None
        if edition["glance"] is not None:
            counts["with_glance"] += 1
            view = glance.view(edition["glance"])
            snapshot = run_archive.glance_snapshot(edition["glance"], view, True,
                                                   edition["packet"]["run"].get("target_time"))
            lines.append(f"{edition['name']} glance_view {digest(view)} glance_snapshot {digest(snapshot)}")
        try:
            markdown, legacy = render(edition["packet"], glance=view, **kwargs)
            amon = render(edition["packet"], target="amon_hen", recorded=True, route="x", glance=view, **kwargs)[1]
        except Exception as exc:  # noqa: BLE001 - refused identically by both trees, by name
            lines.append(f"{edition['name']} RENDER_REFUSED {type(exc).__name__}")
            counts["refused"] += 1
            continue
        lines.append(f"{edition['name']} legacy {digest(legacy.encode())} md {digest(markdown.encode())} "
                     f"amon {digest(amon.encode())}")
        counts["rendered"] += 1

    funds = {"EWY": (139.47, -13.97), "EWT": (80.57, -11.47), "SPY": (697.4, 0.0)}
    bars = {s: [{"t": f"2026-12-{d:02d}T05:00:00Z", "c": c, "o": c, "h": c, "l": c} for d in (10, 11, 14)]
            for s, (c, _) in funds.items()}
    snaps = {s: {"latestTrade": {"t": "2026-12-15T16:01:50Z", "p": c * (1 + m / 100)},
                 "dailyBar": {"t": "2026-12-15T05:00:00Z", "c": c * (1 + m / 100)}, "prevDailyBar": bars[s][-1]}
             for s, (c, m) in funds.items()}
    asked = []
    closing = datetime(2026, 12, 15, 21, 0, tzinfo=timezone.utc)

    def request(path, params, *args):
        asked.append(path)
        if path.endswith("/trades"):  # the last regular-session trade, two seconds before the bell
            symbol = path.split("/")[3]
            return {"symbol": symbol, "trades": [{"t": "2026-12-15T20:59:58Z", "p": snaps[symbol]["latestTrade"]["p"]}]}
        return {"bars": bars} if path.endswith("bars") else snaps
    collect._alpaca_request = request
    out = strip(collect.alpaca_collect(NOW, tuple(funds), "k", "s"))
    lines.append(f"collect_drive {digest(out)} requests {sorted(set(asked))}")
    record = glance.resolve(NOW, dict(open="2026-12-15T14:30:00+00:00", close="2026-12-15T21:00:00+00:00"),
                            "HOURLY_1100", lambda codes: {c: snaps.get(c, snaps["EWY"]) for c in codes}, lambda: NOW)
    lines.append(f"glance_drive record {digest(record)} view {digest(glance.view(record))}")
    asked.clear()
    snaps["EWY"] = dict(snaps["EWY"], latestTrade=dict(snaps["EWY"]["latestTrade"], t="2026-12-15T21:00:30Z"))
    for symbol in ("SPY", "EWT"):
        snaps[symbol] = dict(snaps[symbol], latestTrade=dict(snaps[symbol]["latestTrade"], t="2026-12-15T20:59:59Z"))

    class Clock(datetime):  # the collector's clock for this drive: 4:01:06 PM ET, so the close lookup runs
        @classmethod
        def now(cls, tz=None):
            return closing + timedelta(seconds=66)
    collect.datetime = Clock
    out = strip(collect.alpaca_collect(closing + timedelta(seconds=65), tuple(funds), "k", "s"))
    lines.append(f"collect_drive_close {digest(out)} requests {sorted(set(asked))} "
                 f"recovered {sorted(o['topic'] for o in out['observations'] if 'historical' in o['reason'])}")
    Path(sys.argv[2]).write_text("\n".join(lines) + "\n")
    print(counts, "lines", len(lines))


main()
