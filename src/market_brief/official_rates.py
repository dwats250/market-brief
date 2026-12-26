"""Three small, page-only statements about official rates (MI-CHRISTMAS-03). Each has its own dated flag, off by default
(`experiments.dated`), so a page of an earlier session never changes. Nothing here fetches, and nothing reaches the
analyst: the request, the evidence and every stored record are the same with the flags on or off.

- `target_line` (`target_range_line`): the page gives ranges of overnight rates over some weeks. When the Fed changed
  its target range inside those weeks, part of the range is that step. The line says so, by arithmetic on the rows the
  page already has: the New York Fed gives the target range with each day's EFFR. It names no cause and no effect.
- `notice` (`nyfed_notice`): the notice the New York Fed's terms require with any presentation of its reference rates.
- `name_absent` (`absent_credit_liquidity`): two things the page never measures, named with the others it does not.

One that fails is left out, with its name and the kind of fault in the log: it never costs the page.
"""

import functools

from . import experiments

# https://www.newyorkfed.org/privacy/termsofuse, "Reference Rates", read 2026-12-22: "If you use or distribute reference
# rate data or related information posted to the website, you must include the following notice and disclaimer with your
# presentation of that data or information". The bracketed parts of its form are filled in; the rest is word for word.
NYFED_TERMS = "https://www.newyorkfed.org/privacy/termsofuse"
NYFED_NAMES = (("nyfed-sofr", "SOFR"), ("nyfed-effr", "EFFR"))
ABSENT = ("issuer credit spreads", "market liquidity")
NOT_COLLECTED = "Not collected:"


def _optional(without):
    """A statement that cannot be made is left out: the page gets `without` of the same arguments instead."""
    def wrap(make):
        @functools.wraps(make)
        def made(*args, **kwargs):
            try:
                return make(*args, **kwargs)
            except Exception as exc:  # noqa: BLE001 - any at all
                print(f"Official rates: {make.__name__} left out ({type(exc).__name__})", flush=True)
                return without(*args, **kwargs)
        return made
    return wrap


def applies(flag, packet):
    return experiments.dated(flag, packet["run"]["session"]["date"])


def _bp(value):
    return round(value * 100)


def _moved(name, bp):
    return f"{name} was unchanged" if bp == 0 else f"{name} {'rose' if bp > 0 else 'fell'} {abs(bp)} bp"


def target_changes(packet):
    """Each pair of adjacent EFFR entries that carry different target ranges, oldest first, as `(earlier, later)`.

    Read only from an EFFR history the page itself uses: `rates` drops one that disagrees with the run's admitted
    rate or its change, and then nothing is said here either."""
    effr = ((packet.get("rates") or {}).get("funding") or {}).get("effr") or {}
    if effr.get("change_bp") is None:
        return []
    series = ((packet.get("rates_history") or {}).get("nyfed-effr") or {}).get("series") or []
    return [(a, b) for a, b in zip(series, series[1:])
            if a.get("target") and b.get("target") and list(map(_bp, a["target"])) != list(map(_bp, b["target"]))]


@_optional(lambda *_, **__: "")
def target_line(packet, first, last, two_year=None):
    """The line for a window of days `first` to `last` on the page, or "" when its flag is off or no change lies wholly
    inside. `two_year` (`{date: yield}`) adds what the step did to the gap between the 2-year and EFFR."""
    if not applies("target_range_line", packet):
        return ""
    from .render import short_date  # render imports this module
    parts = []
    for a, b in target_changes(packet):
        if not first <= a["date"] < b["date"] <= last:
            continue
        low, high = (_bp(new) - _bp(old) for old, new in zip(a["target"], b["target"]))
        verb = (f"{'raised' if low > 0 else 'lowered'} its target range by {abs(low)} bp" if low == high
                else "changed its target range")
        before, after = (f"{r['target'][0]:.2f}–{r['target'][1]:.2f}%" for r in (a, b))
        text = (f"The Fed {verb} within these dates: {before} applied on {short_date(a['date'])}, {after} on "
                f"{short_date(b['date'])}.")
        step = _bp(b["rate"]) - _bp(a["rate"])
        legs = [(two_year or {}).get(r["date"]) for r in (a, b)]
        if all(isinstance(leg, (int, float)) for leg in legs):
            two = _bp(legs[1]) - _bp(legs[0])
            text += (f" From the one day to the other {_moved('EFFR', step)} and {_moved('the 2-year', two)}, so "
                     f"{_moved('the gap', two - step)}.")
        else:
            text += f" From the one day to the other {_moved('EFFR', step)}."
        parts.append(text)
    return " ".join(parts)


@_optional(lambda *_, **__: None)
def notice(packet, rows, publisher):
    """The required notice for the New York Fed rates among `rows` (everything the page's ledgers print), or None."""
    if not applies("nyfed_notice", packet):
        return None
    shown = {row.get("source_id") for row in rows}
    names = [name for source, name in NYFED_NAMES if source in shown]
    if not names:
        return None
    data = f"{' and '.join(names)} data"
    return dict(before=f"The {data} is subject to the", link="Terms of Use", url=NYFED_TERMS,
                after=(f"posted at newyorkfed.org. The New York Fed is not responsible for publication of the {data} "
                       f"by {publisher}, does not sanction or endorse any particular republication, and has no "
                       "liability for your use."))


@_optional(lambda limitations, packet: limitations)
def name_absent(limitations, packet):
    """The page's limitations with ABSENT added to its one "Not collected" line; the list as it came with the flag off,
    and for a page that has no such line."""
    if not applies("absent_credit_liquidity", packet):
        return limitations
    return [item + "".join(f", {name}" for name in ABSENT if name not in item)
            if item.startswith(NOT_COLLECTED) else item for item in limitations]
