"""Prepare the payout records of one ex-date from the issuer's own files (docs/payout-morning.md). Offline.

    python tools/payout_records.py --ex-date 2026-12-21 DISTRIBUTIONS.xlsx FUND-DATA.xlsx [FUND-DATA.xlsx ...] [--write]

The files are State Street's "historical distributions" and "product data" workbooks, saved as `<name>_<UTC time of the
retrieval, YYYYMMDDTHHMMSSZ>.xlsx`. It prints what a reviewer needs and, with `--write`, adds the records to
`config/payouts.json`. It types no number: amounts, dates, net asset values, hashes and times come from the files. It
never edits a record that is there. Exit 0: every listed fund has its amount; 1: some are missing (the rest can be
written, and comparisons stay on price); 2: refused, nothing written.
"""

import argparse
import hashlib
import json
import re
import sys
import zipfile
from datetime import date, datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from xml.etree import ElementTree

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from market_brief import ex_dates, payouts  # noqa: E402
from market_brief.evidence import ET  # noqa: E402

BASE = "https://www.ssga.com/library-content/products/fund-data/etfs/us/"
FUND_COLUMNS = dict(symbol="Ticker", as_of="As of**", nav="NAV")
PAID_COLUMNS = dict(symbol="TICKER", ex_date="EX-DATE", income="DIVIDEND ($)", short="SHORT TERM CAPITAL GAIN ($)",
                    long="LONG TERM CAPITAL GAIN ($)")
ISSUER = "State Street Investment Management (ssga.com)"
AMOUNTS, DATA = "spdr-etf-historical-distributions.xlsx", "spdr-product-data-us-en.xlsx"
X = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


class Refused(Exception):
    pass


def rows(path):
    """The first sheet as lists of `{column letter: text}`."""
    with zipfile.ZipFile(path) as book:
        def text(node):
            return "".join(t.text or "" for t in node.iter(X + "t")).strip()
        shared = [text(item) for item in ElementTree.fromstring(book.read("xl/sharedStrings.xml"))]
        found = []
        for row in ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml")).iter(X + "row"):
            cells = {}
            for cell in row.iter(X + "c"):
                value = cell.find(X + "v")
                raw = text(cell) if value is None else value.text or ""
                cells[re.sub(r"\d", "", cell.get("r"))] = shared[int(raw)] if cell.get("t") == "s" else raw.strip()
            found.append(cells)
    return found


