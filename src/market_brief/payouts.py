"""What a fund's return is with its payout counted, beside the price return and never instead of it (DB-01, step 5).

On its ex-date a fund's price drops by about the payout. Every row the Brief measures is price-only and stays so: this
module adds one record to the packet, `packet["payouts"]`, and edits no row. The record holds, for each price row whose
window contains an ex-date with a known amount, `payout_pct` and `with_payout`:

    with_payout = 100 x ((end price + payouts in the window) / start price - 1) = price return + 100 x payouts / start

A payout is held as cash, not reinvested. A twenty-session spread counts the payouts of both funds. Price levels,
averages, crosses and size labels have no companion: they are statements about price. A payout still moves a fund
against its average, so the record gives the distance from the fifty-session average with the payout added back to every
close since the ex-date (`averages`), and the analyst's note says what the price rows include: a fund in this table
leaves the `ex_dates` note, which said it before.

Where funds are compared with one another the companion decides instead of the price row: the sector ranking, the
three-point attention trigger, the up/down counts of the market-state notice, and the mark on a carried watch whose
comparison comes out differently on the two bases. One comparison never mixes the two. There are three: this session's
prints, the daily returns, and the twenty-session returns with their spreads. If one fund in one of them has a payout
that cannot be counted, no fund has a companion there: the ranking, the trigger, the counts, the page's brackets and the
analyst's column are all on price, `withheld` names the comparison and the fund, page and analyst are told, and
`ex_dates` goes on saying a payout was due.

The percentage is worked out from the closes the run itself holds; the table holds no market price. Price history is
split-adjusted, an amount is not, so each record carries `nav`: the issuer's own net asset value a share, in whole
dollars, for a day in the two weeks before the ex-date. It enters no calculation. When the run's close of that day is
not near it, the share count changed since, and the amount is not counted. A change of less than about one share in
twenty could pass.

`config/payouts.json` holds the amounts. A record is read from the issuer's own per-share document, whose bytes are
retained privately under the hash given. `known_at` is when the later of a record's documents was retrieved, so it
can only be late, never early, and a run uses a record only from then on. A correction is a new record of the same fund
and date with a later `known_at`; records are never edited. `calendar` states which funds, between which dates, have
every ex-date either here or in `ex_dates.json`; outside it nothing is counted.

Switch: `analysis.payout_companion`. Off, or with nothing to count, the packet has no `payouts` key, and every consumer
reads the packet alone, never the table: a saved run says for ever what was known when it was made.
"""

import json
import math
import re
from datetime import date

import exchange_calendars as xcals

from . import ex_dates, experiments
from .evidence import ET, ROOT, SECTOR_ETFS, SECTOR_FLOOR, USABLE, finite, timestamp
from .metrics import dma_distance

CONFIG = ROOT / "config/payouts.json"
SCHEMA = "mb-payouts/1"
RULE = "payout-companion.v1"
PER_SHARE, FUND_DATA = "issuer_per_share", "issuer_fund_data"  # the only kinds of source: the issuer's own
BENCHMARK = "SPY"
SPREAD_TRIGGER = 3  # the same threshold as the price trigger in `metrics.derive`
COUNTED = "with_payout"
PRIOR_CLOSE = re.compile(r"prior close (\d{4}-\d{2}-\d{2}) regular session")
AMOUNT = re.compile(r"\d{1,4}\.\d{2,8}")
NAV = re.compile(r"[1-9]\d{1,5}")
# A fund's close and its issuer's net asset value of the same day differ by well under this; the smallest usual split
# moves the close by more. Half a dollar is added for the rounding of the value.
SAME_SHARE = 0.02
COMPARISONS = ("prints", "daily", "spreads")
# Why a payout cannot be counted: a listed date without an amount; a share count that changed; anything else.
NO_AMOUNT, NEW_SHARES, UNKNOWN = "amount", "shares", "unknown"

