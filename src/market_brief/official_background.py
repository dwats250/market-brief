"""Official background for the funding part of the page (MI-CHRISTMAS-03, flag `official_background`, off by default):
the rate the Fed pays on reserve balances, overnight repo by the way it is settled, and OFR's financial stress index.

Two steps, like the overseas line and the breadth line, so that nothing here can reach evidence, continuity or the
analyst, and no failure can cost an edition:

- `keep(folder, packet)`: after the run is finished and its metadata is on disk, three public requests, one read each,
  bounded in time. What they gave, or why they gave nothing, is written beside the run as `official_background.json`.
- `view(kept, packet)`: the few rows the native page shows inside "Overnight funding", each on its own date, or None.

- The rate on reserve balances. Federal Reserve Board, `collect.IORB`: updated each business day at 4:30 p.m. New York
  with the next business day's rate. Read: the rate, the day it is for, the day it took effect.
- Repo, overnight and open. Office of Financial Research (OFR), `collect.OFR_REPO`: business days at 3 p.m. New York;
  cleared repo one day late, tri-party two. Read: the latest average rate (weighted by volume) and volume, preliminary.
- The financial stress index. OFR, `collect.OFR_FSI`: after each US trading day, two business days late. Read: the index
  and its credit and funding parts.

A reader accepts exactly the published shape: a changed name, unit, order or sum is a refusal with its reason, never a
guess. A day the publisher left blank stays blank. Rates here are never subtracted from SOFR except the rate on
reserves, and only for a day on which it was in force: OFR states that its averages and SOFR do not compare directly.
"""

import csv
import hashlib
import json
import math
import re
import time
from datetime import date, datetime, timedelta, timezone
from zipfile import BadZipFile, ZipFile

from . import experiments
from .collect import (
    IORB,
    OFR_FSI,
    OFR_REPO,
    OFR_REPO_SERIES,
    SourceError,
    bounded_fetch,
    failure,
    fetch,
)
from .evidence import ET

FLAG = "official_background"
FILE = "official_background.json"
SCHEMA = "mb-official-background/1"
SECONDS, EACH = 15, 6  # for all three requests together, and for one
MAX_AGE_DAYS = 7  # an older observation is named as too old and not shown
LOOKBACK_DAYS = 21  # how much repo history is asked for: enough to reach past a closed week
IORB_PAGE = "https://www.federalreserve.gov/monetarypolicy/reserve-balances.htm"
REPO_PAGE = "https://www.financialresearch.gov/short-term-funding-monitor/datasets/repo/"
FSI_PAGE = "https://www.financialresearch.gov/financial-stress-index/"
FSI_PARTS = ("Credit", "Equity valuation", "Safe assets", "Funding", "Volatility")
FSI_REGIONS = ("United States", "Other advanced economies", "Emerging markets")
FSI_HEADER = ["Date", "OFR FSI", *FSI_PARTS, *FSI_REGIONS]
MINUS = "−"


