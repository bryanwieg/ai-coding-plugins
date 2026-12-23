"""The gate of a revise's finding answers and the step that follows a reviewer's check of them."""
import json
from types import SimpleNamespace

import pytest
from test_run_plan import PLANNED, finding, ran

from pd.rules.plan_driver import PlanState, next_plan_action
from pd.rules.revise_gate import revise_problems
from pd.services.plan_revise import answered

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
    unread = [p for p in ["app/views.py", "app/other.py"] if p not in opened]
    got = revise_problems(findings, answers, changed, unread, "codex")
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


def read_event(path):
    use = {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": path, "offset": 1, "limit": 5}}
    done = {"type": "tool_result", "tool_use_id": "t1", "content": "1\tx = 1", "is_error": False}
    events = [{"type": "assistant", "message": {"content": [use]}}, {"type": "user", "message": {"content": [done]}}]
    return "".join(json.dumps(e) + "\n" for e in events)


@pytest.mark.parametrize("first_session, problems", [
    ("author", []),  # the retry resumed the first try's session, which read the other file
    ("another", ["AR1: the step did not open app/views.py"]),
])
def test_answer_gate_counts_the_files_every_try_of_the_session_opened(tmp_path, first_session, problems):
    plan_dir = tmp_path / "plan"
    for name in ("app/views.py", "app/other.py"):
        (tmp_path / name).parent.mkdir(exist_ok=True)
        (tmp_path / name).write_text("x = 1\n")
    for folder, path in (("try-1", "app/views.py"), ("try-2", "app/other.py")):
        (plan_dir / folder).mkdir(parents=True)
        (plan_dir / folder / "stream.jsonl").write_text(read_event(str(tmp_path / path)))
    runs = [ran("architecture", "accepted", findings=[NOW], seen={}),
            ran("plan", "failed", session=first_session, folder="try-1"),
            ran("plan", "accepted", session="author", folder="try-2")]
    (plan_dir / "planning.json").write_text(json.dumps({"runs": runs}))
    ctx = SimpleNamespace(top=str(tmp_path), plan_dir=str(plan_dir), args=SimpleNamespace(spec=None, design=None))
    last = str(plan_dir / "try-2")
    res = {"output": {"finding_answers": [answer("disputed", line="app/views.py:1")]}, "folder": last}
    got = answered(ctx, {"layer": "plan", "phase": None, "now": [NOW]}, None, res, {"result": "accepted", "folder": last})
    assert [p["msg"][:len(want)] for p, want in zip(got["problems"], problems)] == problems
    assert got["result"] == ("failed" if problems else "accepted")
