"""Scripted pushback and coding as writing difficulty: plan-check on the rate-limit plan of test_pd_plan_check."""

import pytest
from test_layered_plan import listing
from test_pd_plan_check import brief, kinds

from pd.rules.load import NEEDS
from pd.rules.pushback import routed

# 01.2's items as plan-check lists them from its draft: its no-pattern, after_run and format facts and two candidates
ANSWERED = (("k1", "kept"), ("k2", "kept"), ("k3", "kept"), ("c1", "keep"), ("c2", "keep"))
OFFERED = [{"id": m, "efforts": ["medium", "high"]} for m in ("haiku", "sonnet", "opus")]


def load(pattern=True, semantics=(), after_run=False):
    return {"pattern": {"where": "app/views.py:1-2", "shows": "def login"} if pattern else None, "choices": [],
            "relies_on": [], "semantics": list(semantics), "after_run": after_run, "retires": []}


def loaded(sid, **facts):
    def change(f):
        brief(f, sid)["load"] = load(**facts)
        brief(f, sid).pop("model_basis", None)
    return change


def layered(fmt, answers=()):
    """Format fmt, phase 01 a work phase meeting the phase contracts; 01.2 crosses with no pattern, after_run and
    format (coding 2, span 4), its items answered by answers, (id, verdict) pairs; the other stages have none."""
    def change(f):
        kinds("interfaces", "internals")(f)
        plan = f["plan.json"]
        plan["format"] = fmt
        plan["outcomes"][0]["phase"] = "01"
        plan["phases"][0].update(**listing(f, ("01.1", "01.2")))
        f["models-available.json"] = {"tool": "claude", "subagent_model_choice": "allowed", "models": OFFERED}
        loaded("01.1")(f)
        loaded("01.2", pattern=False, semantics=["format"], after_run=True)(f)
        for sid in ("01.1", "02.1"):
            brief(f, sid)["item_answers"] = []
        brief(f, "01.2")["item_answers"] = [item_answer(i, v) for i, v in answers]
    return change


def item_answer(id_, verdict):
    return {"id": id_, "verdict": verdict, "reason": "the brief needs it", "command": "", "file": ""}


def listed(id_, kind, rule):
    return {"id": id_, "kind": kind, "evidence": "e", "rule": rule, "file": ""}


# prepare listed the outline's after_run and format facts and its candidates; the brief then dropped its pattern
LISTED = [listed("k1", "kept", "after_run"), listed("k2", "kept", "format"), listed("c1", "candidate", "band-edge"),
          listed("c2", "candidate", "no-pattern-crossing")]


@pytest.mark.parametrize("semantics, one_fact", [(["secrets"], True)])
def test_one_fact_shared_flag(semantics, one_fact):
    rows = [{"tier": t, "premium": False, "ratings": dict.fromkeys(NEEDS, 3 * t)} for t in (0, 1)]
    b = {"kind": "integration", "provides": [], "uses": [], "files": [], "checks": ["c"],
         "load": load(semantics=semantics)}
    dims = {"reasoning": 0, "span": 0, "modules": 0, "context_lines": 0, "thinking": 1}
    assert ("one-fact" in routed(rows, b, dims, 1)["held"]) == one_fact
