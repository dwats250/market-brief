"""Global Equity Proxies: five US-listed country ETFs, each one's current print against its previous US close.

These are proxies, not the foreign indices: US-listed funds priced in US dollars during US hours. They do not report
the latest foreign-market sessions. Display only: nothing here enters the evidence packet, continuity or the analyst's
context, and nothing here may fail a run. Collection reuses the existing Alpaca integration (one snapshot request per
run, same keys and host) and the existing freshness rules (`evidence.normalize_observation`).
"""

import bisect
import csv
import json
import math
import os
import time
from datetime import datetime, timezone

from . import experiments
from .collect import _alpaca_intraday, _alpaca_request, _snapshot_prior_close, alpaca_distributions
from .distribution_gate import describe
from .evidence import ET, ROOT, USABLE, normalize_observation, timestamp
from .schedule import prior_session_date

MARKETS = (("EWY", "Korea"), ("EWJ", "Japan"), ("EWT", "Taiwan"), ("EWH", "Hong Kong"), ("EWG", "Germany"))
CODES = tuple(code for code, _ in MARKETS)
BASELINE = ROOT / "config/glance_baseline.json"
THRESHOLD = 95.0  # percentile of the fund's own absolute daily moves at which a move is shown as unusual
MIN_BASELINE = 250  # completed sessions a baseline needs before it may highlight anything
WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
MINUS = "−"


def alpaca_snapshots(symbols):
    """One IEX snapshot request on the existing Alpaca integration; None when no credentials are configured."""
    key_id, secret_key = os.environ.get("APCA_API_KEY_ID"), os.environ.get("APCA_API_SECRET_KEY")
    if not key_id or not secret_key:
        return None
    return _alpaca_request("/v2/stocks/snapshots", {"symbols": ",".join(symbols), "feed": "iex"},
                           time.monotonic() + 20, key_id, secret_key)


ISSUER_CHECKED = "issuer-checked"  # the record's distributions went through `distribution_gate` (MI-FOUNDATION-02)
LEGACY_CHECKED = "checked"  # the provider-only code (17e32f1 and before): never shown as confirmed by the issuer


def distributions_for(day, as_of=None):
    """The run's one distributions answer for `day`, gated against the issuer records (`collect.alpaca_distributions`),
    on the same keys."""
    return alpaca_distributions(day, time.monotonic() + 20, os.environ["APCA_API_KEY_ID"],
                                os.environ["APCA_API_SECRET_KEY"], as_of)


def utc_now():
    return datetime.now(timezone.utc)


def resolve(now, session, checkpoint, fetch=alpaca_snapshots, clock=utc_now):
    """Each fund's current print under the Brief's own freshness rules, or None when nothing is configured.

    The snapshot's own response time is its evidence cutoff (as for the main collection, PR #50), so a fund that
    traded seconds after the run's cutoff is current, not "future". Never raises: any failure is a quiet state.
    """
    try:
        payload = fetch(CODES)
        if payload is None:
            return None
        retrieved = max(now, clock())
        missing, paid, undated, withheld, parts, together, checked, adjustments = {}, {}, (), {}, {}, {}, {}, {}
        if experiments.enabled("distribution_adjusted_proxies"):
            # A lookup that fails leaves the prices standing as price changes, and the line says so (`view`). Only a
            # distribution the issuer's own record confirms is removed (`distribution_gate`); any other stays in.
            try:
                verdict = distributions_for(now.astimezone(ET).date().isoformat(), now)
                paid, undated, withheld, parts, together, adjustments = (
                    verdict[k] for k in ("paid", "undated", "withheld", "components", "compared", "adjustments"))
                # `ISSUER_CHECKED`, not the provider-only code's "checked" (17e32f1 and before): a replayed older
                # record never takes the issuer-confirmation wording (review B8). The gate's versioned decision
                # records ride with the record, for the funds on this line.
                checked = dict(distributions=ISSUER_CHECKED,
                               distributions_on_file=sorted(set(verdict["on_file"]).intersection(CODES)),
                               distributions_removed=sorted(set(paid).intersection(CODES)),
                               distribution_checks={c: v for c, v in verdict["checks"].items() if c in CODES})
            except Exception as exc:  # noqa: BLE001 - optional data, as below
                checked = dict(distributions=f"not checked: {type(exc).__name__}")
        rows = {row["topic"]: row for row in _alpaca_intraday(
            payload, [{"symbol": code} for code in CODES], now, retrieved, "alpaca-iex", missing,
            prior_session=prior_session_date(now), adjustments={c: a for c, a in adjustments.items() if c in paid})}
        close = timestamp(session["close"])
        markets = {}
        for code in CODES:
            if code not in rows:
                markets[code] = dict(change_pct=None, reason=missing.get(code, "not returned"))
                continue
            row = normalize_observation(rows[code], retrieved, close if checkpoint == "CLOSE_1M" else None, close)
            usable = row["status"] in USABLE and row["value"] is not None
            markets[code] = dict(change_pct=round(row["value"], 2) if usable else None,
                                 observed_at=row["observed_at"] if usable else None,
                                 reason="" if usable else row["reason"])
            if usable and code in paid:
                alone = 100 * ((1 + row["value"] / 100) * (1 - paid[code] / _prior_close(payload[code], now)) - 1)
                markets[code].update(distribution=paid[code], price_change_pct=round(alone, 2),
                                     distribution_parts=parts.get(code) or {})
                if together.get(code):  # only when the gate compared parts together, so other records are unchanged
                    markets[code]["distribution_compared"] = list(together[code])
            elif usable and code in withheld:
                markets[code]["distribution_withheld"] = withheld[code]
            elif usable and code in undated:
                markets[code]["undated_distribution"] = True
        return dict(status="ok", markets=markets, **checked)
    except Exception as exc:  # noqa: BLE001 - optional data: any failure is a quiet unavailable state
        return dict(status="unavailable", markets={}, reason=type(exc).__name__)


