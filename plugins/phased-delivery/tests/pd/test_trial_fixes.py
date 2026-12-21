"""Plan re-review after a re-outline, the brief's unbuilt-stage writes and a resumed call's own cost."""

import json

import pytest

from pd.effects.fakes import FakeClock, FakeRunner, Spawn
from pd.effects.models import Models
from pd.effects.system import Completed
from pd.rules.plan import unbuilt_writes
from pd.rules.plan_driver import PlanState, next_plan_action

PLAN = {"phases": [{"phase": "01"}]}


def ran(layer, phase=None, findings=None, **more):
    return {"layer": layer, "phase": phase, "result": "accepted", "findings": findings, **more}


BASE = [ran("plan"), ran("architecture", findings=[])]
CHECKED = {"layer": "outline-review", "phase": "01", "step": "check", "result": "accepted", "findings": [],
           "verdicts": [{"id": "OR01-1", "verdict": "resolved", "reason": "r"}]}
NOW = {"id": "OR01-1", "when": "now"}
ANSWER = {"revise": {"session": "new"}, "answers": [{"id": "OR01-1", "answer": "changed", "entries": ["outline 01"],
                                                      "line": ""}]}


@pytest.mark.parametrize("size, runs, expected", [
    ("full", [*BASE, ran("outline", "01"), ran("outline-review", "01", []), ran("plan"), ran("outline", "01")],
     ("outline-review", "outline-review", "01")),
    ("full", [*BASE, ran("outline", "01"), ran("outline-review", "01", [NOW]), ran("outline", "01", **ANSWER), CHECKED],
     ("finish", None, None)),
    ("quick", [ran("plan"), ran("outline", "01"), ran("plan"), ran("outline", "01")], ("finish", None, None)),
])
def test_outline_written_again_after_its_review_is_reviewed_again(size, runs, expected):
    act = next_plan_action(PlanState(PLAN, {"01": {}}, {"runs": runs}, None, size, {}, 0.0))
    assert (act.kind, act.args.get("layer"), act.args.get("phase")) == expected


def stage(order, files, commit=None):
    return {"brief": {"order": order, "files": [{"path": p, "action": a} for p, a in files]},
            "record": {"commit": commit} if commit else {}}


def test_unbuilt_writes_name_strictly_earlier_uncommitted_stages_that_write_the_file():
    stages = {"01.1": stage("first", [("ledger/budgets.py", "create"), ("ledger/rules.py", "read")]),
              "01.2": stage("after 01.1", [("ledger/budgets.py", "edit"), ("ledger/rules.py", "edit")]),
              "01.3": stage("parallel with 01.2", [("ledger/budgets.py", "edit")])}
    assert unbuilt_writes(stages, "01.2") == [("ledger/budgets.py", [("01.1", "create")])]
    assert unbuilt_writes(stages, "01.3") == [("ledger/budgets.py", [("01.1", "create")])]
    assert unbuilt_writes(stages, "01.1") == []
    stages["01.1"]["record"]["commit"] = "abc"
    assert unbuilt_writes(stages, "01.2") == []


LIMITS = {"background": 1800.0, "command": 900.0, "model": 300.0, "hung": 1800.0}
PARENT = "4bae852f-0855-43b9-96a3-b4eeb566ff5c"


def result_event(cost):
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "ok",
                       "total_cost_usd": cost, "duration_api_ms": 1000, "session_id": PARENT,
                       "usage": {"input_tokens": 1, "output_tokens": 1}}) + "\n"


@pytest.mark.parametrize("session, earlier, line", [
    ("resume", 1.2, "result: success, $0.30 (session $1.50)"),
    ("resume", "unknown", "result: success, session $1.50"),
    ("new", None, "result: success, $1.50"),
])
def test_result_line_of_a_resumed_call_shows_its_own_cost_beside_the_sessions(tmp_path, session, earlier, line):
    pair = {"model": "claude-sonnet-5-5", "effort": "high", "cap_usd": 3.0, "session": {"mode": "new"}}
    if session == "resume":
        before = tmp_path / "earlier"
        before.mkdir()
        (before / "session.json").write_text(json.dumps(
            {"id": PARENT, "mode": "new", "from": None, "steps": 1, "totals": {"cost": earlier}}))
        pair["session"] = {"mode": "resume", "after": str(before)}
    folder = tmp_path / "call"
    folder.mkdir()
    clock = FakeClock(1000.0)
    runner = FakeRunner(clock, [Spawn([result_event(1.5)]), Completed(0, "", "")])
    Models(runner, clock, str(tmp_path)).call("build", ["- Stage: 01.1"], None, pair, str(folder), LIMITS)
    assert [x for x in (folder / "progress.log").read_text().splitlines() if x.startswith("result:")] == [line]
