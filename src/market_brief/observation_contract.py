"""Brief evidence rows as `mi-observation/1` observations (MI-CONVERGENCE-03 WP3).

One adapter and one validator, both deterministic, offline and standard-library only. Nothing is recomputed: every
value, clock and basis is the evidence row's own. The adapter adds only what the row already implies but does not
state as a field: the contract unit, the baseline's actual date, the session date in New York, and the session phase of
an intraday print (whose internal metric string `premarket return` is identity and is never renamed).

The validator is a port of the reference rules (MI-ANALYTICS-FOUNDATION-01 `mi_analytics/observation.py`), not a
dependency on it. Parity is proved by the shared vectors in `conformance/mi-observation-1/vectors.json`, which every
implementation loads (no shared runtime library).

The contract's unit set is closed. Three Brief row kinds have no contract unit; this module names them with the
`PROPOSED_UNITS` and the unchanged reference validator answers `E_UNIT` for them until the contract adds them (an owner
decision, recorded in docs/observation-contract.md). The extension is pinned by `conformance/mi-observation-1/
extension-units.json` (byte-identical in the Lab) and applies only on request: `validate(o, proposed=True)`.

`annotate(packet)` (flag `observation_contract`, off in production) writes `contract_unit` and `baseline_date` onto the
evidence rows. Both are additive: identity, comparisons, the analyst's context and the page do not read them.
"""

from __future__ import annotations

import math
import numbers
import re
from collections.abc import Mapping
from datetime import date, datetime
from zoneinfo import ZoneInfo

SCHEMA = "mi-observation/1"
NEW_YORK = ZoneInfo("America/New_York")
FIELDS = ("schema", "metric", "symbol", "unit", "source", "price_basis", "status", "reason", "value", "last_value",
          "as_of", "collected_at", "session_date", "baseline", "coverage", "input_sha256")
STATUSES = ("ok", "missing", "stale", "invalid", "insufficient")
# The contract's closed unit set: unit -> (needs a baseline, needs coverage). Identical to the reference.
UNITS = {
    "price": (False, False), "percent_yield": (False, False), "bp_spread": (False, False), "vol_pct": (False, False),
    "pct_change": (True, False), "bp_change": (True, False), "pp": (True, False),
    "pct_of_members": (False, True), "member_pct_change": (True, True),
    "contract_ratio": (False, True), "usd_gamma_per_1pct": (False, True),
}
# Units the Brief needs and the contract does not have yet (owner decision). Same shape as UNITS.
PROPOSED_UNITS = {"bp_per_day": (False, False), "percent_level": (False, False), "thousand_jobs": (True, False)}

# Brief (unit, metric) -> contract unit; (unit, None) is the default for the unit.
UNIT_MAP = {
    ("%", None): "pct_change",                    # returns, and the distance from the fifty-session average
    ("% yield", None): "percent_yield", ("% rate", None): "percent_yield",
    ("bp spread", None): "bp_spread", ("bp", None): "bp_change", ("pp", None): "pp", ("USD", None): "price",
    ("percentile", None): "pct_of_members",      # share of the trailing window at or below today's value
    ("percent change", None): "pct_change",      # a release's monthly or 12-month change
    ("% of members", None): "pct_of_members",    # participation digest: advancers share (Lab)
    ("% median member change", None): "member_pct_change",  # participation digest: median member (Lab)
    ("bp/day", None): "bp_per_day", ("percent", None): "percent_level", ("thousand jobs", None): "thousand_jobs",
}
PRINT_METRICS = {"premarket return", "intraday return"}
PRINT_METRIC = "brief.change_vs_prior_close"  # one name at every checkpoint; the phase is in the price basis
# The Brief's price and rate bases, named so they can never be mistaken for the Lab's (`yahoo_5m_*`).
SOURCE_BASIS = {
    "alpaca-iex": "alpaca_iex_last_trade", "alpaca-daily": "alpaca_regular_close",
    "treasury": "treasury_par_curve_daily", "treasury-real": "treasury_real_par_curve_daily",
    "nyfed-sofr": "nyfed_published_rate", "nyfed-effr": "nyfed_published_rate",
    "bls-empsit": "bls_release", "bls-cpi": "bls_release", "bls-ppi": "bls_release",
    "fed-statement": "fomc_statement", "market-lab": "market_lab_digest",
}
NOT_OK = {"UNAVAILABLE", "INVALID", "MISSING"}
DATE = re.compile(r"\d{4}-\d\d-\d\d")
WINDOW_STEPS = {"daily return": 1, "twenty-session return": 20, "distance from 50DMA": 49}


