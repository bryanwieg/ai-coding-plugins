"""Routing candidates of pd.rules.pushback: the one-fact candidate of a stage's load."""

import pytest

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
