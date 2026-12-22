r"""What production installs is pinned: actions, Python packages and Wrangler.

To move a pin:
- every package (this one command, then run the suite):
    uv pip compile pyproject.toml --extra dev --python-version 3.11 \
      --python-platform x86_64-unknown-linux-gnu -o constraints.txt --upgrade
  Without `--upgrade`, after a change to pyproject.toml, every pin that still fits is kept;
- an action: `gh api repos/OWNER/REPO/commits/TAG -q .sha`, with the release in the comment (one that schedule.yml
  uses also in `DB25_EDITS`, tests/test_archive_push.py). Read `runs:` in its action.yml at that commit: if it is
  `composite`, whatever it `uses:` must be a commit too, or it floats inside the pin;
- setuptools and Wrangler: by hand, in pyproject.toml and cloudflare-scheduler.yml.
"""

import os
import re
import tomllib
from importlib.metadata import distributions
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = {path.name: path.read_text() for path in sorted((ROOT / ".github/workflows").glob("*.yml"))}
PROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text())


def test_every_action_is_pinned_to_a_commit_with_its_release():
    uses = [line.strip() for text in WORKFLOWS.values() for line in text.splitlines()
            if re.match(r"\s*(- )?uses:", line)]
    assert uses
    for line in uses:
        assert re.fullmatch(r"(- )?uses: [\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+", line), line


def test_the_composite_action_is_the_commit_that_pins_what_it_calls():
    # The only composite action in use. Up to v3.0.1 it calls actions/upload-artifact@v4, a movable tag, inside the
    # checkpoint job that holds the secrets; v4.0.0 calls upload-artifact at the commit schedule.yml uses.
    uses = [line.strip() for text in WORKFLOWS.values() for line in text.splitlines()
            if "actions/upload-pages-artifact@" in line]
    assert len(uses) == 2   # pages.yml and schedule.yml
    for line in uses:
        assert line.endswith("@7b1f4a764d45c48632c6b24a0339c27f5614fb0b # v4.0.0"), line


def test_every_package_install_uses_the_constraints():
    installs = [line.strip() for text in WORKFLOWS.values() for line in text.splitlines() if "pip install" in line]
    assert installs
    for line in installs:
        assert "pip install -c constraints.txt -e " in line, line


def test_constraints_agree_with_the_direct_requirements():
    # A direct requirement bumped without recompiling would make every production install fail to resolve.
    pinned = dict(re.findall(r"^([A-Za-z0-9._-]+)==(\S+)", (ROOT / "constraints.txt").read_text(), re.M))
    project = PROJECT["project"]
    for requirement in project["dependencies"] + project["optional-dependencies"]["dev"]:
        name, version = requirement.split("==")
        assert pinned.get(name.lower().replace("_", "-")) == version, requirement


@pytest.mark.skipif(os.environ.get("GITHUB_ACTIONS") != "true", reason="only GitHub's runner installs from the pins")
def test_the_runner_installed_exactly_the_pinned_packages():
    pinned = dict(re.findall(r"^([A-Za-z0-9._-]+)==(\S+)", (ROOT / "constraints.txt").read_text(), re.M))
    installed = {re.sub(r"[-_.]+", "-", dist.metadata["Name"]).lower(): dist.version for dist in distributions()}
    for tool in ("market-brief", "pip", "setuptools", "wheel"):   # this project, and what Python's own setup brings
        installed.pop(tool, None)
    assert installed == pinned


def test_the_build_backend_is_pinned():
    # pip's isolated build does not read `-c`, so the backend is pinned where it is declared.
    assert all("==" in requirement for requirement in PROJECT["build-system"]["requires"])


def test_wrangler_is_one_exact_version():
    text = WORKFLOWS["cloudflare-scheduler.yml"]
    version = re.search(r'wranglerVersion: "(\d+\.\d+\.\d+)"', text).group(1)
    calls = re.findall(r"npx wrangler(\S*)", text)
    assert calls and set(calls) == {f"@{version}"}