ANALYST_NOTE = (
    "Every catalog row is price-only. From a fund's ex-date (`ex_dates`) on, its price, any return spanning that "
    "date, its distance from an average and a cross of it include a drop of about the payout, which is not evidence"
    " of selling, weakness or a broken average. Here the issuer-confirmed payout is counted; `vs_average` is the "
    "distance from the fifty-session average with it added back to each close since. These values have no evidence "
    "ID: write no number from them, and match direction words to the price row cited. `payout_decides` on a watch: "
    "a comparison that differs between the two.")
COMPARE_NOTE = (
    " Compare funds on the return columns given; where `ranked_on` is `with_payout`, `sector_leadership` and the "
    "spread triggers do.")
WITHHELD_NOTE = (
    " A return named in `on_price` is withheld here for every fund, because the payout of the funds it lists could "
    "not be counted (`unconfirmed`: their listed ex-dates). There `sector_leadership`, the triggers and every "
    "comparison are on price, and part of a gap between two funds may be a payout.")
POSSIBLE_NOTE = (
    " On the dates in `possible` the issuer's schedule says only that a payout may be made; whether one was made is not"
    " known.")


# --- the reviewed table -------------------------------------------------------------------------------------------

def _day(value):
    if date.fromisoformat(value).isoformat() != value:
        raise ValueError("a date is not written YYYY-MM-DD")
    return value


def load(path=None):
    """The table, or None. One malformed record refuses the whole table, and nothing here ever raises: the edition is
    then the price-only one."""
    try:
        table = json.loads((path or CONFIG).read_text())
        if table["schema"] != SCHEMA:
            return None
        funds, calendar, sources = table["funds"], table["calendar"], table["sources"]
        if not (isinstance(funds, list) and all(isinstance(f, str) and f for f in funds)
                and _day(calendar["from"]) < _day(calendar["through"])):
            return None
        for source in sources.values():
            if (source["kind"] not in (PER_SHARE, FUND_DATA) or not re.fullmatch(r"[0-9a-f]{64}", source["sha256"])
                    or not all(source[key] for key in ("issuer", "document", "url"))):
                return None
        seen = set()
        for row in table["records"]:
            known, nav = timestamp(row["known_at"]), row["nav"]
            before = (date.fromisoformat(row["ex_date"]) - date.fromisoformat(_day(nav["date"]))).days
            key = (row["symbol"], _day(row["ex_date"]), known)
            if (row["symbol"] not in funds or key in seen or not AMOUNT.fullmatch(row["amount"])
                    or not NAV.fullmatch(nav["dollars"]) or not 0 < before <= 14
                    or sources[row["source"]]["kind"] != PER_SHARE or sources[nav["source"]]["kind"] != FUND_DATA
                    or known < max(timestamp(sources[name]["retrieved_at"]) for name in (row["source"], nav["source"]))
                    or not calendar["from"] <= row["ex_date"] <= calendar["through"]):
                return None
            seen.add(key)
        return table
    except Exception:  # any at all: this table must never cost an edition
        return None


