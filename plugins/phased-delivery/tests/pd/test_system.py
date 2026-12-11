"""O4: the real Runner and Git, and usage readings waited on the fake clock."""

import datetime
import json
import os
import signal

from pd.effects.fakes import FakeClock
from pd.effects.system import Git, Runner
from pd.effects.usage import rejected, wait_under_limit

START = datetime.datetime(2026, 12, 3, 10, 0, tzinfo=datetime.UTC).timestamp()
RESETS = START + 3600


def rate_limit_stream(path, status, five_hour):
    event = {"type": "rate_limit_event", "written_at": "2026-12-03T10:00:00Z",
             "rate_limit_info": {"status": status, "unifiedWindows": {
                 "five_hour": {"utilization": five_hour, "resetsAt": RESETS},
                 "seven_day": {"utilization": 0.2, "resetsAt": RESETS + 86400}}}}
    path.write_text(json.dumps({"type": "system"}) + "\n" + json.dumps(event) + "\n")
    return str(path)


def check_child(tmp_path):
    proc = Runner().spawn(["sh", "-c", "echo one; echo two; sleep 30 & sleep 30"], str(tmp_path), None, None)
    read = proc.lines(0.1)
    got = [next(read), next(read), next(read)]
    assert got == ["one\n", "two\n", None]
    proc.stop_group()
    assert proc.wait() == -signal.SIGTERM
    try:
        os.killpg(proc.popen.pid, 0)
        alive = True
    except ProcessLookupError:
        alive = False
    assert not alive, "a child of the stopped group still runs"


def check_git(tmp_path):
    runner = Runner()
    repo = tmp_path / "repo"
    repo.mkdir()
    for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@example.com"],
                ["git", "config", "user.name", "t"]):
        assert runner.run(cmd, str(repo)).code == 0
    (repo / "a.txt").write_text("a\n")
    git = Git(str(repo), runner)
    assert git.changed_paths() == ["a.txt"]
    first = git.commit(["a.txt"], "add a")
    assert git.changed_paths() == []
    assert git.head().startswith(first)
    (repo / "a.txt").write_text("b\n")
    (repo / "new.txt").write_text("n\n")
    assert sorted(git.changed_paths()) == ["a.txt", "new.txt"]
    assert "+b" in git.diff(first, ["a.txt"])
    patch = git.patch(first, ["a.txt", "new.txt"])
    assert "+b" in patch and "new file mode" in patch and "+n" in patch
    second = git.commit(["a.txt"], "change a")
    assert second != first
    assert git.changed_paths() == ["new.txt"]
    # a bad base fails even when every path is untracked, as `git diff BASE -- paths` does
    try:
        git.patch("nosuch", ["new.txt"])
    except RuntimeError as e:
        assert str(e).startswith("git diff nosuch: ")
    else:
        raise AssertionError("patch over a bad base did not raise")


def check_usage(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))  # no status line reading
    stream = rate_limit_stream(tmp_path / "stream.jsonl", "allowed", 0.96)
    clock, said = FakeClock(START), []
    wait_under_limit([stream], clock, said.append)
    assert said == ["Claude's 5h window is 96% used (limit 95%); waiting until it resets at 2026-12-03 11:00 UTC"]
    assert clock.now() > RESETS
    under = rate_limit_stream(tmp_path / "under.jsonl", "allowed", 0.94)
    clock, said = FakeClock(START), []
    wait_under_limit([under], clock, said.append)
    assert said == [] and clock.now() == START
    assert rejected(stream) is None
    refused = rate_limit_stream(tmp_path / "refused.jsonl", "rejected", 1)
    assert rejected(refused) == {"window": "5h window", "used": 100.0, "resets_at": RESETS}
    assert rejected(str(tmp_path / "missing.jsonl")) is None


def test_runner_git_usage(tmp_path, monkeypatch):
    check_child(tmp_path)
    check_git(tmp_path)
    check_usage(tmp_path, monkeypatch)