def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _iso(text):
    if not isinstance(text, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise SourceError("unreadable date")
    return date.fromisoformat(text).isoformat()


def read_reserve_rate(text, today):
    """`{rate, for_date, effective, updated}` from the Board's file, four fields and no other."""
    raw = json.loads(text)
    if not isinstance(raw, dict) or set(raw) != {"Value", "ForDate", "EffectiveDate", "LastUpdated"}:
        raise SourceError("the file's fields are not the four published before")
    if not isinstance(raw["Value"], str) or not re.fullmatch(r"\d{1,2}\.\d{2}", raw["Value"]):
        raise SourceError("the rate is not a two-decimal percentage")
    days = {}
    for key in ("ForDate", "EffectiveDate", "LastUpdated"):
        if not isinstance(raw[key], str) or not re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", raw[key]):
            raise SourceError(f"{key} is not a date")
        days[key] = datetime.strptime(raw[key], "%m/%d/%Y").date()
    if not days["EffectiveDate"] <= days["ForDate"] or not days["LastUpdated"] <= min(days["ForDate"], today):
        raise SourceError("the file's dates are out of order")
    if days["ForDate"] - today > timedelta(days=MAX_AGE_DAYS):
        raise SourceError("the file is for a day too far ahead")
    return dict(rate=float(raw["Value"]), for_date=days["ForDate"].isoformat(),
                effective=days["EffectiveDate"].isoformat(), updated=days["LastUpdated"].isoformat())


def _latest(entry, mnemonic, unit, today):
    """`(date, value or None)`: a series' latest published day before today. None is the publisher's own blank."""
    meta = entry["metadata"]
    if (meta["mnemonic"] != mnemonic or meta["unit"]["name"] != unit or meta["unit"]["magnitude"] != 0
            or meta["description"]["vintage"] != "Preliminary"
            or not re.search(r"\bovernight and open\b", meta["description"]["description"])):
        raise SourceError(f"{mnemonic} is not the series expected")
    points = {}
    # A day whose figure OFR withheld is listed apart, as null; it may or may not be repeated in the series.
    for day, value in [*(entry["timeseries"].get("disclosure_edits") or []), *entry["timeseries"]["aggregation"]]:
        if value is not None and not number(value):
            raise SourceError(f"{mnemonic} holds a value that is not a number")
        points[_iso(day)] = value
    points = {day: value for day, value in points.items() if day < today.isoformat()}
    if not points:
        raise SourceError(f"{mnemonic} has no published day")
    day = max(points)
    return day, points[day]


def read_repo(text, today):
    """`{cleared: {...}, triparty: {...}}`, each `{date, rate, volume}`; a pair on two dates is refused."""
    raw = json.loads(text)
    if not isinstance(raw, dict) or set(raw) != set(OFR_REPO_SERIES):
        raise SourceError("the answer does not hold exactly the series asked for")
    result = {}
    for key, rate_id, volume_id in (("cleared", *OFR_REPO_SERIES[:2]), ("triparty", *OFR_REPO_SERIES[2:])):
        day, rate = _latest(raw[rate_id], rate_id, "Percent", today)
        other, volume = _latest(raw[volume_id], volume_id, "USD", today)
        if day != other:
            raise SourceError(f"the {key} rate and volume are for different days")
        if (rate is not None and not -5 <= rate <= 25) or (volume is not None and not 1e9 <= volume <= 1e14):
            raise SourceError(f"the {key} figures are outside any plausible range")
        result[key] = dict(date=day, rate=rate, volume=volume)
    return result


def read_stress(text, today):
    """`{date, index, parts}` from the last row before today. The five parts, and the three regions, add up to the
    index in the published file; a row where they do not is refused."""
    rows = list(csv.reader(text.splitlines()))
    if len(rows) < 2 or rows[0] != FSI_HEADER:
        raise SourceError("the file's columns are not the ones published before")
    days = [_iso(row[0]) if len(row) == len(FSI_HEADER) else None for row in rows[1:]]
    if None in days or any(a >= b for a, b in zip(days, days[1:])):
        raise SourceError("the file's rows are not complete and in date order")
    usable = [row for row, day in zip(rows[1:], days) if day < today.isoformat()]
    if not usable:
        raise SourceError("the file has no published day")
    values = [float(cell) for cell in usable[-1][1:]]
    if not all(map(math.isfinite, values)) or any(
            abs(sum(part) - values[0]) > 0.0051 for part in (values[1:6], values[6:])):
        raise SourceError("the parts do not add up to the index")
    return dict(date=usable[-1][0], index=values[0], parts=dict(zip(FSI_PARTS, values[1:6])))


def requests(today):
    start = (today - timedelta(days=LOOKBACK_DAYS)).isoformat()
    return (("reserve_rate", "Federal Reserve Board, interest on reserve balances", IORB, read_reserve_rate),
            ("repo", "Office of Financial Research, U.S. Repo Markets Data Release",
             f"{OFR_REPO}?mnemonics={','.join(OFR_REPO_SERIES)}&start_date={start}", read_repo),
            ("stress", "Office of Financial Research, OFR Financial Stress Index", OFR_FSI, read_stress))


def resolve(packet, fetcher=fetch, clock=lambda: datetime.now(timezone.utc)):
    """One read of each address: the record to keep. Never raises; each item stands or fails alone."""
    run = packet["run"]
    record = dict(schema=SCHEMA, run_id=run.get("run_id"), target_time=run["target_time"], items={}, sources=[])
    deadline = time.monotonic() + SECONDS
    today = clock().astimezone(ET).date()
    for ident, name, url, reader in requests(today):
        source = dict(id=ident, name=name, url=url, status="UNAVAILABLE", reason="", retrieved_at=clock().isoformat())
        try:
            text = bounded_fetch(fetcher, url, deadline, EACH)
            source.update(retrieved_at=clock().isoformat(), sha256=hashlib.sha256(text.encode()).hexdigest())
            record["items"][ident] = reader(text, today)
            source["status"] = "AVAILABLE"
        except SourceError as exc:
            source["reason"] = failure(exc)
        except Exception as exc:  # noqa: BLE001 - optional background must never cost anything else
            source["reason"] = f"unreadable answer ({type(exc).__name__})"
        record["sources"].append(source)
    return record


def keep(folder, packet, fetcher=fetch):
    """Write the run's record, or nothing with the flag off. Called last, when the edition, with an analysis or without,
    is finished and every file it needs is on disk. Never raises."""
    try:
        if not experiments.dated(FLAG, packet["run"]["session"]["date"]):
            return None
        record = resolve(packet, fetcher)
        (folder / FILE).write_text(json.dumps(record, indent=2, ensure_ascii=False, allow_nan=False) + "\n")
        return record
    except Exception as exc:  # noqa: BLE001 - as above
        print(f"Official background not kept ({type(exc).__name__}).", flush=True)
        return None


def from_archive(path):
    """The record inside a run archive, or None: no such member, or one that cannot be read."""
    try:
        with ZipFile(path) as archive:
            name, = [n for n in archive.namelist() if n.rpartition("/")[2] == FILE]
            return json.loads(archive.read(name))
    except (OSError, ValueError, RecursionError, BadZipFile):
        return None


def _signed(value):
    return f"{MINUS if value < 0 else '+' if value > 0 else ''}{abs(value):.2f}"


def _dollars(value):
    return f"${value / 1e12:.2f} trillion" if value >= 1e12 else f"${value / 1e9:.0f} billion"


def view(kept, packet):
    """`{rows, note, missing, sources}` for the native page, or None. `kept` must be this run's own record."""
    run = packet["run"]
    if not experiments.dated(FLAG, run["session"]["date"]) or not isinstance(kept, dict):
        return None
    if (kept.get("schema"), kept.get("run_id"), kept.get("target_time")) != (
            SCHEMA, run.get("run_id"), run["target_time"]):
        return None
    try:
        return _view(kept, packet)
    except (KeyError, TypeError, ValueError, AttributeError):  # a damaged record is no record
        return None


def _view(kept, packet):
    from .render import short_date  # render imports the page modules
    today = datetime.fromisoformat(packet["run"]["target_time"]).astimezone(ET).date()
    funding = (packet.get("rates") or {}).get("funding") or {}
    items, rows, missing = kept["items"], [], []

    def fresh(day, name):
        if (today - date.fromisoformat(day)).days > MAX_AGE_DAYS:
            missing.append(f"{name}: the latest is for {short_date(day)}, too old to show")
            return False
        return True

    rate = items.get("reserve_rate")
    if rate is None:
        missing.append("The rate on reserve balances")
    elif fresh(rate["for_date"], "The rate on reserve balances"):
        target, on = (funding.get("effr") or {}).get("target"), (funding.get("effr") or {}).get("date") or ""
        if target and rate["effective"] <= on <= rate["for_date"] and not target[0] <= rate["rate"] <= target[1]:
            missing.append("The rate on reserve balances: it does not lie in the target range on this page")
        else:
            day = min(rate["for_date"], today.isoformat())
            starts = rate["effective"] > day
            text = f"{'takes effect' if starts else 'in force since'} {short_date(rate['effective'])}"
            sofr = funding.get("sofr") or {}
            if sofr and rate["effective"] <= sofr["date"] <= rate["for_date"]:
                gap = round(sofr["rate"] * 100) - round(rate["rate"] * 100)
                where = f"{abs(gap)} bp {'above' if gap > 0 else 'below'}" if gap else "level with it"
                text += f"; SOFR {where} on {short_date(sofr['date'])}"
            rows.append(dict(name="Reserve rate", date=short_date(rate["effective"] if starts else day),
                             value=f"{rate['rate']:.2f}%", text=text,
                             detail="what the Fed pays banks on their reserves"))
    repo = items.get("repo") or {}
    for key, name, detail in (("cleared", "Cleared repo", "settled through a clearing house (DVP), overnight and open"),
                              ("triparty", "Tri-party", "repo settled through a bank, overnight and open, without the "
                                                        "Fed’s own trades")):
        item = repo.get(key)
        if item is None:
            missing.append(name)
        elif fresh(item["date"], name):
            blank = item["rate"] is None or item["volume"] is None
            value, text = (("not published", "the publisher gives no figure for that day") if blank else
                           (f"{item['rate']:.2f}%", _dollars(item["volume"])))
            rows.append(dict(name=name, date=short_date(item["date"]), value=value, text=text, detail=detail))
    stress = items.get("stress")
    if stress is None:
        missing.append("The financial stress index")
    elif fresh(stress["date"], "The financial stress index"):
        parts = stress["parts"]
        rows.append(dict(name="Stress index", date=short_date(stress["date"]), value=_signed(stress["index"]),
                         text=f"credit part {_signed(parts['Credit'])}, funding part {_signed(parts['Funding'])}",
                         detail="33 market series worldwide; 0 is the average, below 0 less stress than average"))
    if not rows:
        return None
    shown = {row["name"] for row in rows}
    notes, sources = [], []
    if "Reserve rate" in shown:
        sources.append(dict(name="Federal Reserve Board", url=IORB_PAGE))
    if shown & {"Cleared repo", "Tri-party"}:
        notes.append("The repo rates are averages weighted by volume and preliminary; their publisher says they do not "
                     "compare directly with SOFR.")
        sources.append(dict(name="Office of Financial Research, repo data", url=REPO_PAGE))
    if "Stress index" in shown:
        notes.append("The credit part mixes bond spreads from several regions; it is not one company’s cost of "
                     "borrowing.")
        sources.append(dict(name="Office of Financial Research, Financial Stress Index", url=FSI_PAGE))
    notes.append("None of these figures measures how easily a market trades.")
    return dict(rows=rows, note=" ".join(notes), sources=sources,
                missing=("Not available for this edition: " + "; ".join(missing) + ".") if missing else "")
