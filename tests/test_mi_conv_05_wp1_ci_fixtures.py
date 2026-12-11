"""MI-CONVERGENCE-05 WP1 (backlog B-8): CI-visible stand-in for the retained 2026-11-25 session tests.

The retained-archive tests in test_mi_conv_03_wp2_ledger.py read the gitignored `local/retained/` and skip in CI. The
code path they exercise is a session whose two syntheses were rejected (nothing published) followed by deterministic
refreshes that published nothing because no interpretation of the session was admitted; flag off nothing is
admitted, flag on the refreshes become data-only editions and the rejected analysis never appears. This builds that
shape from the repository's own fixtures (no private archive is committed) and runs everywhere. The retained tests
stay as they are and still run where the private archives exist.
"""

import json
import zipfile

import pytest
from test_market_state import HOUR_CLOCK, HOUR_NOW, HOURLY, OPEN_CLOCK, OPEN_NOW, OPENING, prints
from test_mi_conv_03_wp2_ledger import build, flag_on, ledger, restore_config, write_archive  # noqa: F401
from test_pipeline import narrative

from market_brief import amon_ledger

REJECTED_BANNER = "Rejected analysis banner that must never reach a page"
SESSION = "2026-11-16"
ERROR = "no accepted interpretation for this session: absent"

# checkpoint -> (kind, packet builder). Refreshes and the close publish nothing; the two syntheses were rejected.
SYNTHESES = ("PREMARKET", "OPEN_30M")
REFRESHES = ("OPEN_1M", "HOURLY_1200", "HOURLY_1300", "HOURLY_1400", "HOURLY_1500")


def packet_for(checkpoint, number):
    if checkpoint in SYNTHESES or checkpoint == "OPEN_1M":
        packet = prints(OPEN_NOW, checkpoint, OPENING, OPEN_CLOCK)
    else:
        packet = prints(HOUR_NOW, checkpoint, HOURLY, HOUR_CLOCK)
    packet["run"].update(mode="LIVE", run_id=f"live-{checkpoint.lower()}-{number:06d}-cccccccc")
    return packet


def rejected_session(folder):
    """Two rejected syntheses (with the rejected narrative kept beside them) and five refreshes with no page."""
    files = {}
    for number, checkpoint in enumerate((*SYNTHESES, *REFRESHES), 1):
        members = {}
        if checkpoint in SYNTHESES:
            rejected = narrative()
            rejected["banner"] = dict(rejected["banner"], title=f"{REJECTED_BANNER} ({checkpoint})")
            members["narrative.rejected.json"] = rejected
        meta = dict(published=None, validation="FAILED", publication=None, interpretation=None, error=ERROR)
        path = folder / f"{SESSION}_market-brief-run-{checkpoint}-{number}_{number}.zip"
        files[checkpoint] = write_archive(path, packet_for(checkpoint, number), meta, members, page=False)
    return files


def test_flag_off_a_session_of_rejected_syntheses_publishes_nothing(tmp_path):
    folder = tmp_path / "in"
    folder.mkdir()
    rejected_session(folder)
    rows, _ = ledger(folder, tmp_path / "out")
    assert len(rows) == 7 and not any(r["admitted"] for r in rows)
    assert all(r["reason"] for r in rows)


@pytest.mark.private_tree
def test_flag_on_the_refreshes_become_data_only_editions_and_the_syntheses_stay_refused(tmp_path, flag_on):  # noqa: F811
    folder = tmp_path / "in"
    folder.mkdir()
    rejected_session(folder)
    rows, out = ledger(folder, tmp_path / "out")
    admitted = sorted(r["checkpoint"] for r in rows if r["admitted"])
    assert admitted == sorted(REFRESHES)
    assert all(r["edition"] == amon_ledger.DATA_ONLY_UNPUBLISHED for r in rows if r["admitted"])
    assert {r["checkpoint"] for r in rows if not r["admitted"]} == set(SYNTHESES)
    for row in rows:
        if row["admitted"]:
            assert row["provenance"]["reconstruction"] == ["no_page_published_that_day"]
    site, built = build(folder, out)
    assert len(built) == 5
    pages = [p for p in (site / "editions").glob("*/index.html")]
    assert len(pages) == 5
    for page in pages:
        text = page.read_text()
        assert "Analysis unavailable" in text
        assert REJECTED_BANNER not in text


@pytest.mark.private_tree
def test_a_rejected_narrative_never_reaches_a_page_even_though_its_archive_is_in_the_ledger_inputs(tmp_path, flag_on):  # noqa: F811
    folder = tmp_path / "in"
    folder.mkdir()
    files = rejected_session(folder)
    with zipfile.ZipFile(files["PREMARKET"]) as archive:
        kept = [n for n in archive.namelist() if n.endswith("narrative.rejected.json")]
        assert kept and REJECTED_BANNER in json.loads(archive.read(kept[0]))["banner"]["title"]
    rows, out = ledger(folder, tmp_path / "out")
    site, _ = build(folder, out)
    assert REJECTED_BANNER not in "".join(p.read_text() for p in site.rglob("*.html"))


def test_the_session_ledger_is_byte_deterministic(tmp_path, flag_on):  # noqa: F811
    folder = tmp_path / "in"
    folder.mkdir()
    rejected_session(folder)
    _, one = ledger(folder, tmp_path / "one")
    _, two = ledger(folder, tmp_path / "two")
    for name in ("editions.jsonl", "records.json"):
        assert (one / name).read_bytes() == (two / name).read_bytes()


def test_flag_on_a_refresh_after_an_admitted_interpretation_is_not_made_data_only(tmp_path, flag_on):  # noqa: F811
    """The safeguard the retained session cannot show: an accepted interpretation earlier in the session blocks the
    data-only reading of a later refresh (it would hide the analysis)."""
    from test_mi_conv_03_wp2_ledger import opening_archive, stored_record
    folder = tmp_path / "in"
    folder.mkdir()
    opening_archive(folder, v2_record=stored_record())
    packet = packet_for("HOURLY_1500", 9)
    write_archive(folder / f"{SESSION}_market-brief-run-HOURLY_1500-9_9.zip", packet,
                  dict(published=None, validation="FAILED", publication=None, interpretation=None, error=ERROR),
                  page=False)
    rows, _ = ledger(folder, tmp_path / "out")
    refusal = next(r for r in rows if r["checkpoint"] == "HOURLY_1500")
    assert not refusal["admitted"] and "admitted earlier" in refusal["data_only_refusal"]
