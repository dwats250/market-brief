"""DB-01 component-completeness gate (MI-FOUNDATION-02, R1): a distribution is removed from a fund's move only when
the price provider's record and an admitted issuer record agree on it, component by component.

The provider's answer alone is never enough. On 2026-12-15 it held only the capital-gains part of the EWY ($10.10 of
$16.08) and EWT ($5.78 of $7.45) distributions, in an answer with no further page, so a total taken from it would have
been removed as if it were the whole payment. Here a distribution is removed only when, for that fund and ex-date:

- an issuer record admitted before the run (`config/issuer_distributions.json`, schema `SCHEMA`) states, from the
  issuer's own per-share record, the ex-date, the payment date, the currency, an explicit split state, every component
  (income, return of capital, short- and long-term capital gains, zeros included) and the total, with the hash of the
  retained original bytes, its retrieval and admission times (retrieved, then admitted, then the run) and its place in
  a revision chain (a correction is a new revision, never an edit);
- the provider lists a distribution going ex that day, with usable dollar amounts, whose payment date and (when stated)
  processing date each equal the issuer's payment date, in an answer that never lists one record id two ways;
- every component the provider states agrees with the issuer's matching component within `TOLERANCE`, and so do the
  totals. The provider files one cash amount (so income and return of capital are compared as their sum) and may file
  capital gains unsplit (then compared as one sum, and the basis says so: `TOGETHER`). An amount the provider puts on a
  component the issuer states as zero is a conflict, and capital gains filed both split and unsplit are not reconciled;
- no share split takes effect that day.

Anything else withholds the adjusted figure: the price change stands, labelled as the price change alone, with the
reason in reader language. Every fund the gate looks at gets a versioned decision record (`CHECK_SCHEMA`) naming the
issuer record's revision and hash, the provider's records and every comparison made. A removed distribution travels as
structure (`adjustment`): the reader's prose is generated from it, never read back. Pure functions only: nothing here
reads the network.
"""

import json
import math
import re
from datetime import date

from .evidence import ROOT, timestamp

RECORDS = ROOT / "config/issuer_distributions.json"
SCHEMA = "mb-issuer-distributions/2"  # /2 (R1): explicit split state, source kind, chronology, revision chain
CHECK_SCHEMA = "mb-distribution-check/1"  # the gate's decision record for one fund and ex-date
SOURCE_KIND = "issuer_per_share"  # the record's figures and ex-date are read from the issuer's own per-share record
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
UNPAID = "the price provider does not state its payment date"
MIXED = ("the price provider states capital gains both split into short and long term and unsplit, which cannot be "
         "matched to the issuer's parts")
AMBIGUOUS = "two issuer records of it disagree"
# Where the provider states one amount for parts the issuer splits, the two are compared at that coarser level.
TOGETHER = dict(cash="income and return of capital checked together, as the price provider does not split them",
                capital_gain="short-term and long-term capital gains checked together, as the price provider does not "
                             "split them")
# How a print that still holds a gated-out distribution says so in its reason; the equity table reads it back.
WITHHELD_NOTE = "includes a distribution that went ex this session, not removed"
# The row's `adjustment` when a verified distribution was removed. The prior close is a split-adjusted daily bar, so a
# price-only print carries no `adjustment` field: split only.
ADJUSTED = "split_dividend"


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
    if "split" not in record:  # an omitted split is not a statement that there is none
        return "its split state is not stated"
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
    if source.get("kind") != SOURCE_KIND:
        return "its ex-date and amounts are not stated as taken from the issuer's own per-share record"
    if not _instant(record.get("admitted_at")):
        return "its admission time is not stated"
    if timestamp(source["retrieved_at"]) > timestamp(record["admitted_at"]):
        return "its source was retrieved after its admission"
    if record.get("synthetic") is not False and not (allow_synthetic and record.get("synthetic") is True):
        return "it is a synthetic stand-in, not an issuer record"
    return None


