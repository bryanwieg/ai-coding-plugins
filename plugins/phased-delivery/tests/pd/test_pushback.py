"""Routing candidates of pd.rules.pushback and the item problems of pd.rules.items."""

import pytest

from pd.rules.items import item_problems
from pd.rules.load import NEEDS
from pd.rules.pushback import routed


def load(semantics):
    return {"pattern": {"where": "app/views.py:1-2", "shows": "def login"}, "choices": [],
            "relies_on": [], "semantics": list(semantics), "after_run": False, "retires": []}


@pytest.mark.parametrize("semantics, one_fact", [(["secrets"], True)])
def test_one_fact_shared_flag(semantics, one_fact):
    rows = [{"tier": t, "premium": False, "ratings": dict.fromkeys(NEEDS, 3 * t)} for t in (0, 1)]
    b = {"kind": "integration", "provides": [], "uses": [], "files": [], "checks": ["c"],
         "load": load(semantics=semantics)}
    dims = {"reasoning": 0, "span": 0, "modules": 0, "context_lines": 0, "thinking": 1}
    assert ("one-fact" in routed(rows, b, dims, 1)["held"]) == one_fact


def test_unanswered_item_problem_quotes_the_item():
    # the brief writer answers from the problem alone, so it holds the item's evidence, not only its id
    item = {"id": "k1", "kind": "kept", "evidence": "raises coding: after_run", "rule": "after_run", "file": ""}
    found = item_problems("01.1.json", "01.1", [item], [], {"files": [], "checks": []})
    assert [(x["kind"], x["msg"]) for x in found] == [
        ("item-unanswered", "item k1 (raises coding: after_run) is not answered; answer it once")]
