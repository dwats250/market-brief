"""Candidate behaviours that ship dark (MI-WEEKEND-01 WP2-B).

`config/experiments.json` lists each candidate as a boolean flag, false in production. A flag is read when it is
asked about, from that file alone (no environment variable, no network), so a flag's state is visible in review and
recorded with the run (`metadata.experiments`). An unknown name, a missing file entry or a value that is not exactly
`true` reads as off; a malformed file reads as everything off. Nothing here activates a candidate: turning one on is
a reviewed edit of the config file.
"""

import json
from datetime import date

from .evidence import ROOT

CONFIG = ROOT / "config/experiments.json"
FLAGS = ("source_health_gate", "session_handoff_line", "continuity_line", "session_relative_label", "synopsis",
         "session_timeline", "observation_contract", "participation_digest",
         # MI-CONVERGENCE-05, native reading surface only: each adds one composition to the Amon Hen Brief and
         # leaves the production page, the analyst request and every stored record unchanged.
         "macro_relationships", "participation_section", "analysis_depth",
         # MI-BRIEF-COMPOSITION-01, native reading surface only: recomposes the page (order, hierarchy, what is
         # shown open) from views the page already holds; it adds no measurement and changes no stored record.
         "brief_composition",
         # MI-INTEGRITY-01 (DB-01): the Global Equity Proxies line removes a cash distribution going ex this session.
         # One more request per run to the existing price provider.
         "distribution_adjusted_proxies",
         # MI-CHRISTMAS-01 (DB-01), native reading surface only: says which moves may include a payout (`ex_dates`). It
         # also needs `distribution_note.from_session` in the same file; earlier sessions' pages never change.
         "distribution_note",
         # MI-CHRISTMAS-02, native reading surface only: one sentence of S&P 500 breadth at the open (`breadth_line`).
         # It also needs `breadth_line.from_session` in the same file and the desk's kept Lab figures.
         "breadth_line",
         # MI-CHRISTMAS-02: says under a verdict on an earlier watch when the closing prices contradict the watch's own
         # stated confirmation (`verdict_check`). Stored with the analysis; no request, verdict or word changes.
         "verdict_check",
         # MI-CHRISTMAS-03, reader wording: an analysis written with no earlier one of its session says so, and that the
         # previous session's calls were not reviewed (`continuity.first_analysis`). No request or record changes.
         "first_analysis_wording",
         # MI-CHRISTMAS-03: how each watch's own two tests ended, settled from the edition's prices whether or not an
         # analysis was accepted (`outcomes`). Stored in the evidence and the edition state; the analyst gets nothing.
         "watch_outcomes",
         # MI-CHRISTMAS-03, page only (`official_rates`, `official_background`). Each also needs its own section's
         # `from_session` in the same file (`dated`): an earlier session's page never changes. No request changes.
         # A line where a funding range on the page crosses a change of the Fed's target range.
         "target_range_line",
         # The notice the New York Fed's terms ask for wherever its rates are shown.
         "nyfed_notice",
         # Issuer credit spreads and market liquidity named in the page's list of what is not collected.
         "absent_credit_liquidity",
         # The rate on reserve balances, repo and the financial stress index, kept beside the run after the edition is
         # finished and shown on the native page only. Three more public requests per run.
         "official_background",
         # MI-CHRISTMAS-03, display only (`beneath`): twelve more funds and companies on the run's own price requests,
         # kept out of the evidence and the analyst's request; three measures of them; and the rules that decide whether
         # one earns space. Records also need `beneath.from_session` in the same file. Each does nothing without the
         # first, and the last nothing without the measures.
         "beneath_prices", "beneath_participation", "beneath_contribution", "beneath_markets", "beneath_records")


def section(name, path=None):
    """One section of the flag file as a dict, read now (no cache: an edit is seen by the next read). A file that is
    missing or unreadable, is not JSON, or whose root or section is not an object gives `{}`, so every flag in it
    reads off. The one parser for every flag in the file."""
    try:
        listed = json.loads((path or CONFIG).read_text()).get(name, {})
    except (OSError, ValueError, AttributeError):
        return {}
    return listed if isinstance(listed, dict) else {}


def load(path=None):
    """`{flag: bool}` for every known flag; anything unreadable or not exactly `true` is off."""
    listed = section("flags", path)
    return {name: listed.get(name) is True for name in FLAGS}


# Analyst-request candidates (MI-CONVERGENCE-03 WP4), kept apart from the presentation flags above: they change the
# synthesis request or its accounting, never the page. Same rules: read from the `analysis` section of the same file,
# anything not exactly `true` is off.
ANALYSIS_FLAGS = ("context_projection", "usage_record", "session_basis_labels", "depth_fields",
                  # MI-INTEGRITY-01 (DB-01): the same correction for the prints the analyst reads, switched apart.
                  "distribution_adjusted_prints",
                  # MI-CHRISTMAS-01 (DB-01): tells the analyst which returns may include a payout; no number moves.
                  "distribution_context",
                  # MI-CHRISTMAS-02: an edition over its input budget is sent, up to `input_limit_raised_bytes`, instead
                  # of refused. A request within the budget is unchanged.
                  "raised_input_limit",
                  # MI-CHRISTMAS-02 (DB-01): returns with payouts counted, beside the price rows; funds are compared on
                  # them (`payouts`). It reaches the page too, because one ranking serves both.
                  "payout_companion",
                  # MI-CHRISTMAS-02: names, per expired watch, the daily rows a verdict may cite. It needs the rule
                  # `horizon-daily-row.v1` in config/editions.json and does nothing without it.
                  "horizon_row_names",
                  # MI-CHRISTMAS-02: when no analysis of this session was accepted before the opening one, the opening
                  # one is given the previous close's watches and relationships, as the premarket was.
                  "carry_past_premarket",
                  # MI-CHRISTMAS-03: when the previous session's close was never recorded, its last accepted edition
                  # hands its watches and relationships to the next session instead of nothing.
                  "carry_past_close")


def analysis_enabled(name, path=None):
    if name not in ANALYSIS_FLAGS:
        raise KeyError(f"unknown analysis flag: {name}")
    return section("analysis", path).get(name) is True


def enabled(name):
    if name not in FLAGS:
        raise KeyError(f"unknown experiment flag: {name}")
    return load()[name]


def dated(name, session, path=None):
    """Whether the flag `name` is on for the session dated `session`: exactly `true`, and its own section of the file
    gives a valid `from_session` on or before it. `through_session`, when set, is the last session it applies to, so a
    part of the page can be ended without changing a page that has it. A date that cannot be read is off."""
    if name not in FLAGS:
        raise KeyError(f"unknown experiment flag: {name}")
    listed = section(name, path)
    start, end = listed.get("from_session"), listed.get("through_session")
    try:
        if any(date.fromisoformat(day).isoformat() != day for day in (start, session, *([end] if end else []))):
            return False
    except (TypeError, ValueError):
        return False
    return load(path)[name] and start <= session and (not end or session <= end)


def active():
    """The names of the flags that are on (recorded in a run's metadata only when there are any)."""
    return sorted(name for name, on in load().items() if on)
