"""Every test is offline: no OpenRouter request, no Claude CLI invocation, no paid synthesis."""

import shutil

import pytest
from private_tree import MODULES as PRIVATE_MODULES
from private_tree import PRESENT as PRIVATE_TREE

_real_which = shutil.which
collect_ignore = [] if PRIVATE_TREE else list(PRIVATE_MODULES)


def pytest_configure(config):
    config.addinivalue_line("markers",
                            "private_tree: reads the rights-held native-publication tree (tests/private_tree.py)")


def pytest_collection_modifyitems(config, items):
    if PRIVATE_TREE:
        return
    skip = pytest.mark.skip(
        reason="needs the private native-publication tree (rights-held; not in the public repository)")
    for item in items:
        if item.get_closest_marker("private_tree"):
            item.add_marker(skip)


@pytest.fixture(autouse=True)
def no_live_synthesis(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("MARKET_BRIEF_MODEL", raising=False)
    # A developer's own BLS contact must neither change the request identity tests expect nor reach a fixture.
    monkeypatch.delenv("BLS_CONTACT", raising=False)
    # Actions sets this for the test job too; without it the scheduler never lists real attempt records.
    monkeypatch.delenv("GITHUB_REPOSITORY", raising=False)

    def forbidden(*args, **kwargs):
        raise AssertionError("tests must never open a connection to OpenRouter")

    monkeypatch.setattr("market_brief.synthesize.urlopen", forbidden)

    def no_wait(seconds):
        raise AssertionError("tests must never really wait out a provider rate limit")

    # The grammar-rate-limit retry sleeps a real minute unless a test injects its own sleeper.
    monkeypatch.setattr("market_brief.synthesize.sleep", no_wait)
    # The analyst CLI may be installed on a developer machine; tests must stub the runner explicitly.
    monkeypatch.setattr(shutil, "which",
                        lambda cmd, *args, **kwargs: None if cmd == "claude" else _real_which(cmd, *args, **kwargs))


@pytest.fixture
def experiment_flags(monkeypatch, tmp_path):
    """Turn WP2-B candidate flags on for one test: `flags(source_health_gate=True)`. Everything else stays off."""
    import json

    from market_brief import experiments

    def turn_on(**values):
        path = tmp_path / "experiments.json"
        path.write_text(json.dumps(dict(version="v1", flags=values)))
        monkeypatch.setattr(experiments, "CONFIG", path)
        return values
    return turn_on


def _optional_inputs():
    """The inputs some tests need and no checkout carries (MI-TECHNICAL-DEBT-01 TD-10): each present or not, so a run's
    pass and skip counts can be read against its environment. The table of expected counts per environment is in the
    TD-10 evidence (TEST-ENVIRONMENTS.md); the paths below are the tests' own."""
    import os
    import subprocess
    from pathlib import Path

    root, home = Path(__file__).resolve().parents[1], Path.home()
    zips = home / "mi-convergence-05/work/inputs"
    runs = len(list(zips.glob("*market-brief-run-*.zip"))) if zips.is_dir() else 0
    try:
        history = subprocess.run(["git", "cat-file", "-e", "aee01a8^{commit}"], cwd=root, capture_output=True,
                                 timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        history = False
    found = {
        "local/inputs": (root / "local/inputs").is_dir(),
        "local/letters": (root / "local/letters").is_dir(),
        "local/experiments-all-on.json": (root / "local/experiments-all-on.json").is_file(),
        "local/retained": (root / "local/retained").is_dir(),
        "MB_RECOVERY_EVIDENCE": Path(os.environ.get("MB_RECOVERY_EVIDENCE", "/tmp/mb-wp-recovery-evidence")).is_dir(),
        "MB_ARCHIVE_ZIPS": bool(os.environ.get("MB_ARCHIVE_ZIPS")),
        "MB_WP2B_ARCHIVE": Path(os.environ.get(
            "MB_WP2B_ARCHIVE", "/home/dustin/Research/market-intelligence/mi-weekend-01/wp1/replay/archive")).is_dir(),
        f"~/mi-convergence-05 run archives ({runs})": bool(runs),
        "~/mi-convergence-05 wp2 digests": (home / "mi-convergence-05/work/wp2/digests").is_dir(),
        "~/Projects/mi-conv-05-wp2-lab": (home / "Projects/mi-conv-05-wp2-lab/lab/digest.py").exists(),
        "git history to aee01a8": history,
        "node": bool(_real_which("node")),
        f"private native-publication tree ({len(PRIVATE_MODULES)} modules not collected without it)": PRIVATE_TREE,
        "headless Chrome": bool(_real_which("google-chrome") or _real_which("google-chrome-stable")
                                or _real_which("chromium")),
    }
    return " · ".join(f"{name} {'yes' if present else 'no'}" for name, present in found.items())


def pytest_terminal_summary(terminalreporter):
    """One line naming the optional inputs present, so the skip count is explained by the run itself (TD-10), and one
    for each reason tests did not run: `-q` alone gives a number, which nobody can judge."""
    terminalreporter.write_line(f"optional test inputs: {_optional_inputs()}")
    reasons = {}
    for report in terminalreporter.stats.get("skipped", ()):
        why = report.longrepr[2] if isinstance(report.longrepr, tuple) else str(report.longrepr)
        why = why.removeprefix("Skipped: ").split(": /")[0][:140]
        reasons[why] = reasons.get(why, 0) + 1
    for why, count in sorted(reasons.items(), key=lambda item: -item[1]):
        terminalreporter.write_line(f"NOT RUN {count}: {why}")
