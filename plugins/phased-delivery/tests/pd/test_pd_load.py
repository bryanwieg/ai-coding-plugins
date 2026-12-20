"""pd's load (pd.rules.load and pd.services.load) on the fixture plan's brief and two more, at a base on a temporary
repository, against fixed values."""
import json
import os
from pathlib import Path
import subprocess

from pd.effects.system import Git, Runner
from pd.rules import load as rules
from pd.services import load as service

FIXTURE = Path(__file__).parent / "fixtures" / "plan"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def briefs():
    """The fixture plan's brief and two more: edits with and without tests, a delete, a create and citations."""
    fixture = json.loads((FIXTURE / "01-one" / "01.1.json").read_text())["brief"]
    load = {"pattern": "a", "choices": [], "relies_on": [{"where": "`app/other.py:5-14`", "why": "w"}],
            "semantics": ["secrets"], "after_run": False, "retires": []}
    files = [("app/core.py", "edit", "30-150"), ("app/big.py", "edit", "over 150"), ("app/tests_x.py", "edit", "under 30"),
             ("tests/test_core.py", "edit", "30-150"), ("app/new.py", "create", "under 30"), ("README.md", "edit", "over 150")]
    wide = {"title": "Wide", "files": [{"path": p, "action": a, "lines": n} for p, a, n in files],
            "provides": [{"name": "f"}], "uses": ["g", "h"], "checks": ["pytest tests/test_core.py"], "load": load,
            "context": {"code_read": [{"where": "app/helper.py:1-40"}, {"where": "app/core.py:3-9"}]},
            "behaviour": [{"target": t, "given": str(i)} for i, t in enumerate(["app/core.py"] * 3 + [None] * 2)]}
    gone = {"title": "Gone", "files": [{"path": "app/old.py", "action": "delete", "lines": "over 150"},
                                       {"path": "app/user.py", "action": "edit", "lines": "under 30"}],
            "provides": [], "uses": [], "checks": [], "behaviour": [{"target": "app/user.py"}],
            "load": {**load, "relies_on": [], "semantics": [], "retires": ["x"]},
            "context": {"code_read": [{"where": "app/user.py:1-20"}]}}
    return [fixture, wide, gone]


def repository(root, briefs):
    """A repository holding the briefs' edited files, some with a test file, so every dimension varies."""
    paths = sorted({f["path"] for b in briefs for f in b["files"] if f["action"] != "create"})
    for i, path in enumerate(paths):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("line\n" * (len(path) % 7 + 1))
        if i % 3 == 0:
            (root / "tests").mkdir(exist_ok=True)
            (root / "tests" / f"test_{rules.module_of(path)}.py").write_text(f"# {os.path.basename(path)}\n")
    env = {**os.environ, **GIT_ENV}
    for cmd in (["init", "-q"], ["add", "-A"], ["commit", "-q", "--allow-empty", "-m", "base"]):
        subprocess.run(["git", "-C", str(root), *cmd], env=env, check=True, capture_output=True)
    return subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True,
                          check=True).stdout.strip()


# the dimensions, then the needs at no prompt estimate and at 35000 tokens and their arguments, for each of briefs()
# on repository(): the values the script pd.services.load replaced gave, which the test adjusts where pd differs;
# Gone's thinking is 2 concerns, as no checks and its untested file are the one untested concern
OLD = [
    ({"reasoning": 1, "span": 1, "modules": 1, "context_lines": 4, "thinking": 1, "change_lines": 15},
     [{"comprehension": 0, "context": 0, "thinking": 1}, {"comprehension": 0, "context": 1, "thinking": 1}],
     ["comprehension:0,context:0,thinking:1", "comprehension:0,context:1,thinking:1"]),
    ({"reasoning": 2, "span": 8, "modules": 5, "context_lines": 68, "thinking": 3, "change_lines": 610},
     [{"comprehension": 1, "context": 0, "thinking": 3}, {"comprehension": 1, "context": 1, "thinking": 3}],
     ["comprehension:1,context:0,thinking:3", "comprehension:1,context:1,thinking:3"]),
    ({"reasoning": 0, "span": 2, "modules": 2, "context_lines": 9, "thinking": 2, "change_lines": 215},
     [{"comprehension": 0, "context": 0, "thinking": 2}, {"comprehension": 0, "context": 1, "thinking": 2}],
     ["comprehension:0,context:0,thinking:2", "comprehension:0,context:1,thinking:2"]),
]


