"""MI-CONVERGENCE-05 WP1: the merged receipt audit keeps every failure classification and alarm.

The integrated audit gained a sixth verdict (a failed private-archive push, exit 6) on top of the five that existed on
the design-standard source `aee01a8` (missed wake 1, source failure 3, sustained synthesis failure or operational alarm
4, silent publication 5). The archive verdict was written on a main where exit 4 was free and was moved to 6 with the
lowest precedence at the merge. This matrix proves, offline, over the receipts the existing audit tests already use:

(a) each verdict alone gives its code and headline exactly as before the archive merge;
(b) every pair gives the higher-precedence code, with BOTH verdict lines present (and both headlines whenever the
    higher-precedence code is not the missed wake, which by design carries no headline), so an archive failure never
    hides a synthesis failure and a synthesis failure never hides an archive failure;
(c) with no archive record in any receipt, the report is byte-identical to what the pre-merge audit produced for the
    same receipts (the reference is the audit module at `aee01a8`, kept verbatim as a fixture and checked against
    git when the commit is available).

MI-FOUNDATION-02 DB-02 later added the session-completeness verdict on purpose: a `SESSION /` line, an
`INCOMPLETE SESSION /` headline, the benchmark and delivery facts at the end of each checkpoint's line, and exit 7
where the reference passed an incomplete session. MI-FOUNDATION-02-R1 added two more headlines that never change the
exit code: `LEGACY SESSION /` (receipts written before the benchmark record, as every receipt here is) and `NOT
AUDITED /` (no payload reader). `pre_db02` removes exactly those additions, so every other byte is still compared with
the reference. The tests named "byte identical" below therefore prove identity only after that
removal: the full report and exit code are not identical to the reference, and no switch restores them.
"""

import importlib.util
import itertools
import subprocess
import sys
from pathlib import Path

import pytest
from test_data_only_recovery import MON, Payloads, day_with_payloads
from test_receipt_audit import EVENING, REPO, FakeGitHub

from market_brief import audit

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / "tests/fixtures/pre_merge_audit_aee01a8.py.txt"
REFERENCE_COMMIT = "aee01a8"

DOWN = dict(status="UNAVAILABLE", reason="HTTP 404", observed_through="2026-12-01")
REJECTED = dict(outcome="published_data_only", page="published_data_only", synthesis=dict(status="rejected", calls=1))
ALARM = dict(kind="credit_exhausted", title="analyst credit exhausted", fails_run=True,
             action="Add credit to the OpenRouter account.")
SILENT = dict(outcome="pipeline_crashed", page="not_published", deployed=False)
ARCHIVE_FAILED = dict(archive_push=dict(step="failure", result="failed", state="failed"))
ARCHIVE_OK = dict(archive_push=dict(step="success", result="archived", state="archived"))

# verdict -> (changes per checkpoint, checkpoints dropped from the listing, the headline start (None: no headline),
#             an exact text every report of that verdict must contain, the code)
VERDICTS = {
    "missed": dict(changes={}, drop=("HOURLY_1500",), headline=None, line=("MISSED / ",), code=1),
    "source": dict(changes={c: dict(sources=dict(treasury=DOWN)) for c in audit.CHECKPOINTS},
                   drop=(), headline="SOURCE FAILURE / ", line=("SOURCES / ", "FAILING: treasury"), code=3),
    "synthesis": dict(changes=dict(PREMARKET=REJECTED, OPEN_30M=REJECTED), drop=(), headline="SYNTHESIS FAILURE / ",
                      line=("SYNTHESIS / ", "FAILING: 2 consecutive analyst opportunities"), code=4),
    "alarm": dict(changes=dict(OPEN_30M=dict(alarm=ALARM, **REJECTED)), drop=(), headline="SYNTHESIS FAILURE / ",
                  line=("SYNTHESIS / ", "FAILING: credit_exhausted at OPEN_30M"), code=4),
    "silent": dict(changes=dict(HOURLY_1100=SILENT), drop=(), headline="PUBLICATION FAILURE / ",
                   line=("PUBLICATION / ", "FAILED OR UNVERIFIED for", "HOURLY_1100"), code=5),
    "archive": dict(changes=dict(HOURLY_1200=ARCHIVE_FAILED), drop=(), headline="ARCHIVE FAILURE / ",
                    line=("ARCHIVE / ", "FAILED: HOURLY_1200 (failed)"), code=6),
}
# "alarm" is the operational-alarm half of exit 4; it is paired with the others like the synthesis run is.
PRECEDENCE = ["missed", "silent", "synthesis", "source", "archive"]  # exit 1 first, then 5, 4, 3, 6


