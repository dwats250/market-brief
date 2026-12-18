"""DB-01 component-completeness gate (MI-FOUNDATION-02): a distribution is removed from a fund's move only when the
price provider's record and an admitted issuer record agree on it, component by component.

The provider's answer alone is never enough. On 2026-12-15 it held only the capital-gains part of the EWY ($10.10 of
$16.08) and EWT ($5.78 of $7.45) distributions, in an answer with no further page, so a total taken from it would have
been removed as if it were the whole payment. Here a distribution is removed only when, for that fund and ex-date:

- an issuer record admitted before the run (`config/issuer_distributions.json`) states the ex-date, the payment date,
  every component (income, return of capital, short- and long-term capital gains) and the total, with its source;
- the provider lists a distribution going ex that day, with usable dollar amounts, for the same payment date;
- every component the provider states agrees with the issuer's matching component within `TOLERANCE`, and so do the
  totals. The provider files one cash amount (so income and return of capital are compared as their sum) and may
  file capital gains unsplit (then compared as one sum); where that is coarser than the issuer's record the basis
  says so (`TOGETHER`);
- no share split takes effect that day.

Anything else withholds the adjusted figure: the price change stands, labelled as the price change alone, with the
reason in reader language. Pure functions only: nothing here reads the network.
"""

import json
import math
import re
from datetime import date

from .evidence import ROOT, timestamp

RECORDS = ROOT / "config/issuer_distributions.json"
SCHEMA = "mb-issuer-distributions/1"
TOLERANCE = 0.0005  # dollars a share, for each compared component and for the total
COMPONENTS = ("income", "return_of_capital", "capital_gain_short", "capital_gain_long")
NAMES = dict(income="income", return_of_capital="return of capital", capital_gain_short="short-term capital gains",
             capital_gain_long="long-term capital gains", capital_gain="capital gains")
HEX64 = re.compile(r"[0-9a-f]{64}")

NO_ISSUER = "no issuer record of this distribution has been checked"
SPLIT = "a share split also takes effect this session"
PROVIDER_ABSENT = "the price provider does not list it as going ex this session"
PROVIDER_UNDATED = "the price provider lists it without its ex-date"
UNUSABLE = "the price provider lists it without a usable dollar amount"
AMBIGUOUS = "two issuer records of it disagree"
# Where the provider states one amount for parts the issuer splits, the two are compared at that coarser level.
TOGETHER = dict(cash="income and return of capital checked together, as the price provider does not split them",
                capital_gain="short-term and long-term capital gains checked together, as the price provider does not "
                             "split them")
# How a print that still holds a gated-out distribution says so in its reason; the equity table reads it back.
WITHHELD_NOTE = "includes a distribution that went ex this session, not removed"


