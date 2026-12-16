"""The test-reviewer pass of a phase run: removes deleted, cuts sent to the writer's resumed session, one commit of
test files; a lint line on a new test, sent to the writer and then recorded; the fact sheet's Tests section; and
drop_test's edit of a test file."""
import pytest

from pd.data.plan import RecordedPhase
from pd.rules.phase_tests import drop_test
from pd.render.assess import record_sections
from test_run_throughs import BUILD, HAPPY, PLAN, built, call_inputs, call_labels, drive, make_repo, read

NEW = "tests/test_new.py"
BODY = "def test_a():\n    assert 1 == 1\n\n\ndef test_b():\n    assert 2 == 2\n\n\ndef test_c():\n    assert 3 == 3\n    assert 4 == 4\n"
CUT = "def test_a():\n    assert 1 == 1\n\n\ndef test_c():\n    assert 3 == 3\n"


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
    tests = [written("test_a", "assert 1 == 1"), written("test_b", "assert 2 == 2"),
             written("test_c", "assert 3 == 3", "assert 4 == 4")]
    reviewed = {"structured": {"tests": [verdict("test_b", "remove"),
                                         verdict("test_c", "cut", ["assert 4 == 4"])], "process": None}}
    steps = [*HAPPY[:3], writer_step(BODY, *tests), reviewed, {**writer_step(BODY, *tests[::2]), "files": {}, "run": ["sed -i '/assert 4 == 4/d' tests/test_new.py"]}, *HAPPY[3:]]
    built(drive(repo, steps))
    assert (repo / NEW).read_text() == CUT
    assert read(repo, "phase.json")["record"]["tests"]["reviewer"]["verdicts"] == {"keep": 1, "cut": 1, "remove": 1}
    labels = call_labels(tmp_path / "work")
    assert [x for x in labels if x.startswith("test-")] == ["test-writer", "test-reviewer", "test-writer"]


def test_lint_line_on_a_new_test_goes_to_the_writer_then_to_the_review(tmp_path):
    plan = {**PLAN, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}]}
    report = 'for f; do echo "$f:2: E1 bad"; done; exit 1'
    linters = [{"files": "tests/*.py", "command": ["sh", "-c", report, "lint"]}]
    repo = make_repo(tmp_path, plan=plan, more={"build.json": {**BUILD, "linters": linters}})
    writer = writer_step("def test_a():\n    assert 1 == 1\n", written("test_a", "assert 1 == 1"))
    reviewed = {"structured": {"tests": [verdict("test_a", "keep")], "process": None}}
    drive(repo, [*HAPPY[:3], writer, reviewed, {**writer, "files": {}}, *HAPPY[3:]])
    sent = call_inputs(tmp_path / "work", "test-writer")[1].splitlines()
    assert [x for x in sent if x.startswith("- tests/")] == ["- tests/test_new.py:2: E1 bad"]
    found = read(repo, "review-tests.json")["findings"]
    assert [(x["kind"], x["file"], x["line"]) for x in found] == [("lint", "tests/test_new.py", 2)]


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


@pytest.mark.parametrize("text,expect", [
    ("def test_a():\n    pass\n\n\ndef test_b():\n    pass\n\n\ndef test_c():\n    pass\n",
     "def test_a():\n    pass\n\n\ndef test_c():\n    pass\n"),
    ("import pytest\n\n\n@pytest.mark.x\n@pytest.mark.y\ndef test_b():\n    pass\n\n\ndef test_c():\n    pass\n",
     "import pytest\n\n\ndef test_c():\n    pass\n"),
    ("class T:\n    def test_b(self):\n        pass\n", "class T:\n    pass\n"),
])
def test_dropped_test_leaves_valid_file(text, expect):
    assert drop_test("tests/test_x.py", text, "test_b") == expect
