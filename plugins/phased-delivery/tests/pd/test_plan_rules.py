"""O5: the plan-wide checks are pd.rules functions, tested by tables of small plans with no file access."""

from pd.rules.mode import bounds, plan_parts, score
from pd.rules.plan import build_positions, derived_depends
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


GOOD = stages(stage("01.1", files=("app/a.py", "tests/test_a.py")),
              stage("02.1", kind="docs", order="after 01.1", files=("README.md",)))
# a built stage keeps the outcome test it listed: an unbuilt one may list none
BUILT = stages({**stage("01.1", tests=[TEST], files=("app/a.py", "tests/test_a.py")), "record": {"commit": "abc1234"}},
               stage("02.1", kind="docs", order="after 01.1", files=("README.md",)))
NO_DOCS = [{"phase": "01", "dir": "01-work", "name": "work", "kind": "work", "depends_on": []}]
UNKNOWN_USE = stages(stage("01.1", files=("app/a.py", "tests/test_a.py"), uses=["nowhere"]))
SUITE = stages(stage("01.1", files=("app/a.py", "tests/test_a.py"), checks=["pytest"]))
INTERNALS = stages(stage("01.1", files=("app/a.py", "tests/test_a.py")),
                   stage("01.2", order="after 01.1", files=("app/b.py",)))

# (rule, its arguments, the problem kinds it reports)
ROWS = [
    (plan_problems, (plan(), GOOD, set(), None, ""), set()),
    (plan_problems, (plan(outcomes=[{**OUTCOME, "id": "O2"}]), BUILT, set(), None, ""),
     {"id", "ref"}),
    (plan_problems, (plan(phases=NO_DOCS), UNKNOWN_USE, set(), None, ""), {"phase", "ref"}),
    (plan_problems, (plan(), GOOD, {"app/a.py"}, None, ""), {"files"}),
    (plan_problems, (plan(), GOOD, {"app/a.py"}, "02", ""), set()),
    (plan_problems, (plan(phases=NO_DOCS), SUITE, set(), None, "pytest"), {"phase", "checks"}),
    (plan_problems, (plan(outcomes=[{**OUTCOME, "id": "O1"}, {**OUTCOME, "id": "O2"}]), GOOD, set(), None, ""),
     set()),
    (shape_problems, (plan(), GOOD, {"01.1": 0, "02.1": 1}), set()),
    (shape_problems, (plan(phases=NO_DOCS), INTERNALS, {"01.1": 0, "01.2": 1}), {"layers"}),
]


def test_plan_rules_tables():
    found = [(rule.__name__, i, {x["kind"] for x in rule(*args)}) for i, (rule, args, _) in enumerate(ROWS)]
    assert found == [(rule.__name__, i, kinds) for i, (rule, _, kinds) in enumerate(ROWS)]
    assert build_positions(INTERNALS) == {"01.1": 1, "01.2": 2}


def part(title, kind, lines, reach=(), files=("app/a.py",), **changes):
    return {"title": title, "kind": kind, "lines": lines, "reach": list(reach), "reach_files": len(reach),
            "files": list(files), **changes}


USERS = [f"app/u{i}.py" for i in range(4)]
FIFTEEN = [part("i", "interface", "30-150", USERS[:3]), part("a", "architecture", "30-150")]
# (parts, open questions, unresolved, the mode, total and reasons)
SCORES = [
    ([part("a", "internal", "30-150"), part("b", "internal", "30-150")], [], [], ("direct", 4, [])),
    (FIFTEEN, ["q"] * 3, [], ("quick", 15, [])),
    (FIFTEEN + [part("n", "new", "under 30")], ["q"] * 3, [], ("full", 15.5, [])),
    ([part("d", "data", "under 30", existing_data=True)], [], ["u"],
     ("full", 3, ["d: changes data already written -> full"])),
    ([part("a", "internal", "under 30")], [], ["u"], ("quick", 1, ["1 unresolved -> at least quick"])),
]
SKETCH = {"open_questions": [], "unresolved": []}
# (sketch, parts, the mode, low, high and reasons)
BOUNDS = [
    (SKETCH, [part("i", "interface", "unsure", USERS, files=())],
     (None, 2, 20, ["direct to full: locate and read before deciding"])),
    (SKETCH, [part("a", "internal", "under 30")], ("direct", 1, 1, [])),
    ({**SKETCH, "unresolved": ["u"]}, [part("a", "internal", "under 30")],
     (None, 1, 1, ["unresolved parts: locate and read before deciding"])),
]


def test_mode_tables():
    scored = [score(*row[:3]) for row in SCORES]
    assert [(m, t, why) for m, t, _, why in scored] == [row[3] for row in SCORES]
    found = [bounds(form, parts) for form, parts, _ in BOUNDS]
    assert [(b["mode"], b["low"], b["high"], b["reasons"]) for b in found] == [row[2] for row in BOUNDS]
    provider = stage("01.1", provides=[{"name": "f", "used_by": ["app/z.py"]}])
    parts = plan_parts(plan(), [stages(provider, stage("01.2"))])
    assert [(p["kind"], p["changes"], p["listed"], p["lines"]) for p in parts] == [
        ("interface", ["f"], {"app/z.py"}, "30-150"), ("new", [], set(), "30-150")]


def test_derived_depends():
    phases = [{"phase": "01", "kind": "work", "provides": [{"name": "a"}]}, {"phase": "02", "kind": "work"},
              {"phase": "03", "kind": "work", "provides": [{"name": "c"}]}, {"phase": "04", "kind": "docs"}]
    outlined = {"02": {"02.1": {"brief": {"provides": [{"name": "b"}], "uses": ["a", "c", "login"]}}}}
    assert derived_depends({"phases": phases}, "02", outlined) == ["01"]
    assert derived_depends({"phases": phases}, "04", outlined) == ["01", "02", "03"]