def _amount(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def _day(value):
    try:
        return date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


def _instant(value):
    try:
        timestamp(value)
        return True
    except (TypeError, ValueError, AttributeError):
        return False


def record_problem(record, allow_synthetic=False):
    """Why an issuer record cannot be admitted, or None. Every field is required, so a partial record is refused."""
    parts = record.get("components")
    split = record.get("split")
    source = record.get("source")
    revision = record.get("revision")
    if not (_day(record.get("ex_date")) and _day(record.get("payable_date"))):
        return "its dates are not stated"
    if record.get("currency") != "USD":
        return "its currency is not US dollars"
    if not isinstance(parts, dict) or set(parts) != set(COMPONENTS) or not all(_amount(parts[k]) for k in COMPONENTS):
        return "it does not state every component"
    if not _amount(record.get("total")) or not record["total"] > 0 \
            or abs(sum(parts.values()) - record["total"]) > TOLERANCE:
        return "its components do not add up to its total"
    if split is not None and not (isinstance(split, dict) and all(
            _amount(split.get(k)) and split[k] > 0 for k in ("new", "old"))):
        return "its split is not stated as new and old shares"
    if not (isinstance(revision, int) and not isinstance(revision, bool) and revision >= 1
            and record.get("supersedes") == (None if revision == 1 else revision - 1)):
        return "its revision is not stated"
    if not (isinstance(source, dict) and all(isinstance(source.get(k), str) and source[k].strip()
                                             for k in ("issuer", "document"))
            and _instant(source.get("retrieved_at")) and HEX64.fullmatch(str(source.get("sha256")))):
        return "its source is not stated"
    if not _instant(record.get("admitted_at")):
        return "its admission time is not stated"
    if record.get("synthetic") is not False and not (allow_synthetic and record.get("synthetic") is True):
        return "it is a synthetic stand-in, not an issuer record"
    return None


def load_records(path=None, allow_synthetic=False):
    """The admitted issuer records. A malformed record that still names its fund and ex-date is kept as refused, so
    that fund's distribution stays price-only and says why; an unreadable file gives no records (every distribution
    then stays price-only). Synthetic stand-ins are refused unless a test asks for them."""
    try:
        data = json.loads((path or RECORDS).read_text())
        rows = data["records"] if data.get("schema") == SCHEMA else []
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []
    records = []
    for row in rows if isinstance(rows, list) else []:
        if not (isinstance(row, dict) and isinstance(row.get("symbol"), str) and isinstance(row.get("ex_date"), str)):
            continue
        problem = record_problem(row, allow_synthetic)
        records.append(dict(row, refused=f"the issuer record is not usable: {problem}") if problem else row)
    return records


def issuer_record(records, symbol, day, as_of):
    """`(record, problem)`: the latest revision admitted by `as_of` (a later admission is not known yet)."""
    known = [r for r in records if r.get("symbol") == symbol and r.get("ex_date") == day
             and (as_of is None or not _instant(r.get("admitted_at")) or timestamp(r["admitted_at"]) <= as_of)]
    if not known:
        return None, None
    refused = [r["refused"] for r in known if r.get("refused")]
    if refused:
        return None, refused[0]
    top = max(r["revision"] for r in known)
    latest = [r for r in known if r["revision"] == top]
    if len(latest) > 1:
        return None, AMBIGUOUS
    return latest[0], None


def _paid_on(row):
    return row.get("payable_date") or row.get("process_date")


def provider_parts(rows):
    """`(parts, problem)`: the provider's income and capital gains for one fund and ex-date. Capital gains are split
    into short and long term only when every record splits them. Not US dollars, or any amount unusable: a problem."""
    income, short, long_, whole, split_known = 0.0, 0.0, 0.0, 0.0, True
    for row in rows:
        if (row.get("currency") or "USD") != "USD":
            return None, UNUSABLE
        if row["record_type"] == "cash_dividends":
            if not (_amount(row.get("rate")) and row["rate"] > 0):
                return None, UNUSABLE
            income += row["rate"]
            continue
        legs = {k: row.get(k) for k in ("rate", "short_term_rate", "long_term_rate") if row.get(k) is not None}
        if not legs or not all(_amount(v) for v in legs.values()) or not sum(legs.values()) > 0:
            return None, UNUSABLE
        if "short_term_rate" in legs or "long_term_rate" in legs:
            parts = legs.get("short_term_rate", 0) + legs.get("long_term_rate", 0)
            if "rate" in legs and abs(legs["rate"] - parts) > TOLERANCE:
                return None, UNUSABLE
            short += legs.get("short_term_rate", 0)
            long_ += legs.get("long_term_rate", 0)
            whole += parts
        else:
            split_known = False
            whole += legs["rate"]
    parts = dict(income=income, capital_gain=whole)
    if split_known:
        parts.update(capital_gain_short=short, capital_gain_long=long_)
    return parts, None


def describe(parts, digits=2):
    shown = [f"${parts[k]:.{digits}f} {NAMES[k]}" for k in (*COMPONENTS, "capital_gain") if parts.get(k)
             and not (k == "capital_gain" and ("capital_gain_short" in parts or "capital_gain_long" in parts))]
    return ", ".join(shown) or "nothing"


def _disagreement(got, record):
    """`(problem or None, notes)`. Every component the provider states is compared with the issuer's matching component,
    and the totals are compared too, each within `TOLERANCE`. Where the provider does not split what the issuer does,
    the two are compared at the finest level both state, and `notes` says so (review B4)."""
    issuer = record["components"]
    notes = []
    pairs = [(got["income"], issuer["income"] + issuer["return_of_capital"])]
    if issuer["income"] and issuer["return_of_capital"]:
        notes.append(TOGETHER["cash"])
    if "capital_gain_short" in got:
        pairs += [(got[k], issuer[k]) for k in ("capital_gain_short", "capital_gain_long")]
    else:
        pairs.append((got["capital_gain"], issuer["capital_gain_short"] + issuer["capital_gain_long"]))
        if issuer["capital_gain_short"] and issuer["capital_gain_long"]:
            notes.append(TOGETHER["capital_gain"])
    total = got["income"] + got["capital_gain"]
    pairs.append((total, record["total"]))
    if all(abs(a - b) <= TOLERANCE for a, b in pairs):
        return None, notes

    def said(digits):
        return (f"${total:.{digits}f} ({describe(got, digits)})", f"${record['total']:.{digits}f} "
                                                                  f"({describe(issuer, digits)})")
    provider, stated = said(2)
    if provider == stated:  # the difference is below a cent: show it
        provider, stated = said(4)
    return f"the price provider lists {provider} and the issuer's record {stated}", notes


def verify(rows, day, records, as_of):
    """Gate one session's distributions. `rows` are the provider's validated records (`collect.distribution_rows`).

    Returns `paid` {symbol: dollars a share, verified}, `components` {symbol: the issuer's stated parts}, `compared`
    {symbol: notes naming the parts compared together because the provider does not split them},
    `withheld` {symbol: why its change stays price-only}, `undated` (provider records without an ex-date) and
    `on_file` (symbols the provider lists as going ex `day`, verified or not)."""
    on_day, undated = {}, set()
    for row in rows:
        if not row.get("ex_date"):
            undated.add(row["symbol"])
        elif row["ex_date"] == day:
            on_day.setdefault(row["symbol"], []).append(row)
    named = {r["symbol"] for r in records if r.get("ex_date") == day}
    paid, components, compared, withheld = {}, {}, {}, {}
    for symbol in sorted(set(on_day) | named):
        record, problem = issuer_record(records, symbol, day, as_of)
        if problem or record is None:
            if problem or symbol in on_day:
                withheld[symbol] = problem or NO_ISSUER
            continue
        if record.get("split") is not None:
            withheld[symbol] = SPLIT
            continue
        if symbol not in on_day:
            other = sorted(r["ex_date"] for r in rows if r["symbol"] == symbol and r.get("ex_date")
                           and _paid_on(r) == record["payable_date"])
            withheld[symbol] = (f"the price provider dates it ex {other[0]}" if other
                                else PROVIDER_UNDATED if symbol in undated else PROVIDER_ABSENT)
            continue
        got, problem = provider_parts(on_day[symbol])
        if problem:
            withheld[symbol] = problem
            continue
        filed = sorted({str(_paid_on(r)) for r in on_day[symbol]})
        if filed != [record["payable_date"]]:
            withheld[symbol] = (f"the price provider files it for payment on {' and '.join(filed)}, "
                                f"the issuer on {record['payable_date']}")
            continue
        problem, notes = _disagreement(got, record)
        if problem:
            withheld[symbol] = problem
            continue
        paid[symbol] = record["total"]
        components[symbol] = {k: v for k, v in record["components"].items() if v}
        if notes:
            compared[symbol] = notes
    return dict(paid=paid, components=components, compared=compared, withheld=withheld, undated=undated,
                on_file=sorted(on_day))


def main(argv=None):
    """Offline check of a saved provider answer against the issuer records. Sends nothing.

        python -m market_brief.distribution_gate ANSWER.json --day 2026-12-18 [--records RECORDS.json] [--as-of T]

    Prints, per fund the provider or an issuer record names for that ex-date, whether the distribution would be
    removed or why it would stay in the price change. Exit 0 when every one would be removed (nothing to withhold),
    1 when any would be withheld, 2 when the answer itself is refused (incomplete, multi-page or unreadable)."""
    import argparse
    from pathlib import Path

    from .collect import SourceError, distribution_rows  # local: collect imports this module

    parser = argparse.ArgumentParser(prog="python -m market_brief.distribution_gate")
    parser.add_argument("answer", type=Path)
    parser.add_argument("--day", required=True, help="the ex-date to check, YYYY-MM-DD")
    parser.add_argument("--records", type=Path, help=f"issuer records (default {RECORDS.relative_to(ROOT)})")
    parser.add_argument("--as-of", help="the run time (UTC ISO); records admitted later are not used")
    parser.add_argument("--allow-synthetic", action="store_true", help="admit records marked synthetic (tests only)")
    args = parser.parse_args(argv)
    try:
        rows = distribution_rows(json.loads(args.answer.read_text()))
    except (SourceError, ValueError, OSError) as exc:
        print(f"REFUSED  {exc}: every change would stay price-only")
        return 2
    records = load_records(args.records, args.allow_synthetic)
    verdict = verify(rows, args.day, records, timestamp(args.as_of) if args.as_of else None)
    for symbol, amount in sorted(verdict["paid"].items()):
        notes = "".join(f"; {note}" for note in verdict["compared"].get(symbol, ()))
        print(f"REMOVED  {symbol} ${amount:.4f} ({describe(verdict['components'][symbol], 4)}{notes})")
    for symbol, why in sorted(verdict["withheld"].items()):
        print(f"WITHHELD {symbol}: {why}")
    for symbol in sorted(verdict["undated"]):
        print(f"UNDATED  {symbol}: a provider record has no ex-date")
    print(f"{len(records)} issuer record(s) read; {len(verdict['paid'])} removed, {len(verdict['withheld'])} withheld")
    return 1 if verdict["withheld"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