def _chain_problem(row, rows):
    """A correction must follow the revision it corrects, on file and admitted earlier (never an edit in place)."""
    if row["revision"] == 1:
        return None
    before = [r for r in rows if r is not row and r.get("symbol") == row["symbol"]
              and r.get("ex_date") == row["ex_date"] and r.get("revision") == row["revision"] - 1]
    if not before:
        return f"revision {row['revision'] - 1} of it is not on file"
    if any(not _instant(r.get("admitted_at")) or timestamp(r["admitted_at"]) >= timestamp(row["admitted_at"])
           for r in before):
        return f"it was admitted before revision {row['revision'] - 1}, which it corrects"
    return None


def load_records(path=None, allow_synthetic=False):
    """The admitted issuer records. A malformed record that still names its fund and ex-date is kept as refused, so
    that fund's distribution stays price-only and says why; an unreadable file, or one on another schema, gives no
    records (every distribution then stays price-only). Synthetic stand-ins are refused unless a test asks for them."""
    try:
        data = json.loads((path or RECORDS).read_text())
        rows = data["records"] if data.get("schema") == SCHEMA else []
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return []
    named = [row for row in (rows if isinstance(rows, list) else [])
             if isinstance(row, dict) and isinstance(row.get("symbol"), str) and isinstance(row.get("ex_date"), str)]
    records = []
    for row in named:
        problem = record_problem(row, allow_synthetic) or _chain_problem(row, named)
        records.append(dict(row, refused=f"the issuer record is not usable: {problem}") if problem else row)
    return records


def issuer_record(records, symbol, day, as_of):
    """`(record, problem)`: the latest revision admitted by `as_of` (a later admission is not known yet)."""
    known = [r for r in records if r.get("symbol") == symbol and r.get("ex_date") == day
             and (as_of is None or (_instant(r.get("admitted_at")) and timestamp(r["admitted_at"]) <= as_of))]
    if not known:
        return None, None
    refused = [r["refused"] for r in known if r.get("refused")]
    if refused:
        return None, refused[0]
    top = max(r["revision"] for r in known)
    latest = []
    for r in known:  # an identical repeat is one record; two different ones at one revision are ambiguous
        if r["revision"] == top and r not in latest:
            latest.append(r)
    if len(latest) > 1:
        return None, AMBIGUOUS
    return latest[0], None


def provider_parts(rows):
    """`(parts, problem)`: the provider's income and capital gains for one fund and ex-date. Capital gains are split
    into short and long term when any record splits them; records that split them beside records that do not are
    kept apart (`capital_gain_unsplit`), never summed into a match. Not US dollars, or an unusable amount: a problem."""
    income, short, long_, unsplit, split_rows, unsplit_rows = 0.0, 0.0, 0.0, 0.0, 0, 0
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
            split_rows += 1
        else:
            unsplit += legs["rate"]
            unsplit_rows += 1
    parts = dict(income=income, capital_gain=short + long_ + unsplit)
    if split_rows:
        parts.update(capital_gain_short=short, capital_gain_long=long_)
        if unsplit_rows:
            parts["capital_gain_unsplit"] = unsplit
    return parts, None


def describe(parts, digits=2):
    shown = [f"${parts[k]:.{digits}f} {NAMES[k]}" for k in (*COMPONENTS, "capital_gain") if parts.get(k)
             and not (k == "capital_gain" and ("capital_gain_short" in parts or "capital_gain_long" in parts))]
    return ", ".join(shown) or "nothing"


