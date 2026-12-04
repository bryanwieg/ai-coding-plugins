"""O5: the plan-wide checks are pd.rules functions, tested by tables of small plans with no file access."""

import pytest

from pd.rules.plan import build_positions
from pd.rules.plan_checks import plan_problems
from pd.rules.stage_shape import shape_problems

OUTCOME = {"id": "O1", "title": "t", "observable": "it works", "how_to_check": "run it",
           "sources": [{"doc": "spec", "section": "Goals", "quote": "it works"}]}
TEST = {"test": "tests/test_a.py::test_a", "kind": "outcome", "action": "writes", "proves": "p", "outcome": "O1"}


def plan(**changes):
    return {"format": 2, "description": "d", "goal": "g", "why": "w", "size": {"verdict": "quick", "evidence": ["e"]},
            "outcomes": [OUTCOME], "decisions": [], "existing": [],
            "phases": [{"phase": "01", "dir": "01-work", "name": "work", "kind": "work", "depends_on": []},
                       {"phase": "02", "dir": "02-docs", "name": "docs", "kind": "docs", "depends_on": ["01"]}],
            **changes}


def stage(sid, kind="internals", order="first", files=("app/a.py",), tests=(), **changes):
    phase = sid[:2]
    brief = {"revision": 1, "title": "t", "kind": kind, "order": order,
             "files": [{"path": p, "action": "create", "role": "r", "lines": "30-150"} for p in files],
             "provides": [], "uses": [], "goal": "g", "context": {"builds_on": [], "code_read": [], "design": []},
             "behaviour": [], "external_inputs": [], "tests": list(tests), "done_when": ["it works"],
             "checks": ["pytest tests/test_a.py"], "out_of_scope": [], "model_basis": dict.fromkeys("JRCKPVS", 0),
             **changes}
    return {"brief": brief, "record": {}, "phase": phase, "file": f"{phase}-work/{sid}.json"}


def stages(*items):
    return {s["file"].split("/")[1][:-5]: s for s in items}


GOOD = stages(stage("01.1", tests=[TEST], files=("app/a.py", "tests/test_a.py")),
              stage("02.1", kind="docs", order="after 01.1", files=("README.md",)))
NO_DOCS = [{"phase": "01", "dir": "01-work", "name": "work", "kind": "work", "depends_on": []}]
UNKNOWN_USE = stages(stage("01.1", tests=[TEST], files=("app/a.py", "tests/test_a.py"), uses=["nowhere"]))
SUITE = stages(stage("01.1", tests=[TEST], files=("app/a.py", "tests/test_a.py"), checks=["pytest"]))
INTERNALS = stages(stage("01.1", tests=[TEST], files=("app/a.py", "tests/test_a.py")),
                   stage("01.2", order="after 01.1", files=("app/b.py",)))

# (rule, its arguments, the problem kinds it reports)
ROWS = [
    (plan_problems, (plan(), GOOD, set(), None, False, ""), set()),
    (plan_problems, (plan(outcomes=[{**OUTCOME, "id": "O2"}]), GOOD, set(), None, False, ""),
     {"id", "coverage", "ref"}),
    (plan_problems, (plan(phases=NO_DOCS), UNKNOWN_USE, set(), None, False, ""), {"phase", "ref"}),
    (plan_problems, (plan(), GOOD, {"app/a.py"}, None, False, ""), {"files"}),
    (plan_problems, (plan(), GOOD, {"app/a.py"}, "02", False, ""), set()),
    (plan_problems, (plan(phases=NO_DOCS), SUITE, set(), None, False, "pytest"), {"phase", "checks"}),
    (plan_problems, (plan(outcomes=[{**OUTCOME, "id": "O1"}, {**OUTCOME, "id": "O2"}]), GOOD, set(), None, True, ""),
     set()),
    (shape_problems, (plan(), GOOD, {"01.1": 0, "02.1": 1}), set()),
    (shape_problems, (plan(phases=NO_DOCS), INTERNALS, {"01.1": 0, "01.2": 1}), {"layers"}),
]


@pytest.mark.xfail(strict=True, reason="01.1 scaffold: the plan rules are mocks")
def test_plan_rules_tables():
    found = [(rule.__name__, i, {x["kind"] for x in rule(*args)}) for i, (rule, args, _) in enumerate(ROWS)]
    assert found == [(rule.__name__, i, kinds) for i, (rule, _, kinds) in enumerate(ROWS)]
    assert build_positions(INTERNALS) == {"01.1": 1, "01.2": 2}
