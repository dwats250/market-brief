"""A rejected analysis says why in the public run log without a word of the analyst's (MI-CHRISTMAS-02,
review of the first release)."""

import ast
import inspect
import json
import re
import textwrap

import pytest
import test_cadence
from test_cadence import TUE, Day
from test_comparison_alias import paid_response

from market_brief import cli, continuity, synthesize
from market_brief.synthesize import REJECTION_REASONS, NarrativeRejected, log_reason

INVENTED = "SPY-x\n::error title=planted::Buy now\r##[error]planted"


@pytest.fixture
def day(monkeypatch, tmp_path):
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    return Day(monkeypatch, tmp_path)


def rejecting(day, *checkpoints):
    def wire(packet, full=False, context=None, on_request=None, **kwargs):
        checkpoint = packet["run"]["checkpoint"]
        value = test_cadence.edition_response(test_cadence.edition_profile(checkpoint), context)
        value["mode"] = "LIVE"
        if checkpoint in checkpoints:
            value["summary"][0]["evidence_ids"] = [INVENTED]
        return synthesize.synthesize_openrouter(packet, api_key="k", requester=paid_response(value, day.calls),
                                                context=context, on_request=on_request)
    day.monkeypatch.setattr(test_cadence, "wire_synthesize", wire)


def assert_clean(captured):
    printed = captured.out + captured.err
    assert "planted" not in printed and "SPY-x" not in printed and "Buy now" not in printed
    assert not re.search(r"^\s*::error", printed, re.M) and "##[" not in printed
    return printed


REASON = "analysis rejected: unknown, unavailable, or unsupplied evidence reference; the full message is in the run's"


@pytest.mark.parametrize("scheduled", [True, False])
def test_a_rejected_premarket_never_prints_what_the_analyst_wrote(day, capsys, scheduled):
    """Published as observations only when scheduled, a red run otherwise; the archive holds the whole message."""
    rejecting(day, "PREMARKET")
    code = day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule" if scheduled else "premarket", wire=True)
    printed = assert_clean(capsys.readouterr())
    metadata = day.metadata("PREMARKET")
    assert code == (0 if scheduled else 2) and metadata["validation"] == "FAILED"
    assert INVENTED in metadata["error"]
    assert INVENTED in json.loads((day.folder("PREMARKET") / "narrative.rejected.json").read_text()
                                  )["summary"][0]["evidence_ids"]
    if scheduled:
        assert "planted" not in day.page("PREMARKET")
    else:
        assert f"Brief not accepted: {REASON}" in printed


def test_a_rejected_opening_never_prints_what_the_analyst_wrote(day, capsys):
    rejecting(day, "OPEN_30M")
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    printed = assert_clean(capsys.readouterr())
    assert f"Synthesis not accepted ({REASON}" in printed
    metadata = day.metadata("OPEN_30M")
    assert metadata["validation"] == "DEGRADED" and INVENTED in metadata["degraded_from"]["reason"]
    assert "planted" not in day.page("OPEN_30M")


def test_a_relationship_named_twice_costs_the_analysis_and_not_the_page(day, capsys):
    """The accepted answer stopped the program after it was paid for (KeyError in `edition_state`): nothing went out."""
    def wire(packet, full=False, context=None, on_request=None, **kwargs):
        value = test_cadence.edition_response(test_cadence.edition_profile(packet["run"]["checkpoint"]), context)
        value["mode"] = "LIVE"
        for record in (context.get("prior_state") or {}).get("relationships", [])[:1]:
            value["relationships"] = [dict(carried_id=record["id"], instruments=["SPY"], assessment="unresolved",
                                           statement="x", reason="y", evidence_ids=["SPY-intraday"])] * 2
        return synthesize.synthesize_openrouter(packet, api_key="k", requester=paid_response(value, day.calls),
                                                context=context, on_request=on_request)
    day.monkeypatch.setattr(test_cadence, "wire_synthesize", wire)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 0
    assert day.run(f"{TUE}T14:01:00+00:00", "OPEN_30M", command="schedule", wire=True) == 0
    metadata = day.metadata("OPEN_30M")
    assert metadata["validation"] == "DEGRADED" and metadata["published"] is True
    assert "analysis rejected: repeated carried relationship at relationships[1]; the full" in capsys.readouterr().out


def test_a_rendering_defect_that_quotes_the_analysis_is_logged_by_its_type(day, monkeypatch, capsys):
    rejecting(day)

    def broken(*args, **kwargs):
        raise KeyError(INVENTED)
    monkeypatch.setattr(cli, "render", broken)
    assert day.run(f"{TUE}T13:01:00+00:00", "PREMARKET", command="schedule", wire=True) == 2
    assert "Brief not accepted: render failed after acceptance (KeyError). " in assert_clean(capsys.readouterr())
    assert "planted" in day.metadata("PREMARKET")["error"]


@pytest.mark.parametrize("message, said", [
    (f"unknown, unavailable, or unsupplied evidence reference at changes[1]: {INVENTED}",
     "unknown, unavailable, or unsupplied evidence reference at changes[1]"),
    ("malformed narrative at watches.0.condition; diagnostic={}", "malformed narrative at watches.0.condition"),
    (f"unknown attention trigger: x at watches[0]: {INVENTED}", "unknown attention trigger"),
    (f"a rule added later {INVENTED}", "a rule of the evidence contract")])
def test_a_rejection_keeps_the_rule_and_the_place(message, said):
    assert log_reason(NarrativeRejected(message, {})) == (
        f"analysis rejected: {said}; the full message is in the run's metadata.json")


def test_any_other_failure_keeps_its_message_on_one_line_that_is_no_command():
    assert log_reason(ValueError("refresh has no prints: 3 stale")) == "refresh has no prints: 3 stale"
    assert log_reason(ValueError("a\n::error::b\u2028c ##[error]d")) == "a ::error::b c # [error]d"


def test_every_message_of_the_validator_is_listed():
    """So the log keeps the real reason: a new rule must be added to the list, or it reads as the general one."""
    for function in (synthesize.validate_narrative, continuity.validate_state):
        tree = ast.parse(textwrap.dedent(inspect.getsource(function)))
        raised = [n.exc.args[0] for n in ast.walk(tree) if isinstance(n, ast.Raise) and isinstance(n.exc, ast.Call)]
        assert len(raised) >= 13
        for node in raised:
            opening_text = next(n.value for n in ast.walk(node) if isinstance(n, ast.Constant))
            while isinstance(node, (ast.BinOp, ast.JoinedStr)):  # the leftmost piece of the message
                node = node.left if isinstance(node, ast.BinOp) else node.values[0]
            opening_text = node.value
            assert any(opening_text.startswith(known) for known in REJECTION_REASONS), opening_text
