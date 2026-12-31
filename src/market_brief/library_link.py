"""One link from the rates panel to the Library entry that explains what its figures show (MI-CHRISTMAS-04, flag
`library_link`, dated, off by default). Native page only.

The four rules read official rows of the edition and nothing else: no word, claim or subject of the analysis. The first
that holds gives the link, and when none holds there is none. Every figure must be of the weekday a reader expects
(`curve.curve_freshness`). A link says what the entry explains; it names no cause and rates no move.

The limits were chosen looking back over the 35 sessions from November 3 to December 22, 2026, so that no link stands
on more than half of them (docs/library-link.md).
"""

from datetime import date

from . import experiments, official_rates
from .curve import curve_freshness
from .evidence import ET, timestamp

FUNDING_BP = 8      # SOFR above EFFR
APART_20_BP = 10    # the real yield and inflation compensation in opposite directions, each at least this, 20 sessions
APART_DAY_BP = 3    # the same in one day
ENTRY = "research/reference/"
LINKS = tuple(dict(id=name, to=ENTRY + to, title=title) for name, to, title in (
    ("policy", "overnight-money/index.html#since-then", "What a raise does to overnight rates"),
    ("funding", "overnight-money/index.html#sofr-minus-iorb", "Why overnight cash can suddenly cost more"),
    ("parts", "real-yields-and-breakevens/index.html#opposite", "Why the parts can move opposite ways"),
    ("curve", "yield-curve/index.html#four-shapes", "Four ways the curve can move")))


def _raised(packet, current):
    """The target range was raised at one of the last two EFFR entries."""
    series = packet["rates_history"]["nyfed-effr"]["series"] if official_rates.target_changes(packet) else []
    return bool(series) and current(series[-1]["date"]) and any(
        later["date"] >= series[-2]["date"] and later["target"][0] > earlier["target"][0]
        for earlier, later in official_rates.target_changes(packet))


def holding(packet):
    """The names of all rules that hold, in their order."""
    today = timestamp(packet["run"]["target_time"]).astimezone(ET).date()

    def current(day):
        return curve_freshness(date.fromisoformat(day), today)["status"] == "current"

    values = {r["id"]: r["value"] for r in (*packet["observations"], *packet["derived"])
              if r["id"].startswith(("treasury-", "nyfed-")) and r.get("status") == "BACKGROUND"
              and r.get("value") is not None and r.get("observed_at") and current(r["observed_at"])}

    def apart(span, least):
        real, parts = (values.get(f"treasury-{name}-{span}") for name in ("real-10y", "10y-inflation-comp"))
        return None not in (real, parts) and real * parts < 0 and min(abs(real), abs(parts)) >= least

    curve = packet.get("curve") or {}
    held = dict(policy=_raised(packet, current), funding=values.get("nyfed-sofr-effr", 0) >= FUNDING_BP,
                parts=apart("change-20s", APART_20_BP) or apart("change", APART_DAY_BP),
                curve=curve.get("rule") in ("twist", "steepness") and curve.get("freshness") == "current")
    return [link["id"] for link in LINKS if held[link["id"]]]


def choose(packet):
    first = next(iter(holding(packet)), None)
    return next((dict(link) for link in LINKS if link["id"] == first), None)


def shown(packet):
    """The link for this edition's page, or None: off, no rule holds, or a fault, which is logged and costs no page."""
    try:
        return choose(packet) if experiments.dated("library_link", packet["run"]["session"]["date"]) else None
    except Exception as exc:  # noqa: BLE001 - any at all
        print(f"Library link left out ({type(exc).__name__})", flush=True)
        return None