def _comparisons(got, record):
    """Every comparison the gate makes, finest level first, as decision-record entries. The provider's one cash amount
    is compared with income plus return of capital; capital gains per term where the provider splits them, otherwise as
    one sum; then the totals."""
    issuer = record["components"]
    cash = ["income", "return_of_capital"]
    rows = [dict(part="income", parts=cash, level="together",
                 provider=got["income"], issuer=issuer["income"] + issuer["return_of_capital"])]
    if "capital_gain_short" in got:
        rows += [dict(part=k, parts=[k], level="component", provider=got[k], issuer=issuer[k])
                 for k in ("capital_gain_short", "capital_gain_long")]
    else:
        gains = ["capital_gain_short", "capital_gain_long"]
        rows.append(dict(part="capital_gain", parts=gains, level="together", provider=got["capital_gain"],
                         issuer=issuer["capital_gain_short"] + issuer["capital_gain_long"]))
    rows.append(dict(part="total", parts=list(COMPONENTS), level="total", provider=got["income"] + got["capital_gain"],
                     issuer=record["total"]))
    for row in rows:
        row["agrees"] = abs(row["provider"] - row["issuer"]) <= TOLERANCE
    return rows


def _disagreement(got, record, compared):
    """`(problem or None, notes)`. An amount on a component the issuer states as zero is a conflict; capital gains
    filed both split and unsplit are not reconciled; otherwise every comparison must agree within `TOLERANCE`. Where
    the provider does not split what the issuer does, `notes` says the two were compared together (review B4)."""
    issuer = record["components"]
    for row in compared:
        if row["level"] != "total" and row["provider"] > TOLERANCE and not any(issuer[k] for k in row["parts"]):
            return (f"the price provider assigns ${row['provider']:.4f} to {NAMES[row['part']]}, which the issuer's "
                    "record states as zero"), []
    if "capital_gain_unsplit" in got:
        return MIXED, []
    notes = [TOGETHER["cash"]] if issuer["income"] and issuer["return_of_capital"] else []
    if "capital_gain_short" not in got and issuer["capital_gain_short"] and issuer["capital_gain_long"]:
        notes.append(TOGETHER["capital_gain"])
    if all(row["agrees"] for row in compared):
        return None, notes
    total = got["income"] + got["capital_gain"]

    def said(digits):
        return (f"${total:.{digits}f} ({describe(got, digits)})", f"${record['total']:.{digits}f} "
                                                                  f"({describe(issuer, digits)})")
    provider, stated = said(2)
    if provider == stated:  # the difference is below a cent: show it
        provider, stated = said(4)
    return f"the price provider lists {provider} and the issuer's record {stated}", notes


def _issuer_ref(record):
    return dict(schema=SCHEMA, symbol=record["symbol"], ex_date=record["ex_date"], revision=record["revision"],
                sha256=record["source"]["sha256"], admitted_at=record["admitted_at"])


def _check(symbol, day, as_of, record=None, rows=(), compared=(), reason=None, notes=()):
    """The versioned decision record for one fund and ex-date: what was used, what was compared, and the outcome."""
    return dict(schema=CHECK_SCHEMA, symbol=symbol, ex_date=day, as_of=as_of.isoformat() if as_of else None,
                decision="withheld" if reason else "removed", reason=reason,
                issuer=_issuer_ref(record) if record else None,
                provider=dict(ids=sorted(str(r.get("id")) for r in rows),
                              payable_dates=sorted({str(r.get("payable_date")) for r in rows}),
                              process_dates=sorted({str(r.get("process_date")) for r in rows})) if rows else None,
                compared=list(compared), compared_together=list(notes), tolerance=TOLERANCE)


def adjustment(check, record):
    """The structure a removed distribution travels as (`baseline.distribution` in the session contract): the amount,
    the issuer's four components (zeros kept), whether the gate verified it, and the gate's decision record. A
    withheld distribution removes nothing and is not verified."""
    removed = check["decision"] == "removed" and record is not None
    return dict(removed=record["total"] if removed else 0.0,
                components=dict(record["components"]) if removed else None, verified=removed, record=check)


