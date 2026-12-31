"""The Lab's participation digest, read by the Brief (`mi-participation-digest/1`, MI-CONVERGENCE-03 WP3).

The Market Lab measures constituent breadth (S&P 500, Nasdaq-100) and four relative spreads; the Brief does not. The
Lab writes one small digest per checkpoint; this module reads it, applies the reader gates, and produces either an
evidence block or "not measured", which is what the Brief says today. Flag `participation_digest`, off in production.

The digest is the Lab's reading on the Lab's price basis (Yahoo, its own baseline). It is shown beside the Brief's
own prints, labelled as the Lab's, and never subtracted from or blended with a Brief value: this module reads no Brief
price at all. Its rows are `page_only` and their source is not a permitted analyst source, so the analyst's context is
unchanged even with the flag on.

Reader gates (any failure -> "not measured"):
- `schema` is exactly `mi-participation-digest/1`; `source.producer` is `market-lab`;
- `session_date` equals the Brief's session date;
- `as_of` (ISO-8601 with offset) is not after the Brief checkpoint and not older than 20 minutes before it;
- `as_of` is not before that session's regular open (premarket breadth is invalid and must never be read);
- for SPX and NDX, `n`/`of` >= 0.90 with integer counts; every breadth figure and the four spreads are finite;
- the source identity is well formed (`record_sha256` 64 lowercase hex, `record_schema` a Lab observation schema,
  `checkpoint` a Lab checkpoint) and, when the Brief edition's checkpoint is known, the digest's checkpoint is the one
  that edition can use (OPEN_30M reads the Lab's OPEN30; nothing else is read in this scope).

`mi-participation-digest/2` (MI-CONVERGENCE-05) carries a time on every component. Its gates differ from /1 in one
way, chosen deliberately: future leakage anywhere refuses the whole digest (a component dated after the Brief's own
checkpoint shows the producer's cut was wrong, so none of the block is trusted), while a stale component, one below
90% coverage, a non-finite figure or one outside its plausible range (declared constants below, never clamped) is "not
measured" on its own and the others stand. /2 also refuses a digest whose `source.captured_at` (when the Lab's capture
began) is missing or after the checkpoint instant; the labels alone cannot show when prices were read, and the record
carries no fetch-completion time, so an admitted digest states that limit (`capture_limitation`). /1 is read exactly
as before by the attach path (with the same plausibility ranges), but the reading surface (`section`,
`carried_reference`) does not present a /1 digest as measured: it has one time for the whole block.
`section()` turns an admitted digest into the view the page renders (see its docstring).
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, time, timedelta
from pathlib import Path

from .evidence import ET, ROOT, metric_identity
from .observation_contract import finite
from .own_prints import previous

SCHEMA = "mi-participation-digest/1"
SCHEMA2 = "mi-participation-digest/2"
PRODUCER = "market-lab"
INDEXES = ("SPX", "NDX")
INDEX_NAMES = {"SPX": "S&P 500 constituents", "NDX": "Nasdaq-100 constituents"}
SPREADS = ("RSP/SPY", "QEW/QQQ", "SMH-QQQ", "IWM-SPY")
SPREAD_NAMES = {"RSP/SPY": "Equal-weight vs cap-weight S&P 500 (RSP minus SPY)",
                "QEW/QQQ": "Equal-weight vs cap-weight Nasdaq-100 (QEW minus QQQ)",
                "SMH-QQQ": "Semiconductors vs Nasdaq-100 (SMH minus QQQ)",
                "IWM-SPY": "Small caps vs S&P 500 (IWM minus SPY)"}
BREADTH_FIELDS = ("adv_pct", "median_pct")
COUNT_FIELDS = ("up_1pct", "down_1pct", "n", "of")
MAX_AGE = timedelta(minutes=20)
MIN_COVERAGE = 0.90
MIN_COVERAGE_PCT = 90
# Plausibility ranges (a figure outside them is a data error, never a reading; there is no clamping anywhere). A share
# is a percentage of members, so 0..100. An index fund's move in one session cannot honestly exceed the largest on
# record (the S&P 500's worst day was about -20.5%, 19 October 1987, and trading halts at -20%), so 25% is a bound
# no real session reaches; the same bound covers the member median and mean and a relative spread in pp. `of` is the
# index's requested membership: the S&P 500 holds about 503 listings and the Nasdaq-100 about 101, so a count more than
# 5% away is a different universe, not a measurement of this one.
SHARE_MAX_PCT = 100.0
MOVE_MAX_PCT = 25.0
NOMINAL_MEMBERS = {"SPX": 503, "NDX": 101}
MEMBERS_TOLERANCE = 0.05
# The equal-weight fund's own move is used only when it agrees with the stated spread to rounding (three figures each
# rounded to 0.01), otherwise it is not printed as an exact figure.
LEG_TOLERANCE_PP = 0.02
REGULAR_OPEN = time(9, 30)
NOT_MEASURED = "not measured"
MEASURED_TEXT = "Constituent participation: measured by the Market Lab (its own price basis)"
DEFAULT_PATH = ROOT / "data" / "participation" / "digest.json"
IDENTITY_SHA = re.compile(r"[0-9a-f]{64}")
IDENTITY_SCHEMA = re.compile(r"market-lab-observation/\d+")
# Lab record lanes whose own error flag makes the data a participation digest reads untrustworthy.
RECORD_LANES_READ = {"tape", "breadth"}
LAB_CHECKPOINTS = ("OPEN30", "MIDDAY", "CLOSE")
# The initial scope: the Brief's OPEN_30M edition (10:01 ET) can read the Lab's 10:00 OPEN30, nothing else. A CLOSE
# digest is timed after the Brief's own CLOSE_1M, so the not-after gate refuses it whatever is mapped here.
BRIEF_CHECKPOINTS = {"OPEN_30M": ("OPEN30",)}


def canonical(digest):
    """The digest's exact serialisation: sorted keys, compact separators, UTF-8."""
    return json.dumps(digest, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _instant(text):
    if not isinstance(text, str) or "T" not in text:
        return None
    try:
        when = datetime.fromisoformat(text)
    except ValueError:
        return None
    return when if when.utcoffset() is not None else None


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _identity_ok(digest):
    source = digest.get("source")
    return (isinstance(source, dict) and isinstance(source.get("record_sha256"), str)
            and IDENTITY_SHA.fullmatch(source["record_sha256"]) is not None
            and isinstance(source.get("record_schema"), str)
            and IDENTITY_SCHEMA.fullmatch(source["record_schema"]) is not None
            and digest.get("checkpoint") in LAB_CHECKPOINTS)


def _older_close(digest):
    """Whether the digest says its changes are measured from another close than the session before its own."""
    found = re.findall(r"\d{4}-\d{2}-\d{2}", digest["basis"]["baseline"])
    try:
        return bool(found) and set(found) != {previous(digest["session_date"])}
    except (KeyError, TypeError, ValueError):
        return False  # no session to compare with: E_SESSION_DATE speaks for it


def _bound(digest, brief_checkpoint):
    """The digest's checkpoint is one the Brief edition can read. Unknown Brief checkpoint (None) is not checked."""
    return brief_checkpoint is None or digest.get("checkpoint") in BRIEF_CHECKPOINTS.get(brief_checkpoint, ())


def breadth_in_range(index, block):
    """Whether one index's breadth block is plausible, given that every field is already a finite number or a count:
    a share in 0..100, a median and a mean member move within MOVE_MAX_PCT, tails and quoted count within the
    members, and `of` within MEMBERS_TOLERANCE of the index's nominal membership. No value is ever clamped."""
    n, of, up, down = block["n"], block["of"], block["up_1pct"], block["down_1pct"]
    nominal = NOMINAL_MEMBERS[index]
    mean = finite(block.get("eqw_mean_pct"))
    return (0.0 <= block["adv_pct"] <= SHARE_MAX_PCT and abs(block["median_pct"]) <= MOVE_MAX_PCT
            and (mean is None or abs(mean) <= MOVE_MAX_PCT) and 0 <= up <= n and 0 <= down <= n and up + down <= n
            and abs(of - nominal) * 100 <= MEMBERS_TOLERANCE * 100 * nominal)


def _equal_weight(item):
    """`(symbol, pct)` of the equal-weight fund's own move carried beside an index move, or None when absent or not
    a finite number."""
    leg = item.get("equal_weight") if isinstance(item, dict) else None
    pct = finite(leg.get("pct")) if isinstance(leg, dict) else None
    symbol = leg.get("symbol") if isinstance(leg, dict) else None
    return (symbol, pct) if pct is not None and isinstance(symbol, str) else None


def problems(digest, session_date, checkpoint_at, brief_checkpoint=None):
    """Sorted digest-level gate failures for a Brief session and checkpoint instant; empty means admitted. For /2 the
    components that fail on their own are not here: see `assess`."""
    if isinstance(digest, dict) and digest.get("schema") == SCHEMA2:
        return assess(digest, session_date, checkpoint_at, brief_checkpoint)[0]
    if not isinstance(digest, dict):
        return ["E_DIGEST"]
    found = set()
    if digest.get("schema") != SCHEMA:
        return ["E_SCHEMA"]
    if not isinstance(digest.get("source"), dict) or digest["source"].get("producer") != PRODUCER:
        found.add("E_PRODUCER")
    if not _identity_ok(digest):
        found.add("E_IDENTITY")
    if not _bound(digest, brief_checkpoint):
        found.add("E_CHECKPOINT_BINDING")
    if digest.get("session_date") != session_date:
        found.add("E_SESSION_DATE")
    as_of = _instant(digest.get("as_of"))
    if as_of is None:
        found.add("E_AS_OF")
    else:
        if as_of > checkpoint_at:
            found.add("E_AS_OF_AFTER_CHECKPOINT")
        elif as_of < checkpoint_at - MAX_AGE:
            found.add("E_AS_OF_STALE")
        local = as_of.astimezone(ET)
        if local.date().isoformat() == digest.get("session_date") and local.time() < REGULAR_OPEN:
            found.add("E_PREMARKET")
    basis = digest.get("basis")
    if not (isinstance(basis, dict) and isinstance(basis.get("price"), str) and basis["price"]
            and isinstance(basis.get("baseline"), str) and basis["baseline"]):
        found.add("E_BASIS")
    elif _older_close(digest):
        found.add("E_BASELINE_DATE")
    breadth = digest.get("breadth") if isinstance(digest.get("breadth"), dict) else {}
    for index in INDEXES:
        block = breadth.get(index)
        if not isinstance(block, dict):
            found.add(f"E_BREADTH:{index}")
            continue
        if any(finite(block.get(k)) is None for k in BREADTH_FIELDS) or not all(
                _count(block.get(k)) for k in COUNT_FIELDS):
            found.add(f"E_BREADTH:{index}")
            continue
        n, of = block["n"], block["of"]
        if of <= 0 or not 0 <= n <= of or n * 100 < MIN_COVERAGE_PCT * of:  # integer test: 90/100 is in
            found.add(f"E_COVERAGE:{index}")
        elif not breadth_in_range(index, block):
            found.add(f"E_RANGE:{index}")
    spreads = digest.get("spreads_pp") if isinstance(digest.get("spreads_pp"), dict) else {}
    if any(finite(spreads.get(name)) is None for name in SPREADS):
        found.add("E_SPREADS")
    elif any(abs(spreads[name]) > MOVE_MAX_PCT for name in SPREADS):
        found.add("E_RANGE:spreads")
    return sorted(found)


def _component_list(digest):
    """`(name, item)` for every /2 component, whether or not it is well formed."""
    out = []
    for group, names in (("breadth", INDEXES), ("spreads", SPREADS), ("index_moves", INDEXES)):
        block = digest.get(group) if isinstance(digest.get(group), dict) else {}
        out.extend((f"{group}:{name}", block.get(name)) for name in names)
    return out


def assess(digest, session_date, checkpoint_at, brief_checkpoint=None):
    """Gates for a /2 digest: `(refused, not_measured)`. `refused` holds digest-level codes (empty: admitted);
    `not_measured` maps a component name (`breadth:SPX`, `spreads:RSP/SPY`, `index_moves:NDX`) to its own codes.
    Future leakage and an inconsistent or missing component time refuse the whole digest; staleness, coverage and
    non-finite figures leave that component alone not measured."""
    if not isinstance(digest, dict) or digest.get("schema") != SCHEMA2:
        return ["E_SCHEMA"], {}
    refused = set()
    if not isinstance(digest.get("source"), dict) or digest["source"].get("producer") != PRODUCER:
        refused.add("E_PRODUCER")
    if digest.get("session_date") != session_date:
        refused.add("E_SESSION_DATE")
    if not _identity_ok(digest):
        refused.add("E_IDENTITY")
    if not _bound(digest, brief_checkpoint):
        refused.add("E_CHECKPOINT_BINDING")
    lanes = digest["source"].get("record_errors") if isinstance(digest.get("source"), dict) else None
    if lanes is not None and not (isinstance(lanes, list) and all(isinstance(x, str) for x in lanes)):
        refused.add("E_IDENTITY")
    elif lanes and RECORD_LANES_READ & set(lanes):
        refused.add("E_RECORD_ERROR")
    basis = digest.get("basis")
    if not (isinstance(basis, dict) and isinstance(basis.get("price"), str) and basis["price"]
            and isinstance(basis.get("baseline"), str) and basis["baseline"]):
        refused.add("E_BASIS")
    elif _older_close(digest):
        refused.add("E_BASELINE_DATE")
    times = {}
    for name, item in _component_list(digest):
        at = _instant(item.get("as_of")) if isinstance(item, dict) else None
        if at is None:
            refused.add("E_AS_OF")
        else:
            times[name] = at
    source = digest["source"] if isinstance(digest.get("source"), dict) else {}
    captured = _instant(source.get("captured_at"))
    if captured is None:
        refused.add("E_CAPTURED_AT")           # the record cannot show when its prices were read
    elif captured > checkpoint_at:
        refused.add("E_CAPTURED_AFTER_CHECKPOINT")   # the capture began after the checkpoint instant
    if times:
        if min(times.values()) != _instant(digest.get("as_of_oldest")) or max(times.values()) != _instant(
                digest.get("as_of_newest")):
            refused.add("E_AS_OF_RANGE")
        if any(at > checkpoint_at for at in times.values()):
            refused.add("E_AS_OF_AFTER_CHECKPOINT")
        for at in times.values():
            local = at.astimezone(ET)
            if local.date().isoformat() == digest.get("session_date") and local.time() < REGULAR_OPEN:
                refused.add("E_PREMARKET")
    missing = {}
    if not refused:
        for name, at in times.items():
            group, key = name.split(":", 1)
            item, codes = digest[group][key], set()
            if at < checkpoint_at - MAX_AGE:
                codes.add("E_AS_OF_STALE")
            if group == "breadth":
                n, of = item.get("n"), item.get("of")
                if not (_count(n) and _count(of) and of > 0 and 0 <= n <= of and n * 100 >= MIN_COVERAGE_PCT * of):
                    codes.add("E_COVERAGE")
                if any(finite(item.get(k)) is None for k in BREADTH_FIELDS) or not all(
                        _count(item.get(k)) for k in ("up_1pct", "down_1pct")):
                    codes.add("E_BREADTH")
                elif "E_COVERAGE" not in codes and not breadth_in_range(key, item):
                    codes.add("E_RANGE")
            else:
                value = finite(item.get("pp" if group == "spreads" else "pct"))
                if value is None:
                    codes.add("E_NUMBER")
                elif abs(value) > MOVE_MAX_PCT:
                    codes.add("E_RANGE")
                elif group == "index_moves" and item.get("equal_weight") is not None:
                    leg = _equal_weight(item)
                    if leg is None:
                        codes.add("E_NUMBER")
                    elif abs(leg[1]) > MOVE_MAX_PCT:
                        codes.add("E_RANGE")
            if codes:
                missing[name] = sorted(codes)
    return sorted(refused), missing


def read(path=None):
    """`(digest, None)` or `(None, reason)`; an absent or unreadable file is "not measured", never an error."""
    path = Path(path or DEFAULT_PATH)
    try:
        raw = path.read_bytes()
    except OSError:
        return None, "no digest"
    try:
        return json.loads(raw.decode("utf-8")), None
    except (UnicodeDecodeError, ValueError):
        return None, "digest is not valid JSON"


def _row(ident, topic, metric, value, unit, baseline, digest, read_at, observed_at=None, **extra):
    row = dict(id=ident, topic=topic, metric=metric, value=value, unit=unit, baseline=baseline,
               frequency="intraday", observed_at=observed_at or digest["as_of"], retrieved_at=read_at,
               source_id=PRODUCER,
               status="AVAILABLE", reason="", freshness="LIVE", expected_freshness="LIVE", magnitude="NEUTRAL",
               page_only=True, price_basis=f"market_lab:{digest['basis']['price']}",
               digest_sha256=hashlib.sha256(canonical(digest)).hexdigest(), **extra)
    row["identity"] = metric_identity(row)
    return row


def evidence_rows(digest, read_at):
    """The admitted digest as evidence rows: advancers share and median member per index, and the four spreads.
    The ±1% counts and coverage ride on the advancers row. Values are the Lab's, unrounded and unconverted."""
    baseline = f"Market Lab: {digest['basis']['baseline']}"
    rows = []
    for index in INDEXES:
        block = digest["breadth"][index]
        key = index.lower()
        rows.append(_row(f"participation-{key}-advancers", INDEX_NAMES[index], "advancers share", block["adv_pct"],
                         "% of members", baseline, digest, read_at, coverage_n=block["n"], coverage_of=block["of"],
                         up_1pct=block["up_1pct"], down_1pct=block["down_1pct"]))
        rows.append(_row(f"participation-{key}-median", INDEX_NAMES[index], "median member change",
                         block["median_pct"], "% median member change", baseline, digest, read_at,
                         coverage_n=block["n"], coverage_of=block["of"]))
    for name in SPREADS:
        slug = name.lower().replace("/", "-")
        rows.append(_row(f"participation-spread-{slug}", SPREAD_NAMES[name], "Lab relative spread",
                         digest["spreads_pp"][name], "pp", baseline, digest, read_at))
    return rows


def evidence_rows_v2(digest, read_at, skip=()):
    """The /2 digest's measured components as evidence rows (same ids and shape as /1), each at its own time."""
    baseline = f"Market Lab: {digest['basis']['baseline']}"
    rows = []
    for index in INDEXES:
        if f"breadth:{index}" in skip:
            continue
        block = digest["breadth"][index]
        key, at = index.lower(), block["as_of"]
        rows.append(_row(f"participation-{key}-advancers", INDEX_NAMES[index], "advancers share", block["adv_pct"],
                         "% of members", baseline, digest, read_at, at, coverage_n=block["n"], coverage_of=block["of"],
                         up_1pct=block["up_1pct"], down_1pct=block["down_1pct"]))
        rows.append(_row(f"participation-{key}-median", INDEX_NAMES[index], "median member change",
                         block["median_pct"], "% median member change", baseline, digest, read_at, at,
                         coverage_n=block["n"], coverage_of=block["of"]))
    for name in SPREADS:
        if f"spreads:{name}" in skip:
            continue
        item = digest["spreads"][name]
        rows.append(_row(f"participation-spread-{name.lower().replace('/', '-')}", SPREAD_NAMES[name],
                         "Lab relative spread", item["pp"], "pp", baseline, digest, read_at, item["as_of"]))
    return rows


def _producer(digest):
    source = digest.get("source") if isinstance(digest, dict) and isinstance(digest.get("source"), dict) else {}
    return dict(origin=source.get("origin") or "unrecorded", host=source.get("host"), run=source.get("run"),
                captured_at=source.get("captured_at"), delay_min=source.get("delay_min"),
                record_schema=source.get("record_schema"), record_sha256=source.get("record_sha256"),
                digest_schema=digest.get("schema") if isinstance(digest, dict) else None)


def block(digest, session_date, checkpoint_at, read_at=None, reason=None, brief_checkpoint=None):
    """The participation block: `measured` with rows, or `not_measured` with the reasons. Never raises."""
    if digest is None:
        return dict(status="not_measured", text=f"Constituent participation: {NOT_MEASURED}",
                    reasons=[reason or "no digest"], rows=[])
    if isinstance(digest, dict) and digest.get("schema") == SCHEMA2:
        refused, missing = assess(digest, session_date, checkpoint_at, brief_checkpoint)
        measured = [n for n, _ in _component_list(digest)] if not refused else []
        if refused or len(missing) == len(measured):
            reasons = refused or sorted({c for codes in missing.values() for c in codes})
            return dict(status="not_measured", text=f"Constituent participation: {NOT_MEASURED}", reasons=reasons,
                        rows=[], producer=_producer(digest))
        rows = evidence_rows_v2(digest, read_at or checkpoint_at.isoformat(), skip=set(missing))
        return dict(status="measured", text=MEASURED_TEXT,
                    reasons=[], rows=rows, checkpoint=digest.get("checkpoint"), as_of=digest["as_of_oldest"],
                    as_of_oldest=digest["as_of_oldest"], as_of_newest=digest["as_of_newest"],
                    source=dict(digest["source"]), basis=dict(digest["basis"]), producer=_producer(digest),
                    not_measured_components={k: v for k, v in sorted(missing.items())})
    failed = problems(digest, session_date, checkpoint_at, brief_checkpoint)
    if failed:
        return dict(status="not_measured", text=f"Constituent participation: {NOT_MEASURED}", reasons=failed,
                    rows=[], producer=_producer(digest))
    rows = evidence_rows(digest, read_at or checkpoint_at.isoformat())
    return dict(status="measured", text=MEASURED_TEXT,
                reasons=[], rows=rows, checkpoint=digest.get("checkpoint"), as_of=digest["as_of"],
                source=dict(digest["source"]), basis=dict(digest["basis"]), producer=_producer(digest))


def attach(packet, path=None, read_at=None):
    """Flag `participation_digest`: record the block as `packet["participation"]` and, when measured, append its
    rows to `packet["derived"]` (page-only, Lab source). With no digest the Brief keeps saying "not measured". The
    edition's own checkpoint (when the packet states one) binds the digest's checkpoint, and the producer that wrote
    the digest is recorded with the block."""
    from .evidence import timestamp

    checkpoint_at = timestamp(packet["run"]["target_time"])
    digest, reason = read(path)
    result = block(digest, packet["run"]["session"]["date"], checkpoint_at, read_at, reason,
                   brief_checkpoint=packet["run"].get("checkpoint"))
    packet["participation"] = {k: v for k, v in result.items() if k != "rows"}
    packet["participation"]["row_ids"] = [row["id"] for row in result["rows"]]
    existing = {row["id"] for row in packet.get("derived", [])}
    packet.setdefault("derived", []).extend(row for row in result["rows"] if row["id"] not in existing)
    return packet


# --- the page view ----------------------------------------------------------------------------------------------------
# One deterministic, versioned reading of an index's direction against its breadth. Every threshold is a declared
# constant; the rule is described on the page in plain words (RULE_TEXT). It reads only the Lab's own figures: the
# index fund's move (SPY, QQQ) comes from the same tape frame as the spreads, never from a Brief print.
# /2: a fund on an ex-date is judged only where its payout cannot matter. /3: so is one whose dates are not known, SPY
# on every day after its dates end, QQQ late in the months it pays in.
RULE_VERSION = "participation-rule/3"
DIRECTION_BAND_PCT = 0.10      # |index move| below this is flat
WEAK_BREADTH_PCT = 40.0        # share of members rising at or below this is weak
STRONG_BREADTH_PCT = 60.0      # at or above this is strong
CONCENTRATION_PP = 0.25        # equal-weight minus cap-weight beyond +/- this is not "in line"
DISPERSION_WIDE_PCT = 50.0     # share of members beyond +/-1% at or above this is wide
DISPERSION_TIGHT_PCT = 20.0    # at or below this is tight
# On its ex-date a fund's move holds the fall by its payout, and no feed here says how much that is (the Lab's prior
# close takes a payout in only from the next session). A listed fund's move is therefore a range, from the move shown to
# that plus this much; a reading that is not the same over the whole range is not judged. SPY's December 2026 payout was
# 0.33% of its price; this is a little under twice that. It is a bound, not an estimate, and is never shown as one.
PAYOUT_MAX_PCT = 0.60
# QQQ's issuer's dates were never held. To leave it open on every day would silence it: a gap to the equal-weight fund
# that is in line could never be called so, and its direction was within reach of a payout on 6 of 34 openings (Nov 3 -
# Dec 22 2026). It pays once a quarter, and the two dates known to us are Sep 21 and Dec 21 2026, so only the second
# half of these months is left open. A payout at any other time would not be seen.
PAYOUT_MONTHS, PAYOUT_FROM_DAY = ("03", "06", "09", "12"), "15"
# RSP holds the members at equal weights, so it moves with the Lab's own mean member move: in 110 readings near 10:00
# (Oct 7 - Dec 17 2026) RSP minus that mean had a spread of 0.14 and fell below -0.21 on one session (Nov 23, SPY +4.6).
# A larger lag means that RSP's move holds something else, such as a payout the table does not list. QEW follows its
# members too loosely (spread 0.50) for the same check.
RSP_LAG_PP = 0.30
MINUS = "\N{MINUS SIGN}"
VIEW_NAMES = {"SPX": "S&P 500", "NDX": "Nasdaq-100"}
PROXY = {"SPX": "SPY", "NDX": "QQQ"}
EQUAL_WEIGHT_FUND = {"SPX": ("RSP/SPY", "RSP", "SPY"), "NDX": ("QEW/QQQ", "QEW", "QQQ")}
RULE_TEXT = (
    "How this is read: the direction of the Lab's own index fund (SPY for the S&P 500, QQQ for the Nasdaq-100; a move "
    f"smaller than {DIRECTION_BAND_PCT:.2f}% counts as flat) against the share of members rising "
    f"({WEAK_BREADTH_PCT:.0f}% or fewer is weak, {STRONG_BREADTH_PCT:.0f}% or more is strong). A rising index with "
    "weak breadth, or a falling one with strong breadth, is a divergence; direction and breadth that agree are a "
    f"confirmation. Concentration compares the equal-weight fund with the cap-weight fund; a gap under "
    f"{CONCENTRATION_PP:.2f} percentage points is in line. On a day a fund is listed to trade without a payout, a "
    "reading its payout could change is not judged. The issuer's dates are held for SPY; once they end, every day is "
    "treated so. For QQQ none are held, and it is treated so from the 15th of March, June, September and December to "
    "the end of the month; for the equal-weight funds none are held either, and that is not allowed for. "
    f"Rule {RULE_VERSION}. It does not use the median stock minus "
    "the index, which mostly follows semiconductors rather than the market.")
REASON_TEXT = {
    "no digest": "no Market Lab reading reached this edition",
    "digest is not valid JSON": "the Market Lab reading could not be read",
    "E_SCHEMA": "the Market Lab reading is in a format this edition does not know",
    "E_PRODUCER": "the reading is not from the Market Lab",
    "E_SESSION_DATE": "the Market Lab reading is for another session",
    "E_AS_OF": "a part of the Market Lab reading carries no usable time",
    "E_AS_OF_RANGE": "the Market Lab reading's stated times do not match its parts",
    "E_AS_OF_AFTER_CHECKPOINT": "part of the Market Lab reading is timed after this edition, so none of it is used",
    "E_AS_OF_STALE": "the Market Lab reading is more than 20 minutes older than this edition",
    "E_PREMARKET": "the Market Lab reading is from before the regular open",
    "E_BASIS": "the Market Lab reading does not state its price basis",
    "E_BASELINE_DATE": "its changes are not measured from the prior session's close",
    "E_IDENTITY": "the Market Lab reading does not identify its source record",
    "E_RECORD_ERROR": "the Market Lab's own record flags an error in the data this reading uses",
    "E_CHECKPOINT_BINDING": "the Market Lab reading is for a checkpoint this edition does not use",
    "E_SPREADS": "the Market Lab reading carries no relative spreads",
    "E_NUMBER": "a figure in the Market Lab reading is missing or not a number",
    "E_BREADTH": "the Market Lab's breadth figures are incomplete",
    "E_COVERAGE": "fewer than 90% of the index's members were quoted",
    "E_RANGE": "a figure in the Market Lab reading is outside any plausible range",
    "E_CAPTURED_AT": "the Market Lab reading does not say when its capture began, so it cannot be shown to predate "
                     "this edition",
    "E_CAPTURED_AFTER_CHECKPOINT": "the Market Lab began its capture after this edition's checkpoint, so none of "
                                   "it is used",
    "E_NO_COMPONENT_TIMES": "the digest does not carry a time per component",
}


def direction(move_pct):
    """`up`, `down` or `flat` for an index move in percent; None when there is no move."""
    if move_pct is None:
        return None
    return "up" if move_pct >= DIRECTION_BAND_PCT else "down" if move_pct <= -DIRECTION_BAND_PCT else "flat"


def breadth_class(adv_pct):
    """`weak` (at or below WEAK_BREADTH_PCT), `strong` (at or above STRONG_BREADTH_PCT) or `mixed`."""
    return "weak" if adv_pct <= WEAK_BREADTH_PCT else "strong" if adv_pct >= STRONG_BREADTH_PCT else "mixed"


_NEITHER = "and breadth is neither strong nor weak"
VERDICTS = {
    ("up", "strong"): ("confirmed", "Broad advance", "the index is up and most members are rising"),
    ("up", "weak"): ("divergent", "Narrow advance", "the index is up while few members are rising"),
    ("up", "mixed"): ("mixed", "Advance without clear breadth", f"the index is up {_NEITHER}"),
    ("down", "weak"): ("confirmed", "Broad decline", "the index is down and few members are rising"),
    ("down", "strong"): ("divergent", "Narrow decline", "the index is down while most members are rising"),
    ("down", "mixed"): ("mixed", "Decline without clear breadth", f"the index is down {_NEITHER}"),
    ("flat", "strong"): ("divergent", "Flat index, strong breadth underneath",
                         "the index is flat while most members are rising"),
    ("flat", "weak"): ("divergent", "Flat index, weak breadth underneath",
                       "the index is flat while few members are rising"),
    ("flat", "mixed"): ("mixed", "Flat index, mixed breadth", f"the index is flat {_NEITHER}"),
}


def _over(move_pct, reading, listed):
    """`reading` of a fund's move, or None when the fund is on an ex-date and the answer depends on its payout."""
    found = {reading(move_pct), reading(move_pct + (PAYOUT_MAX_PCT if listed else 0.0))}
    return found.pop() if len(found) == 1 else None


def payouts(packet, digest, index):
    """`{fund: why}` for the two funds of one index whose move may hold a payout's fall this session."""
    from . import ex_dates, payout_coverage
    from .evidence import timestamp

    _, equal, cap = EQUAL_WEIGHT_FUND[index]
    run = packet["run"]
    out = {fund: "listed" for fund in ex_dates.listed(run["session"]["date"], timestamp(run["target_time"]),
                                                      {equal, cap})}
    # A fund whose dates have ended, or were never held, is not known to be free of a payout (MI-CHRISTMAS-04).
    day = run["session"]["date"]
    known = payout_coverage.standing(cap, day, timestamp(run["target_time"]))
    if known["state"] == payout_coverage.UNKNOWN:
        if known.get("ended"):
            out.setdefault(cap, "ended")
        elif day[5:7] in PAYOUT_MONTHS and day[8:] >= PAYOUT_FROM_DAY:
            out.setdefault(cap, "unknown")
    leg = _equal_weight((digest.get("index_moves") or {}).get(index) or {})
    mean = finite(((digest.get("breadth") or {}).get(index) or {}).get("eqw_mean_pct"))
    if equal == "RSP" and leg is not None and leg[0] == equal and mean is not None and round(
            leg[1] - mean, 4) <= -RSP_LAG_PP:
        out.setdefault(equal, "lag")
    return out


def payout_note(found, unjudged):
    """The plain sentence for one index, or "". `found` is `payouts`; `unjudged` what was left open because of it."""
    if not unjudged:
        return ""
    listed = [fund for fund, why in found.items() if why == "listed"]
    parts = []
    if listed:
        parts.append(f"{' and '.join(listed)} {'was' if len(listed) == 1 else 'were'} listed to begin trading without "
                     "a payout this session, which lowers the price whatever the market does")
    if ended := [fund for fund, why in found.items() if why == "ended"]:
        parts.append(f"the payout dates we hold for {' and '.join(ended)} have run out, so a payout this session is "
                     "possible")
    if unknown := [fund for fund, why in found.items() if why == "unknown"]:
        parts.append(f"we hold no payout dates for {' and '.join(unknown)} from its issuer, and a payout is due late "
                     "in this month, so one this session is possible")
    if found.get("RSP") == "lag":
        parts.append("RSP fell behind its own members by more than it normally does, which a payout would explain")
    return f"{'; '.join(parts)}. Not judged here for that reason: {'; '.join(unjudged)}."


def verdict(move_pct, adv_pct):
    """The rule's reading: `{key, label, because, direction, breadth}`. `key` is confirmed, divergent, mixed or
    not_determined (no index move, so direction cannot be judged)."""
    way = direction(move_pct)
    if way is None or adv_pct is None:
        return dict(key="not_determined", label="Direction not measured", direction=way, breadth=None,
                    because="the digest carries no move for the index fund, so direction cannot be set against breadth")
    level = breadth_class(adv_pct)
    key, label, because = VERDICTS[(way, level)]
    return dict(key=key, label=label, because=because, direction=way, breadth=level)


def concentration(spread_pp):
    """Equal-weight fund minus cap-weight fund, in pp: `large_weights_led`, `equal_weight_led` or `in_line`."""
    if spread_pp is None:
        return dict(key="not_measured", text="Concentration not measured", spread_pp=None)
    key = ("large_weights_led" if spread_pp <= -CONCENTRATION_PP
           else "equal_weight_led" if spread_pp >= CONCENTRATION_PP else "in_line")
    return dict(key=key, spread_pp=spread_pp)


def dispersion(block_):
    """Members beyond +/-1% against the index's members: `wide`, `moderate` or `tight`. The full distribution
    (a standard deviation) is not in the record, so only the tails are described."""
    n, up, down = block_["n"], block_["up_1pct"], block_["down_1pct"]
    share = 100.0 * (up + down) / n
    key = "wide" if share >= DISPERSION_WIDE_PCT else "tight" if share <= DISPERSION_TIGHT_PCT else "moderate"
    return dict(key=key, share_pct=share, up_1pct=up, down_1pct=down, n=n)


def _signed(value, places=2, unit="%"):
    value = round(value, places)
    if value == 0:
        return f"{0:.{places}f}{unit}" if unit == "%" else f"{0:.{places}f} {unit}"
    sign = MINUS if value < 0 else "+"
    return f"{sign}{abs(value):.{places}f}{unit}" if unit == "%" else f"{sign}{abs(value):.{places}f} {unit}"


def _clock(at, seconds=False):
    from .schedule import VANCOUVER, VANCOUVER_LABEL

    face = "%-I:%M:%S %p" if seconds else "%-I:%M %p"
    return f"{at.astimezone(ET):{face}} ET ({at.astimezone(VANCOUVER):{face}} {VANCOUVER_LABEL})"


def _span(seconds):
    seconds = max(0, round(seconds))
    return f"{seconds} second{'' if seconds == 1 else 's'}" if seconds < 120 else f"{round(seconds / 60, 1):g} minutes"


def capture_limitation(digest, checkpoint_at):
    """What the record cannot show about when its prices were read, as a machine-readable limitation, or None when
    the digest states no usable capture time (the gates refuse such a digest first). `captured_at` is the moment the
    Lab's process started; its downloads follow it and their completion is not recorded. So a capture that began
    shortly before the checkpoint may still have fetched after it, and the record cannot say. No margin is assumed."""
    source = digest.get("source") if isinstance(digest, dict) and isinstance(digest.get("source"), dict) else {}
    captured = _instant(source.get("captured_at"))
    if captured is None:
        return None
    lead = (checkpoint_at - captured).total_seconds()
    text = (f"The record states when the Lab's capture began, {_clock(captured, True)}, {_span(lead)} before the "
            "checkpoint, not when each price was read, so it cannot show that every price was read before the "
            "checkpoint.")
    return dict(code="FETCH_END_NOT_RECORDED", scope="record", captured_at=captured.isoformat(),
                seconds_before_checkpoint=round(lead, 1), clock=_clock(captured, True), text=text)


def _reason_text(codes, reason=None):
    if not codes:
        return REASON_TEXT.get(reason, "no Market Lab reading reached this edition")
    parts = []
    for code in codes:
        text = REASON_TEXT.get(code.split(":")[0], f"the Market Lab reading failed a check ({code})")
        if text not in parts:
            parts.append(text)
    return "; ".join(parts)


def _component_name(component):
    group, key = component.split(":", 1)
    if group == "breadth":
        return f"{VIEW_NAMES[key]} breadth"
    if group == "index_moves":
        return f"the Lab's {PROXY[key]} move"
    return f"the {key.replace('/', ' against ').replace('-', ' minus ')} spread"


def _members(count, name):
    return f"{count} {name} member{'' if count == 1 else 's'}"


def _limitation_text(item):
    code, scope = item.get("code"), item.get("scope")
    name = VIEW_NAMES.get(scope, scope)
    if code == "QUOTES_FORWARD_FILLED":
        return (f"{_members(item['count'], name)} had a last quote older than the frame time "
                f"(oldest {item['oldest'][11:16]} ET).")
    if code == "QUOTES_MISSING":
        verb = "was" if item["count"] == 1 else "were"
        return f"{_members(item['count'], name)} had no quote and {verb} not counted."
    if code == "QUOTE_TIMES_NOT_RECORDED":
        return f"The {name} quote times were not recorded, so stale quotes cannot be counted."
    if code == "COLLECTED_LATE":
        return f"The Lab collected this reading {item['delay_min']:g} minutes after its schedule."
    if code == "TAPE_SINGLE_FRAME":
        return "The spreads and index moves share one frame time; the Lab stores no time per fund."
    if code == "REGULAR_SESSION_CLOSE_NOT_RECORDED":
        return "The record carries no regular-session close, so the close-basis spreads are not measured."
    return f"{code} ({scope})."


def _origin_text(origin):
    if origin == "github-lab":
        return "GitHub Lab collection"
    if isinstance(origin, str) and origin.startswith("host:"):
        return f"collected on {origin[5:]}"
    return "collection host not recorded in the record"


def _price_text(price):
    return {"yahoo_5m_regular": "Yahoo 5-minute bars, regular session"}.get(price, price)


def _move_words(pct):
    """A fund's move in words: `fell 0.47%`, `rose 0.20%` or `was flat (+0.09%)`."""
    way = direction(pct)
    if way == "flat":
        return f"was flat ({_signed(pct)})"
    return f"{'rose' if way == 'up' else 'fell'} {abs(round(pct, 2)):.2f}%"


# What the figures show, by the cap-weight fund's direction and by which fund was ahead. Only the Lab's own figures;
# no cause. `_BOTH` is for an equal-weight leg that moved the same way as the cap-weight fund; `_RELATIVE` is for
# when only the gap is known, so it says who did better or worse and not how far either moved.
_BOTH = {
    ("down", "large_weights_led"): "the largest weights fell less than the typical member, so the index understates "
                                   "the decline.",
    ("down", "equal_weight_led"): "the largest weights fell more than the typical member, so the index overstates "
                                  "the decline.",
    ("up", "large_weights_led"): "the largest weights rose more than the typical member, so the index overstates "
                                 "the advance.",
    ("up", "equal_weight_led"): "the largest weights rose less than the typical member, so the index understates "
                                "the advance.",
}
_RELATIVE = {
    ("down", "large_weights_led"): "the largest weights did better than the typical member, so the index understates "
                                   "the decline.",
    ("down", "equal_weight_led"): "the largest weights did worse than the typical member, so the index overstates "
                                  "the decline.",
    ("up", "large_weights_led"): "the largest weights did better than the typical member, so the index overstates "
                                 "the advance.",
    ("up", "equal_weight_led"): "the largest weights did worse than the typical member, so the index understates "
                                "the advance.",
}
_FLAT = {
    "large_weights_led": "the largest weights did better than the typical member, so the flat index hides weaker "
                         "members.",
    "equal_weight_led": "the largest weights did worse than the typical member, so the flat index hides stronger "
                        "members.",
}
_OPPOSITE = ("the two moved in opposite directions, so the index move does not show the typical member's "
             "direction.")
_APART = ("the typical member did not move with the index, so the index move does not show how the typical member "
          "fared.")


def _tail(key, way, equal_way):
    """The closing clause of the concentration line; `equal_way` is the equal-weight fund's direction, or None when
    only the spread is known."""
    if way == "flat":
        return _FLAT[key]
    if equal_way is None:
        return _RELATIVE[(way, key)]
    if equal_way == way:
        return _BOTH[(way, key)]
    return _OPPOSITE if equal_way != "flat" else _APART


def concentration_sentence(key, spread_pp, move_pct, cap, equal, equal_move_pct=None):
    """The concentration line for one index. `spread_pp` is equal-weight minus cap-weight, `move_pct` the cap-weight
    fund's own move in the same frame, `equal_move_pct` the equal-weight fund's own move when the digest carries it.
    Both legs are printed only as the Lab states them: the equal-weight leg is never derived from the spread (the
    two are rounded separately), so without it the line gives the gap and says who did better, not by how much each
    moved. Direction-aware: in a decline a cap-weight fund ahead means the largest weights fell less, not that they
    carried the move; when the two moved in opposite directions it says so and what the index move does not show."""
    if key == "not_measured" or spread_pp is None:
        return f"Equal-weight against cap-weight ({equal} against {cap}): not measured."
    gap = f"{abs(spread_pp):.2f} pp"
    if move_pct is None:   # the spread alone: which fund was ahead, with no claim about direction
        if key == "in_line":
            return (f"The equal-weight fund ({equal}) and the cap-weight fund ({cap}) were within "
                    f"{CONCENTRATION_PP:.2f} pp of each other ({_signed(spread_pp, 2, 'pp')}); the Lab's {cap} move "
                    "itself is not measured.")
        first, second = (("cap-weight", cap), ("equal-weight", equal)) if key == "large_weights_led" else (
            ("equal-weight", equal), ("cap-weight", cap))
        return (f"The {first[0]} fund ({first[1]}) was ahead of the {second[0]} fund ({second[1]}) by {gap}; the "
                f"Lab's {cap} move itself is not measured.")
    cap_leg = f"{cap} {_move_words(move_pct)}"
    if equal_move_pct is not None:
        equal_leg = f"the equal-weight fund ({equal}) {_move_words(equal_move_pct)}"
        joiner = "and" if key == "in_line" else "while"
    elif key == "in_line":
        return (f"{cap_leg}; the equal-weight fund ({equal}) was within {CONCENTRATION_PP:.2f} pp of it "
                f"({_signed(spread_pp, 2, 'pp')}).")
    else:
        word = "trailed" if key == "large_weights_led" else "led"
        equal_leg = f"the equal-weight fund ({equal}) {word} it by {gap}"
        joiner = "and"
    if key == "in_line":
        return f"{cap_leg} {joiner} {equal_leg}: within {CONCENTRATION_PP:.2f} pp of each other."
    way = direction(move_pct)
    equal_way = direction(equal_move_pct) if equal_move_pct is not None else None
    return f"{cap_leg} {joiner} {equal_leg}: {_tail(key, way, equal_way)}"


def _index_view(index, digest, missing, found=None):
    """The view of one index: figures as numbers and display strings, its components' clocks, the rule's reading.
    `found` is `payouts`: a reading that the payout of a fund named there could change is left open, and says so."""
    found = found or {}
    v2 = digest.get("schema") == SCHEMA2
    name = VIEW_NAMES[index]
    block_ = digest["breadth"][index]
    out = dict(key=index, name=name, proxy=PROXY[index], status="measured", reason="", sentence="")
    if f"breadth:{index}" in missing:
        out.update(status="not_measured", reason=_reason_text(missing[f"breadth:{index}"]),
                   sentence=f"{name}: not measured; {_reason_text(missing[f'breadth:{index}'])}.")
        return out
    as_of = _instant(block_["as_of"] if v2 else digest["as_of"])
    move = None
    if v2 and f"index_moves:{index}" not in missing:
        move = digest["index_moves"][index].get("pct")
    spread_name = EQUAL_WEIGHT_FUND[index][0]
    spread = None
    if v2 and f"spreads:{spread_name}" not in missing:
        spread = digest["spreads"][spread_name].get("pp")
    elif not v2:
        spread = digest["spreads_pp"].get(spread_name)
    fund, equal, cap = EQUAL_WEIGHT_FUND[index]
    reading, carried, unjudged = verdict(move, block_["adv_pct"]), concentration(spread), []
    if move is not None and _over(move, direction, cap in found) is None:
        reading = dict(key="not_determined", label="Direction not judged", direction=None, breadth=reading["breadth"],
                       because=f"{cap}'s move may be its payout")
        unjudged.append(f"whether the index itself rose or fell ({cap})")
    # The sentence about the gap says that the index rose or fell, so it goes with the direction. (The issuers often pay
    # on one day, and no date is held for the equal-weight funds.)
    if spread is not None and (unjudged or len({concentration(spread + a * PAYOUT_MAX_PCT - b * PAYOUT_MAX_PCT)["key"]
                                   for a in {0, int(equal in found)} for b in {0, int(cap in found)}}) > 1):
        carried = dict(key="not_judged", spread_pp=spread)
        unjudged.append(f"the gap between {equal} and {cap}")
    tails = dispersion(block_)
    out.update(
        adv_pct=block_["adv_pct"], adv_display=f"{block_['adv_pct']:.1f}%", at=max(0.0, min(100.0, block_["adv_pct"])),
        median_pct=block_["median_pct"], median_display=_signed(block_["median_pct"]),
        eqw_mean_display=(_signed(block_["eqw_mean_pct"]) if finite(block_.get("eqw_mean_pct")) is not None else None),
        coverage=dict(n=block_["n"], of=block_["of"], display=f"{block_['n']} of {block_['of']}"),
        up_1pct=block_["up_1pct"], down_1pct=block_["down_1pct"], as_of=as_of.isoformat(), clock=_clock(as_of),
        move=(dict(pct=move, display=_signed(move), symbol=PROXY[index], tone=direction(move),
                   as_of=digest["index_moves"][index]["as_of"] if v2 else None) if move is not None else None),
        verdict=reading, concentration=carried, dispersion=tails)
    leg = _equal_weight(digest["index_moves"][index]) if v2 and f"index_moves:{index}" not in missing else None
    equal_move = None
    if leg is not None and move is not None and spread is not None and leg[0] == equal and abs(
            (leg[1] - move) - spread) <= LEG_TOLERANCE_PP:
        equal_move = leg[1]
    carried["equal_move_pct"] = equal_move
    out["payout_note"] = payout_note(found, unjudged)
    carried["text"] = "" if carried["key"] == "not_judged" else concentration_sentence(
        carried["key"], spread, move, cap, equal, equal_move)
    if carried["key"] != "not_measured":
        carried["display"] = _signed(spread, 2, "pp")
    tails["text"] = (f"{tails['share_pct']:.0f}% of the {tails['n']} members moved more than 1% either way "
                     f"({tails['up_1pct']} up, {tails['down_1pct']} down); the spread of moves is {tails['key']}.")
    move_part = f"; the Lab's {PROXY[index]} {_signed(move)}" if move is not None else ""
    out["sentence"] = f"{name}: {reading['label']} ({block_['adv_pct']:.1f}% of members rising{move_part})."
    return out


def _values(i):
    """The exact figures of one measured index, each with the clock of the component it came from."""
    clock, name = i["clock"], i["name"]
    rising = f"{i['adv_display']} of {i['coverage']['display']}"
    out = [dict(label=f"{name} members rising", display=rising, clock=clock),
           dict(label=f"{name} median member", display=i["median_display"], clock=clock)]
    if i["eqw_mean_display"]:
        out.append(dict(label=f"{name} equal-weight mean member", display=i["eqw_mean_display"], clock=clock))
    tails = f"{i['up_1pct']} up, {i['down_1pct']} down"
    out.append(dict(label=f"{name} members beyond ±1%", display=tails, clock=clock))
    if i["move"]:
        out.append(dict(label=f"Lab {i['proxy']} move", display=i["move"]["display"], clock=clock))
    if i["concentration"].get("equal_move_pct") is not None:
        out.append(dict(label=f"Lab {EQUAL_WEIGHT_FUND[i['key']][1]} move", display=_signed(i["concentration"][
            "equal_move_pct"]), clock=clock))
    if i["concentration"]["key"] != "not_measured":
        pair = EQUAL_WEIGHT_FUND[i["key"]][0].replace("/", " against ")
        out.append(dict(label=f"{pair} (equal-weight minus cap-weight)", display=i["concentration"]["display"],
                        clock=clock))
    return out


# What each index shows, in a phrase that says which way the index move points and what it hides.
_SHOWS = {
    ("down", "weak"): "a broad decline",
    ("up", "strong"): "a broad advance",
    ("up", "weak"): "a rising index that hides weak breadth",
    ("down", "strong"): "a falling index that hides strong breadth",
    ("flat", "weak"): "a flat index that hides weak breadth",
    ("flat", "strong"): "a flat index that hides strong breadth",
    ("up", "mixed"): "an advance without clear breadth",
    ("down", "mixed"): "a decline without clear breadth",
    ("flat", "mixed"): "a flat index with mixed breadth",
}


def _shows(i):
    reading = i["verdict"]
    if reading["key"] == "not_determined":
        why = "an index move that may hold a payout" if i["payout_note"] else "no index move to set that against"
        return f"{i['adv_display']} of members rising with {why}"
    return _SHOWS[(reading["direction"], reading["breadth"])]


def together(indexes):
    """One sentence on what the two indexes show together: whether they agree and which index move hides what.
    Empty unless both indexes are measured (one index alone is already in its own figure)."""
    measured = [i for i in indexes if i["status"] == "measured"]
    if len(measured) != 2:
        return ""
    first, second = measured
    a, b = _shows(first), _shows(second)
    if "not_determined" in (first["verdict"]["key"], second["verdict"]["key"]):
        return f"The {first['name']} shows {a}; the {second['name']} shows {b}."
    if a == b:
        return f"The two indexes agree: both show {a}."
    return f"The two indexes read differently: the {first['name']} shows {a}; the {second['name']} shows {b}."


def _read_for_view(digest, session, checkpoint_at, read_at, reason, checkpoint):
    """`block` for the reading surface. A /1 digest has one time for the whole block (the oldest part's), so the
    views, which print a clock per part, do not present it as measured."""
    if isinstance(digest, dict) and digest.get("schema") == SCHEMA:
        return dict(status="not_measured", text=f"Constituent participation: {NOT_MEASURED}",
                    reasons=["E_NO_COMPONENT_TIMES"], rows=[], producer=_producer(digest))
    return block(digest, session, checkpoint_at, read_at, reason, brief_checkpoint=checkpoint)


def section(digest, packet, *, reason=None, read_at=None):
    """The participation section as the page needs it, or None when this edition's checkpoint is outside the scope
    (only OPEN_30M reads a Lab digest). Everything a template draws is here; the template adds layout only.

    `status` is `measured` (every index), `partial` (one index not measured) or `not_measured` (a plain `text` and
    `reason`, no figure). Measured, it carries `indexes` (figures and display strings, each with its own clock, the
    rule's verdict, concentration and dispersion), the one `sentence` on what the two indexes show together (empty
    when only one is measured), the `rule` text and constants, `basis_line` and
    `source_line` (the Lab as producer, its price basis, the producer's origin), `values`
    (the exact figures for the disclosure) and `limitations` as plain sentences. Never raises on a bad digest."""
    from .evidence import timestamp

    run = packet["run"]
    checkpoint = run.get("checkpoint")
    if checkpoint not in BRIEF_CHECKPOINTS:
        return None
    checkpoint_at = timestamp(run["target_time"])
    result = _read_for_view(digest, run["session"]["date"], checkpoint_at, read_at, reason, checkpoint)
    base = dict(kind="section", id="participation", checkpoint=checkpoint, rule_version=RULE_VERSION,
                producer=result.get("producer"))
    if result["status"] != "measured":
        why = _reason_text(result["reasons"], result["reasons"][0] if result["reasons"] else None)
        return dict(base, status="not_measured", text=result["text"] + ".", reason=why[:1].upper() + why[1:] + ".",
                    codes=list(result["reasons"]), indexes=[], limitations=[], values=[])
    missing = result.get("not_measured_components", {})
    v2 = digest.get("schema") == SCHEMA2
    indexes = [_index_view(index, digest, missing, payouts(packet, digest, index)) for index in INDEXES]
    measured = [i for i in indexes if i["status"] == "measured"]
    notes = [i["concentration"]["text"] for i in measured if i["concentration"]["key"] != "not_measured"]
    clocks = sorted({i["clock"] for i in measured})
    basis = digest["basis"]
    origin = _origin_text(result["producer"]["origin"])
    values = [v for i in measured for v in _values(i)]
    capture = capture_limitation(digest, checkpoint_at)    # never None here: the gates need a capture time
    began = f"capture began {capture['clock']}; " if capture else ""
    return dict(
        base, status="measured" if len(measured) == len(indexes) else "partial", indexes=indexes,
        sentence=together(indexes), concentration_sentence=" ".join(filter(None, notes)),
        payout_note=" ".join(filter(None, (i["payout_note"] for i in measured))),
        dispersion_sentence=" ".join(i["dispersion"]["text"] for i in measured),
        rule=dict(version=RULE_VERSION, text=RULE_TEXT, direction_band_pct=DIRECTION_BAND_PCT,
                  weak_breadth_pct=WEAK_BREADTH_PCT, strong_breadth_pct=STRONG_BREADTH_PCT,
                  concentration_pp=CONCENTRATION_PP, dispersion_wide_pct=DISPERSION_WIDE_PCT,
                  dispersion_tight_pct=DISPERSION_TIGHT_PCT),
        clock=clocks[0] if len(clocks) == 1 else " · ".join(clocks),
        not_measured_note=("Not measured: " + "; ".join(
            f"{_component_name(n)} ({_reason_text(c)})" for n, c in sorted(missing.items())) + "." if missing else ""),
        basis_line=f"Market Lab, {', '.join(clocks)}; its own price basis, not the Brief's prints.",
        source_line=(f"Source: Market Lab ({origin}); {began}{_price_text(basis['price'])}; baseline "
                     f"{basis['baseline'].split(':')[-1]} previous regular-session close; the index moves are the "
                     "Lab's own SPY and QQQ, never subtracted from a Brief print."),
        values=values, reader_limitations=[capture] if capture else [],
        limitations=([capture["text"]] if capture else []) + (
            [_limitation_text(x) for x in digest.get("limitations", [])] if v2 else []),
        digest_sha256=hashlib.sha256(canonical(digest)).hexdigest())


def carried_reference(digest, packet, origin, reason=None):
    """The dated reference a later edition of the same session shows beside its carried OPEN_30M analysis, or None.

    `origin` is the carried interpretation's origin (`checkpoint`, `target_time`, `run_id`). Nothing is returned
    unless the packet's checkpoint is a later one of the SAME session and the origin is OPEN_30M. The digest goes
    through the same gates, but against the origin's own target time (the OPEN_30M instant), never the later
    edition's: a Lab file that postdates the analysis cannot be admitted through a later edition. A digest that is not
    measured says nothing (None). The view is marked `kind: carried_reference` and is a short dated block, not the
    section: one line per measured index (share rising, the Lab's index-fund move, the rule's label), the Lab clock,
    a note that it is the opening reading and not a current one, and `route` for a link to that edition."""
    from .evidence import timestamp
    from .schedule import CHECKPOINT_TITLES, CHECKPOINTS

    run = packet["run"]
    checkpoint = run.get("checkpoint")
    if not (isinstance(origin, dict) and origin.get("checkpoint") == "OPEN_30M"):
        return None
    if checkpoint not in CHECKPOINTS or checkpoint == "OPEN_30M":
        return None
    try:
        made, now = timestamp(origin["target_time"]), timestamp(run["target_time"])
    except (KeyError, TypeError, ValueError):
        return None
    session = run["session"]["date"]
    if made.astimezone(ET).date().isoformat() != session or now <= made:
        return None
    result = _read_for_view(digest, session, made, None, reason, "OPEN_30M")
    if result["status"] != "measured":
        return None
    missing = result.get("not_measured_components", {})
    shown = [i for i in (_index_view(index, digest, missing, payouts(packet, digest, index)) for index in INDEXES)
             if i["status"] == "measured"]
    if not shown:
        return None
    clocks = sorted({i["clock"] for i in shown})
    lines = []
    for i in shown:
        move = f" · Lab {i['proxy']} {i['move']['display']}" if i["move"] else ""
        lines.append(dict(key=i["key"], name=i["name"], adv_display=i["adv_display"], move=i["move"],
                          proxy=i["proxy"], label=i["verdict"]["label"], tone=i["verdict"]["key"], clock=i["clock"],
                          text=f"{i['name']}: {i['adv_display']} of members rising{move} · {i['verdict']['label']}"))
    clock = " · ".join(clocks)
    capture = capture_limitation(digest, made)
    return dict(
        kind="carried_reference", id="participation-reference", checkpoint="OPEN_30M", session=session,
        rule_version=RULE_VERSION, producer=result.get("producer"), status="measured", indexes=lines, clock=clock,
        payout_note=" ".join(i["payout_note"] for i in shown if i["payout_note"]),
        route=f"{session}-open-30m", edition_title=CHECKPOINT_TITLES["OPEN_30M"],
        note=(f"Market Lab reading at {clock}. It is the opening reading, not a current one."
              + (f" Its capture began {capture['clock']}." if capture else "")
              + "".join(f" {i['payout_note']}" for i in shown if i["payout_note"])),
        reader_limitations=[capture] if capture else [],
        digest_sha256=hashlib.sha256(canonical(digest)).hexdigest())
