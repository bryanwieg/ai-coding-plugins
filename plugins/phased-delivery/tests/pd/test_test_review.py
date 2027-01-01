import subprocess

import pytest

from conftest import refused_for_usage
from pd.data.plan import RecordedPhase
from pd.rules.phase_tests import drop_test
from pd.render.assess import record_sections
from test_run_throughs import (BUILD, HAPPY, PHASE_JSON, PLAN, STAGE_REVIEW, TABLE, built, build_report, call_inputs,
                               call_labels, drive, git, make_repo, read, stage)

NEW = "tests/test_new.py"
BODY = "def test_a():\n    assert 1 == 1\n    assert 4 == 4\n\n\ndef test_b():\n    assert 2 == 2\n"
CUT = "def test_a():\n    assert 1 == 1\n"


def written(name, *lines):
    part = {"asserts": list(lines), "decides": "src/one.txt:1", "line": "x", "reader": "r", "change": "c",
            "failed": lines[0]}
    return {"test": f"{NEW}::{name}", "outcomes": ["O1"], "entry": "e", "parts": [part]}


def writer_step(files, *tests):
    return {"files": {NEW: files},
            "structured": {"tests": list(tests), "covered": [], "skipped": [], "failing": [], "conventions": [],
                           "process": None}}


def verdict(name, kind, cut=()):
    return {"test": f"{NEW}::{name}", "verdict": kind, "failed": [1] if kind == "cut" else [], "cut": list(cut),
            "reason": "r"}


def test_reviewer_removes_and_cuts_reach_the_commit(tmp_path):
    plan = {**PLAN, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}]}
    repo = make_repo(tmp_path, plan=plan)
    tests = [written("test_a", "assert 1 == 1", "assert 4 == 4"), written("test_b", "assert 2 == 2")]
    reviewed = {"structured": {"tests": [verdict("test_b", "remove"),
                                         verdict("test_a", "cut", ["assert 4 == 4"])], "process": None}}
    steps = [*HAPPY[:6], writer_step(BODY, *tests), reviewed, {**writer_step(BODY, *tests[:1]), "files": {}, "run": ["sed -i '/assert 4 == 4/d' tests/test_new.py"]}, *HAPPY[6:]]
    built(drive(repo, steps))
    assert (repo / NEW).read_text() == CUT
    assert read(repo, "phase.json")["record"]["tests"]["reviewer"]["verdicts"] == {"keep": 0, "cut": 1, "remove": 1}
    subjects = git(repo, "log", "--format=%s", "--", NEW).splitlines()
    assert subjects == ["01-demo tests: revised after their review", "01-demo tests: written"]
    labels = call_labels(tmp_path / "work")
    assert [x for x in labels if x.startswith("test-")] == ["test-writer", "test-reviewer", "test-writer"]


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_removed_tests_stay_removed_when_the_writers_resumed_call_moves(tmp_path, claude_first):
    plan = {**PLAN, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}]}
    repo = make_repo(tmp_path, plan=plan)
    table = claude_first(repo, repo / "docs/plan", TABLE)
    tests = [written("test_a", "assert 1 == 1", "assert 4 == 4"), written("test_b", "assert 2 == 2")]
    reviewed = {"structured": {"tests": [verdict("test_b", "remove"),
                                         verdict("test_a", "cut", ["assert 4 == 4"])], "process": None}}
    cut = {**writer_step(BODY, *tests[:1]), "files": {}, "run": ["sed -i '/assert 4 == 4/d' tests/test_new.py"]}
    steps = [*HAPPY[:6], writer_step(BODY, *tests), reviewed, refused_for_usage(), cut, *HAPPY[6:]]
    built(drive(repo, steps, table=table))
    assert (repo / NEW).read_text() == CUT


