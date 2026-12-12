"""MI-BRIEF-HARDENING-02 WP2: a failure of one source stays inside that source.

The collector's HTTP opener is replaced by a deterministic fake serving a valid body for every source. One source at a
time is then given a fault (an HTTP status, a timeout, a cut connection, undecodable bytes, an empty body, malformed or
unexpected XML or JSON, a missing required field). For every pair the real `fetch` and `collect_live` must

- return normally (a source can never abort the collection),
- leave every OTHER source's status, reason and rows exactly as in the fault-free run,
- never present the faulty source as available, and never emit a row, event or item attributed to it.

No Alpaca prices are involved (no credentials: that leg is tested in test_alpaca.py), and the BLS release-page and
fed-calendar legs, already unavailable in the fault-free run here, are covered by test_release_actuals. Synthetic bodies
throughout.
"""

import http.client
import json
import socket
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest

from market_brief import collect
from market_brief.collect import BEA, BLS, FED, FUNDING, NVIDIA_IR, collect_live, treasury_real_url, treasury_url

FIXTURES = Path(__file__).parent / "fixtures"
NOW = datetime(2026, 12, 3, 14, 0, tzinfo=timezone.utc)  # Thursday premarket

NYFED = {kind: json.dumps({"refRates": [
    {"effectiveDate": day, "type": kind.upper(), "percentRate": rate, "volumeInBillions": 1000,
     "targetRateFrom": 4.25, "targetRateTo": 4.5}
    for day, rate in (("2026-12-01", 4.30), ("2026-12-02", 4.31))]}) for kind in ("sofr", "effr")}
FED_RSS = ('<?xml version="1.0"?><rss version="2.0"><channel><title>FOMC</title><item><title>Statement</title>'
           '<pubDate>Wed, 02 Dec 2026 19:00:00 GMT</pubDate></item></channel></rss>')

VALID = {
    "treasury": (treasury_url(2026), (FIXTURES / "treasury-archive.2026-12.xml").read_text()),
    "treasury-real": (treasury_real_url(2026), (FIXTURES / "treasury-real-archive.2026-12.xml").read_text()),
    "fed": (FED, FED_RSS),
    # The BLS fixture's September 11 events moved to this run's day, so the calendar covers it.
    "bls": (BLS, (FIXTURES / "bls.2026-09-11.ics").read_text().replace("20260911", "20261203")),
    "bea": (BEA, (FIXTURES / "bea-calendar.ics").read_text()),
    "nyfed-sofr": (FUNDING["sofr"], NYFED["sofr"]),
    "nyfed-effr": (FUNDING["effr"], NYFED["effr"]),
    "nvidia-ir": (NVIDIA_IR, (FIXTURES / "nvidia/press-releases.xml").read_text()),
}
# The archived 2025 file is the history fetch; it is absent (HTTP 404) in every run, which only shortens a history.
JSON_SOURCES = {"nyfed-sofr", "nyfed-effr"}
GROUP = {"treasury": {"treasury"}, "treasury-real": {"treasury-real"}, "fed": {"fed"}, "bls": {"bls"},
         "bea": {"bea"}, "nyfed-sofr": {"nyfed-sofr"}, "nyfed-effr": {"nyfed-effr"}, "nvidia-ir": {"nvidia-ir"}}


class Response:
    def __init__(self, body, read_error=None):
        self.body, self.read_error = body, read_error

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, limit=None):
        if self.read_error:
            raise self.read_error
        return self.body if limit is None else self.body[:limit]


def http_error(code):
    return lambda url: HTTPError(url, code, "fault", {}, None)


