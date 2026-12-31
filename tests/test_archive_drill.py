"""MI-CHRISTMAS-04: the restore drill (scripts/archive_store/drill.py) on a real run folder, a local archive and a saved
artifact. It passes on a sound archive and on nothing less. Nothing leaves the machine."""

import importlib.util
import io
import json
import shutil
import subprocess
import sys
import zipfile

import pytest
from test_archive_push import full_clone, tool
from test_cadence import TUE, day  # noqa: F401  (fixture)

from market_brief.evidence import ROOT

sys.path.insert(0, str(ROOT / "scripts/archive_store"))
SPEC = importlib.util.spec_from_file_location("archive_drill", ROOT / "scripts/archive_store/drill.py")
drill = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(drill)
sys.path.pop(0)
HEAD = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
pytestmark = pytest.mark.skipif(not HEAD, reason="needs this repository's own history")
RUN = "70"
ATTEMPT = '{"schema_version": "market-brief.synthesis-attempt.v1"}'


@pytest.fixture
def kept(day, tmp_path, monkeypatch):  # noqa: F811
    """(archive, saved artifacts, run folder) of one accepted run made with the code at HEAD."""
    monkeypatch.delenv("APCA_API_KEY_ID", raising=False)
    assert day.run(f"{TUE}T13:00:00+00:00", "PREMARKET", intraday=False) == 0
    folder = day.folder("PREMARKET")
    meta = json.loads((folder / "metadata.json").read_text())
    (folder / "metadata.json").write_text(json.dumps(dict(meta, code_revision=HEAD)))
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path in sorted(folder.iterdir()):
            archive.write(path, f"{TUE}/{folder.name}/{path.name}")
        archive.writestr(f"attempts/{TUE}-PREMARKET.json", ATTEMPT)  # production's artifact holds it since December 22
    saved = tmp_path / "saved"
    (saved / "runs").mkdir(parents=True)
    (saved / "5.zip").write_bytes(buffer.getvalue())
    (saved / "runs" / f"{RUN}.json").write_text(json.dumps([dict(
        id=5, name=f"market-brief-run-PREMARKET-{RUN}", expired=False,
        digest="sha256:" + tool.sha256_bytes(buffer.getvalue()))]))
    runs = tmp_path / "pushed"
    shutil.copytree(folder, runs / TUE / folder.name)
    (runs / "attempts").mkdir()
    (runs / "attempts" / f"{TUE}-PREMARKET.json").write_text(ATTEMPT)
    store = tmp_path / "store"
    tool.ingest_run(store, "b", runs, None, RUN, "1")
    remote = tmp_path / "archive.git"
    subprocess.run(["git", "init", "--quiet", "--bare", "--initial-branch=main", str(remote)], check=True)
    tool.push(store, str(remote), tmp_path / "work", "Seed")
    return remote, saved, folder


def ran(kept, tmp_path, capsys, name="drill", **more):
    remote, saved, _ = kept
    argv = dict(archive=remote, code=ROOT, work=tmp_path / name, saved=saved, **more)
    code = drill.main([part for key, value in argv.items() for part in (f"--{key}", str(value))])
    return code, capsys.readouterr().out


def test_a_sound_archive_gives_back_github_s_files_and_the_page(kept, tmp_path, capsys):
    # The page was never published, so that one step stays open; with it in the history the drill passes.
    code, out = ran(kept, tmp_path, capsys)
    assert "files equal GitHub's artifact 5, whose digest was checked" in out
    assert "is the kept page, byte for byte" in out and "FAILED" not in out
    assert code == 1 and out.count("NOT DONE") == 1 and "not in the clone's published history" in out
    public = full_clone(ROOT, tmp_path / "public")
    (public / "publish/index.html").write_bytes((kept[2] / "brief.html").read_bytes())
    subprocess.run(["git", "-c", "user.name=x", "-c", "user.email=x@invalid", "commit", "--quiet", "-am", "Publish"],
                   cwd=public, check=True)
    remote, saved, _ = kept
    assert drill.main(["--archive", str(remote), "--code", str(public), "--work", str(tmp_path / "again"),
                       "--saved", str(saved)]) == 0
    assert "DRILL PASSED" in capsys.readouterr().out


def test_a_page_that_cannot_be_built_again_fails(kept, tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(drill, "REBUILD", "print('another page')")
    code, out = ran(kept, tmp_path, capsys)
    assert code == 1 and "differs from the kept page" in out


def test_github_naming_another_digest_fails(kept, tmp_path, capsys):
    _, saved, _ = kept
    listing = json.loads((saved / "runs" / f"{RUN}.json").read_text())
    listing[0]["digest"] = "sha256:" + "0" * 64
    (saved / "runs" / f"{RUN}.json").write_text(json.dumps(listing))
    code, out = ran(kept, tmp_path, capsys)
    assert code == 1 and "does not have the digest GitHub names" in out


def test_a_missing_run_and_an_uncompared_one_are_no_pass(kept, tmp_path, capsys):
    code, out = ran(kept, tmp_path, capsys, run="71")
    assert code == 1 and "run 71: not in the archive" in out
    (kept[1] / "runs" / f"{RUN}.json").unlink()
    code, out = ran(kept, tmp_path, capsys, "second")
    assert code == 1 and "NOT DONE run 70: GitHub's own artifact was not there" in out


def test_it_never_writes_into_a_folder_that_holds_something(kept, tmp_path, capsys):
    (tmp_path / "full").mkdir()
    (tmp_path / "full" / "mine").write_text("x")
    with pytest.raises(SystemExit, match="is not empty"):
        ran(kept, tmp_path, capsys, "full")