def test_review_removes_a_writer_created_file_after_its_last_test(tmp_path):
    plan = {**PLAN, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}]}
    existing = "tests/test_existing.py"
    before = tmp_path / "repo" / existing
    before.parent.mkdir(parents=True)
    before.write_text("import math\n")
    repo = make_repo(tmp_path, plan=plan)
    test = written("test_a", "assert math.sqrt(4) == 2")
    other = {**written("test_b", "assert math.sqrt(9) == 3"), "test": f"{existing}::test_b"}
    writer = writer_step("import math\n\n\ndef test_a():\n    assert math.sqrt(4) == 2\n", test, other)
    writer["files"][existing] = before.read_text() + "\n\ndef test_b():\n    assert math.sqrt(9) == 3\n"
    removals = [verdict("test_a", "remove"), {**verdict("test_b", "remove"), "test": other["test"]}]
    reviewed = {"structured": {"tests": removals, "process": None}}
    built(drive(repo, [*HAPPY[:6], writer, reviewed, *HAPPY[6:]]))
    assert not (repo / NEW).exists()
    listing = subprocess.check_output(["git", "ls-tree", "--name-only", "HEAD", "--", NEW], cwd=repo, text=True)
    assert listing.splitlines() == []
    assert before.is_file()


def test_lint_line_on_a_new_test_goes_to_the_writer_then_to_the_review(tmp_path):
    plan = {**PLAN, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}]}
    report = 'for f; do echo "$f:2: E1 bad"; done; exit 1'
    linters = [{"files": "tests/*.py", "command": ["sh", "-c", report, "lint"]}]
    repo = make_repo(tmp_path, plan=plan, more={"build.json": {**BUILD, "linters": linters}})
    writer = writer_step("def test_a():\n    assert 1 == 1\n", written("test_a", "assert 1 == 1"))
    reviewed = {"structured": {"tests": [verdict("test_a", "keep")], "process": None}}
    drive(repo, [*HAPPY[:6], writer, reviewed, {**writer, "files": {}}, *HAPPY[6:]])
    sent = call_inputs(tmp_path / "work", "test-writer")[1].splitlines()
    assert [x for x in sent if x.startswith("- tests/")] == ["- tests/test_new.py:2: E1 bad"]
    found = read(repo, "review-tests.json")["findings"]
    assert [(x["kind"], x["file"], x["line"]) for x in found] == [("lint", "tests/test_new.py", 2)]


# the review of required_repo's phase, which adds the code file src/one.py
NEEDED = {"file": "src/one.py", "verdict": "needed", "requirement": "O1", "closest_file": "src/base.txt", "finding": None}
ANSWERED = {"structured": {**HAPPY[6]["structured"], "new_files": [NEEDED]}}
REQUIRED = "import src.one\n\n\ndef test_req():\n    assert src.one.X == 1\n"


def required_repo(tmp_path):
    """The tests stage 01.2 covers O1; O2 is left to the test step."""
    outcomes = [{**PLAN["outcomes"][0], "phase": "01"}, {**PLAN["outcomes"][0], "id": "O2", "phase": "01"}]
    phases = [{**PLAN["phases"][0], "kind": "work"},
              {"phase": "02", "dir": "02-docs", "name": "Docs", "kind": "docs", "depends_on": ["01"]}]
    first = stage("Write one", "first", "src/one.py")
    first["brief"]["kind"] = "skeleton+interfaces"
    second = stage("Write the outcome test", "after 01.1", "tests/test_req.py")
    second["brief"].update(kind="tests", tests=[{"test": "tests/test_req.py::test_req", "kind": "outcome",
                                                 "action": "writes", "proves": "p", "outcome": "O1"}])
    docs = stage("Docs", "first", "docs/one.md")
    repo = make_repo(tmp_path, {"01.1": first, "01.2": second}, plan={**PLAN, "outcomes": outcomes, "phases": phases},
                     more={"02-docs/phase.json": PHASE_JSON, "02-docs/02.1.json": docs})
    one = {"files": {"src/one.py": "X = 1\n"}, "structured": build_report("src/one.py")}
    req = {"files": {"tests/test_req.py": REQUIRED},
           "structured": build_report("tests/test_req.py")}
    return repo, [*HAPPY[:2], one, STAGE_REVIEW, req, STAGE_REVIEW]


