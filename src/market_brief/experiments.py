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
         # MI-EDITORIAL-04, native reading surface only. Each also needs its own section's `from_session` (`dated`), so
         # an earlier session's page never changes; none changes a figure, a stored record or the analyst's request.
         # Policy and funding drawn as one picture with two rule-bound sentences (`amon_funding`).
         "policy_funding_scale",
         # The first screen says what each number measures and when it was printed (`amon_measures`).
         "opening_measures",
         # The exact values of the tables and the rates section in one drawer, in Sources & coverage (`amon_drawer`).
         "figures_drawer",
         # MI-CHRISTMAS-04, native page only: one link from the rates panel to the Library entry that explains what its
         # figures show, chosen by official rows (`library_link`). It also needs `library_link.from_session`.
         "library_link",
         # MI-CHRISTMAS-03, display only (`beneath`): twelve more funds and companies on the run's own price requests,
         # kept out of the evidence and the analyst's request; three measures of them; and the rules that decide whether
         # one earns space. Records also need `beneath.from_session` in the same file. Each does nothing without the
         # first, and the last nothing without the measures.
         "beneath_prices", "beneath_participation", "beneath_contribution", "beneath_markets", "beneath_records",
         # MI-EDITORIAL-04, native reading surface only (`event_day`): the next Fed decision or minutes at the head of
         # What matters next, and the prints either side of a statement once it is out. It also needs
         # `event_day.from_session` in the same file. No request, stored record or evidence changes.
         "event_day",
         # MI-CHRISTMAS-04 (DB-01), native page only: how far the payout dates held reach, and for what they are not
         # known (`payout_coverage`). It also needs `payout_coverage.from_session` in the same file (`dated`).
         "payout_coverage",
         # MI-CHRISTMAS-04, record only (`causes`): every cause in an accepted answer that nothing collected can show
         # (positions, flows, haven demand), kept in the run's metadata. No request, answer or page changes.
         "cause_notes",
         # MI-CHRISTMAS-04 (DB-15), production page only: the time under an older price in a table may wrap, so the page
         # is no wider than a 320 px phone. The native page has the rule already. One style rule, no word changes.
         "wrap_table_times",
         # MI-CHRISTMAS-04, native page only: an edition ends with its hour and the way to the page of its day
         # (`amon_day`), and the watches nobody could decide stand in one fold. It also needs
         # `edition_close.from_session` in the same file (`dated`), and a site that has pages of its days.
         "edition_close",
         # MI-CHRISTMAS-04, native page only: the subject that an accepted rule chose (`amon_subjects`), as one block on
         # the opening edition and one line on later ones, and the page behind it. It also needs
         # `subject_blocks.from_session` in the same file (`dated`), a direction that measures (`beneath_records`), and
         # `beneath.rights` that say `cleared`.
         "subject_blocks",
         # MI-FOUNDATION-03, native reading surface only. Each also needs its own section's `from_session` (`dated`);
         # none changes a figure, a stored record or the analyst's request.
         # A carried read whose own cited instruments have turned against it says so above its headline.
         "carried_guard",
         # What matters next by consequence, with reviewed release and auction dates; a line on release mornings.
         "economic_events",
         # Fewer repeated numbers, chiefly at phone width; composed page only.
         "compact_reading")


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
ANALYSIS_FLAGS = ("context_projection", "session_basis_labels", "depth_fields",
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
                  "carry_past_close",
                  # MI-CHRISTMAS-04 (DB-01): tells the analyst for which funds payout dates are held, until when, and
                  # for which they are unknown (`payout_coverage`). No number moves.
                  "payout_coverage",
                  # MI-CHRISTMAS-04 (DB-16): an expired watch that cites daily rows alone is judged on the prints of the
                  # instruments its confirmation names (`continuity.horizon_refs`, `continuity.evaluability`).
                  "named_horizon_prints",
                  # MI-CHRISTMAS-04 (DB-05, DB-16): asks the analyst for watches that prices can settle (`measurable`),
                  # and records which of the new ones they cannot. Nothing is rejected.
                  "measurable_watches",
                  # MI-CHRISTMAS-04: the analyst's instructions say what the validator asks (`validator_wording`).
                  "validator_wording",
                  # MI-CHRISTMAS-04: edits the system prompt (`causes.PATCHES`) so that such a cause is left open or
                  # unsaid. Its effect on answers has not been measured; that takes a paid evaluation.
                  "cause_discipline",
                  # MI-CHRISTMAS-04: daily closes, and the previous close every move is measured from, come from all US
                  # exchanges and not from IEX's own last trade (`collect._daily_bars`). The same request, another feed;
                  # every price row and average can move. Turn it on between sessions, never within one.
                  "official_prior_close")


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