def adjustment_label(distribution):
    """`split_dividend` only for a verified, removed distribution; otherwise None (the price-only, split-adjusted
    basis). The one rule every writer and reader of the label uses, so an adjusted row is never labelled split only."""
    ok = isinstance(distribution, dict) and distribution.get("verified") is True \
        and _amount(distribution.get("removed")) and distribution["removed"] > 0
    return ADJUSTED if ok else None


def baseline_text(price_only, distribution):
    """The reader's words for an adjusted print's baseline, generated from its structure (never parsed back)."""
    text = f"{price_only} less a ${distribution['removed']:.4f} cash distribution"
    parts = {k: v for k, v in (distribution.get("components") or {}).items() if v}
    if parts:
        together = "".join(f"; {note}" for note in distribution["record"].get("compared_together") or ())
        text += f" ({describe(parts, 4)}, as the issuer states{together})"
    return text


def verify(rows, day, records, as_of):
    """Gate one session's distributions. `rows` are the provider's validated records (`collect.distribution_rows`).

    Returns `paid` {symbol: dollars a share, verified}, `components` {symbol: the issuer's stated nonzero parts},
    `compared` {symbol: notes naming the parts compared together because the provider does not split them},
    `withheld` {symbol: why its change stays price-only}, `checks` {symbol: the versioned decision record},
    `adjustments` {symbol: the structure each checked fund's row carries, `adjustment()`; nothing removed when
    withheld}, `undated` (provider records without an ex-date) and `on_file` (symbols the provider lists as going ex
    `day`, verified or not)."""
    on_day, undated = {}, set()
    for row in rows:
        if not row.get("ex_date"):
            undated.add(row["symbol"])
        elif row["ex_date"] == day:
            on_day.setdefault(row["symbol"], []).append(row)
    named = {r["symbol"] for r in records if r.get("ex_date") == day}
    paid, components, compared, withheld, checks, adjustments = {}, {}, {}, {}, {}, {}
    for symbol in sorted(set(on_day) | named):
        record, problem = issuer_record(records, symbol, day, as_of)
        mine = on_day.get(symbol, [])

        def withhold(why, comparisons=(), record=record, mine=mine, symbol=symbol):
            withheld[symbol] = why
            checks[symbol] = _check(symbol, day, as_of, record, mine, comparisons, why)
            adjustments[symbol] = adjustment(checks[symbol], record)
        if problem or record is None:
            if problem or symbol in on_day:
                withhold(problem or NO_ISSUER)
            continue
        if record.get("split") is not None:
            withhold(SPLIT)
            continue
        if symbol not in on_day:
            other = sorted(r["ex_date"] for r in rows if r["symbol"] == symbol and r.get("ex_date")
                           and r.get("payable_date") == record["payable_date"])
            withhold(f"the price provider dates it ex {other[0]}" if other
                     else PROVIDER_UNDATED if symbol in undated else PROVIDER_ABSENT)
            continue
        got, problem = provider_parts(mine)
        if problem:
            withhold(problem)
            continue
        # The payment date and the processing date are two fields: each is matched on its own, and a processing date
        # never stands in for a payment date the provider does not state.
        payable = sorted({r.get("payable_date") or "" for r in mine})
        if payable == [""] or "" in payable:
            withhold(UNPAID)
            continue
        if payable != [record["payable_date"]]:
            withhold(f"the price provider files it for payment on {' and '.join(payable)}, "
                     f"the issuer on {record['payable_date']}")
            continue
        processed = sorted({r["process_date"] for r in mine if r.get("process_date")})
        if processed and processed != [record["payable_date"]]:
            withhold(f"the price provider processes it on {' and '.join(processed)}, the issuer pays on "
                     f"{record['payable_date']}")
            continue
        comparisons = _comparisons(got, record)
        problem, notes = _disagreement(got, record, comparisons)
        if problem:
            withhold(problem, comparisons)
            continue
        paid[symbol] = record["total"]
        components[symbol] = {k: v for k, v in record["components"].items() if v}
        if notes:
            compared[symbol] = notes
        checks[symbol] = _check(symbol, day, as_of, record, mine, comparisons, None, notes)
        adjustments[symbol] = adjustment(checks[symbol], record)
    return dict(paid=paid, components=components, compared=compared, withheld=withheld, undated=undated,
                on_file=sorted(on_day), checks=checks, adjustments=adjustments)