def build(*names):
    """A Monday of receipts with the named verdicts failing together; returns (artifacts, archives)."""
    changes, drop = {}, set()
    for name in names:
        for checkpoint, change in VERDICTS[name]["changes"].items():
            changes[checkpoint] = {**changes.get(checkpoint, {}), **change}
        drop.update(VERDICTS[name]["drop"])
    artifacts, archives = day_with_payloads(**changes)
    return [a for a in artifacts if not any(f"-{c}-" in a["name"] for c in drop)], archives


def run(module, names=(), now=EVENING, changes=None):
    artifacts, archives = build(*names) if changes is None else day_with_payloads(**changes)
    return module.audit(now, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))


def pre_db02(report):
    """The report without the DB-02 additions (see the module docstring), to compare with the reference."""
    code, lines = report
    kept = [line.split(" · benchmarks ", 1)[0] if line.startswith("  ") else line for line in lines
            if not line.startswith(("SESSION / ", "INCOMPLETE SESSION / ", "LEGACY SESSION / ", "NOT AUDITED / "))]
    return (0 if code == audit.INCOMPLETE_SESSION else code), kept


def starts(lines, text):
    return [line for line in lines if line.startswith(text)]


def expected_code(names):
    for name in PRECEDENCE:
        if name in names or (name == "synthesis" and "alarm" in names):
            return VERDICTS[name]["code"]
    return 0


@pytest.fixture(scope="module")
def before():
    """The audit module exactly as it was before the archive merge, loaded under the package's name so its relative
    imports resolve. Its constants and functions are the reference the merged module is compared with."""
    if not REFERENCE.is_file():
        pytest.skip("reference audit fixture absent")
    spec = importlib.util.spec_from_loader("market_brief._audit_before_archive_merge", loader=None)
    module = importlib.util.module_from_spec(spec)
    module.__package__ = "market_brief"
    sys.modules[spec.name] = module
    exec(compile(REFERENCE.read_text(), str(REFERENCE), "exec"), module.__dict__)  # noqa: S102 - a repository fixture
    yield module
    sys.modules.pop(spec.name, None)


# --- the reference is the source's audit ------------------------------------------------------------------------