class _Known:
    """The amounts and listed dates one run may use, at `as_of`, and the closes it measures from."""

    def __init__(self, table, as_of, history, dates_path=None):
        self.funds, self.calendar = set(table["funds"]), table["calendar"]
        # A history the vendor also adjusted for payouts holds them already: no amount is counted on it.
        self.closes = {h["symbol"]: dict(zip(h["dates"], h["closes"])) for h in history
                       if h.get("adjustment") == "split"}
        self.records = {}
        for row in sorted(table["records"], key=lambda row: timestamp(row["known_at"])):
            if timestamp(row["known_at"]) <= as_of:
                self.records[row["symbol"], row["ex_date"]] = row
        dates = [(symbol, row["ex_date"], row["status"]) for row in ex_dates.load(dates_path)[0]
                 if timestamp(row["admitted_at"]) <= as_of for symbol in row["symbols"]]
        self.listed = {(symbol, day) for symbol, day, _ in dates}
        # Dates no record calls more than possible: nobody may be told that a payout was due then.
        self.possible = {(symbol, day) for symbol, day, status in dates if status == "possible"} - {
            (symbol, day) for symbol, day, status in dates if status == "scheduled"}
        self.used, self.missing = {}, {}

    def _same_shares(self, row):
        """Whether the history is still on the share the amount was paid on: its close of the day the issuer's net asset
        value is for lies near that value. A split since restates the close and not the value."""
        nav = float(row["nav"]["dollars"])
        close = self.closes.get(row["symbol"], {}).get(row["nav"]["date"])
        return bool(close) and abs(close / nav - 1) <= SAME_SHARE + 0.5 / nav

    def paid(self, symbol, after, through):
        """Dollars a share with an ex-date in (after, through], or the reason (a string) why that cannot be said."""
        if symbol not in self.funds or not self.calendar["from"] <= after <= through <= self.calendar["through"]:
            return UNKNOWN
        days = {key for key in self.listed | set(self.records) if key[0] == symbol and after < key[1] <= through}
        rows = {key: self.records[key] for key in days if key in self.records}
        problem = {key: NO_AMOUNT for key in days - set(rows)} | {
            key: NEW_SHARES for key, row in rows.items() if float(row["amount"]) and not self._same_shares(row)}
        if problem:
            self.missing |= problem
            return sorted(problem.values())[0]
        self.used.update(rows)
        return math.fsum(float(row["amount"]) for row in rows.values())

    def percent(self, symbol, start, through):
        """The payouts after the session `start`, in percent of its close; or the reason."""
        paid = self.paid(symbol, start, through)
        if isinstance(paid, str) or not paid:
            return paid
        close = self.closes.get(symbol, {}).get(start)
        return 100 * paid / close if close else UNKNOWN


# --- the companions -----------------------------------------------------------------------------------------------

def _print_window(row):
    """`(prior close date, print date)` of an intraday row, or None."""
    if "T" not in str(row.get("observed_at") or ""):
        return None
    day = timestamp(row["observed_at"]).astimezone(ET).date().isoformat()
    stated = PRIOR_CLOSE.search(row.get("reason") or "")
    if stated:
        return stated[1], day
    calendar = xcals.get_calendar("XNYS")
    return (calendar.previous_session(day).date().isoformat(), day) if calendar.is_session(day) else None


def _print_paid(row, known):
    """The payout inside one print's move, in percent of its prior close (0.0 when none), or the reason why that cannot
    be said. A print from which the payout is already removed (`distribution_gate`) is never counted twice."""
    window = _print_window(row)
    return known.percent(row["topic"], *window) if window and not row.get("adjustment") else UNKNOWN


def _average_distance(symbol, history, known):
    """The distance from the fifty-session average with every payout added back to the closes since its ex-date; None
    when no payout lies between the first of them and the last, or one cannot be counted."""
    dates, closes = history["dates"][-50:], history["closes"][-50:]
    paid = [known.paid(symbol, dates[0], day) for day in dates]
    if len(dates) < 50 or any(isinstance(value, str) for value in paid) or not paid[-1]:
        return None
    full = [close + value for close, value in zip(closes, paid)]
    return round(dma_distance(full[-1], math.fsum(full) / 50), 6)


def attach(packet, path=None, as_of=None, dates_path=None):
    """Add `packet["payouts"]` and let the sector ranking and the spread triggers read it. No row changes.

    `as_of` is for replays only: later than the run, the record says `hindsight`, so a study of what the amounts would
    have changed can never be read as what the run knew."""
    if not experiments.analysis_enabled("payout_companion"):
        return packet
    try:
        change = _build(packet, load(path), as_of, dates_path)
    except Exception as exc:  # beside the price rows, never at their cost: the edition is then the price-only one
        print(f"Returns with payouts counted are not shown: {type(exc).__name__}: {exc}", flush=True)
        change = {}
    packet.update(change)
    return packet