def main(argv=None):
    """Offline check of a saved provider answer against issuer records, including a candidate record file before it is
    admitted. Sends nothing.

        python -m market_brief.distribution_gate ANSWER.json --day 2026-12-18 [--records CANDIDATE.json]
            [--as-of T] [--original RETAINED_FILE ...]

    Prints, per record, whether it meets the admission requirements and (with `--original`, the privately retained
    original bytes) whether its `sha256` is one of theirs; then, per fund the provider or a record names for that
    ex-date, whether the distribution would be removed or why it would stay in the price change. Exit 0 when every
    record is admissible and every distribution would be removed, 1 when any would be withheld, 2 when the answer
    itself is refused (incomplete, multi-page, conflicting or unreadable), 3 when a record is not admissible or no
    retained original matches its hash. Whether the document supports the figures stays a human check."""
    import argparse
    import hashlib
    from pathlib import Path

    from .collect import SourceError, distribution_rows  # local: collect imports this module

    parser = argparse.ArgumentParser(prog="python -m market_brief.distribution_gate")
    parser.add_argument("answer", type=Path)
    parser.add_argument("--day", required=True, help="the ex-date to check, YYYY-MM-DD")
    parser.add_argument("--records", type=Path, help=f"issuer records (default {RECORDS.relative_to(ROOT)})")
    parser.add_argument("--as-of", help="the run time (UTC ISO); records admitted later are not used")
    parser.add_argument("--original", type=Path, action="append", default=[],
                        help="a retained original issuer document; repeat for each (read locally, never copied)")
    parser.add_argument("--allow-synthetic", action="store_true", help="admit records marked synthetic (tests only)")
    args = parser.parse_args(argv)
    records = load_records(args.records, args.allow_synthetic)
    held = {hashlib.sha256(path.read_bytes()).hexdigest(): path.name for path in args.original}
    unfit = 0
    for row in records:
        name = f"{row['symbol']} {row['ex_date']} revision {row.get('revision')}"
        if row.get("refused"):
            unfit += 1
            print(f"NOT ADMISSIBLE {name}: {row['refused'].removeprefix('the issuer record is not usable: ')}")
            continue
        print(f"ADMISSIBLE {name}")
        if args.original:
            match = held.get(row["source"]["sha256"])
            unfit += match is None
            print(f"BYTES {name}: " + (f"sha256 matches {match}" if match else "no retained original has its sha256"))
        else:
            print(f"BYTES {name}: not checked (no --original given)")
    try:
        rows = distribution_rows(json.loads(args.answer.read_text()))
    except (SourceError, ValueError, OSError) as exc:
        print(f"REFUSED  {exc}: every change would stay price-only")
        return 2
    verdict = verify(rows, args.day, records, timestamp(args.as_of) if args.as_of else None)
    for symbol, amount in sorted(verdict["paid"].items()):
        notes = "".join(f"; {note}" for note in verdict["compared"].get(symbol, ()))
        print(f"REMOVED  {symbol} ${amount:.4f} ({describe(verdict['components'][symbol], 4)}{notes})")
    for symbol, why in sorted(verdict["withheld"].items()):
        print(f"WITHHELD {symbol}: {why}")
    for symbol in sorted(verdict["undated"]):
        print(f"UNDATED  {symbol}: a provider record has no ex-date")
    print(f"{len(records)} issuer record(s) read, {unfit} not admissible; {len(verdict['paid'])} removed, "
          f"{len(verdict['withheld'])} withheld")
    return 3 if unfit else 1 if verdict["withheld"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
