"""O3: --packet, --pack and --relocate of python3 -m pd.cli.plan_check do what plan-check.py's do."""

import copy
import subprocess
import sys

from pd.services.pack import pack
from pd.services.packet import packet, relocate
from test_pd_plan_check import SCRIPT, old, unloaded, unloaded_all
import test_plan_check as plan_tests

PHASE_DIR = "plan/01-rate-limit"


def moved_repo(root):
    """The old tests' plan citing login in a repository whose later commit moves login down; the base commit."""
    files = copy.deepcopy(plan_tests.FILES)
    plan_tests.brief(files, "01.2")["context"]["code_read"] = [
        {"where": "app/views.py:1-2", "shows": "def login", "fact": "the view"}]
    root.mkdir()
    plan_tests.run(root, files)
    git, base = plan_tests.commit_base(root)
    (root / "app" / "views.py").write_text("import os\n\n\n\n\n\ndef login():\n    return render()\n")
    subprocess.run(git + ["commit", "-qam", "move login"], check=True)
    return base


def outputs(root, base):
    """The packet, pack and relocate runs' exit, stdout and stderr, and the stage files after --relocate."""
    runs = [subprocess.run([sys.executable, str(SCRIPT), str(root / "plan"), "--repo", str(root), *args],
                           capture_output=True, text=True)
            for args in (["--packet", "01.2"], ["--packet", "09.9"], ["--pack", "01.2"],
                         ["--pack", "01.2", "--base", base], ["--relocate", "01", "--base", base])]
    stages = {f.name: f.read_text() for f in sorted((root / PHASE_DIR).glob("01.*.json"))}
    return {"runs": [[p.returncode, p.stdout, p.stderr] for p in runs], "stages": stages}


def test_same_packet_text(tmp_path):
    root = tmp_path / "repo"
    base = moved_repo(root)
    assert unloaded_all(outputs(root, base)) == old("packet", root, base)


def test_packet_and_relocate(tmp_path):
    root = tmp_path / "repo"
    base = moved_repo(root)
    captured = old("packet", root, base)
    # the packet runs first, as relocation rewrites the citation the packet shows
    assert unloaded(packet(str(root / "plan"), "01.2", str(root))) == captured["runs"][0][1]
    assert relocate(str(root / "plan"), "01", str(root), base) == (0, captured["runs"][4][1].splitlines(), [])
    assert "01.2: app/views.py:1-2 -> " in captured["runs"][4][1]
    assert (root / PHASE_DIR / "01.2.json").read_text() == captured["stages"]["01.2.json"]


def test_pack_relative_repo(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    base = moved_repo(root)
    whole = pack(str(root / "plan"), ["01.2"], str(root), base)
    monkeypatch.chdir(tmp_path)
    # Git runs `git -C top` with cwd top, so a relative top other than "." would be applied twice
    assert pack(str(root / "plan"), ["01.2"], "repo", base) == whole