def test_tests_stage_outcomes_are_covered_and_its_tests_shown_as_required(tmp_path):
    repo, steps = required_repo(tmp_path)
    test = written("test_a", "assert 1 == 1")
    test["outcomes"] = ["O2"]
    writer = writer_step("def test_a():\n    assert 1 == 1\n", test)
    reviewed = {"structured": {"tests": [verdict("test_a", "keep")], "process": None}}
    built(drive(repo, [*steps, writer, reviewed, ANSWERED]))
    labels = call_labels(tmp_path / "work")
    assert [x for x in labels if x.startswith("test-")] == ["test-writer", "test-reviewer"]
    for label in ("test-writer", "test-reviewer"):
        text = call_inputs(tmp_path / "work", label)[0]
        assert "required by the plan; never change them: `tests/test_req.py`" in text
        assert "`tests/test_req.py` imports `src/one.py`" in text
    text = call_inputs(tmp_path / "work", "review")[0]
    assert "- Files the phase's test writer changed:\n  - `tests/test_new.py`\n- New code files:" in text


def recorded(pid, written, verdicts):
    writer = {"model": "opus", "effort": "high", "tokens": 100, "cost": 1.0, "seconds": 60, "written": written,
              "skipped": [], "conventions": 0}
    reviewer = {"model": "opus", "effort": "medium", "tokens": 50, "cost": 0.5, "seconds": 30, "verdicts": verdicts}
    return RecordedPhase(pid, "n", f"{pid}-n", {"tests": {"done": [], "writer": writer, "reviewer": reviewer}}, [], {}, {})


def test_fact_sheet_keep_rate_per_phase_and_plan():
    plan = {"description": "d", "size": {"verdict": "full"}}
    phases = [recorded("01", 3, {"keep": 2, "cut": 1, "remove": 0}), recorded("02", 2, {"keep": 1, "cut": 0, "remove": 1})]
    lines = record_sections(plan, phases)[7]
    keep = [line.split("keep rate ")[1] for line in lines]
    assert keep == ["2/3", "1/2", "3/5"]


@pytest.mark.parametrize("text,name,expect", [
    ("def test_a():\n    pass\n\n\ndef test_b():\n    pass\n\n\ndef test_c():\n    pass\n",
     "test_b", "def test_a():\n    pass\n\n\ndef test_c():\n    pass\n"),
    ("import pytest\n\n\n@pytest.mark.x\n@pytest.mark.y\ndef test_b():\n    pass\n\n\ndef test_c():\n    pass\n",
     "test_b", "import pytest\n\n\ndef test_c():\n    pass\n"),
    ("class T:\n    def test_b(self):\n        pass\n", "T::test_b", "class T:\n    pass\n"),
])
def test_dropped_test_leaves_valid_file(text, name, expect):
    assert drop_test("tests/test_x.py", text, name) == expect


def test_writer_changing_a_tests_stage_file_is_undone(tmp_path):
    repo, steps = required_repo(tmp_path)
    test = written("test_a", "assert 1 == 1")
    test["outcomes"] = ["O2"]
    writer = writer_step("def test_a():\n    assert 1 == 1\n", test)
    writer["files"]["tests/test_req.py"] = REQUIRED + "\n\ndef test_more():\n    assert src.one.X\n"
    built(drive(repo, [*steps, writer, ANSWERED]))
    assert read(repo, "phase.json")["record"]["tests"]["writer"]["rejected"] == (
        "it changed a tests stage's test file: tests/test_req.py")
    assert (repo / "tests/test_req.py").read_text() == REQUIRED
    assert not (repo / NEW).exists()


def test_review_that_changes_the_plan_is_rejected(tmp_path):
    plan = {**PLAN, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}]}
    repo = make_repo(tmp_path, plan=plan, more={"spec.md": "Goals: one and two exist."})
    spec = repo / "docs/plan/spec.md"
    before = spec.read_bytes()
    tests = [written("test_a", "assert 1 == 1", "assert 4 == 4"), written("test_b", "assert 2 == 2")]
    reviewed = {"files": {"docs/plan/spec.md": "overwritten\n"},
                "structured": {"tests": [verdict("test_b", "remove")], "process": None}}
    result = drive(repo, [*HAPPY[:6], writer_step(BODY, *tests), reviewed, *HAPPY[6:]])
    built(result)
    assert spec.read_bytes() == before
    assert "docs/plan/spec.md" in result.stdout + result.stderr
    assert "docs/plan/spec.md" in read(repo, "phase.json")["record"]["tests"]["reviewer"]["rejected"]
    assert (repo / NEW).read_text() == BODY
