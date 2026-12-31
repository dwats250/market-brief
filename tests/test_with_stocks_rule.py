"""The frozen statement of `with-stocks.v1` and the code say the same."""
import hashlib
import json

from test_with_stocks_trial import trial

from market_brief import with_stocks
from market_brief.evidence import ROOT

RULE = json.loads((ROOT / "docs/RULE-WITH-STOCKS-2026-12.json").read_text())


def test_the_frozen_statement_is_whole():
    body = {k: v for k, v in RULE.items() if k not in ("sha256", "sha256_of")}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    assert hashlib.sha256(text.encode()).hexdigest() == RULE["sha256"]


def test_the_code_still_has_its_limits_and_marks():
    """A change of any of these is a new version with a new count, not an edit here."""
    assert RULE["rule"] == with_stocks.RULE
    assert (RULE["limits"]["large"], RULE["limits"]["fewest"]) == (with_stocks.LARGE, with_stocks.FEWEST)
    assert RULE["definitions"]["others"].startswith(", ".join(with_stocks.MARKETS))
    marks = RULE["trial"]
    assert (marks["first"], marks["sessions"], marks["most_large_days"], marks["last"]) == (
        trial.FIRST, trial.SESSIONS, trial.MOST, trial.LAST)