# fault name -> how the opener misbehaves for the faulty source's URL: ("raise", exception factory) or ("body", bytes)
TRANSPORT = {
    "http-403": ("raise", http_error(403)), "http-404": ("raise", http_error(404)),
    "http-429": ("raise", http_error(429)), "http-500": ("raise", http_error(500)),
    "http-503": ("raise", http_error(503)),
    "timeout": ("raise", lambda url: TimeoutError("timed out")),
    "socket-timeout": ("raise", lambda url: socket.timeout("timed out")),
    "connection-refused": ("raise", lambda url: URLError(ConnectionRefusedError("refused"))),
    "dns-failure": ("raise", lambda url: URLError("name not resolved")),
    "disconnected": ("raise", lambda url: http.client.RemoteDisconnected("closed without response")),
    "cut-body": ("read", lambda url: http.client.IncompleteRead(b"<feed", 4000)),
    "undecodable-bytes": ("body", b"\xff\xfe\x00\xd8 not utf-8 \x80\x81"),
    "empty-body": ("body", b""),
    "html-error-page-200": ("body", b"<!doctype html><html><title>Service unavailable</title></html>"),
    "oversize-body": ("body", b"x" * 1_000_001),
    "truncated-document": ("body", b"<feed><entry"),
    "binary-garbage": ("body", bytes(range(128, 256)) * 4),
}
# Faults whose body depends on the source's format.
CONTENT = {
    "wrong-schema-xml": ("xml", "<root><unexpected/></root>", None),
    "wrong-schema-json-object": ("json", '{"unexpected": 1}', None),
    "wrong-schema-json-list": ("json", "[]", None),
    "wrong-schema-json-null": ("json", "null", None),
    "truncated-json": ("json", '{"refRates": [{"effectiveDate": ', None),
}


def fault_for(source, fault):
    """`(mode, payload)` for the opener, or None when the fault does not apply to this source's format."""
    if fault in TRANSPORT:
        return TRANSPORT[fault]
    kind, body, _ = CONTENT[fault]
    if kind == "json" and source not in JSON_SOURCES:
        return None
    if kind == "xml" and source in JSON_SOURCES:
        return None
    return ("body", body.encode())


@pytest.fixture
def opener(monkeypatch):
    """Serve every source's valid body; `state["faulty"]` names the one whose URL misbehaves."""
    state = dict(faulty=None, fault=None)

    class FakeOpener:
        def open(self, request, timeout=None):
            url = request.full_url
            if state["faulty"] and url == VALID[state["faulty"]][0] and state["fault"]:
                mode, payload = state["fault"]
                if mode == "raise":
                    raise payload(url)
                if mode == "read":
                    return Response(b"", read_error=payload(url))
                return Response(payload)
            served = {u: body for u, body in VALID.values()}  # read at open time: a test may swap a body
            if url in served:
                return Response(served[url].encode())
            raise HTTPError(url, 404, "not served", {}, None)

    monkeypatch.setattr(collect, "build_opener", lambda *handlers: FakeOpener())
    monkeypatch.setattr(collect.time, "sleep", lambda seconds: None, raising=False)
    return state


def collect_now(state, source=None, fault=None):
    state.update(faulty=source, fault=fault_for(source, fault) if source else None)
    return collect_live(NOW)


def summary(raw, excluded=frozenset()):
    """Everything a different source could notice: its record, and its rows, events and items."""
    records = {r["id"]: (r["status"], r["reason"]) for r in raw["sources"]
               if not any(r["id"] == g or r["id"].startswith(g + "-") and g == "bls" for g in excluded)}
    rows = sorted((r["source_id"], r["id"], r.get("value"), r.get("observed_at")) for r in raw["observations"]
                  if r["source_id"] not in excluded)
    events = sorted((e.get("source_id"), e["id"]) for e in raw["events"] if e.get("source_id") not in excluded)
    items = sorted((i.get("source_id"), i["id"]) for i in raw["context_items"] if i.get("source_id") not in excluded)
    return records, rows, events, items


def attributed(raw, group):
    ids = {r["source_id"] for r in raw["observations"]} | {e.get("source_id") for e in raw["events"]} \
        | {i.get("source_id") for i in raw["context_items"]}
    return {ident for ident in ids if any(ident == g or ident.startswith(g + "-") and g == "bls" for g in group)}


@pytest.fixture
def baseline(opener):
    return collect_now(opener)


def cases():
    for source in VALID:
        for fault in [*TRANSPORT, *CONTENT]:
            if fault_for(source, fault) is not None:
                yield pytest.param(source, fault, id=f"{source}:{fault}")


def test_the_fault_free_run_has_every_matrix_source_available(baseline):
    status = {r["id"]: r["status"] for r in baseline["sources"]}
    for source in VALID:
        assert status[source] == "AVAILABLE", (source, status[source])


