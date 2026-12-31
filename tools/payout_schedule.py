"""Enter one calendar year of payout dates from an issuer's own schedule (docs/payout-schedule.md). Offline.

    python tools/payout_schedule.py --issuer ssga --year 2027 --typed typed.txt schedule_<retrieved>.pdf [--write]

Two readings must agree: this tool's of the PDF, and the one a person typed from the page (`SYMBOL ... YYYY-MM-DD
scheduled|possible`, one date a line). The PDF is saved as `<name>_<UTC time of the retrieval, YYYYMMDDTHHMMSSZ>.pdf`.
A year is entered whole or not at all: SPY and the eleven sector funds from State Street, GDX from VanEck. With
`--write` it adds the records, the source and the covered period to `config/ex_dates.json`, the same dates to
`config/beneath.json` and, for State Street, the end of the calendar in `config/payouts.json`. It edits no record.
Exit 0: complete; 2: refused, and every file is as it was.
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import exchange_calendars as xcals

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

from payout_records import written  # noqa: E402

from market_brief import beneath, ex_dates, payout_coverage, payouts  # noqa: E402

SECTORS = tuple(sorted(ex_dates.SECTOR_FUNDS))
MONTHS = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November",
          "December")
QUARTERLY = ("March", "June", "September", "December")
EXCISE = "Potential Excise Distribution"
ISSUERS = {
    "ssga": dict(funds=("SPY", *SECTORS), issuer="State Street Investment Management (ssga.com)",
                 document="SPDR Dividend Distribution Schedule, calendar year {}",
                 url="https://www.ssga.com/library-content/products/fund-data/etfs/us/distribution/"
                     "SPDR_Dividend_Distribution_Schedule.pdf"),
    "vaneck": dict(funds=("GDX",), issuer="VanEck (vaneck.com)",
                   document="VanEck ETFs {} Distribution Schedule, annual distributions",
                   url="https://www.vaneck.com/us/en/vaneck-etfs-distributions-schedule-{}.pdf"),
}
DAY = r"(\d{1,2}/\d{1,2}/\d{4})"
HEADER = re.compile(r"^\s*Ex Date\s+Record Date\s+Payable Date\b")
ROW = re.compile(rf"^\s*({'|'.join((*MONTHS, EXCISE))})\s+{DAY}\s+{DAY}\s+{DAY}\b")
MARKED = re.compile(rf"^\s*{DAY}(\S?)\s+{DAY}\2\s+{DAY}\2\s+{DAY}\2(?:\s|$)")
TYPED = re.compile(r"((?:[A-Z]{1,5} )+)(\d{4}-\d{2}-\d{2}) (scheduled|possible)")


class Refused(Exception):
    pass


def text_of(path):
    return subprocess.run(["pdftotext", "-layout", str(path), "-"], check=True, capture_output=True, text=True,
                          timeout=60).stdout


def day_of(text):
    month, day, year = map(int, text.split("/"))
    return date(year, month, day)


def ssga(text, year):
    """`{(fund, ISO date): status}` for SPY and the sector funds from State Street's schedule."""
    years = set(re.findall(r"Calendar Year (\d{4})", text))
    if years != {str(year)}:
        raise Refused(f"the document is for calendar year {', '.join(sorted(years)) or 'unknown'}, not {year}")
    blocks = []
    for line in text.splitlines():
        if HEADER.match(line):
            blocks.append(([], []))
        elif "Dividend Distribution Schedule" in line:
            blocks.append(([], []))  # the top of a page: names that follow belong to no block yet
        if blocks:
            if row := ROW.match(line):
                blocks[-1][0].append(row.groups())
            blocks[-1][1].extend(re.findall(r"\(([A-Z]{2,5})\)", line))
    found = {}
    for fund in ISSUERS["ssga"]["funds"]:
        mine = [rows for rows, names in blocks for name in names if name == fund]
        if len(mine) != 1:
            raise Refused(f"{fund} stands in {len(mine)} blocks of the schedule, not one")
        if [name for name, *_ in mine[0]] != [*QUARTERLY, EXCISE]:
            raise Refused(f"{fund}: its block does not list exactly {', '.join(QUARTERLY)} and one {EXCISE}")
        for name, ex, record, _ in mine[0]:
            day = day_of(ex)
            if record != ex:
                raise Refused(f"{fund}: {name}'s ex-date {ex} and record date {record} differ")
            if name != EXCISE and MONTHS[day.month - 1] != name:
                raise Refused(f"{fund}: {ex} stands in the row of {name}")
            found[fund, day.isoformat()] = "possible" if name == EXCISE else "scheduled"
        if len([key for key in found if key[0] == fund]) != 5:
            raise Refused(f"{fund}: the schedule gives one day twice")
    return found


