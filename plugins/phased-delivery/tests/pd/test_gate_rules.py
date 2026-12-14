import pytest

from pd.rules import gate

BRIEF = {"files": [{"path": "src/a.py"}, {"path": "tests/test_a.py"}]}
HIGH = {"level": "high"}
LOW = {"level": "medium"}
PASS, FAIL = {"cmd": "c", "exit": 0}, {"cmd": "c", "exit": 1}


def att(model="m", effort="high", revision=1, result="failed"):
    return {"model": model, "effort": effort, "revision": revision, "result": result}


SCOPE = [  # changed, fix, fix_tests, plan_rel, outside, tests_outside
    (["src/a.py", "tests/test_a.py"], False, False, "docs/plan", [], []),
    (["src/b.py", "tests/test_b.py"], False, False, "docs/plan", ["src/b.py", "tests/test_b.py"], []),
    (["src/b.py", "tests/test_b.py"], True, False, "docs/plan", ["src/b.py", "tests/test_b.py"], []),
    (["src/b.py", "tests/test_b.py"], False, ["tests/test_b.py"], "docs/plan", ["src/b.py", "tests/test_b.py"], []),
    (["src/b.py", "tests/test_b.py", "tests/test_c.py"], True, ["tests/test_b.py", "tests/test_d.py"], "docs/plan",
     ["src/b.py", "tests/test_c.py"], ["tests/test_b.py"]),
    (["x/__pycache__/a.cpython.pyc", "b.pyc", ".pytest_cache/v"], False, False, "docs/plan", [], []),
    (["docs/plan/01/a.json", "docs/planner.md"], False, False, "docs/plan", ["docs/planner.md"], []),
    (["anything.py"], False, False, ".", [], []),
]

VERDICT = [  # exit, checks, measured, outside, (result, why)
    (8, [], [], [], ("stopped", "budget reached")),
    (2, [], [], [], ("error", "build exit 2")),
    (0, [], [], ["x.py"], ("failed", "changed files outside the stage: x.py")),
    (0, [PASS, FAIL], [HIGH], [], ("failed", "check failed")),
    (0, [PASS], [LOW, HIGH], [], ("failed", "measured")),
    (0, [PASS], [LOW], [], ("accepted", "")),
]

CAN_TRY = [  # attempts, model, effort, revision, index of the blocking attempt or None
    ([], "m", "high", 1, None),
    ([att()], "m", "high", 1, 0),
    ([att(result="error")], "m", "high", 1, None),
    ([att(result="accepted")], "m", "high", 2, None),
    ([att(model="o"), att(effort="low"), att(result="stopped")], "m", "high", 1, 2),
]

SPEND = [  # spent, total
    ([], 0),
    ([{"premium": True, "cost": 1.5, "cap": 3.0}, {"premium": False, "cost": 9.0, "cap": 9.0}], 1.5),
    ([{"premium": True, "cost": None, "cap": 3.0}, {"premium": True, "cost": None, "cap": None}], 3.0),
    ([{"premium": True, "cost": 0.0, "cap": 3.0}], 0.0),
]

RUN = {"stage": "01.1", "fingerprint": "f", "checks": [{"cmd": "a", "exit": 0, "tail": "ok"}]}
REUSE = [  # run, stage, commands, fingerprint, reused
    (RUN, "01.1", ["a"], "f", [{"cmd": "a", "exit": 0, "tail": ""}]),
    (RUN, "01.2", ["a"], "f", []),
    (RUN, "01.1", ["b"], "f", []),
    (RUN, "01.1", ["a"], "g", []),
    ({**RUN, "checks": [{"cmd": "a", "exit": 1, "tail": ""}]}, "01.1", ["a"], "f", []),
    ({}, "01.1", [], "f", []),
]


def test_gate_rule_tables():
    for changed, fix, fix_tests, plan_rel, outside, tests in SCOPE:
        assert gate.scope(changed, BRIEF, fix, fix_tests, plan_rel) == (outside, tests), changed
    for exit, checks, measured, outside, want in VERDICT:
        assert gate.verdict(exit, checks, measured, outside) == want, want
    for attempts, model, effort, revision, blocking in CAN_TRY:
        want = None if blocking is None else attempts[blocking]
        assert gate.can_try(attempts, model, effort, revision) is want, attempts
    for spent, total in SPEND:
        assert gate.spend(spent) == pytest.approx(total), spent
    for run, stage, commands, fingerprint, want in REUSE:
        assert gate.reused(run, stage, commands, fingerprint) == want, (stage, commands, fingerprint)


def test_added_tests_names_only_new_test_functions():
    """A test kept, renamed away or moved between files is not added; a new Python or Go test is."""
    texts = {"tests/test_a.py": ("def test_kept():\n    pass\ndef test_moved():\n    pass\n",
                                 "def test_kept():\n    pass\n\nasync def test_new():\n    pass\n"),
             "tests/test_b.py": ("", "def helper():\n    pass\ndef test_moved():\n    pass\n"),
             "pkg/a_test.go": ("", "func TestGo(t *testing.T) {}\n")}
    assert gate.added_tests(texts) == ["pkg/a_test.go::TestGo", "tests/test_a.py::test_new"]
    assert gate.verdict(0, [], [], [], ["tests/test_a.py::test_new"]) == (
        "failed", "adds tests: tests/test_a.py::test_new")