# --- validator (port of the reference rules) ------------------------------------------------------------------------

def finite(x: object) -> float | None:
    if isinstance(x, bool) or not isinstance(x, numbers.Real):
        return None
    x = float(x)
    return x if math.isfinite(x) else None


def _day(text: object) -> date | None:
    if isinstance(text, str) and len(text) == 10:
        try:
            return date.fromisoformat(text)
        except ValueError:
            return None
    return None


def _instant(text: object) -> datetime | None:
    if not isinstance(text, str) or len(text) <= 10:
        return None
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when if when.utcoffset() is not None else None


def session_day(when: datetime) -> date:
    """The New York calendar date of an instant."""
    return when.astimezone(NEW_YORK).date()


def validate(observation: Mapping, units: Mapping = UNITS, *, proposed: bool = False) -> list[str]:
    """Sorted problem codes; empty means the observation satisfies `mi-observation/1`. `proposed` (default off)
    also admits PROPOSED_UNITS, the extension pinned by conformance/mi-observation-1/extension-units.json."""
    if proposed:
        units = {**units, **PROPOSED_UNITS}
    missing = [f"E_FIELD:{f}" for f in FIELDS if f not in observation]
    if missing:
        return sorted(missing)
    o, problems = observation, set()
    if o["schema"] != SCHEMA:
        problems.add("E_SCHEMA")
    problems |= {f"E_FIELD:{k}" for k in ("metric", "symbol", "source", "price_basis")
                 if not (isinstance(o[k], str) and o[k])}
    ok_status = o["status"] == "ok"
    if o["status"] not in STATUSES:
        return sorted(problems | {"E_STATUS"})
    if any(o[k] is not None and finite(o[k]) is None for k in ("value", "last_value")):
        problems.add("E_NUMBER")
    if ok_status == (o["value"] is None):
        problems.add("E_VALUE_STATUS")
    if not ok_status and not o["reason"]:
        problems.add("E_REASON")
    if o["last_value"] is not None and o["status"] != "stale":
        problems.add("E_LAST_VALUE")

    dated = ok_status or o["last_value"] is not None
    as_of_day, as_of_instant = _day(o["as_of"]), _instant(o["as_of"])
    if (o["as_of"] is None and dated) or (o["as_of"] is not None and not (as_of_day or as_of_instant)):
        problems.add("E_AS_OF")
    collected = _instant(o["collected_at"])
    if o["collected_at"] is not None and collected is None:
        problems.add("E_COLLECTED_AT")
    if collected and ((as_of_instant and as_of_instant > collected)
                      or (as_of_day and as_of_day > session_day(collected))):
        problems.add("E_CLOCK_ORDER")

    session = _day(o["session_date"])
    if (session is None and (dated or o["session_date"] is not None)) or (
            session and as_of_instant and session != session_day(as_of_instant)):
        problems.add("E_SESSION_DATE")

    if o["unit"] not in units:
        problems.add("E_UNIT")
    else:
        needs_baseline, needs_coverage = units[o["unit"]]
        base = o["baseline"]
        if needs_baseline and ok_status:
            start = _day(base.get("session_date")) if isinstance(base, Mapping) else None
            if not start or not base.get("basis") or (session and start >= session):
                problems.add("E_BASELINE")
        cover = o["coverage"]
        if cover is None:
            if needs_coverage and ok_status:
                problems.add("E_COVERAGE")
        else:
            n, expected = (cover.get("n"), cover.get("expected")) if isinstance(cover, Mapping) else (None, None)
            counts = all(isinstance(v, int) and not isinstance(v, bool) for v in (n, expected))
            if not (counts and 0 <= n <= expected) or (ok_status and n == 0):
                problems.add("E_COVERAGE")
    return sorted(problems)


def subtractable(a: Mapping, b: Mapping) -> list[str]:
    """Why `a - b` would be meaningless, as problem codes; empty means the two may be differenced."""
    problems = set()
    if a["status"] != "ok" or b["status"] != "ok":
        problems.add("E_STATUS")
    if a["unit"] != b["unit"]:
        problems.add("E_UNIT")
    if a["price_basis"] != b["price_basis"]:
        problems.add("E_PRICE_BASIS")
    if any((a["baseline"] or {}).get(k) != (b["baseline"] or {}).get(k) for k in ("session_date", "basis")):
        problems.add("E_BASELINE")
    return sorted(problems)