def vaneck(text, year):
    """The same for GDX: the annual funds' dates and, by its footnotes, which of them are its."""
    if not re.match(rf"\s*{year} Distribution Schedule\b", text):
        raise Refused(f"the document is not headed {year} Distribution Schedule")
    flat = " ".join(re.sub(r"[\x00-\x1f]", " ", text).split())  # the 2027 file has a control character in a footnote
    if len(re.findall(r"\bGDX\b", text)) != 1:
        raise Refused("GDX does not stand in the document once")
    names = text[:text.index("GDX")]
    if names.rfind("Annual Distributions") <= names.rfind("Quarterly Distributions"):
        raise Refused("GDX no longer stands under the annual distributions")
    block = re.search(r"^ *Annual Distribution Dates.*?"
                      r"(?=^ *\S+(?: and \S+)? (?:Quarterly|Monthly) Distribution Dates|\Z)", text, re.S | re.M)
    rows = [row.groups() for row in map(MARKED.match, block[0].splitlines()) if row] if block else []
    found = {}
    for _, mark, ex, record, _ in rows:
        note = re.search(rf"{re.escape(mark)} ((?:Excludes|Applicable for) [^.]*\.)", flat) if mark else None
        if not note:
            raise Refused(f"the annual date {ex} has no footnote this reader knows")
        if note[1].startswith("Excludes") and "GDX" not in note[1]:
            status = "scheduled"
        elif "potential income distribution" in note[1] and "all other Annual" in note[1]:
            status = "possible"
        elif "all other" not in note[1]:
            continue  # named funds only, GDX not among them
        else:
            raise Refused(f"the footnote of {ex} is not one this reader knows: {note[1]}")
        if record != ex:
            raise Refused(f"GDX: the ex-date {ex} and the record date {record} differ")
        found["GDX", day_of(ex).isoformat()] = status
    if sorted(found.values()) != ["possible", "scheduled"]:
        raise Refused("GDX does not have one scheduled and one possible date")
    return found


def typed_dates(text):
    """The person's reading. A line that is not one is refused, never skipped."""
    found = {}
    for number, line in enumerate(text.splitlines(), 1):
        if not (line := " ".join(line.split())):
            continue
        match = TYPED.fullmatch(line)
        if not match:
            raise Refused(f"typed line {number} is not `SYMBOL ... YYYY-MM-DD scheduled|possible`")
        for fund in match[1].split():
            if (fund, match[2]) in found:
                raise Refused(f"typed line {number} repeats {fund} {match[2]}")
            found[fund, match[2]] = match[3]
    return found


def checked(found, typed, funds, year):
    """Refuse unless both readings are the same and every date can be what it is said to be."""
    if found != typed:
        lines = [f"{fund} {day}: {found.get((fund, day), 'not')} in the document, {typed.get((fund, day), 'not')} typed"
                 for fund, day in sorted(set(found) ^ set(typed) | {k for k in set(found) & set(typed)
                                                                    if found[k] != typed[k]})]
        raise Refused("the two readings differ:\n  " + "\n  ".join(lines))
    if {fund for fund, _ in found} != set(funds):
        raise Refused("not every fund of this issuer has dates")
    market = xcals.get_calendar("XNYS", start=f"{year - 1}-01-02", end=f"{year + 1}-01-31")
    sessions = {day.date().isoformat() for day in market.sessions_in_range(f"{year}-01-01", f"{year}-12-31")}
    for fund, day in sorted(found):
        if day not in sessions:
            raise Refused(f"{fund} {day} is not a trading day of {year}")
    regular = {fund: sorted(day for name, day in found if name == fund and found[name, day] == "scheduled")
               for fund in funds}
    if "SPY" in regular:
        for month, day in zip((3, 6, 9, 12), regular["SPY"]):
            first = date(year, month, 1)
            friday = first + timedelta(days=(4 - first.weekday()) % 7 + 14)
            due = market.date_to_session(friday.isoformat(), "previous").date()
            if day != due.isoformat():
                raise Refused(f"SPY {day}: its prospectus gives {due} (the third Friday or the business day before)")
            after = market.next_session(day).date().isoformat()
            for fund in SECTORS:
                sector = [other for other in regular[fund] if other[:7] == day[:7]]
                if sector != [after]:
                    raise Refused(f"{fund} {', '.join(sector) or 'no date'}: the sector funds have followed SPY by one "
                                  f"session, so {after} was expected; settle it with the issuer before entering it")


