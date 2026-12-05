import copy
import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import load  # noqa: E402

_spec = importlib.util.spec_from_file_location("plan_check", SCRIPTS / "plan-check.py")
plan_check = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan_check)
SCHEMA = plan_check.read_json(str(SCRIPTS.parent / "skills" / "plan-in-phases" / "stage.schema.json"))

FILES = {"src/covered.py": 10, "tests/test_covered.py": 3, "docs/guide.md": 2, "src/other.py": 40,
         "README.md": 8, "src/lonely.py": 5, "src/named.py": 5, "tests/test_misc.py": 1}


@pytest.fixture(scope="module")
def repo(tmp_path_factory):
    r = tmp_path_factory.mktemp("repo")
    for path, n in FILES.items():
        (r / path).parent.mkdir(parents=True, exist_ok=True)
        (r / path).write_text("".join(f"line {i}\n" for i in range(n - 1)) + ("named.py\n" if "misc" in path else "x\n"))
    env = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
    for args in (["init", "-q"], ["add", "."], [*env, "commit", "-q", "-m", "base"]):
        subprocess.run(["git", "-C", str(r), *args], check=True, capture_output=True)
    return str(r)


def behaviour(*targets):
    return [{"given": "g", "when": "w", "then": "t", "target": t} for t in targets]


BRIEF = {"revision": 1, "title": "t", "order": "first", "goal": "g", "external_inputs": [], "tests": [],
         "done_when": [], "out_of_scope": [],
         "files": [{"path": "src/covered.py", "action": "edit", "role": "r", "lines": "30-150"},
                   {"path": "tests/test_covered.py", "action": "edit", "role": "r", "lines": "under 30"},
                   {"path": "src/new.py", "action": "create", "role": "r", "lines": "under 30"},
                   {"path": "docs/guide.md", "action": "edit", "role": "r", "lines": "under 30"}],
         "provides": [{"kind": "function", "name": "f", "shape": "f()", "used_by": []}], "uses": ["g", "f"],
         "context": {"builds_on": [], "design": [],
                     "code_read": [{"where": "src/other.py:10-19", "shows": "s", "fact": "f"},
                                   {"where": "src/covered.py:1-3", "shows": "s", "fact": "f"},
                                   {"where": "README.md:1-4", "shows": "s", "fact": "f"}]},
         "behaviour": behaviour("a", "a"),
         "checks": ["python -m pytest -q tests/test_covered.py"],
         "load": {"pattern": {"where": "src/other.py:1", "shows": "s"}, "choices": [],
                  "relies_on": [{"where": "src/covered.py:1-5", "shows": "s", "fact": "f"}],
                  "semantics": [], "after_run": False, "retires": []}}
# modules covered and new (a cited file is not one); contracts f and g; lines 10 + 3 + 2 at BASE plus 10 + 4 cited
BASE_DIMS = {"reasoning": 0, "span": 4, "modules": 2, "context_lines": 29, "thinking": 0, "change_lines": 135}


def varied(**changes):
    b = copy.deepcopy(BRIEF)
    for key, value in changes.items():
        where = b["load"] if key in b["load"] else b
        where[key] = value
    return b


REASONING = [varied(pattern=None), varied(choices=["algorithm"]), varied(behaviour=behaviour("a", "a", "a")),
             varied(relies_on=[{"where": "src/other.py:1-2", "shows": "s", "fact": "f"}]),
             varied(semantics=["ordering"]), varied(after_run=True)]
FILE = {"action": "edit", "role": "r", "lines": "under 30"}
THINKING = [varied(files=BRIEF["files"] + [{**FILE, "path": "src/lonely.py"}]),
            varied(files=BRIEF["files"] + [{**FILE, "path": "src/other.py", "action": "delete"}]),
            varied(retires=["old path"]), varied(semantics=["secrets"]), varied(checks=[]),
            varied(behaviour=behaviour("a", "b", "c", "d", "e"))]