def _build(packet, table, as_of, dates_path):
    """The keys `attach` sets, all of them or none; the packet is only read."""
    if table is None:
        return {}
    target = timestamp(packet["run"]["target_time"])
    known = _Known(table, as_of or target, packet.get("history", []), dates_path)
    histories = {h["symbol"]: h for h in packet.get("history", [])}
    derived = {row["id"]: row for row in packet["derived"]}
    prints = {row["topic"]: row for row in packet.get("observations", []) if row.get("frequency") == "intraday"
              and row.get("status") in USABLE and finite(row.get("value")) and row.get("topic") in known.funds}

    def since(symbol, count):
        """The payouts of the last `count` sessions in percent of the close they start from, or the reason."""
        dates = histories[symbol]["dates"]
        return known.percent(symbol, dates[-1 - count], dates[-1]) if len(dates) > count else UNKNOWN

    # What each fund of each comparison was paid, before anything is decided: one that cannot be counted withholds all.
    held = sorted(set(histories) & known.funds)
    parts = dict(prints={symbol: _print_paid(row, known) for symbol, row in prints.items()},
                 daily={symbol: since(symbol, 1) for symbol in held if f"{symbol}-daily" in derived},
                 spreads={symbol: since(symbol, 20) for symbol in held if f"{symbol}-r20" in derived})
    if not any(value and not isinstance(value, str) for part in parts.values() for value in part.values()):
        return {}  # nothing known to count: the price-only edition, with the date note
    withheld = {}
    for name, part in parts.items():
        unknown = {symbol: why for symbol, why in sorted(part.items()) if isinstance(why, str)}
        if unknown:
            # Outside the table's calendar nothing is known of any fund, and nothing needs to be said of it.
            if set(unknown.values()) != {UNKNOWN} or len(unknown) < len(part):
                withheld[name] = unknown
            parts[name] = {}
    rows = {}

    def add(row, percent):
        rows[row["id"]] = dict(payout_pct=round(percent, 6), with_payout=round(row["value"] + percent, 6))

    for symbol, percent in parts["prints"].items():
        if percent:
            add(prints[symbol], percent)
    for symbol, percent in parts["daily"].items():
        if percent:
            add(derived[f"{symbol}-daily"], percent)
    other = parts["spreads"].get(BENCHMARK)
    for symbol, own in parts["spreads"].items():
        if own:
            add(derived[f"{symbol}-r20"], own)
        row = derived.get(f"{symbol}-spread20")
        # Both funds may have paid the same: a companion equal to the price row is still a companion.
        if row and row["metric"] == f"relative to {BENCHMARK}" and other is not None and (own or other):
            add(row, own - other)
    sectors = [derived[f"{symbol}-spread20"] for symbol in sorted(SECTOR_ETFS) if f"{symbol}-spread20" in derived]
    ranked = COUNTED if any(row["id"] in rows for row in sectors) else "price"
    averages = {symbol: distance for symbol in held if f"{symbol}-dma50" in derived
                and (distance := _average_distance(symbol, histories[symbol], known)) is not None}
    # Without a print of the benchmark there is no state to count (`state`): the counts then stay on price.
    counts = COUNTED if BENCHMARK in parts["prints"] and any(parts["prints"].values()) else "price"
    record = dict(rule=RULE, basis=dict(spreads=ranked, prints=counts), rows=rows, averages=averages,
                  amounts=[{key: row[key] for key in ("symbol", "ex_date", "amount", "known_at", "source")}
                           for _, row in sorted(known.used.items())])
    if withheld:
        record["withheld"] = withheld
    if known.missing:
        record["missing"] = [dict(symbol=symbol, ex_date=day, reason=why)
                             | (dict(possible=True) if why == NO_AMOUNT and (symbol, day) in known.possible else {})
                             for (symbol, day), why in sorted(known.missing.items())]
    if as_of and as_of > target:
        record["hindsight"] = as_of.isoformat()
    change = dict(payouts=record)
    if ranked == COUNTED and len(sectors) >= SECTOR_FLOOR:
        order = sorted(sectors, key=lambda row: rows.get(row["id"], row).get("with_payout", row["value"]), reverse=True)
        change["sector_leadership"] = dict(top=order[:3], bottom=list(reversed(order[-3:])))
    attention, changed = _triggers(packet["attention"], derived, rows)
    if changed:
        change["attention"], record["triggers"] = attention, changed
    return change


