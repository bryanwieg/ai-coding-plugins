"""The test-reviewer pass of a phase run: removes deleted, cuts sent to the writer's resumed session, one commit of
test files; a lint line on a new test, sent to the writer and then recorded; the fact sheet's Tests section; and
drop_test's edit of a test file."""
import pytest

from conftest import refused_for_usage
from pd.data.plan import RecordedPhase
from pd.rules.phase_tests import drop_test
from pd.render.assess import record_sections
from test_run_throughs import (BUILD, HAPPY, PHASE_JSON, PLAN, TABLE, TOOL_NAMES, assert_inputs_kept, assert_one_move,
                               assert_totals, built, build_report, call_inputs, call_labels, continues, cut_off, drive,
                               first_on, launched, make_repo, read, recorded_calls, stage, transcribed)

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


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_removed_tests_stay_removed_when_the_writers_resumed_call_moves(tmp_path, claude_first):
    plan = {**PLAN, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}]}
    repo = make_repo(tmp_path, plan=plan)
    table = claude_first(repo, repo / "docs/plan", TABLE)
    tests = [written("test_a", "assert 1 == 1"), written("test_b", "assert 2 == 2"),
             written("test_c", "assert 3 == 3", "assert 4 == 4")]
    reviewed = {"structured": {"tests": [verdict("test_b", "remove"),
                                         verdict("test_c", "cut", ["assert 4 == 4"])], "process": None}}
    cut = {**writer_step(BODY, *tests[::2]), "files": {}, "run": ["sed -i '/assert 4 == 4/d' tests/test_new.py"]}
    steps = [*HAPPY[:3], writer_step(BODY, *tests), reviewed, refused_for_usage(), cut, *HAPPY[3:]]
    built(drive(repo, steps, table=table))
    assert (repo / NEW).read_text() == CUT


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


REQUIRED = "import src.one\n\n\ndef test_req():\n    assert src.one.X == 1\n"


def required_repo(tmp_path):
    """(repo, the steps up to the test step) of a phase whose stage 01.2, of kind tests, writes tests/test_req.py for
    O1, with O2 left to the test step."""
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
    return repo, [HAPPY[0], one, req]


def test_tests_stage_outcomes_are_covered_and_its_tests_shown_as_required(tmp_path):
    """An outcome a committed tests stage covers is no send-back of the writer, and the writer and the reviewer are
    shown the tests stage's test file as required and among the existing tests."""
    repo, steps = required_repo(tmp_path)
    test = written("test_a", "assert 1 == 1")
    test["outcomes"] = ["O2"]
    writer = writer_step("def test_a():\n    assert 1 == 1\n", test)
    reviewed = {"structured": {"tests": [verdict("test_a", "keep")], "process": None}}
    built(drive(repo, [*steps, writer, reviewed, *HAPPY[3:]]))
    labels = call_labels(tmp_path / "work")
    assert [x for x in labels if x.startswith("test-")] == ["test-writer", "test-reviewer"]
    for label in ("test-writer", "test-reviewer"):
        text = call_inputs(tmp_path / "work", label)[0]
        assert "required by the plan; never change them: `tests/test_req.py`" in text
        assert "`tests/test_req.py` imports `src/one.py`" in text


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


def test_writer_changing_a_tests_stage_file_is_undone(tmp_path):
    """A writer call that edits a tests stage's test file is rejected and undone: the file and no new test stay."""
    repo, steps = required_repo(tmp_path)
    test = written("test_a", "assert 1 == 1")
    test["outcomes"] = ["O2"]
    writer = writer_step("def test_a():\n    assert 1 == 1\n", test)
    writer["files"]["tests/test_req.py"] = REQUIRED + "\n\ndef test_more():\n    assert src.one.X\n"
    built(drive(repo, [*steps, writer, *HAPPY[3:]]))
    assert read(repo, "phase.json")["record"]["tests"]["writer"]["rejected"] == (
        "it changed a tests stage's test file: tests/test_req.py")
    assert (repo / "tests/test_req.py").read_text() == REQUIRED
    assert not (repo / NEW).exists()