# --- adapter --------------------------------------------------------------------------------------------------------

def instant(text):
    """An ISO instant with offset, fractional seconds cut to microseconds (Alpaca prints nanoseconds), or None."""
    if not isinstance(text, str) or "T" not in text:
        return None
    try:
        when = datetime.fromisoformat(re.sub(r"(\.\d{6})\d+", r"\1", text.replace("Z", "+00:00")))
    except ValueError:
        return None
    return when if when.utcoffset() is not None else None


def contract_unit(row):
    return UNIT_MAP.get((row.get("unit"), row.get("metric"))) or UNIT_MAP.get((row.get("unit"), None))


def print_phase(row):
    """`(trade date, stage)` of an intraday print (overnight, premarket, regular, after_hours), or (None, None)."""
    from .editorial import PRINT_VENUE, phase  # the Brief's one phase rule; imported late (editorial is heavy)

    when = instant(row.get("observed_at"))
    if row.get("frequency") != "intraday" or row.get("metric") not in PRINT_METRICS or when is None:
        return None, None
    day, stage = phase(when, PRINT_VENUE)
    return day, (None if day is None else stage)


def _month(period, back):
    year, month = (int(part) for part in period.split("-"))
    month -= back
    while month <= 0:
        month += 12
        year -= 1
    return f"{year:04d}-{month:02d}-01"


def _release_baseline(row, siblings):
    """The baseline month of a monthly release value, as its first day (a month has no session)."""
    period = row.get("reference_period") or ""
    if not re.fullmatch(r"\d{4}-\d\d", period):
        return None
    metric = row.get("metric") or ""
    if metric == "payroll revision" and re.fullmatch(r"\d{4}-\d\d", row.get("revised_month") or ""):
        return f"{row['revised_month']}-01"
    if metric == "combined payroll revision":
        months = sorted(r["revised_month"] for r in siblings if r.get("metric") == "payroll revision"
                        and r.get("observed_at") == row.get("observed_at")
                        and re.fullmatch(r"\d{4}-\d\d", r.get("revised_month") or ""))
        return f"{months[0]}-01" if months else None
    if "12-month" in metric:
        return _month(period, 12)
    if metric in ("nonfarm payroll change", "average hourly earnings, monthly change") or "monthly" in metric:
        return _month(period, 1)
    return None


def baseline_date(row, packet):
    """The actual date of the entry a change is measured from, or None when the row has no dated baseline."""
    if row.get("baseline_date"):
        return row["baseline_date"]
    metric = row.get("metric") or ""
    if metric in PRINT_METRICS:
        day, _ = print_phase(row)
        if day is None:
            stated = re.search(r"prior close (\d{4}-\d\d-\d\d)", row.get("reason") or "")
            return stated.group(1) if stated else None
        from .editorial import prior_close_date

        return prior_close_date(row, day)[0]
    if row.get("source_id") == "alpaca-daily":
        steps = 20 if metric.startswith("relative to ") else WINDOW_STEPS.get(metric)
        if steps is None:
            return None
        symbol = row.get("topic")
        dates = next((h.get("dates") or [] for h in packet.get("history", []) if h.get("symbol") == symbol), [])
        observed = row.get("observed_at")
        if observed in dates:
            at = dates.index(observed)
            return dates[at - steps] if at - steps >= 0 else None
        return None
    if row.get("source_id") == "market-lab":  # the Lab states its baseline close in words: take its date
        stated = DATE.search(row.get("baseline") or "")
        return stated.group(0) if stated else None
    if row.get("window_start") and "entries earlier" in (row.get("baseline") or ""):
        return row["window_start"]  # a horizon change: its baseline is the official entry the window starts at
    stated = DATE.search(row.get("baseline") or "")
    if stated and (row.get("baseline") or "").startswith("daily observation"):
        return stated.group(0)
    if row.get("frequency") == "release":
        return _release_baseline(row, [*packet.get("observations", []), *packet.get("derived", [])])
    return None


def _baseline_basis(row, date_text):
    text = row.get("baseline") or "unstated"
    if row.get("metric") == "distance from 50DMA" and date_text:
        return f"fifty-session simple average of regular closes from {date_text} to {row.get('observed_at')}"
    return text