def _triggers(attention, derived, rows):
    """The three-point spread trigger, fund by fund, where both sides can be counted: `(items, what changed)`."""
    items, changed = list(attention), []
    for ident in sorted(ident for ident in rows if ident.endswith("-spread20")):
        row, value = derived[ident], rows[ident]["with_payout"]
        name = f"attention-{row['topic']}-spread"
        held = any(item["id"] == name for item in items)
        if held and abs(value) < SPREAD_TRIGGER:
            items = [item for item in items if item["id"] != name]
            changed.append(dict(id=name, change="dropped"))
        elif not held and abs(value) >= SPREAD_TRIGGER:
            items.append(dict(
                id=name, symbol=row["topic"], evidence_ids=[ident], horizon="daily", date=row["observed_at"],
                reason=f"Material twenty-session return spread versus {BENCHMARK}, payouts counted"))
            changed.append(dict(id=name, change="added"))
    return items, changed


# --- readers of the record (the packet alone; no table, no switch) --------------------------------------------------

def companions(packet):
    return (packet.get("payouts") or {}).get("rows") or {}


def counted(packet, row):
    """One row's value with payouts counted, or its price value when it holds none."""
    return companions(packet).get(row["id"], {}).get("with_payout", row["value"])


def ranking(packet):
    """`{row id: value}` for a table ordered by the twenty-session spread; empty when it is ordered on price."""
    record = packet.get("payouts") or {}
    if (record.get("basis") or {}).get("spreads") != COUNTED:
        return {}
    return {ident: row["with_payout"] for ident, row in record["rows"].items() if ident.endswith("-spread20")}


def prints_counted(packet):
    return ((packet.get("payouts") or {}).get("basis") or {}).get("prints") == COUNTED


def withheld(packet):
    """`{comparison: {fund: reason}}` for the comparisons left on price because one of their payouts is not counted."""
    return (packet.get("payouts") or {}).get("withheld") or {}


def _by_date(pairs):
    dates = {}
    for symbol, day in sorted(pairs):
        dates.setdefault(day, []).append(symbol)
    return dict(sorted(dates.items()))


def analyst(packet, supplied):
    """The compact table for the analyst's context, for funds with a supplied row; None leaves the context as it is."""
    columns, table = ("print", "daily", "spread20", "vs_average"), {}  # the twenty-session return is in the spread
    record = packet.get("payouts") or {}
    for ident, row in companions(packet).items():
        symbol, _, kind = ident.rpartition("-")
        kind = "print" if kind == "intraday" else kind
        if ident in supplied and kind in columns:
            table.setdefault(symbol, {})[kind] = round(row["with_payout"], 2)
    for symbol, distance in (record.get("averages") or {}).items():
        if any(f"{symbol}-{kind}" in supplied for kind in ("dma50", "sma50", "close")):
            table.setdefault(symbol, {})["vs_average"] = round(distance, 2)
    held = withheld(packet)
    if not table and not held:
        return None
    used = [name for name in columns if any(name in row for row in table.values())]
    note = ANALYST_NOTE + (COMPARE_NOTE if set(used) - {"vs_average"} else "") + (WITHHELD_NOTE if held else "")
    result = dict(note=note, ranked_on=record["basis"]["spreads"],
                  ex_dates=_by_date((row["symbol"], row["ex_date"]) for row in record["amounts"]
                                    if row["symbol"] in table and float(row["amount"])),
                  cols=["fund", *used],
                  rows=[[symbol, *(row.get(name) for name in used)] for symbol, row in sorted(table.items())])
    if held:
        names = dict(prints="print", daily="daily", spreads="spread20")
        result["on_price"] = {names[name]: list(funds) for name, funds in held.items()}
        blocking = {symbol for funds in held.values() for symbol in funds}
        missing = [row for row in record.get("missing", []) if row["symbol"] in blocking]
        result["unconfirmed"] = _by_date((row["symbol"], row["ex_date"]) for row in missing)
        if possible := sorted({row["ex_date"] for row in missing if row.get("possible")}):
            result["possible"] = possible
            result["note"] += POSSIBLE_NOTE
    if up := up_counts(packet):
        result["sectors_up"] = up
    return result