def test_review_that_changes_the_plan_is_rejected(tmp_path):
    plan = {**PLAN, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}]}
    repo = make_repo(tmp_path, plan=plan, more={"spec.md": "Goals: one and two exist."})
    spec = repo / "docs/plan/spec.md"
    before = spec.read_bytes()
    tests = [written("test_a", "assert 1 == 1"), written("test_b", "assert 2 == 2"),
             written("test_c", "assert 3 == 3", "assert 4 == 4")]
    reviewed = {"files": {"docs/plan/spec.md": "overwritten\n"},
                "structured": {"tests": [verdict("test_b", "remove")], "process": None}}
    result = drive(repo, [*HAPPY[:3], writer_step(BODY, *tests), reviewed, *HAPPY[3:]])
    built(result)
    assert spec.read_bytes() == before
    assert "docs/plan/spec.md" in result.stdout + result.stderr
    assert "docs/plan/spec.md" in read(repo, "phase.json")["record"]["tests"]["reviewer"]["rejected"]
    assert (repo / NEW).read_text() == BODY


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_moved_writer_retry_does_not_duplicate_tests(tmp_path, claude_first):
    plan = {**PLAN, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}]}
    repo = make_repo(tmp_path, plan=plan)
    table = claude_first(repo, repo / "docs/plan", TABLE)
    tests = [written("test_a", "assert 1 == 1"), written("test_b", "assert 2 == 2"),
             written("test_c", "assert 3 == 3", "assert 4 == 4")]
    reviewed = {"structured": {"tests": [verdict("test_b", "remove"),
                                         verdict("test_c", "cut", ["assert 4 == 4"])], "process": None}}
    cut = {**writer_step(BODY, *tests[::2]), "files": {}, "run": ["sed -i '/assert 4 == 4/d' tests/test_new.py"]}
    steps = [*HAPPY[:3], writer_step(BODY, *tests), reviewed, refused_for_usage(files={NEW: BODY}), cut, *HAPPY[3:]]
    built(drive(repo, steps, table=table))
    assert (repo / NEW).read_text() == CUT
    moved = call_inputs(tmp_path / "work", "test-writer")[1]
    held, = [x for x in moved.splitlines() if "The tree holds these tests" in x]
    assert f"{NEW}::test_a" in held and f"{NEW}::test_b" not in held


# the step of each call that is cut off: the writer, the reviewer and the writer's resumed call
MOVING = (("test-writer", 3), ("test-reviewer", 4), ("test-writer", 5))


@pytest.mark.parametrize("only_codex", ["at-limit"], indirect=True)
def test_writer_and_reviewer_move_between_tools(tmp_path, monkeypatch, claude_first):
    for tool in TOOL_NAMES:
        for how in ("refused", "stalled"):
            for label, at in MOVING:
                with monkeypatch.context() as patched:
                    _moves(tmp_path / f"{tool}-{how}-{at}", patched, claude_first, (tool, how, label, at))


def _moves(tmp, monkeypatch, offer, case):
    tool, how, label, at = case
    repo = make_repo(tmp, plan={**PLAN, "outcomes": [{**PLAN["outcomes"][0], "phase": "01"}]})
    table = offer(repo, repo / "docs/plan", TABLE)
    first_on(tool, monkeypatch, tmp)
    tests = [written("test_a", "assert 1 == 1"), written("test_b", "assert 2 == 2"),
             written("test_c", "assert 3 == 3", "assert 4 == 4")]
    reviewed = {"structured": {"tests": [verdict("test_b", "remove"),
                                         verdict("test_c", "cut", ["assert 4 == 4"])], "process": None}}
    cut = {**writer_step(BODY, *tests[::2]), "files": {}, "run": ["sed -i '/assert 4 == 4/d' tests/test_new.py"]}
    steps = [*HAPPY[:3], writer_step(BODY, *tests), reviewed, cut, *HAPPY[3:]]
    result = drive(repo, transcribed([*steps[:at], *cut_off(tool, how), *steps[at:]]), table=table)
    output = result.stdout + result.stderr
    built(result)
    assert (repo / NEW).read_text() == CUT
    assert_one_move(output, label, tool, how)
    calls, refusals = launched(tmp), len(cut_off(tool, how))
    other = TOOL_NAMES[1 - TOOL_NAMES.index(tool)]
    assert [x[0] for x in calls[at:at + refusals + 1]] == [*[tool] * refusals, other], calls
    assert not continues(calls[at + refusals][1]), calls[at + refusals][1]
    assert_inputs_kept(tmp / "work", label)
    if at == 5:
        assert continues(calls[at][1]), calls[at][1]
        first, *_, rerun = call_inputs(tmp / "work", "test-writer")
        assert set(first.splitlines()) <= set(rerun.splitlines())
    assert [x["result"] for x in recorded_calls(repo)].count("moved") == 1
    assert_totals(repo, output)