def retrieved(path):
    stamp = re.search(r"_(\d{8}T\d{6}Z)\.pdf$", path.name)
    if not stamp:
        raise Refused(f"{path.name}: the name does not end in the time of the retrieval, _YYYYMMDDTHHMMSSZ.pdf")
    at = datetime.strptime(stamp[1], "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    if at > datetime.now(timezone.utc):
        raise Refused(f"{path.name}: retrieved in the future")
    return at


def one_line(value):
    return json.dumps(value, ensure_ascii=False)


def entered(old, issuer, year, found, source, added):
    """`config/ex_dates.json` as text with the year added: lines are added and none is changed."""
    table, name = json.loads(old), f"{issuer}-schedule-{year}"
    funds = ISSUERS[issuer]["funds"]
    if name in table["sources"]:
        raise Refused(f"{name} is already entered; a correction is a record of its own, by hand")
    held = [f"{fund} {row['ex_date']}" for row in table["records"] for fund in row["symbols"]
            if fund in funds and row["ex_date"].startswith(str(year))]
    if held:
        raise Refused(f"dates of {year} are already held: {', '.join(held)}")
    # The period starts where the unbroken one before it does, so that a comparison across the new year is covered.
    last = f"{year - 1}-12-31"
    spans = [span for span in table["covered"] if set(funds) <= set(span["symbols"]) and span["through"] >= last]
    start = min((span["from"] for span in spans), default=f"{year}-01-01")
    period = dict(symbols=list(funds), **{"from": start}, through=f"{year}-12-31", sources=sorted(
        {name, *(s for span in spans for s in span["sources"])}), admitted_at=added)
    records = []
    for day, status in sorted({(day, status) for (_, day), status in found.items()}):
        records.append(dict(symbols=[fund for fund in funds if found.get((fund, day)) == status], ex_date=day,
                            status=status, source=name, admitted_at=added))
    new = old
    for before, item in (
            ('\n  ],\n  "sources"', "    " + one_line(period)),
            ('\n  },\n  "records"', f"    {json.dumps(name)}: {one_line(source)}"),
            ("\n  ]\n}", ",\n".join("    " + one_line(row) for row in records))):
        if new.count(before) != 1:
            raise Refused("config/ex_dates.json is not laid out as this tool expects")
        new = new.replace(before, ",\n" + item + before)
    want = dict(table, covered=[*table["covered"], period], sources=table["sources"] | {name: source},
                records=[*table["records"], *records])
    if json.loads(new) != want:
        raise Refused("the new text does not hold what was meant")
    return new


def write(issuer, year, found, source, added):
    """Every file or none."""
    funds, paths = ISSUERS[issuer]["funds"], [ex_dates.CONFIG, beneath.CONFIG, payouts.CONFIG]
    before = {path: path.read_text() for path in paths}
    after = {ex_dates.CONFIG: entered(before[ex_dates.CONFIG], issuer, year, found, source, added)}
    table, name = json.loads(before[beneath.CONFIG]), f"{issuer}-schedule-{year}"
    table["sources"][name] = dict(kind="issuer_schedule",
                                  document=f"{source['document']} (the record in config/ex_dates.json)")
    for fund in set(funds) & set(table["payouts"]):
        entry = table["payouts"][fund]
        if entry["covered"][1] >= f"{year - 1}-12-31":
            entry["covered"][1] = f"{year}-12-31"
        else:
            entry["covered"] = [f"{year}-01-01", f"{year}-12-31"]
        entry["source"] = name
        entry["dates"] |= {day: status for (one, day), status in sorted(found.items()) if one == fund}
    after[beneath.CONFIG] = json.dumps(table, indent=2, ensure_ascii=False) + "\n"
    if issuer == "ssga":
        book = json.loads(before[payouts.CONFIG])
        if book["calendar"]["through"] < f"{year - 1}-12-31":
            raise Refused("config/payouts.json ends before the last day of the year before")
        book["calendar"]["through"] = f"{year}-12-31"
        after[payouts.CONFIG] = written(book)
    try:
        for path, text in after.items():
            path.write_text(text)
        now = datetime.fromisoformat(added) + timedelta(seconds=1)
        if not ex_dates.load()[0] or payouts.load() is None:
            raise Refused("a table would not be valid")
        if wrong := payout_coverage.contradictions():
            raise Refused("the calendars would contradict each other: " + "; ".join(wrong))
        for fund in funds:
            got = payout_coverage.standing(fund, f"{year}-12-31", now, f"{year}-01-04")
            if got != dict(state="covered", through=f"{year}-12-31"):
                raise Refused(f"{fund} would not be covered until the end of {year}: {got}")
    except BaseException:
        for path, text in before.items():
            path.write_text(text)
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--issuer", required=True, choices=sorted(ISSUERS))
    parser.add_argument("--year", required=True, type=int)
    parser.add_argument("--typed", required=True, type=Path, help="the dates a person typed from the page")
    parser.add_argument("schedule", type=Path)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    try:
        spec, at = ISSUERS[args.issuer], retrieved(args.schedule)
        found = (ssga if args.issuer == "ssga" else vaneck)(text_of(args.schedule), args.year)
        checked(found, typed_dates(args.typed.read_text()), spec["funds"], args.year)
        for day, status in sorted({(day, status) for (_, day), status in found.items()}):
            names = [fund for fund in spec["funds"] if found.get((fund, day)) == status]
            print(f"{day} {date.fromisoformat(day):%a}  {status:9}  {' '.join(names)}")
        print(f"{len(found)} dates; both readings agree")
        if args.write:
            source = dict(kind="issuer_schedule", issuer=spec["issuer"], document=spec["document"].format(args.year),
                          url=spec["url"].format(args.year), retrieved_at=at.isoformat(),
                          sha256=hashlib.sha256(args.schedule.read_bytes()).hexdigest())
            added = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
            write(args.issuer, args.year, found, source, added)
            print(f"written, not committed; admitted_at {added}: merge before the next run, or the time is too early")
    except (Refused, OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        print(f"REFUSED: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