def test_the_reference_fixture_is_the_audit_module_of_the_design_standard_source():
    try:
        shown = subprocess.run(["git", "show", f"{REFERENCE_COMMIT}:src/market_brief/audit.py"], cwd=ROOT,
                               capture_output=True, check=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        pytest.skip(f"{REFERENCE_COMMIT} is not available in this checkout (a shallow clone)")
    assert REFERENCE.read_bytes() == shown


def test_the_reference_has_no_archive_verdict(before):
    assert not hasattr(before, "ARCHIVE_FAILURE") and not hasattr(before, "archive_verdict")
    assert (before.SOURCE_FAILURE, before.SYNTHESIS_FAILURE, before.SILENT_FAILURE) == (3, 4, 5)


def test_the_merged_codes_are_the_reference_codes_plus_the_archive_code(before):
    for name in ("SOURCE_FAILURE", "SYNTHESIS_FAILURE", "SILENT_FAILURE", "SOURCE_RUN", "SYNTHESIS_RUN", "GRACE",
                 "MAX_ALTERNATES", "SYNTHESIS_CHECKPOINTS", "NO_PAGE_BY_DESIGN", "EARLY_SLACK", "QUEUE_SLACK"):
        assert getattr(audit, name) == getattr(before, name), name
    assert audit.ARCHIVE_FAILURE == 6
    codes = [audit.SOURCE_FAILURE, audit.SYNTHESIS_FAILURE, audit.SILENT_FAILURE, audit.ARCHIVE_FAILURE, 1, 0]
    assert len(set(codes)) == len(codes)


# --- (a) each verdict alone ----------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", list(VERDICTS))
def test_each_verdict_alone_gives_its_code_and_headline(name):
    spec = VERDICTS[name]
    code, lines = run(audit, [name])
    assert code == spec["code"], lines[:3]
    if spec["headline"]:
        assert starts(lines, spec["headline"]) == [lines[0]]
    else:
        assert lines[0].startswith("MISSED / ") and not any("FAILURE / " in line for line in lines)
    assert any(all(part in line for part in spec["line"]) for line in lines), lines


@pytest.mark.parametrize("name", [n for n in VERDICTS if n != "archive"])
def test_each_pre_merge_verdict_alone_is_byte_identical_to_the_reference(before, name):
    """The five verdicts that existed before the archive merge produce the same report from the same receipts."""
    assert pre_db02(run(audit, [name])) == run(before, [name])


def test_a_healthy_day_and_the_documented_reading_cases_are_byte_identical_to_the_reference(before):
    cases = {
        "healthy": {},
        "watch only": dict(OPEN_30M=REJECTED),
        "degraded opening": dict(OPEN_30M=dict(outcome="published_degraded", page="published",
                                               synthesis=dict(status="rejected_degraded", calls=1))),
        "data-only hourly": dict(HOURLY_1300=dict(outcome="published_data_only", page="published_data_only")),
        "one source down at two checkpoints": dict(HOURLY_1400=dict(sources=dict(treasury=DOWN)),
                                                   HOURLY_1500=dict(sources=dict(treasury=DOWN))),
        "a red run": dict(HOURLY_1100=dict(outcome="push_failed", page="not_published", deployed=False)),
        "a close recorded without a page": dict(CLOSE_1M=dict(outcome="recorded_without_page",
                                                              page="not_published", deployed=False)),
        "a skipped duplicate": dict(HOURLY_1200=dict(outcome="skipped", page="not_published", deployed=False)),
    }
    for label, changes in cases.items():
        assert pre_db02(run(audit, changes=changes)) == run(before, changes=changes), label


def test_payloads_not_read_is_byte_identical_to_the_reference(before):
    artifacts, _ = build()
    new = pre_db02(audit.audit(EVENING, FakeGitHub(artifacts), REPO))
    old = before.audit(EVENING, FakeGitHub(artifacts), REPO)
    assert new == old and new[0] == 0


# --- (b) every pair ------------------------------------------------------------------------------------------------

PAIRS = list(itertools.combinations(list(VERDICTS), 2))


@pytest.mark.parametrize(("first", "second"), PAIRS, ids=[f"{a}+{b}" for a, b in PAIRS])
def test_every_pair_gives_the_higher_precedence_code_and_shows_both_findings(first, second):
    names = (first, second)
    if "synthesis" in names and "alarm" in names:
        pytest.skip("the alarm and the synthesis run are one verdict (exit 4)")
    code, lines = run(audit, names)
    assert code == expected_code(names), (names, lines[:4])
    # Both findings are always on the page as verdict lines, whatever the code is.
    for name in names:
        spec = VERDICTS[name]
        assert any(all(part in line for part in spec["line"]) for line in lines), (name, lines)
    # Both headlines are present unless the missed wake (exit 1) is one of them: it carries none by design, and
    # it keeps its own code and MISSED line first.
    if "missed" in names:
        assert code == 1 and lines[0].startswith("MISSED / ")
        assert not any(" FAILURE / " in line for line in lines)
    else:
        for name in names:
            assert any(line.startswith(VERDICTS[name]["headline"]) for line in lines), (name, lines)


def test_an_archive_failure_never_hides_a_synthesis_failure_and_the_reverse():
    code, lines = run(audit, ["synthesis", "archive"])
    assert code == audit.SYNTHESIS_FAILURE
    assert lines[0].startswith("SYNTHESIS FAILURE / ") and lines[1].startswith("ARCHIVE FAILURE / ")
    code, lines = run(audit, ["alarm", "archive"])
    assert code == audit.SYNTHESIS_FAILURE and "credit_exhausted" in lines[0] and "OPEN_30M" in lines[0]
    assert lines[1].startswith("ARCHIVE FAILURE / ")
    # The same report without the archive record is the same synthesis headline: the archive adds, never replaces.
    alone = run(audit, ["synthesis"])[1]
    assert lines[0] != "" and run(audit, ["synthesis", "archive"])[1][0] == alone[0]


def test_all_five_findings_together_keep_the_wake_answer_and_name_every_verdict():
    names = ["missed", "silent", "synthesis", "source", "archive"]
    code, lines = run(audit, names)
    assert code == 1 and lines[0].startswith("MISSED / ")
    for prefix in ("PUBLICATION / ", "SOURCES / ", "SYNTHESIS / ", "ARCHIVE / "):
        assert starts(lines, prefix), prefix
    # Without the missed wake every headline is present, in the order of the exit-code precedence, archive last.
    code, lines = run(audit, names[1:])
    assert code == audit.SILENT_FAILURE
    heads = [line.split(" / ")[0] for line in lines[:4]]
    assert heads == ["PUBLICATION FAILURE", "SYNTHESIS FAILURE", "SOURCE FAILURE", "ARCHIVE FAILURE"]


# --- (c) no archive record: the report is what it was ----------------------------------------------------------------

@pytest.mark.parametrize("names", [[], *[[n] for n in VERDICTS if n != "archive"],
                                   *[list(p) for p in PAIRS if "archive" not in p and p != ("synthesis", "alarm")]])
def test_with_no_archive_record_the_report_is_byte_identical_to_the_pre_merge_audit(before, names):
    assert pre_db02(run(audit, names)) == run(before, names)


def test_an_archive_record_that_did_not_fail_only_adds_its_own_line(before):
    """Pushes that all ended archived or not eligible: the exit code and every pre-existing line are the reference's;
    the one addition is the ARCHIVE line."""
    changes = {checkpoint: dict(ARCHIVE_OK) for checkpoint in audit.CHECKPOINTS}
    new, old = pre_db02(run(audit, changes=changes)), run(before, changes=changes)
    assert new[0] == old[0] == 0
    assert [line for line in new[1] if not line.startswith("ARCHIVE / ")] == old[1]
    assert len(starts(new[1], "ARCHIVE / ")) == 1


@pytest.mark.parametrize("garbage", [None, "failed", 7, [], dict(state=None), dict(state=""), dict(state=3)])
def test_a_malformed_archive_record_is_read_as_failed_or_ignored_never_an_error(garbage):
    changes = dict(HOURLY_1200=dict(archive_push=garbage))
    code, lines = run(audit, changes=changes)
    if isinstance(garbage, dict):
        assert code == audit.ARCHIVE_FAILURE  # a record that names no good state is a failed push
    else:
        assert code == 0 and not starts(lines, "ARCHIVE")  # not a record at all: nothing to judge


def test_a_missed_wake_report_carries_the_same_lines_as_the_reference_plus_the_archive_line(before):
    changes = dict(HOURLY_1200=ARCHIVE_FAILED)
    artifacts, archives = day_with_payloads(**changes)
    artifacts = [a for a in artifacts if "-HOURLY_1500-" not in a["name"]]
    new = pre_db02(audit.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives)))
    old = before.audit(EVENING, FakeGitHub(artifacts), REPO, gh_bytes=Payloads(archives))
    assert new[0] == old[0] == 1
    assert [line for line in new[1] if not line.startswith("ARCHIVE / ")] == old[1]


def test_the_session_date_in_every_verdict_line_is_the_audited_session():
    code, lines = run(audit, ["archive"])
    assert all(MON in line for line in lines if line.split(" / ")[0] in
               ("ARCHIVE", "ARCHIVE FAILURE", "PUBLICATION", "SOURCES", "SYNTHESIS", "AUDIT"))
