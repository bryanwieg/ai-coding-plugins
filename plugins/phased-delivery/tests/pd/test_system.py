"""O4: the real Runner and Git, and usage readings waited on the fake clock."""

import datetime
import json
import os
import signal

from pd.effects.fakes import FakeClock
from pd.effects.system import Git, Runner
from pd.effects.usage import rejected, wait_under_limit

START = datetime.datetime(2026, 12, 3, 10, 0, tzinfo=datetime.timezone.utc).timestamp()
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
