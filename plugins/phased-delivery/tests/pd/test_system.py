"""O4: the real Runner and Git, and usage readings waited on the fake clock."""

import datetime

from pd.effects.system import Git, Runner

START = datetime.datetime(2026, 12, 3, 10, 0, tzinfo=datetime.UTC).timestamp()
RESETS = START + 3600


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
    assert failures == [f"{p}: outside the repository" for p in paths]
