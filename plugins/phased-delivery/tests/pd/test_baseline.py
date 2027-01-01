import os
from pathlib import Path

import pytest
from test_run_throughs import git

from pd.effects.baseline import Baseline, BaselineError
from pd.effects.system import Git, Runner


def write(folder, texts):
    for name, text in texts.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)


def files(folder):
    """Each file and link under folder, git's own left out, to a link's target or a file's bytes and mode."""
    found = {}
    for root, folders, names in os.walk(folder):
        folders[:] = [d for d in folders if d != ".git"]
        links = [d for d in folders if os.path.islink(os.path.join(root, d))]
        for name in (*names, *links):
            path = Path(root, name)
            held = os.readlink(path) if path.is_symlink() else (path.read_bytes(), path.stat().st_mode)
            found[str(path.relative_to(folder))] = held
    return found


def state(top):
    return files(top), git(top, "ls-files", "-v", "-s"), git(top, "status", "--porcelain")


def test_restore_puts_back_bytes_modes_links_and_index(tmp_path):
    top = tmp_path / "repo"
    top.mkdir()
    (top / "tool.sh").write_text("#!/bin/sh\n")
    (top / "tool.sh").chmod(0o755)
    (top / "data.bin").write_bytes(b"\x00\xff\x01")
    (top / "link").symlink_to("a.txt")
    write(top, {"a.txt": "base\n", "back.txt": "base\n", "gone.txt": "gone\n", ".gitignore": ".env\ncache/\n",
                ".env": "KEY=1\n", "cache/run": "1\n"})
    git(top, "init", "-q")
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "base")
    write(top, {"a.txt": "staged\n"})
    git(top, "add", "a.txt")
    write(top, {"a.txt": "user\n", "back.txt": "dirty\n", "new/untracked.txt": "mine\n"})
    git(top, "rm", "-q", "gone.txt")
    (top / "mode.txt").write_text("unchanged")
    (top / "mode.txt").chmod(0o644)
    git(top, "update-index", "--assume-unchanged", "back.txt")
    before = state(top)
    baseline = Baseline(Git(str(top), Runner()), str(tmp_path / "plan"), [])

    git(top, "update-index", "--no-assume-unchanged", "back.txt")
    git(top, "update-index", "--skip-worktree", "link")
    assert set(baseline.changed()) == {"back.txt", "link"}
    baseline.restore(["link"])
    assert baseline.changed() == ["back.txt"]
    write(top, {"a.txt": "call\n", "back.txt": "base\n", "gone.txt": "again\n", "made/file.txt": "made\n"})
    git(top, "add", "a.txt", "gone.txt", "made/file.txt")
    git(top, "mv", "data.bin", "moved.bin")
    (top / "tool.sh").unlink()
    write(top, {"tool.sh/inner": "folder\n"})
    (top / "link").unlink()
    (top / "link").write_text("a file\n")
    (top / "new" / "untracked.txt").unlink()

    for mode in (0o654, 0o645):
        (top / "mode.txt").chmod(mode)
        assert "mode.txt" in baseline.changed()
    assert "back.txt" in baseline.changed()
    baseline.restore()
    assert state(top) == before

    write(top, {"cache/run": "22\n"})  # a folder ignored whole is not watched
    assert baseline.changed() == []
    write(top, {".env": "KEY=changed\n"})
    with pytest.raises(BaselineError) as raised:
        baseline.changed()
    assert raised.value.paths == [".env"]