def up_counts(packet):
    """Sector funds up on this session's prints, on both bases; None unless the prints are counted."""
    if not prints_counted(packet):
        return None
    rows = [row for row in packet["observations"] if row.get("frequency") == "intraday"
            and row.get("status") in USABLE and row.get("topic") in SECTOR_ETFS]
    return dict(price=sum(row["value"] > 0 for row in rows), of=len(rows),
                with_payout=sum(counted(packet, row) > 0 for row in rows))


# --- carried watches ------------------------------------------------------------------------------------------------

LEVEL_ROWS = ("-sma50", "-dma50", "-close")


def _side(value):
    return 0 if abs(value) < 0.005 else 1 if value > 0 else -1  # as the page prints it, to two decimals


def watch_marks(packet, prior, path=None, as_of=None, dates_path=None):
    """`{watch id: [sentence]}` for the carried watches one of whose comparisons differs between price and return.

    A watch is judged on the prints at its horizon when the prior state holds them, else on this run's. Its funds are
    those it cites or names. For each: up or down; for each pair: which is ahead. A fund the watch cites at an average
    or a close is a level test and gets no up/down mark. The mark states the two answers; it does not judge the
    watch, whose words may turn on neither."""
    if not experiments.analysis_enabled("payout_companion") or prior.get("status") != "available":
        return {}
    try:
        return _marks(packet, prior, load(path), as_of, dates_path)
    except Exception as exc:  # a mark is an aid; a watch without one reads as it does today
        print(f"No payout marks on carried watches: {type(exc).__name__}: {exc}", flush=True)
        return {}


def _marks(packet, prior, table, as_of, dates_path):
    from .continuity import comparator_refs, horizon_refs, named_prints  # continuity reads this packet's record
    if table is None:
        return {}
    known = _Known(table, as_of or timestamp(packet["run"]["target_time"]), packet.get("history", []), dates_path)
    current = {row["id"]: row for row in packet.get("observations", [])
               if row.get("frequency") == "intraday" and row.get("status") in USABLE}
    marks = {}
    for watch in prior["watches"]:
        cited = set(watch.get("evidence_refs", []))
        if decided := horizon_refs(watch, prior):
            rows = [prior["snapshots"][anchor][ident] for anchor, ident in
                    (ref.split(":", 1) for ref in [*decided, *comparator_refs(watch, prior)])]
        elif watch.get("lifecycle") == "expired":
            continue
        else:
            rows = [current[ident] for ident in sorted((cited & set(current)) | named_prints(watch, current))]
        moves = {}
        for row in rows:
            percent = _print_paid(row, known)
            if not isinstance(percent, str):
                moves[row["topic"]] = (row["value"], row["value"] + percent)
        level = {ident.rsplit("-", 1)[0] for ident in cited if ident.endswith(LEVEL_ROWS)}
        words = {1: "up", 0: "flat", -1: "down"}
        found = [f"{fund} is {words[_side(price)]} on price, {words[_side(full)]} with its payout counted"
                 for fund, (price, full) in sorted(moves.items())
                 if _side(price) != _side(full) and fund not in level]
        funds = sorted(moves)
        for n, one in enumerate(funds):
            for two in funds[n + 1:]:
                price, full = (_side(moves[one][k] - moves[two][k]) for k in (0, 1))
                if price != full:
                    words = {1: f"{one} ahead of {two}", 0: f"{one} level with {two}", -1: f"{two} ahead of {one}"}
                    found.append(f"{words[price]} on price, {words[full]} with payouts counted")
        if found:
            marks[watch["id"]] = found
    return marks
