"""The case gate's two commands: the session hook's denial of a commit and the check of a branch's history."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from pd.effects.system import Git, Runner

CASE_GATE = Path(__file__).parents[2] / "scripts" / "case-gate.py"


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A git repository on branch main, with no commit yet and none of the user's settings."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("PHASED_DELIVERY_PYTEST", raising=False)
    top = tmp_path / "repo"
    top.mkdir()
    git = Git(str(top), Runner())
    git.output("init", "-q", "-b", "main")
    git.output("config", "user.name", "t")
    git.output("config", "user.email", "t@example.invalid")
    return git


def commit(git, text, message):
    Path(git.top, "test_a.py").write_text(text)
    git.output("add", "test_a.py")
    git.output("commit", "-q", "-m", message)


def case_gate(git, *args, event=None):
    return subprocess.run([sys.executable, str(CASE_GATE), *args], cwd=git.top, input=json.dumps(event),
                          capture_output=True, text=True, check=False)


def refusal(line):
    """The allowance and the named cases of a case-refusal line."""
    head, _, named = line.partition(": ")
    return int(head.rsplit(" ", 1)[1]), named.split(", ")


def module_with(*names):
    return "".join(f"def {name}():\n    pass\n\n\n" for name in ("test_base", *names))


def hook(git, text, command="git commit -am x"):
    """The hook's exit code and decision on command with text as the tracked test file, unstaged."""
    Path(git.top, "test_a.py").write_text(text)
    event = {"tool_name": "Bash", "cwd": git.top, "tool_input": {"command": command}}
    run = case_gate(git, "hook", event=event)
    answer = json.loads(run.stdout) if run.stdout else {}
    return run.returncode, answer.get("hookSpecificOutput", answer)


def test_session_commit_is_denied_over_the_allowance_or_when_uncountable(repo):
    commit(repo, module_with(), "base")
    _, alone = hook(repo, module_with("test_one", "test_two", "test_three"))
    repo.output("config", "phased-delivery.base", "gone")
    _, unset = hook(repo, module_with())
    repo.output("config", "--unset", "phased-delivery.base")
    repo.output("checkout", "-q", "-b", "feature")

    _, over = hook(repo, module_with("test_one", "test_two", "test_three"))
    within = hook(repo, module_with("test_one", "test_two"))
    _, broken = hook(repo, "import a_module_that_is_not_there\n" + module_with())
    Path(repo.top, "test_a.py").write_text(module_with("test_one", "test_two", "test_three"))
    repo.output("add", "test_a.py")
    _, skipped = hook(repo, module_with("test_one"), "git diff --cached --quiet && git add -A; git commit -m x")

    assert list(alone) == ["systemMessage"]  # on main with no remote no branch can be compared, so the commit runs
    assert unset.get("permissionDecision") == "deny"
    assert over.get("permissionDecision") == "deny"
    assert refusal(over["permissionDecisionReason"]) == (
        2, ["test_a.py::test_one (1)", "test_a.py::test_three (1)", "test_a.py::test_two (1)"])
    assert within == (0, {})
    assert broken.get("permissionDecision") == "deny"
    assert skipped.get("permissionDecision") == "deny"  # the staged three would be committed, not the file's one


def rows(*ids):
    return (f"import pytest\n\n\n@pytest.mark.parametrize('v', {list(ids)}, ids={list(ids)})\n"
            "def test_x(v):\n    pass\n")


def test_removing_a_phase_row_leaves_the_unphased_addition_charged(repo):
    commit(repo, rows("a"), "base")
    base = repo.head()
    commit(repo, rows("a", "b", "c"), "add two\n\nPhase: plans/p/01-first")
    commit(repo, rows("a", "b", "c", "d"), "add one")
    commit(repo, rows("a", "c", "d"), "remove one")

    run = case_gate(repo, "check", "--base", base)

    assert run.returncode == 1
    assert [refusal(line) for line in run.stdout.splitlines()] == [(0, ["test_a.py::test_x (1)"])]