def test_dimensions_and_needs(repo):
    base = "HEAD"
    assert load.dimensions(BRIEF, repo, base) == BASE_DIMS
    assert plan_check.validate({"brief": BRIEF, "record": {}}, SCHEMA) == []
    assert [load.dimensions(b, repo, base)["reasoning"] for b in REASONING] == [1] * 6
    assert [load.dimensions(b, repo, base)["thinking"] for b in THINKING] == [1] * 6
    # a test file that names the edited file covers it, as does a check naming the cited path
    named = varied(files=BRIEF["files"] + [{**FILE, "path": "src/named.py"}])
    assert load.dimensions(named, repo, base)["thinking"] == 0
    cited = varied(relies_on=[{"where": "src/other.py:1-2", "shows": "s", "fact": "f"}],
                   checks=["python -m pytest -q tests/test_covered.py -k src/other.py"])
    assert load.dimensions(cited, repo, base)["reasoning"] == 0
    assert load.dimensions(varied(pattern=None, choices=["data_structure"], after_run=True), repo, base)["reasoning"] == 3

    def needs(prompt_tokens=None, **dims):
        return load.needs({**BASE_DIMS, **dims}, prompt_tokens)
    assert [needs(reasoning=n)["coding"] for n in (0, 1, 2, 3)] == [0, 1, 2, 2]
    assert [needs(span=n, modules=1)["comprehension"] for n in (3, 4, 6, 7)] == [0, 1, 1, 2]
    assert [needs(span=n, modules=m)["comprehension"] for n, m in ((4, 3), (4, 4))] == [1, 2]
    assert [needs(context_lines=n)["context"] for n in (999, 1000, 2999, 3000)] == [0, 1, 1, 2]
    assert [needs(t, context_lines=n)["context"] for t, n in ((19999, 0), (20000, 0), (20000, 3000))] == [0, 1, 2]
    assert needs(thinking=3) == {"coding": 0, "comprehension": 1, "context": 0, "thinking": 3}
    assert load.needs_arg({"coding": 1, "comprehension": 2, "context": 0, "thinking": 1}) == \
        "coding:1,comprehension:2,context:0,thinking:1"


def test_old_form_converted(repo):
    old = {k: v for k, v in BRIEF.items() if k != "load"}
    old = {**old, "behaviour": [{"given": "g", "when": "w", "then": "t"}],
           "model_basis": {"J": 2, "R": 2, "C": 2, "K": 2, "P": 2, "V": 2, "S": 1}}
    assert plan_check.validate({"brief": old, "record": {}}, SCHEMA) == []
    assert load.dimensions(old, repo, "HEAD") == {**BASE_DIMS, "reasoning": 2, "thinking": 2}
    all_two = {**old, "model_basis": dict.fromkeys("JRCKPVS", 2)}
    assert load.dimensions(all_two, repo, "HEAD")["reasoning"] == 3


def test_modules_keyed_by_path(repo):
    paths = ["a/__init__.py", "b/__init__.py", "x/util.py", "y/util.py", "stage.py", "stage.schema.json",
             "tests/test_util.py", "tests/test_misc.py"]
    brief = {**BRIEF, "files": [{**FILE, "path": p, "action": "create"} for p in paths],
             "context": {**BRIEF["context"], "code_read": []}}
    # six source files, test_util counting as a util, test_misc as its own module misc
    assert load.dimensions(brief, repo, "HEAD")["modules"] == 7


def test_backticked_citation(repo):
    def wrapped(cites):
        return [{**c, "where": f" `{c['where']}` "} for c in cites]
    brief = varied(relies_on=wrapped(BRIEF["load"]["relies_on"]))
    brief["context"] = {**BRIEF["context"], "code_read": wrapped(BRIEF["context"]["code_read"])}
    assert load.dimensions(brief, repo, "HEAD") == BASE_DIMS
