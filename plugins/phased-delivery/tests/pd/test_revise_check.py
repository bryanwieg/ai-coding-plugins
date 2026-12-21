"""The gate of a revise's finding answers and the step that follows a reviewer's check of them."""
import pytest
from test_run_plan import PLANNED, finding, ran

from pd.rules.plan_driver import PlanState, next_plan_action
from pd.rules.revise_gate import revise_problems

NOW = {**finding("now", "the review"), "id": "AR1", "files": ["app/views.py", "app/other.py"]}


def answer(kind, entries=(), line=""):
    return {"id": "AR1", "answer": kind, "entries": list(entries), "line": line, "why": "w"}


GATE_ROWS = [  # case, findings, answers, changed, opened, the gate's problem msgs
    ("settled", [NOW], [answer("changed", ["D1"])], ["D1"], ["app/views.py", "app/other.py"], []),
    ("no answer", [NOW], [], ["D1"], ["app/views.py", "app/other.py"], ["AR1: has no answer"]),
    ("entry unchanged", [NOW], [answer("changed", ["D9"])], ["D1"], ["app/views.py", "app/other.py"],
     ["AR1: entries did not change: D9"]),
    ("no entry", [NOW], [answer("changed")], ["D1"], ["app/views.py", "app/other.py"],
     ["AR1: a changed answer names no entry"]),
    ("dispute without line", [NOW], [answer("disputed")], [], ["app/views.py", "app/other.py"],
     ["AR1: a disputed answer needs a path:line"]),
    ("dispute with line", [NOW], [answer("disputed", line="app/views.py:3")], [], ["app/views.py", "app/other.py"], []),
    ("file unread", [NOW], [answer("changed", ["D1"])], ["D1"], ["app/views.py"],
     ["AR1: the step did not open app/other.py"]),
    ("unknown id", [NOW], [answer("changed", ["D1"]), {**answer("changed", ["D1"]), "id": "AR7"}], ["D1"],
     ["app/views.py", "app/other.py"], ["AR7: no such finding to answer"]),
]


@pytest.mark.parametrize("findings, answers, changed, opened, msgs", [r[1:] for r in GATE_ROWS],
                         ids=[r[0] for r in GATE_ROWS])
def test_revise_gate_names_each_finding_left_unanswered(findings, answers, changed, opened, msgs):
    required = ["app/views.py", "app/other.py"]
    got = revise_problems(findings, answers, changed, required, opened)
    assert [m["msg"][:len(want)] for m, want in zip(got, msgs)] == msgs and len(got) == len(msgs)


def after_check(kind, verdict, session):
    """The action after an accepted architecture check of an answer of `kind` that gave `verdict`."""
    revised = ran("plan", "accepted", revise={"review": "architecture", "session": session},
                  answers=[answer(kind, ["D1"], "a.py:1")])
    runs = [ran("plan", "accepted"), ran("architecture", "accepted", findings=[NOW]), revised]
    last = {"kind": "check", "layer": "architecture", "phase": None, "step": "check", "result": "accepted",
            "answers": revised["answers"], "answered": [NOW], "findings": [], "run": {"tries": {}},
            "verdicts": [{"id": "AR1", "verdict": verdict, "reason": "r"}]}
    runs.append({**last, "layer": "architecture", "folder": "c"})
    act = next_plan_action(PlanState(PLANNED["plan.json"], {}, {"runs": runs}, last, "full", {}, 0.0))
    return act


CHECKED = [  # answer kind, verdict, revise session, the next action's kind and its fresh flag
    ("changed", "resolved", "author", ("outline", None)),
    ("disputed", "withdrawn", "author", ("outline", None)),
    ("changed", "not resolved", "author", ("revise", True)),
    ("disputed", "upheld", "author", ("revise", True)),
    ("changed", "withdrawn", "author", ("revise", True)),
    ("disputed", "upheld", "fresh", ("halt", None)),
]


@pytest.mark.parametrize("kind, verdict, session, want", CHECKED)
def test_check_verdicts_let_planning_go_on_or_send_the_revise_to_a_fresh_one_or_halt(kind, verdict, session, want):
    act = after_check(kind, verdict, session)
    assert (act.kind, act.args.get("fresh")) == want
    if act.kind == "revise":
        assert [v["verdict"] for v in act.args["verdicts"]] == [verdict]
    if act.kind == "halt":
        assert (act.args["reason"], "AR1 upheld" in act.args["detail"]) == ("plan-failed", True)