def _prior_close(snapshot, now):
    return _snapshot_prior_close(snapshot, now.astimezone(ET).date().isoformat())[1]


def percentile(change_pct, history):
    """Share of the fund's historical absolute daily moves strictly smaller than this one, in percent."""
    return round(100 * bisect.bisect_left(history, abs(change_pct)) / len(history), 1)


def load_baseline(path=BASELINE):
    """{code: {"start", "end", "sessions", "abs_returns"}} for each valid fund; anything malformed is dropped."""
    try:
        markets = json.loads(path.read_text())["markets"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    valid = {}
    for code in CODES:
        entry = markets.get(code) if isinstance(markets, dict) else None
        values = entry.get("abs_returns") if isinstance(entry, dict) else None
        if (isinstance(values, list) and len(values) >= MIN_BASELINE
                and all(isinstance(v, (int, float)) and math.isfinite(v) and v >= 0 for v in values)
                and values == sorted(values)):
            valid[code] = dict(start=entry.get("start"), end=entry.get("end"), sessions=len(values),
                               abs_returns=values)
    return valid


def build_baseline(rows):
    """From (symbol, session_date, close) rows, about three years per fund, the static baseline file."""
    series = {}
    for symbol, day, close in rows:
        if symbol in CODES:
            series.setdefault(symbol, {})[str(day)] = float(close)
    markets = {}
    for code, closes in series.items():
        days = sorted(closes)
        moves = sorted(round(abs(100 * (closes[b] / closes[a] - 1)), 4) for a, b in zip(days, days[1:]))
        if moves:
            markets[code] = dict(start=days[0], end=days[-1], abs_returns=moves)
    return dict(version=1, measure="absolute close-to-close daily percentage change", markets=markets)


def write_baseline(source_csv, destination=BASELINE):
    """`python -m market_brief glance-baseline --from-file closes.csv`: columns symbol, date, close."""
    with open(source_csv, newline="") as handle:
        rows = [(r["symbol"], r["date"], r["close"]) for r in csv.DictReader(handle)]
    destination.write_text(json.dumps(build_baseline(rows), separators=(",", ":")) + "\n")
    return destination


def signed(value):
    return f"{'+' if value > 0 else MINUS if value < 0 else ''}{abs(value):.2f}%"


def view(record, baseline=None):
    """What the template shows."""
    if record is None:
        return None
    baseline = load_baseline() if baseline is None else baseline
    items, days = [], set()
    legacy = record.get("distributions") == LEGACY_CHECKED
    for code, label in MARKETS:
        row = record["markets"].get(code) or {}
        if row.get("change_pct") is None:
            items.append(dict(code=code, label=label, text="—", unusual=False, when="",
                              rank=row.get("reason") or "no current print"))
            continue
        observed = timestamp(row["observed_at"]).astimezone(ET)
        days.add(observed.date())
        # A baseline is made of ordinary price-only days, so neither a change less a distribution nor a price change
        # that still holds one is ranked against it.
        history = None if row.get("distribution") or row.get("distribution_withheld") else baseline.get(code)
        share = percentile(row["change_pct"], history["abs_returns"]) if history else None
        rank = ("" if share is None else "largest in its baseline" if share >= 100
                else f"larger than {share:g}% of its daily moves")
        if row.get("distribution") and legacy:
            rank = (f"after a ${row['distribution']:.2f} distribution as the price provider listed it, not checked "
                    f"against the issuer; price alone {signed(row['price_change_pct'])}")
        elif row.get("distribution"):
            parts = row.get("distribution_parts")
            rank = (f"after a ${row['distribution']:.2f} distribution"
                    + (f" ({describe(parts)}, checked against the issuer"
                       + "".join(f"; {note}" for note in row.get("distribution_compared") or ()) + ")" if parts else "")
                    + f"; price alone {signed(row['price_change_pct'])}")
        elif row.get("distribution_withheld"):
            # On the ex-date the fund trades without the distribution; it is paid later, so never say "paid" here.
            rank = ("price change alone; the fund began trading without its distribution today, so this change "
                    f"includes that fall: {row['distribution_withheld']}")
        elif row.get("undated_distribution"):
            rank = "a distribution is on file without its ex-date; price change alone"
        items.append(dict(code=code, label=label, text=signed(row["change_pct"]), rank=rank,
                          unusual=share is not None and share >= THRESHOLD,
                          when=f"{observed:%-I:%M %p} ET"))
    day = max(days) if days else None
    # Funds whose change still holds a distribution the gate did not confirm; the line's heading names them. The key
    # exists only when there are any, so a view without the candidate is unchanged.
    kept = [code for code, _ in MARKETS if (record["markets"].get(code) or {}).get("distribution_withheld")
            and (record["markets"].get(code) or {}).get("change_pct") is not None]
    window = (f"{min(h['start'] for h in baseline.values())} to {max(h['end'] for h in baseline.values())}"
              if baseline else "")
    # `legacy`: removed by the provider-only code, so said that way. `ex_wording`: the switch was on, so the unadjusted
    # fine print dates the fall to the ex-date (on main it says the day a fund pays). Each key exists only when true,
    # so a view with the switch off is unchanged.
    extra = dict(kept=kept, legacy=legacy, ex_wording=bool(record.get("distributions")))
    return dict(status=record["status"], markets=items,
                adjusted=record.get("distributions") == ISSUER_CHECKED,
                threshold=f"{THRESHOLD:g}", window=window,
                session=f"{WEEKDAYS[day.weekday()]}, {day:%b} {day.day}" if day else "",
                **{k: v for k, v in extra.items() if v})
