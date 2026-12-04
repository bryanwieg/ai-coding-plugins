"""O5: the stage, phase and citation checks are pd.rules functions, tested by tables with no file access."""

import pytest

from pd.rules.citations import WHERE, headings, located, section_text, unit
from pd.rules.stage_checks import phase_problems, problem, revision_problems, spec_number_problems, stage_problems

PHASE = {"role": "r", "why": "w", "how": "h", "before": "No limit.", "after": "Logins are limited.",
         "assumptions": [], "test_budget": "1 min", "notes": []}
DOCS = {"spec": "users must log in. five failed logins get 429."}
CODE = ["def login():", "    return render()", "", "x = 1"]
MARKDOWN = "# Title\nintro\n## Goals\nit works\n### Detail\nmore\n## Next\nlater"


def stage(**changes):
    # a built stage: the checks that compare a brief with the repository do not apply to it
    brief = {"revision": 1, "title": "t", "kind": "internals", "order": "first",
             "files": [{"path": "app/a.py", "action": "create", "role": "r", "lines": "30-150"}],
             "provides": [], "uses": [], "goal": "g", "context": {"builds_on": [], "code_read": [], "design": []},
             "behaviour": [], "external_inputs": [], "tests": [], "done_when": ["it works"],
             "checks": ["pytest tests/test_a.py"], "out_of_scope": [], "model_basis": dict.fromkeys("JRCKPVS", 0),
             **changes}
    return {"brief": brief, "record": {"commit": "c", "attempts": [{"revision": 1, "commit": "c"}]},
            "phase": "01", "file": "01-work/01.1.json"}


def revised(revisions):
    s = stage()
    return {**s, "record": {**s["record"], "revisions": revisions}}


UNIT_TEST = {"test": "tests/test_a.py::test_a", "kind": "unit", "action": "writes", "proves": "p"}
QUOTE = {"doc": "spec", "section": "s", "quote": "Admins skip limits"}

# (rule, its arguments, the problem kinds it reports)
PROBLEM_ROWS = [
    (stage_problems, ("01.1", stage(), {"D1"}, DOCS), set()),
    (stage_problems, ("01.1", stage(goal="g" * 251), set(), DOCS), {"length"}),
    (stage_problems, ("01.1", stage(tests=[UNIT_TEST]), set(), DOCS), {"tests"}),
    (stage_problems, ("01.1", stage(context={"builds_on": [], "code_read": [], "design": [QUOTE]}), set(), DOCS),
     {"quote"}),
    (stage_problems, ("01.1", stage(goal="Follows D1."), {"D1"}, DOCS), {"standalone"}),
    (phase_problems, ("01-work/phase.json", PHASE, {"D1"}), set()),
    (phase_problems, ("01-work/phase.json", {**PHASE, "notes": ["Follows D1."]}, {"D1"}), {"standalone"}),
    (phase_problems, ("01-work/phase.json", {**PHASE, "before": "A. " * 7}, set()), {"length"}),
    (revision_problems, ("01.1", stage()), set()),
    (revision_problems, ("01.1", revised({"one": "h"})), {"revision"}),
    (revision_problems, ("01.1", revised({"1": "not the hash"})), {"revision"}),
    (spec_number_problems, ("| limit | 429 |", {"01.1": stage()}, False), {"spec-numbers"}),
    (spec_number_problems, ("| limit | 429 |", {"01.1": stage()}, True), set()),
]

# (function, its arguments, what it returns)
VALUE_ROWS = [
    (problem, ("f", "w", "code", "m"), {"file": "f", "where": "w", "kind": "code", "msg": "m", "level": "warning"}),
    (problem, ("f", "w", "ref", "m"), {"file": "f", "where": "w", "kind": "ref", "msg": "m", "level": "error"}),
    (unit, ("app/a.py", CODE, 2), (1, 2)),
    (unit, ("app/a.txt", CODE, 2), None),
    (unit, ("doc.md", MARKDOWN.splitlines(), 4), (3, 6)),
    (headings, (MARKDOWN.splitlines(),), [(0, 1, "Title"), (2, 2, "Goals"), (4, 3, "Detail"), (6, 2, "Next")]),
    (section_text, (MARKDOWN, "Goals"), "it works\n### Detail\nmore"),
    (section_text, (MARKDOWN, "Missing"), None),
    (located, ("app/a.py", 2, 2, CODE, lambda: CODE, "return render"), ("app/a.py", 1, 4, CODE)),
    (located, ("app/a.py", 2, 2, CODE, lambda: CODE, "return nothing"), None),
]


@pytest.mark.xfail(strict=True, reason="01.1 scaffold: the stage rules and citations are mocks")
def test_stage_rules_tables():
    found = [(rule.__name__, i, {x["kind"] for x in rule(*args)}) for i, (rule, args, _) in enumerate(PROBLEM_ROWS)]
    assert found == [(rule.__name__, i, kinds) for i, (rule, _, kinds) in enumerate(PROBLEM_ROWS)]
    values = [(f.__name__, i, f(*args)) for i, (f, args, _) in enumerate(VALUE_ROWS)]
    assert values == [(f.__name__, i, value) for i, (f, _, value) in enumerate(VALUE_ROWS)]
    assert WHERE.fullmatch("./app/a.py:3-5").groups() == ("app/a.py", "3", "5")