def price_basis(row):
    """The row's price or rate basis as a stable code. An intraday print names its session phase."""
    source = row.get("source_id") or "unstated"
    base = SOURCE_BASIS.get(source, f"{source}_published")
    if row.get("price_basis"):
        return row["price_basis"]
    if row.get("metric") in PRINT_METRICS:
        _, stage = print_phase(row)
        # A print less a verified distribution is another measurement: never differenced with a price-only one.
        adjusted = "_less_distribution" if row.get("adjustment") == "split_dividend" else ""
        return f"{base}_{stage or 'unplaced'}{adjusted}"
    if source == "alpaca-daily" and row.get("adjustment"):
        exchanges = "_all_us_exchanges" if row.get("close_feed") else ""  # never differenced with IEX's own closes
        return f"{base}{exchanges}_{row['adjustment']}_adjusted"
    return base


def _coverage(row, unit):
    if unit != "pct_of_members" and unit != "member_pct_change":
        return None
    n, expected = row.get("coverage_n", row.get("sample_count")), row.get("coverage_of", row.get("sample_count"))
    if row.get("metric") == "volatility percentile, 252 sessions":
        expected = 252
    return dict(n=n, expected=expected) if n is not None and expected is not None else None


def _average_value(row, packet):
    if row.get("metric") != "distance from 50DMA":
        return None
    twin = next((r for r in packet.get("derived", []) if r.get("topic") == row.get("topic")
                 and r.get("metric") == "fifty-session average"), None)
    return twin.get("value") if twin else None


def to_observation(row, packet, input_sha256=None):
    """One evidence row -> one `mi-observation/1` observation, or None when the row's unit has no mapping."""
    unit = contract_unit(row)
    if unit is None:
        return None
    observed = row.get("observed_at") or None
    when = instant(observed)
    as_of = when.isoformat() if when else (observed if _day(observed) else None)
    status = row.get("status")
    value = row.get("value")
    if status == "STALE":
        state, reason = "stale", row.get("reason") or "stale"
        value = value if finite(value) is not None else None
    elif status in NOT_OK or finite(value) is None:
        state, reason = "missing", row.get("reason") or "not observed"
    else:
        state, reason = "ok", ""
    needs_baseline = (UNITS.get(unit) or PROPOSED_UNITS.get(unit) or (False, False))[0]
    baseline = None
    if needs_baseline:
        start = baseline_date(row, packet)
        baseline = dict(session_date=start, basis=_baseline_basis(row, start), value=_average_value(row, packet))
        if row.get("distribution") is not None:  # rows the distribution gate examined (switch on) only
            # The structure as the row carries it, and the label set from it (`split_dividend` only when a verified
            # distribution was removed). A row without it is on the split-adjusted prior close alone.
            baseline.update(adjustment=row.get("adjustment") or "split", distribution=row["distribution"])
    session = (session_day(when).isoformat() if when else observed if _day(observed) else None)
    dated = state == "ok" or (state == "stale" and value is not None)
    collected = instant(row.get("retrieved_at"))
    metric = PRINT_METRIC if row.get("metric") in PRINT_METRICS else \
        "brief." + re.sub(r"[^a-z0-9]+", "_", (row.get("metric") or "").lower()).strip("_")
    return dict(
        schema=SCHEMA, metric=metric, symbol=row.get("topic"), unit=unit, source=row.get("source_id"),
        price_basis=price_basis(row), status=state, reason=reason,
        value=value if state == "ok" else None, last_value=value if state == "stale" else None,
        as_of=as_of if dated else None, collected_at=collected.isoformat() if collected else None,
        session_date=session if dated else None, baseline=baseline, coverage=_coverage(row, unit),
        input_sha256=input_sha256)


def observations(packet, input_sha256=None):
    """`(observations, unmapped)` for every evidence row (observations, then derived) of a packet."""
    out, unmapped = [], []
    for row in [*packet.get("observations", []), *packet.get("derived", [])]:
        item = to_observation(row, packet, input_sha256)
        if item is None:
            unmapped.append((row.get("unit"), row.get("metric")))
        else:
            out.append(item)
    return out, unmapped


def annotate(packet):
    """Write `contract_unit` and `baseline_date` on every evidence row that has them (flag `observation_contract`).

    Additive: no existing field changes, so identity, comparisons, the analyst's context (a field whitelist) and the
    page behave exactly as before."""
    for row in [*packet.get("observations", []), *packet.get("derived", [])]:
        unit = contract_unit(row)
        if unit is not None:
            row["contract_unit"] = unit
        if (UNITS.get(unit) or PROPOSED_UNITS.get(unit) or (False, False))[0]:
            start = baseline_date(row, packet)
            if start:
                row["baseline_date"] = start
    return packet
