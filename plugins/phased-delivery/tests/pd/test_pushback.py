"""Routing candidates of pd.rules.pushback and the item problems of pd.rules.items."""

import pytest

from pd.rules.items import item_problems, merged_answers, with_cover
from pd.rules.load import NEEDS
from pd.rules.pushback import routed


def load(semantics):
    return {"pattern": {"where": "app/views.py:1-2", "shows": "def login"}, "choices": [],
            "relies_on": [], "semantics": list(semantics), "after_run": False, "retires": []}


@pytest.mark.parametrize("semantics, one_fact", [(["secrets"], True), (["secrets", "permissions"], True)])
def test_one_fact_shared_flag(semantics, one_fact):
    rows = [{"tier": t, "premium": False, "ratings": dict.fromkeys(NEEDS, 3 * t)} for t in (0, 1)]
    # secrets and permissions are the one security concern, so dropping it alone lowers the tier
    b = {"kind": "integration", "provides": [], "uses": [], "checks": ["c"],
         "files": [{"path": "app/views.py", "action": "edit", "role": "r", "lines": "under 30"}],
         "load": load(semantics=semantics)}
    dims = {"reasoning": 0, "span": 0, "modules": 0, "context_lines": 0, "thinking": 1}
    assert ("one-fact" in routed(rows, b, dims, 1)["held"]) == one_fact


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
    """covered_by holds exactly the checks commands item_problems accepts for covered_by_check; other items keep
    their fields."""
    checks = ["python -m pytest -q tests/test_views.py", "python -m pytest -q tests/test_other.py", "cat app/views.py"]
    filed = {"id": "k1", "kind": "kept", "evidence": "e", "rule": "relies_on app/views", "file": "app/views.py"}
    bare = {"id": "k2", "kind": "kept", "evidence": "e", "rule": "retires", "file": ""}
    found = with_cover([filed, bare], checks)
    assert found == [{**filed, "covered_by": [checks[0], checks[2]]}, bare]
    for command in checks:
        answer = {"id": "k1", "verdict": "covered_by_check", "reason": "r", "command": command, "file": ""}
        problems = item_problems("f", "01.1", [filed], [answer], {"files": ["app/views.py"], "checks": checks})
        assert (problems == []) == (command in found[0]["covered_by"]), problems
