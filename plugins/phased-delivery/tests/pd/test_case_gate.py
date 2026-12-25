import json
import re
import subprocess
import sys
import time
from pathlib import Path

CASE_GATE = Path(__file__).parents[2] / "scripts" / "case-gate.py"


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


LONG = "\n" * 501
# 26 statements on one line, so that no run of lines repeats
SMALL = "def many():\n    " + "; ".join(["print()"] * 26) + "\n\n\nmany()\n"


def branch_raising_the_limit(git):
    """A feature branch off main whose uncommitted settings allow the 501 lines of app.py."""
    commit(git, module_with(), "base")
    git.output("checkout", "-q", "-b", "feature")
    Path(git.top, ".phased-delivery").mkdir()
    Path(git.top, ".phased-delivery", "helpers.json").write_text('{"limits": {"file_lines": 1000}}')


def reply(run):
    return json.loads(run.stdout or "{}")


def findings(text):
    """The level, place, metric and value of each finding line in text."""
    shape = re.compile(r"  - (\w+) \w+ (\S+) .*?(\S+) (\d+/\d+): ")
    return [found.groups() for found in map(shape.match, text.splitlines()) if found]


def test_turn_reports_high_findings_after_the_edit_sends_back_once_and_tells_what_is_left(repo, tmp_path, monkeypatch):
    monkeypatch.setenv("TMPDIR", str(tmp_path))  # where the session's markers are kept
    branch_raising_the_limit(repo)
    event = {"session_id": "s1", "cwd": repo.top, "tool_name": "Bash", "tool_input": {"command": "w"}}
    case_gate(repo, "prompt", event=event)
    time.sleep(0.05)  # file times are coarse: the writes must be later than the prompt
    Path(repo.top, "app.py").write_text(LONG)
    Path(repo.top, "small.py").write_text(SMALL)
    Path(repo.top, "broken.py").write_text("def (:\n")

    edited = reply(case_gate(repo, "edit", event=event)).get("hookSpecificOutput", {})
    again = case_gate(repo, "edit", event=event)
    sent_back = reply(case_gate(repo, "stop", event={**event, "stop_hook_active": False}))
    ended = reply(case_gate(repo, "stop", event={**event, "stop_hook_active": True}))

    high = ("high", "app.py:1", "file_lines", "501/500")
    assert findings(edited.get("additionalContext", "")) == [high]
    assert (again.returncode, again.stdout) == (0, "")
    assert sent_back["decision"] == "block"
    assert findings(sent_back["reason"]) == [high]
    assert "decision" not in ended
    assert findings(ended["systemMessage"]) == [high, ("low", "small.py:1", "statements", "26/25")]
    lines = ended["systemMessage"].splitlines()
    assert [line[4:].split(":")[0] for line in lines if line.startswith("  - ") and not findings(line)] == ["broken.py"]
    assert [int(n) for line in lines if not line.startswith("  - ") for n in re.findall(r"\d+", line)] == [3]


def test_commit_and_pull_request_check_refuse_only_high_findings_under_the_base_limits(repo):
    branch_raising_the_limit(repo)
    Path(repo.top, "app.py").write_text(LONG)
    Path(repo.top, "small.py").write_text(SMALL)
    repo.output("add", "-A")
    event = {"tool_name": "Bash", "cwd": repo.top, "tool_input": {"command": "git commit -m x"}}

    denied = reply(case_gate(repo, "hook", event=event)).get("hookSpecificOutput", {})
    repo.output("commit", "-q", "-m", "long")
    checked = case_gate(repo, "check", "--base", "main")

    high = ("high", "app.py:1", "file_lines", "501/500")
    assert denied.get("permissionDecision") == "deny"
    assert findings(denied.get("permissionDecisionReason", "")) == [high]
    assert checked.returncode == 1
    assert findings(checked.stdout) == [high]
