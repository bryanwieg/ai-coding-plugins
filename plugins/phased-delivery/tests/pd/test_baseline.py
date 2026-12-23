"""Baseline over real temporary git repositories: what a restore puts back, what it leaves and what it keeps when it
fails."""
import os
import stat
from pathlib import Path

import pytest
from test_run_throughs import git

from pd.effects.baseline import Baseline, BaselineError
from pd.effects.system import Git, Runner


def repository(top, texts):
    """A git repository at top with one commit of texts."""
    top.mkdir(parents=True)
    git(top, "init", "-q")
    write(top, texts)
    git(top, "add", "-A")
    git(top, "commit", "-q", "--allow-empty", "-m", "base")
    return top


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
    return files(top), git(top, "ls-files", "-s"), git(top, "status", "--porcelain")


def backups(top):
    return list((top / ".git").glob("pd-base-*"))


def test_restore_puts_back_bytes_modes_links_and_index(tmp_path):
    top = tmp_path / "repo"
    top.mkdir()
    (top / "tool.sh").write_text("#!/bin/sh\n")
    (top / "tool.sh").chmod(0o755)
    (top / "data.bin").write_bytes(b"\x00\xff\x01")
    (top / "link").symlink_to("a.txt")
    write(top, {"a.txt": "base\n", "back.txt": "base\n", "gone.txt": "gone\n"})
    git(top, "init", "-q")
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "base")
    write(top, {"a.txt": "staged\n"})
    git(top, "add", "a.txt")
    write(top, {"a.txt": "user\n", "back.txt": "dirty\n", "new/untracked.txt": "mine\n"})
    git(top, "rm", "-q", "gone.txt")
    before = state(top)
    baseline = Baseline(Git(str(top), Runner()), str(tmp_path / "plan"), [])

    write(top, {"a.txt": "call\n", "back.txt": "base\n", "gone.txt": "again\n", "made/file.txt": "made\n"})
    git(top, "add", "a.txt", "gone.txt", "made/file.txt")
    git(top, "mv", "data.bin", "moved.bin")
    (top / "tool.sh").unlink()
    write(top, {"tool.sh/inner": "folder\n"})
    (top / "link").unlink()
    (top / "link").write_text("a file\n")
    (top / "new" / "untracked.txt").unlink()

    assert "back.txt" in baseline.changed()
    baseline.restore()
    baseline.close()
    assert state(top) == before


@pytest.mark.parametrize("kind", ["tracked", "ignored", "external"])
def test_plan_folder_is_covered_when_ignored_or_external(tmp_path, kind):
    ignore = {".gitignore": "plan/\n"} if kind == "ignored" else {}
    top = repository(tmp_path / "repo", {"a.txt": "a\n", **ignore})
    plan = (tmp_path if kind == "external" else top) / "plan"
    write(plan, {"spec.md": "spec\n", "plan.json": "{}\n", "01-x/01.1.json": "{}\n", "runs/log": "log\n",
                 "work/call": "call\n", "__pycache__/m.pyc": "old\n"})
    write(top, {".pytest_cache/v": "old\n"})
    if kind == "tracked":
        git(top, "add", "plan/spec.md", "plan/plan.json", "plan/01-x/01.1.json")
        git(top, "commit", "-q", "-m", "plan")
    before = files(plan)
    baseline = Baseline(Git(str(top), Runner()), str(plan), [str(plan / "work")])

    left = {"runs/log": "more\n", "runs/added": "new\n", "work/call": "more\n", "work/added": "new\n",
            "__pycache__/m.pyc": "new\n", "__pycache__/added.pyc": "new\n"}
    write(plan, {**left, "spec.md": "changed\n", "plan.json": "{", "added.md": "added\n"})
    (plan / "01-x" / "01.1.json").unlink()
    write(top, {".pytest_cache/v": "new\n"})
    baseline.restore()
    baseline.close()

    after = files(plan)
    assert {name: after.pop(name)[0] for name in left} == {name: text.encode() for name, text in left.items()}
    assert after == {name: held for name, held in before.items() if name not in left}
    assert (top / ".pytest_cache" / "v").read_text() == "new\n"


def failed(baseline):
    """The BaselineError of restoring baseline, after which close keeps its backup, open to its owner alone."""
    with pytest.raises(BaselineError) as error:
        baseline.restore()
    baseline.close()
    backup = Path(error.value.backup)
    assert backup.is_dir() and stat.S_IMODE(backup.stat().st_mode) == 0o700
    return error.value


def test_failed_restore_keeps_its_backup(tmp_path):
    def taken(name):
        top = repository(tmp_path / name, {"a.txt": "a\n"})
        return top, Baseline(Git(str(top), Runner()), str(tmp_path / "plan"), [])

    top, baseline = taken("locked")
    write(top, {"a.txt": "staged\n"})
    git(top, "add", "a.txt")
    (top / ".git" / "index.lock").touch()
    assert failed(baseline).paths == ["a.txt"]

    top, baseline = taken("moved")
    git(top, "commit", "-q", "--allow-empty", "-m", "moved")
    failed(baseline)

    top, baseline = taken("clean")
    write(top, {"a.txt": "call\n"})
    baseline.restore()
    baseline.close()
    assert not backups(top)
