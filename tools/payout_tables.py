"""How long each table of payout dates still holds. Offline; it reads the tables and changes nothing.

    python tools/payout_tables.py [--on YYYY-MM-DD] [--days 30] [--lab PATH/ex_dates.json]

One line for each fund or group and table: the last day the table vouches for, and where its next dates come from. `--lab`
adds Market Lab's own table, which is not in this repository. Exit 1 when a table that rests on an issuer's schedule ends
within `--days` days or has ended, 2 when a table cannot be read, else 0. Companies announce one quarter at a time and
Invesco publishes no schedule, so their lines say so and never change the exit code. The daily receipt audit says the end
of `config/ex_dates.json` by itself, from fifteen sessions before (`audit.payout_dates_line`), and sends it by email once a
week; this command sends nothing, and is the only one that reads `config/payouts.json` and the Lab's table.
"""

import argparse
import json
import sys
from datetime import date, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from market_brief import beneath, ex_dates, payout_coverage, payouts  # noqa: E402
from market_brief.evidence import ET  # noqa: E402


def named(symbols):
    """The eleven sector funds as a group only when every one is meant."""
    rest = sorted(set(symbols) - ex_dates.SECTOR_FUNDS if ex_dates.SECTOR_FUNDS <= set(symbols) else set(symbols))
    return ", ".join(rest + (["the eleven sector funds"] if ex_dates.SECTOR_FUNDS <= set(symbols) else []))


def grouped(ends):
    """`{(end, source, scheduled): symbols}` from `{symbol: (end, source, scheduled)}`."""
    found = {}
    for symbol, key in ends.items():
        found.setdefault(key, []).append(symbol)
    return found


def where(source):
    return source.get("url") or source["document"]


def disclosure():
    """`config/ex_dates.json`: the latest end of the periods that name each instrument."""
    table = json.loads(ex_dates.CONFIG.read_text())
    if not ex_dates.load()[0]:
        raise ValueError("a malformed record switches the whole table off")
    ends = {}
    for span in table["covered"]:
        for symbol in span["symbols"]:
            if symbol not in ends or span["through"] > ends[symbol][0]:
                # A period of several issuers' funds names all their documents: the page to look at is not one of them.
                source = table["sources"][span["sources"][-1]] if len(span["symbols"]) == 1 else None
                ends[symbol] = (span["through"], where(source) if source else "the issuers' addresses under `sources`",
                                symbol in payout_coverage.YEAR_AHEAD)
    return ends


def under_the_surface():
    """`config/beneath.json`: the funds with a period; one marked `never` has none to run out."""
    table = json.loads(beneath.CONFIG.read_text())
    return {symbol: (fund["covered"][1], where(table["sources"][fund["source"]]),
                     table["sources"][fund["source"]]["kind"] == "issuer_schedule")
            for symbol, fund in table["payouts"].items() if fund.get("covered")}


def amounts():
    table = json.loads(payouts.CONFIG.read_text())
    return {symbol: (table["calendar"]["through"], "extend with config/ex_dates.json", True) for symbol in table["funds"]}


def lab(path):
    """Market Lab's table: one period for all of it, or, in its second form, one for each fund."""
    table = json.loads(Path(path).read_text())
    if "covers" in table:
        symbols = {symbol for row in table["records"] for symbol in row["symbols"]}
        return {symbol: (table["covers"]["through"], "one period for the whole table", True) for symbol in symbols}
    ends = {}
    for span in table["covered"]:
        for symbol in span["symbols"]:
            if symbol not in ends or span["through"] > ends[symbol][0]:
                ends[symbol] = (span["through"], ", ".join(span["sources"]), span.get("schedule", True))
    return ends


def report(day, notice, lab_path=None):
    """`(exit code, lines)` as of `day`."""
    tables = [("config/ex_dates.json", disclosure), ("config/payouts.json", amounts),
              ("config/beneath.json", under_the_surface)]
    if lab_path:
        tables.append(("Lab ex_dates.json", lambda: lab(lab_path)))
    code, lines = 0, []
    for name, read in tables:
        try:
            ends = read()
            for (end, source, scheduled), symbols in sorted(grouped(ends).items()):
                left = (date.fromisoformat(end) - day).days
                near = left <= notice
                word = "ENDED" if left < 0 else "ENDS SOON" if near else "holds"
                if near and not scheduled:
                    word = "ended, and no yearly schedule exists" if left < 0 else "ends soon, and no yearly schedule exists"
                elif near:
                    code = max(code, 1)
                lines.append(f"{name} / {named(symbols)} / {word}: {end} ({left} days) / next: {source}")
        except Exception as exc:  # noqa: BLE001 - the other tables are still read
            code = 2
            lines.append(f"{name} / NOT READ ({type(exc).__name__}: {exc})")
    return code, lines


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--on", type=date.fromisoformat, default=None, help="as of this day (default: today, New York)")
    parser.add_argument("--days", type=int, default=30)
    parser.add_argument("--lab", default=None)
    args = parser.parse_args(argv)
    code, lines = report(args.on or datetime.now(ET).date(), args.days, args.lab)
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