@pytest.mark.parametrize(("source", "fault"), list(cases()))
def test_a_source_failure_is_isolated_and_never_presented_as_available(opener, baseline, source, fault):
    raw = collect_now(opener, source, fault)  # must return, whatever the source did
    group = GROUP[source]
    record = {r["id"]: r for r in raw["sources"]}[source]
    assert record["status"] in ("UNAVAILABLE", "DEGRADED"), (source, fault, record["status"], record["reason"])
    assert record["reason"], (source, fault)  # a failed source always says why
    assert not attributed(raw, group), f"rows attributed to the failed source {source}: {attributed(raw, group)}"
    assert summary(raw, group) == summary(baseline, group), "another source changed because of this fault"


# --- recovery, future-dated and stale observations, missing fields ---------------------------------------------------


@pytest.fixture
def restore_valid():
    saved = dict(VALID)
    yield
    VALID.clear()
    VALID.update(saved)


@pytest.mark.parametrize("source", list(VALID))
def test_a_source_that_failed_and_recovered_leaves_no_trace_in_the_next_collection(opener, baseline, source):
    collect_now(opener, source, "http-503")
    again = collect_now(opener)
    assert summary(again) == summary(baseline)  # nothing carried over from the failed run, nothing left degraded


def levels(raw, source):
    return {r["id"]: r for r in raw["observations"] if r["source_id"] == source}


def test_a_future_dated_treasury_entry_is_never_presented_as_current(opener, restore_valid):
    """The collector admits only entries dated before today (ET): a future-dated entry is ignored, and the latest
    earlier entry stands under its own date, never relabelled."""
    body = VALID["treasury"][1].replace("2026-12-02", "2026-12-09")
    VALID["treasury"] = (VALID["treasury"][0], body)
    raw = collect_now(opener)
    rows = levels(raw, "treasury")
    assert rows and {row["observed_at"] for row in rows.values()} == {"2026-12-01"}
    assert not [r for r in raw["observations"] if r["source_id"] == "treasury" and r["observed_at"] >= "2026-12-03"]


def test_an_entry_dated_today_is_not_used_before_the_next_session(opener, restore_valid):
    body = VALID["treasury"][1].replace("2026-12-02", "2026-12-03")
    VALID["treasury"] = (VALID["treasury"][0], body)
    rows = levels(collect_now(opener), "treasury")
    assert {row["observed_at"] for row in rows.values()} == {"2026-12-01"}


def test_a_treasury_file_that_stopped_updating_is_stale_not_current(opener, restore_valid):
    stale = datetime(2026, 12, 12, 14, 0, tzinfo=timezone.utc)  # ten days after the last entry
    opener.update(faulty=None, fault=None)
    raw = collect_live(stale)
    record = {r["id"]: r for r in raw["sources"]}["treasury"]
    assert record["status"] == "DEGRADED" and "stale" in record["reason"].lower(), (record["status"], record["reason"])


@pytest.mark.parametrize("kind", ["sofr", "effr"])
def test_a_funding_row_missing_its_rate_or_dated_in_the_future_is_never_current(opener, restore_valid, kind):
    rows = json.loads(NYFED[kind])
    rows["refRates"] = [dict(rows["refRates"][0], effectiveDate="2026-12-09")]  # future-dated only
    VALID[f"nyfed-{kind}"] = (VALID[f"nyfed-{kind}"][0], json.dumps(rows))
    raw = collect_now(opener)
    record = {r["id"]: r for r in raw["sources"]}[f"nyfed-{kind}"]
    assert record["status"] != "AVAILABLE", (record["status"], record["reason"])
    rows["refRates"] = [{k: v for k, v in rows["refRates"][0].items() if k != "percentRate"}]
    VALID[f"nyfed-{kind}"] = (VALID[f"nyfed-{kind}"][0], json.dumps(rows))
    raw = collect_now(opener)
    assert {r["id"]: r for r in raw["sources"]}[f"nyfed-{kind}"]["status"] != "AVAILABLE"


def test_a_future_dated_fed_item_is_dropped_not_shown(opener, restore_valid):
    body = FED_RSS.replace("Wed, 02 Dec 2026 19:00:00 GMT", "Fri, 04 Dec 2026 19:00:00 GMT")
    VALID["fed"] = (VALID["fed"][0], body)
    raw = collect_now(opener)
    assert not [i for i in raw["context_items"] if i.get("source_id") == "fed"]
