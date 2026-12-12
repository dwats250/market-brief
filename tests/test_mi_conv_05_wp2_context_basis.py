"""MI-CONVERGENCE-05 WP2 (B-3): the analyst's facts say what an intraday print is, not "premarket return".

The wording already exists at its source: `editorial.return_basis()` names the stage and prior close of each print, and
flag `session_relative_label` (off) writes it onto the row as `basis_label`. What is missing is that the analyst's
context never carries that field. The two one-line changes that carry it are outside this package's files (context.py
and evidence.py); this test applies them in memory and proves they do what is intended and nothing when the flag is off.
"""
from market_brief import context, editorial, evidence

ROW = dict(id="SPY-intraday", topic="SPY", metric="premarket return", value=-0.59, unit="%", status="AVAILABLE",
           frequency="intraday", observed_at="2026-12-10T15:01:42.320802048+00:00", baseline="previous regular close",
           source_id="alpaca-iex", magnitude="NEUTRAL")


def facts(monkeypatch, patched):
    if patched:
        monkeypatch.setattr(context, "FACT_FIELDS", (*context.FACT_FIELDS, "basis_label"))
        monkeypatch.setattr(evidence, "MODEL_RECORD_FIELDS", (*evidence.MODEL_RECORD_FIELDS, "basis_label"))
    return context.compact_fact(evidence.compact_model_record(dict(ROW))), dict(ROW)


def test_the_label_is_the_right_words_for_a_regular_session_print():
    packet = editorial.label_return_bases(dict(observations=[dict(ROW)]))
    assert packet["observations"][0]["basis_label"] == "session return vs prior regular close 2026-12-09"


def test_with_the_proposed_field_the_analyst_fact_names_the_session_and_the_prior_close(monkeypatch):
    packet = editorial.label_return_bases(dict(observations=[dict(ROW)]))
    facts(monkeypatch, True)
    fact = context.compact_fact(evidence.compact_model_record(packet["observations"][0]))
    assert fact["basis_label"] == "session return vs prior regular close 2026-12-09"
    assert fact["metric"] == "premarket return"   # the identity string is untouched


def test_flag_off_the_fact_is_byte_identical(monkeypatch):
    before = context.compact_fact(evidence.compact_model_record(dict(ROW)))
    patched, _ = facts(monkeypatch, True)   # a row that never had basis_label gains nothing
    assert patched == before and "basis_label" not in patched