def new_repo(path):
    """A git repository at path with a.txt committed, and its Git."""
    path.mkdir()
    runner = Runner()
    for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@example.com"],
                ["git", "config", "user.name", "t"]):
        assert runner.run(cmd, str(path)).code == 0
    (path / "a.txt").write_text("a\n")
    git = Git(str(path), runner)
    git.commit(["a.txt"], "add a")
    return git


def test_restore_removes_untracked_worktree(tmp_path):
    repo = tmp_path / "repo"
    git = new_repo(repo)
    assert git.runner.run(["git", "worktree", "add", "-q", "o1wt"], str(repo)).code == 0
    (repo / "plain").mkdir()
    (repo / "plain" / "f").write_text("f\n")
    assert git.restore(["o1wt/", "plain"]) == []
    assert not (repo / "o1wt").exists() and not (repo / "plain").exists()
    assert "o1wt" not in git.runner.run(["git", "worktree", "list", "--porcelain"], str(repo)).out


def test_restore_refuses_outside_paths(tmp_path):
    repo = tmp_path / "repo"
    git = new_repo(repo)
    outside = tmp_path / "outside.txt"
    outside.write_text("o\n")
    paths = ["../outside.txt", str(outside)]
    failures = git.restore(paths)
    assert outside.exists()
    assert len(failures) == 2
    assert all(p in line and "outside the repository" in line for p, line in zip(paths, failures)), failures


def test_restore_edge_cases(tmp_path):
    repo = tmp_path / "repo"
    git = new_repo(repo)
    run = git.runner.run
    assert run(["git", "worktree", "add", "-q", "wt"], str(repo)).code == 0
    (repo / "plain" / "deep").mkdir(parents=True)
    (repo / "plain" / "deep" / "f").write_text("f\n")
    assert git.restore(["wt", "plain/"]) == []
    assert not (repo / "wt").exists() and not (repo / "plain").exists()
    assert "wt" not in run(["git", "worktree", "list", "--porcelain"], str(repo)).out
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "kept.txt").write_text("k\n")
    (repo / "link").symlink_to(folder)
    (repo / "a.txt").write_text("changed\n")
    (repo / "new.txt").write_text("n\n")
    assert git.restore(["a.txt", "../folder/kept.txt", "link", "new.txt"]) == ["../folder/kept.txt: outside the repository"]
    assert (repo / "a.txt").read_text() == "a\n" and not (repo / "new.txt").exists()
    assert not (repo / "link").is_symlink() and (folder / "kept.txt").read_text() == "k\n"
    assert git.restore(["."]) == [".: outside the repository"] and (repo / "a.txt").exists()


def test_git_reads(tmp_path):
    repo, outside = tmp_path / "repo", tmp_path / "outside"
    repo.mkdir()
    outside.mkdir()
    runner = Runner()
    for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@example.com"],
                ["git", "config", "user.name", "t"]):
        assert runner.run(cmd, str(repo)).code == 0
    (repo / "a.txt").write_text("a\n")
    git = Git(str(repo), runner)
    first = git.commit(["a.txt"], "add a")
    (repo / "a.txt").write_text("b\n")
    assert git.show(first, "a.txt") == "a\n"
    assert git.show(first, "missing.txt") is None
    assert git.tracked() == ["a.txt"]
    assert os.path.samefile(git.toplevel(), repo)
    away = Git(str(outside), runner)
    assert (away.show("HEAD", "a.txt"), away.tracked(), away.toplevel()) == (None, [], None)



def test_git_listed(tmp_path):
    repo, outside = tmp_path / "repo", tmp_path / "outside"
    repo.mkdir()
    outside.mkdir()
    runner = Runner()
    for cmd in (["git", "init", "-q"], ["git", "config", "user.email", "t@example.com"],
                ["git", "config", "user.name", "t"]):
        assert runner.run(cmd, str(repo)).code == 0
    (repo / ".gitignore").write_text("ignored.txt\n")
    (repo / "a.txt").write_text("a\n")
    git = Git(str(repo), runner)
    git.commit([".gitignore", "a.txt"], "add a")
    (repo / "new.txt").write_text("n\n")
    (repo / "ignored.txt").write_text("i\n")
    assert sorted(git.listed()) == [".gitignore", "a.txt", "new.txt"]
    assert Git(str(outside), runner).listed() is None
