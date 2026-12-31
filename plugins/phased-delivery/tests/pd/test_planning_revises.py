import json
from types import SimpleNamespace

from pd.render.planning import planning_report
from pd.services.plan_revise import answered
from pd.services.assess import planning_lines
from test_assess import answer, said, write_jsonl


def run(layer, phase, **kw):
    base = {"layer": layer, "phase": phase, "role": "planner", "model": "m", "effort": "high", "tokens": 5,
            "cache_read": 7, "cache_write": 3, "cost": 1.0, "seconds": 2, "result": "accepted"}
    return {**base, **kw}


def planned():
    return [
        run("architecture", "01", findings=[{"id": "AR1", "type": "old"}]),
        run("architecture", "01", findings=[{"id": "AR1", "type": "bug"}, {"id": "AR2", "type": "rule"}]),
        run("plan", "01", step="draft", revise={"review": "architecture", "session": "author", "why": "resumed"},
            answers=[{"id": "AR1", "answer": "changed"}, {"id": "AR2", "answer": "disputed"}]),
        run("architecture", "01", step="check",
            verdicts=[{"id": "AR1", "verdict": "resolved"}, {"id": "AR2", "verdict": "not resolved"}]),
        run("plan", "01", step="draft", revise={"review": "architecture", "session": "fresh", "why": "check failed"},
            answers=[{"id": "AR2", "answer": "changed"}]),
        run("outline", "01", stepped_from="m high", pick="p2", failed=[["x"], ["y"], ["z"]]),
    ]


def test_report_lines_show_revise_and_step_up(tmp_path):
    (tmp_path / "planning.json").write_text(json.dumps({"runs": planned(), "halt": None, "halts": []}))
    lines = [x.strip().removeprefix("- ") for x in planning_report(str(tmp_path))]
    revises = [x for x in lines if " revise (" in x]
    assert [x.split(": ", 1)[1] for x in revises] == [
        ("1 changed, 1 disputed, answers [AR1 bug resolved; AR2 rule not resolved], fresh revise ran, "
         "cache 7 read / 3 written"),
        "1 changed, 0 disputed, answers [AR2 rule unchecked], fresh revise ran, cache 7 read / 3 written"]
    assert [x for x in lines if "step-up" in x] == [
        "outline 01 step-up: ran on p2, left m high, 3 failed tries, accepted"]

    runs = planned()[:4] + [run("plan", "01", result="questions")]
    (tmp_path / "planning.json").write_text(json.dumps({"runs": runs, "halt": None, "halts": []}))
    answered(SimpleNamespace(plan_dir=str(tmp_path)), {"now": [{}], "fresh": True, "phase": "01"},
             None, {}, runs[-1])
    lines = [x for x in planning_report(str(tmp_path)) if " revise (" in x]
    assert "fresh revise ran" in lines[0] and "asked questions" in lines[1]


def test_report_line_of_a_revise_that_failed_its_gate_gives_its_problems_and_no_verdict(tmp_path):
    """A try that failed the answer gate went to no check: `unchecked` and `fresh revise` would say it did."""
    failed = run("outline", "01", step="draft", result="failed", gate=[{"msg": "a"}, {"msg": "b"}],
                 revise={"review": "outline-review", "session": "author", "why": "within the hour"},
                 answers=[{"id": "OR01-1", "answer": "changed"}])
    runs = [run("outline-review", "01", findings=[{"id": "OR01-1", "type": "bug"}]), failed]
    (tmp_path / "planning.json").write_text(json.dumps({"runs": runs, "halt": None, "halts": []}))
    lines = [x.strip().removeprefix("- ") for x in planning_report(str(tmp_path)) if " revise (" in x]
    assert [x.split(": ", 1)[1] for x in lines] == [
        "1 changed, 0 disputed, answers [OR01-1 bug], gate failed, 2 problems, cache 7 read / 3 written"]


def test_check_runs_are_not_plan_review_rounds(tmp_path):
    plan_dir = tmp_path / "plan"
    plan_dir.mkdir()
    write_jsonl(tmp_path / "t" / "s.jsonl", [said(1000, f"plan {plan_dir}"), answer(1001, "r1", "m", 10)])
    logs = (str(tmp_path / "t"), str(tmp_path / "c"))
    out = planning_lines([], str(plan_dir), str(tmp_path), logs, {"runs": planned()})
    assert [x for x in out if x.startswith("Plan reviews")] == ["Plan reviews: 2 rounds"]