def source(path, kind, name, document):
    stamp = re.search(r"_(\d{8}T\d{6}Z)\.xlsx$", path.name)
    if not stamp:
        raise Refused(f"{path.name}: the name does not end in the time of the retrieval, _YYYYMMDDTHHMMSSZ.xlsx")
    at = datetime.strptime(stamp[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    if at > datetime.now(timezone.utc):
        raise Refused(f"{path.name}: retrieved in the future")
    return dict(kind=kind, issuer=ISSUER, document=document, url=BASE + name, retrieved_at=at.isoformat(),
                sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def columns(path, wanted):
    """The rows under the header that holds every wanted column name; a changed layout is refused, never guessed."""
    table = rows(path)
    for at, header in enumerate(table[:5]):
        letters = {name: [c for c, text in header.items() if text == title] for name, title in wanted.items()}
        if all(len(found) == 1 for found in letters.values()):
            return [{name: row.get(found[0], "") for name, found in letters.items()} for row in table[at + 1:]]
    raise Refused(f"{path.name}: the columns {', '.join(wanted.values())} were not found; the layout has changed")


def paid(path, funds):
    """`{(fund, ex-date): amount}`, every part added up, None for a row that states no part; two rows of one fund and
    date are refused."""
    found = {}
    for row in columns(path, PAID_COLUMNS):
        if row["symbol"] not in funds:
            continue
        month, day, year = row["ex_date"].split("/")
        key = row["symbol"], date(int(year), int(month), int(day)).isoformat()
        if key in found:
            raise Refused(f"{path.name}: two rows for {key[0]} {key[1]}; read them by hand")
        parts = [Decimal(row[part]) for part in ("income", "short", "long") if row[part]]
        found[key] = sum(parts, Decimal(0)) if parts else None
    return found


def written_at(path):
    """When the issuer wrote the workbook: the time on its sheet inside the file. It gives no time zone."""
    with zipfile.ZipFile(path) as book:
        return datetime(*book.getinfo("xl/worksheets/sheet1.xml").date_time)


def shown_unpaid(path, first, ex_date):
    """The time the issuer wrote the file, once it is proved newer than the ex-date; only then does a row that is not
    there mean that nothing was paid. A late retrieval alone proves nothing: the issuer may not have updated the file.
    The file's own time has no zone, so its date must be a later one: then it was written on the ex-date in New York at
    the earliest, wherever its clock stands."""
    if datetime.fromisoformat(first["retrieved_at"]).astimezone(ET).date().isoformat() <= ex_date:
        raise Refused("--nothing-paid needs a file retrieved on a later day, in New York, than the ex-date")
    at = written_at(path)
    if at.date().isoformat() <= ex_date:
        raise Refused(f"--nothing-paid needs a file the issuer wrote on a later date than the ex-date; {path.name} "
                      f"was written {at:%Y-%m-%d %H:%M}. Fetch it again later")
    return at


def values(path, funds):
    """`{fund: (day, net asset value)}`."""
    return {row["symbol"]: (datetime.strptime(row["as_of"], "%b %d %Y").date().isoformat(),
                            Decimal(row["nav"].replace("$", "").replace(",", "")))
            for row in columns(path, FUND_COLUMNS) if row["symbol"] in funds}


def prepare(table, listed, ex_date, amounts_file, data_files, nothing_paid=False):
    """`(sources, records, lines to review, funds without an amount)`; nothing is written."""
    funds = set(table["funds"])
    listed = funds & set(listed)
    if not listed or not table["calendar"]["from"] <= ex_date <= table["calendar"]["through"]:
        raise Refused(f"{ex_date}: no fund of the table is listed in config/ex_dates.json, or it is outside `calendar`")
    first = source(amounts_file, payouts.PER_SHARE, AMOUNTS, "SPDR ETF historical distributions workbook")
    found = paid(amounts_file, funds)
    data = []
    for path in data_files:
        entry = source(path, payouts.FUND_DATA, DATA, "SPDR ETF product data workbook")
        data.append((entry, values(path, funds)))
    held = {(row["symbol"], row["ex_date"]): row for row in table["records"]}
    sources, records, lines, missing = {}, [], [], []
    for symbol in sorted(funds & (listed | {fund for fund, day in found if day == ex_date})):
        amount, row = found.get((symbol, ex_date)), (symbol, ex_date) in found
        zero = "  LOOK: zero, stated in the issuer's row" if amount == 0 else ""
        if not row and nothing_paid:
            at = shown_unpaid(amounts_file, first, ex_date)
            if not any(fund == symbol for fund, _ in found):
                raise Refused(f"{amounts_file.name}: no row at all for {symbol}; its absence on one date shows nothing")
            amount = Decimal(0)
            zero = f"  LOOK: zero, because the issuer's file written {at:%Y-%m-%d %H:%M} has no row for this date"
        before = [(day, nav, entry) for entry, book in data for fund, (day, nav) in book.items()
                  if fund == symbol and 0 < (date.fromisoformat(ex_date) - date.fromisoformat(day)).days <= 14]
        if amount is None or not before:
            missing.append(symbol)
            lines.append(f"{symbol:5} MISSING: " + (
                "no net asset value from the two weeks before the ex-date" if amount is not None else
                "a row for this date without an amount" if row else "no row for this date in the issuer's file"))
            continue
        day, nav, entry = max(before, key=lambda item: item[0])
        earlier = max((d for (fund, d), paid_then in found.items()
                       if fund == symbol and d < ex_date and paid_then is not None), default=None)
        last = found.get((symbol, earlier))
        note = "" if last is None else f"  before: {last} on {earlier}" + (
            "  LOOK: under half or over twice the one before" if amount and not last / 2 <= amount <= last * 2 else "")
        note += zero + ("" if symbol in listed else "  LOOK: not listed in config/ex_dates.json for this date")
        old = held.get((symbol, ex_date))
        if old and Decimal(old["amount"]) == amount:
            lines.append(f"{symbol:5} already held, same amount{zero}")
            continue
        note += f"  LOOK: corrects {old['amount']}" if old else ""
        lines.append(f"{symbol:5} {amount:.6f}  {100 * amount / nav:.2f}% of the issuer's value of {day}{note}")
        names = {id(item): f"ssga-{name}-{re.sub('[-:]', '', item['retrieved_at'][:19])}"
                 for name, item in (("distributions", first), ("fund-data", entry))}
        sources |= {names[id(first)]: first, names[id(entry)]: entry}
        records.append(dict(symbol=symbol, ex_date=ex_date, amount=f"{amount:.6f}",
                            known_at=max(first["retrieved_at"], entry["retrieved_at"]), source=names[id(first)],
                            nav=dict(dollars=str(nav.quantize(Decimal(1), ROUND_HALF_UP)), date=day,
                                     source=names[id(entry)])))
    return sources, records, lines, missing


def written(table):
    """The file's own layout: one record a line."""
    head = json.dumps({key: value for key, value in table.items() if key != "records"}, indent=1, ensure_ascii=False)
    return head[:-2] + ',\n "records": [\n' + ",\n".join(
        "  " + json.dumps(row) for row in table["records"]) + "\n ]\n}\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--ex-date", required=True)
    parser.add_argument("distributions", type=Path)
    parser.add_argument("fund_data", type=Path, nargs="+")
    parser.add_argument("--nothing-paid", action="store_true",
                        help="a listed fund without a row paid nothing; needs a file retrieved, and written by the "
                             "issuer, on a later date than the ex-date")
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    try:
        if payouts.load() is None:
            raise Refused("config/payouts.json is not valid as it stands")
        text = payouts.CONFIG.read_text()
        table = json.loads(text)
        day = date.fromisoformat(args.ex_date).isoformat()
        listed = {s for row in ex_dates.load()[0] if row["ex_date"] == day for s in row["symbols"]}
        sources, records, lines, missing = prepare(table, listed, day, args.distributions, args.fund_data,
                                                   args.nothing_paid)
        print(f"Ex-date {day}: {len(records)} to add, {len(missing)} missing")
        print("\n".join(lines))
        if records:
            print("known_at " + ", ".join(sorted({row["known_at"] for row in records})))
        if args.write and records:
            table["sources"] |= sources
            table["records"] += records
            payouts.CONFIG.write_text(written(table))
            if payouts.load() is None:
                payouts.CONFIG.write_text(text)
                raise Refused("the table would not be valid; the file was put back")
            print(f"written: {payouts.CONFIG.name}, not committed")
    except (Refused, OSError, ValueError, KeyError, ArithmeticError, zipfile.BadZipFile,
            ElementTree.ParseError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
