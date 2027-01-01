import pytest

from pd.rules.items import item_problems, merged_answers, with_cover
from pd.rules.pushback import answer_problems, routed


def load(semantics):
    return {"pattern": {"where": "app/views.py:1-2", "shows": "def login"}, "choices": [],
            "relies_on": [], "semantics": list(semantics), "after_run": False, "retires": []}


@pytest.mark.parametrize("span, context_lines, held", [(9, 2999, []), (10, 0, ["top-step"]), (0, 3000, ["top-step"])])
def test_one_fact_shared_flag(span, context_lines, held):
    # top-step is the only candidate, held exactly when comprehension (span 10) or context (3000 lines) needs 2
    b = {"kind": "internals", "provides": [], "uses": [], "checks": ["c"],
         "files": [{"path": "app/views.py", "action": "edit", "role": "r", "lines": "under 30"}],
         "load": load(semantics=["secrets"])}
    dims = {"reasoning": 0, "span": span, "modules": 2, "context_lines": context_lines, "thinking": 1}
    assert routed(b, dims, 1)["held"] == held


def test_unanswered_item_problem_quotes_the_item():
    # the brief writer answers from the problem alone, so it holds the item's evidence, not only its id
    item = {"id": "k1", "kind": "kept", "evidence": "raises thinking: security", "rule": "security", "file": ""}
    found = item_problems("01.1.json", "01.1", [item], [], {"files": [], "checks": []})
    assert [(x["kind"], x["msg"]) for x in found] == [
        ("item-unanswered", "item k1 (raises thinking: security) is not answered; answer it once")]


def test_merged_answers_replace_by_id_and_keep_the_rest():
    kept = [{"id": "k1", "verdict": "kept"}, {"id": "k3", "verdict": "covered_by_check"}, {"id": "c1", "verdict": "keep"}]
    given = [{"id": "k3", "verdict": "kept"}]
    assert merged_answers(kept, given) == [kept[0], given[0], kept[2]]


def test_with_cover_lists_the_commands_the_gate_accepts_for_each_filed_k_item():
    checks = ["python -m pytest -q tests/test_views.py", "python -m pytest -q tests/test_other.py", "cat app/views.py"]
    filed = {"id": "k1", "kind": "kept", "evidence": "e", "rule": "relies_on app/views", "file": "app/views.py"}
    bare = {"id": "k2", "kind": "kept", "evidence": "e", "rule": "retires", "file": ""}
    found = with_cover([filed, bare], checks)
    assert found == [{**filed, "covered_by": [checks[0], checks[2]]}, bare]
    for command in checks:
        answer = {"id": "k1", "verdict": "covered_by_check", "reason": "r", "command": command, "file": ""}
        problems = item_problems("f", "01.1", [filed], [answer], {"files": ["app/views.py"], "checks": checks})
        assert (problems == []) == (command in found[0]["covered_by"]), problems


TOP_STEP = {"phase": "01", "file": "01-one/01.1.json", "held": ["top-step"]}


@pytest.mark.parametrize("answer, reason, open_", [
    ("split", "", False), ("keep", "one contract", False), ("keep", "atomic change", False),
    ("keep", "security boundary", False), ("keep", "tied by one file", True), ("keep", "", True),
    ("keep", "One contract", True), ("keep", " one contract", True), ("pattern found", "one contract", True)])
def test_top_step_candidate_is_answered_by_split_or_a_typed_keep(answer, reason, open_):
    stage = {**TOP_STEP, "brief": {"answers": [{"candidate": "top-step", "answer": answer, "reason": reason}]}}
    found = answer_problems("01.1", stage, gate=True)
    assert [(x["kind"], x["level"]) for x in found] == ([("candidate-unanswered", "error")] if open_ else [])


@pytest.mark.parametrize("verdict, reason, kinds", [
    ("keep", "one contract", []), ("keep", "tied by one file", ["item-verdict"]), ("keep", "", ["item-verdict"]),
    ("split", "one contract", ["item-verdict"])])
def test_candidate_item_keep_takes_a_typed_reason(verdict, reason, kinds):
    item = {"id": "c1", "kind": "candidate", "evidence": "e", "rule": "top-step", "file": ""}
    answer = {"id": "c1", "verdict": verdict, "reason": reason, "command": "", "file": ""}
    found = item_problems("f", "01.1", [item], [answer], {"files": [], "checks": []})
    assert [x["kind"] for x in found] == kinds


def test_pattern_found_does_not_answer_a_candidate_item():
    item = {"id": "c1", "kind": "candidate", "evidence": "e", "rule": "top-step", "file": ""}
    answer = {"id": "c1", "verdict": "pattern found", "reason": "one contract", "command": "", "file": ""}
    found = item_problems("f", "01.1", [item], [answer], {"files": [], "checks": []})
    assert [x["kind"] for x in found] == ["item-verdict"]
    assert found[0]["msg"].endswith("is not one of fact dropped, keep")
    test = {**item, "id": "p1", "kind": "proves", "rule": "tests/test_a.py::test_x"}
    for verdict, kinds in (("covers", []), ("narrower", ["item-verdict"])):
        found = item_problems("f", "01.1", [test], [{**answer, "id": "p1", "verdict": verdict}], {"files": [], "checks": []})
        assert [x["kind"] for x in found] == kinds