def test_load_matches(tmp_path):
    given = briefs()
    base = repository(tmp_path, given)
    git = Git(str(tmp_path), Runner())
    for brief, (expected, needs, args) in zip(given, OLD, strict=True):
        dims = service.dimensions(brief, git, base)
        # pd counts only the brief's own substantive files' modules, the old script every file's and its cited
        # files' too; pd holds no deleted file in context, and counts no load-free file (README.md)
        unheld = sum(len((tmp_path / f["path"]).read_text().splitlines()) for f in brief["files"]
                     if f["action"] == "delete" or rules.no_load(f))
        assert dims["context_lines"] == expected["context_lines"] - unheld, brief["title"]
        free = sum(rules.MIDPOINTS[f["lines"]] for f in brief["files"] if rules.no_load(f))
        assert without(dims) == without({**expected, "change_lines": expected["change_lines"] - free}), brief["title"]
        # coding now counts writing difficulty alone: none of these crosses with no pattern or runs after
        assert dims["reasoning"] == 0, brief["title"]
        # span now adds the moved items: the wide brief's relies_on module no check covers
        assert dims["span"] - dims["modules"] - len(rules.span_items(brief)) == \
            expected["span"] - expected["modules"], brief["title"]
        assert dims["modules"] <= expected["modules"], brief["title"]
        for tokens, want, arg in zip((None, 35000), needs, args):
            assert rules.needs(expected, tokens) == want
            assert rules.needs_arg(want) == arg


def without(dims):
    return {k: v for k, v in dims.items() if k not in ("modules", "span", "context_lines", "reasoning")}


def test_prompt_threshold():
    dims = {"reasoning": 0, "span": 1, "modules": 1, "context_lines": 0, "thinking": 0, "change_lines": 1}
    assert [rules.needs(dims, t)["context"] for t in (34999, 35000)] == [0, 1]


def test_thinking_capped_for_a_stage_of_short_files(tmp_path):
    # three concerns hold (retires by the delete, untested by no checks, five behaviours on one target), and the
    # secret adds security; every file under 30 lines caps nothing
    load = {"pattern": None, "choices": [], "relies_on": [], "semantics": [], "after_run": False, "retires": []}
    short = {"files": [{"path": "a.sh", "action": "delete", "lines": "under 30"}], "checks": [], "load": load,
             "behaviour": [{"target": "a.sh", "given": str(i)} for i in range(5)]}
    git = Git(str(tmp_path), Runner())
    longer = {**short, "files": [{**short["files"][0], "lines": "30-150"}]}
    secret = {**short, "load": {**load, "semantics": ["secrets"]}}
    assert [service.thinking(b, git, "HEAD") for b in (short, longer, secret)] == [3, 3, 4]


def test_untested_skips_a_file_type_the_repository_does_not_test(tmp_path):
    # no test names tool.sh or any .sh file: no fact about tool.sh; core.py has no test among Python tests: counted
    base = repository(tmp_path, [{"files": [{"path": p, "action": "edit"} for p in ("bin/tool.sh", "app/core.py",
                                                                                   "app/a.py", "q", "run")]}])
    git = Git(str(tmp_path), Runner())
    assert [service.untested(git, base, p) for p in ("bin/tool.sh", "app/core.py", "run")] == [False, True, True]


def test_documentation_and_comments_only_files_carry_no_load(tmp_path):
    """A stage of a documentation file and a comments-only change has every dimension 0, whatever its contracts and
    load facts."""
    wide = briefs()[1]
    base = repository(tmp_path, [wide])
    files = [{"path": "README.md", "action": "edit", "lines": "30-150"},
             {"path": "app/core.py", "action": "edit", "lines": "30-150", "comments_only": True}]
    only = {**wide, "files": files, "uses": ["g"], "load": {**wide["load"], "after_run": True}}
    assert service.dimensions(only, Git(str(tmp_path), Runner()), base) == dict.fromkeys(service.DIMENSIONS, 0)


def test_driver_brief_with_empty_checks_and_tested_files_is_not_untested(tmp_path):
    # sorted paths a, b, c, d: repository() gives a and d a test
    paths = ["app/a.py", "app/b.py", "app/c.py", "app/d.py"]
    gone = briefs()[2]
    load = {**gone["load"], "retires": []}

    def brief(*edited):
        return {**gone, "files": [{"path": p, "action": "edit", "lines": "under 30"} for p in edited],
                "behaviour": [], "context": {"code_read": []}, "load": load, "checks": []}
    base = repository(tmp_path, [brief(*paths)])
    git = Git(str(tmp_path), Runner())
    tested, bare = brief("app/a.py", "app/d.py"), brief("app/a.py", "app/b.py")
    assert service.concerns(tested, git, base, True) == []
    assert service.concerns(tested, git, base, False) == ["untested"]
    assert service.concerns(bare, git, base, True) == ["untested"]
    assert service.dimensions(tested, git, base, False)["thinking"] == service.dimensions(tested, git, base, True)["thinking"] + 1
