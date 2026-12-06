"""pd's load (pd.rules.load and pd.services.load) against the values scripts/load.py gave, on the fixture plan's
brief and two more, at a base on a temporary repository."""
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


# scripts/load.py's dimensions, then its needs at no prompt estimate and at 35000 tokens and their arguments, for each
# of briefs() on repository(), captured while that script held its body
OLD = [
    ({"reasoning": 1, "span": 1, "modules": 1, "context_lines": 4, "thinking": 1, "change_lines": 15},
     [{"coding": 1, "comprehension": 0, "context": 0, "thinking": 1}, {"coding": 1, "comprehension": 0, "context": 1, "thinking": 1}],
     ["coding:1,comprehension:0,context:0,thinking:1", "coding:1,comprehension:0,context:1,thinking:1"]),
    ({"reasoning": 2, "span": 8, "modules": 5, "context_lines": 68, "thinking": 3, "change_lines": 610},
     [{"coding": 2, "comprehension": 2, "context": 0, "thinking": 3}, {"coding": 2, "comprehension": 2, "context": 1, "thinking": 3}],
     ["coding:2,comprehension:2,context:0,thinking:3", "coding:2,comprehension:2,context:1,thinking:3"]),
    ({"reasoning": 0, "span": 2, "modules": 2, "context_lines": 9, "thinking": 3, "change_lines": 215},
     [{"coding": 0, "comprehension": 0, "context": 0, "thinking": 3}, {"coding": 0, "comprehension": 0, "context": 1, "thinking": 3}],
     ["coding:0,comprehension:0,context:0,thinking:3", "coding:0,comprehension:0,context:1,thinking:3"]),
]


def test_load_matches(tmp_path):
    given = briefs()
    base = repository(tmp_path, given)
    git = Git(str(tmp_path), Runner())
    for brief, (expected, needs, args) in zip(given, OLD, strict=True):
        dims = service.dimensions(brief, git, base)
        # pd counts only the brief's own substantive files' modules, the old script every file's and its cited
        # files' too; pd holds no deleted file in context
        deleted = sum(len((tmp_path / f["path"]).read_text().splitlines()) for f in brief["files"]
                      if f["action"] == "delete")
        assert dims["context_lines"] == expected["context_lines"] - deleted, brief["title"]
        assert without(dims) == without(expected), brief["title"]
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


def test_modules_count_substantive_files():
    def brief(*files):
        return {"files": [{"path": p, "action": a, "lines": n} for p, a, n in files]}
    # a rename across many files, or deletions with one-line caller fixes, asks little comprehension
    assert rules.modules(brief(*[(f"app/m{i}.py", "edit", "under 30") for i in range(6)])) == set()
    assert rules.modules(brief(("app/old.py", "delete", "over 150"), ("app/user.py", "edit", "under 30"),
                               ("tests/test_old.py", "delete", "over 150"))) == set()
    assert rules.modules(brief(("app/new.py", "create", "under 30"), ("app/core.py", "edit", "30-150"),
                               ("app/big.py", "edit", "over 150"), ("tests/test_core.py", "edit", "30-150"),
                               ("README.md", "edit", "over 150"))) == {"app/new", "app/core", "app/big"}
    # a move, a file created under the name of one the brief deletes, is no more work than the deletion
    assert rules.modules(brief(("tests/test_a.py", "delete", "over 150"), ("tests/pd/test_a.py", "create", "over 150"),
                               ("app/b.py", "delete", "30-150"), ("lib/b.py", "create", "30-150"))) == set()


def test_prompt_threshold():
    dims = {"reasoning": 0, "span": 1, "modules": 1, "context_lines": 0, "thinking": 0, "change_lines": 1}
    assert [rules.needs(dims, t)["context"] for t in (34999, 35000)] == [0, 1]


def shaped(pattern=None, uses=(), files=("app/a.py",), after_run=False, **load):
    """A brief working substantively (30-150 lines) in files, with load facts beyond pattern and after_run."""
    facts = {"pattern": pattern, "choices": [], "relies_on": [], "semantics": [], "after_run": after_run,
             "retires": [], **load}
    return {"files": [{"path": p, "action": "edit", "lines": "30-150"} for p in files], "provides": [],
            "uses": list(uses), "checks": ["pytest tests/test_a.py"], "behaviour": [], "load": facts,
            "context": {"code_read": []}}


def test_coding_items():
    internal = shaped()
    assert rules.coding_items(internal) == [] and rules.needs(dims_of(internal))["coding"] == 0
    for crossing in (shaped(uses=["g"], after_run=True), shaped(files=("app/a.py", "lib/b.py"), after_run=True)):
        assert rules.coding_items(crossing) == ["no-pattern", "after_run"] and rules.needs(dims_of(crossing))["coding"] == 2
    targeted = shaped(pattern={"where": "app/a.py:1-2"}, uses=["g"], choices=["a heap"],
                      semantics=["ordering", "concurrency"])
    targeted["behaviour"] = [{"target": "app/a.py", "given": str(i)} for i in range(3)]
    assert rules.coding_items(targeted) == [] and rules.reasoning(targeted) == 0
    old = {"model_basis": {"P": 2, "J": 2, "S": 1, "K": 0}}
    assert rules.reasoning(old) == 2


def dims_of(brief):
    return {"reasoning": rules.reasoning(brief), "span": 0, "modules": 0, "context_lines": 0, "thinking": 0}


def test_span_items(tmp_path):
    base = repository(tmp_path, [])
    git = Git(str(tmp_path), Runner())
    relied = [{"where": "`app/auth.py:1-5`", "why": "w"}, {"where": "app/auth.py:20-30", "why": "w"}]
    brief = shaped(uses=["g"], semantics=["format", "trust_boundary"], relies_on=relied)
    assert rules.span_items(brief) == ["format", "trust_boundary", "relies_on app/auth"]
    assert service.dimensions(brief, git, base)["span"] == 1 + 1 + 3
    many = shaped(pattern={"where": "app/a.py:1-2"})
    many["behaviour"] = [{"target": "app/a.py", "given": "g", "when": "w"}] * 2 + \
        [{"target": "app/a.py", "given": str(i), "when": "w"} for i in range(3)]
    assert service.thinking(many, git, base) == 1  # the edited file has no test; four distinct rules
    outline = {k: v for k, v in brief.items() if k not in ("behaviour", "checks", "context")}
    dims = service.dimensions(outline, git, base)
    assert rules.span_items(outline) == ["format", "trust_boundary"] and dims["span"] == 4
    assert dims["thinking"] == 1  # only the untested edited file: no checks field is not the no-checks item
