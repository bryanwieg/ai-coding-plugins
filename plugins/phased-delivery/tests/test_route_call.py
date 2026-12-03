import json
import math
import os
from pathlib import Path
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import fable_week  # noqa: E402
import route_call  # noqa: E402

NEEDS = {"coding": 1, "comprehension": 2, "context": 0, "thinking": 1}
WHERE = {"plan": "/plans/p", "plan_phases": 1, "phase": "04"}
PAIR = {"name": "Claude Fable 5.2 medium", "model": "claude-fable-5-2", "effort": "medium", "premium": True}


def test_route_args():
    request = {"up": 2, "down": 0, "prompt_tokens": 21000, "change_lines": 120}
    assert route_call.route_args("build", NEEDS, request) == [
        "--role", "build", "--needs", "coding:1,comprehension:2,context:0,thinking:1",
        "--up", "2", "--prompt-tokens", "21000", "--change-lines", "120"]
    assert route_call.route_args("review", None, {}) == ["--role", "review"]
    assert route_call.route_args("top", None, {"premium_cap_usd": 0, "prompt_tokens": 0}) == [
        "--role", "top", "--premium-cap-usd", "0"]


def test_fix_lines_and_top():
    dims = {"change_lines": 120}
    assert route_call.fix_change_lines(dims, [{"size": "local"}, {"size": "local"}]) == 30
    assert route_call.fix_change_lines(dims, [{"size": "local"}, {"size": "stage"}]) == 135
    assert route_call.is_top([NEEDS, {"coding": 2, "comprehension": 2, "context": 2, "thinking": 0}])
    assert route_call.is_top([{"coding": 2, "comprehension": 0, "context": 0, "thinking": 2}])
    assert not route_call.is_top([NEEDS, {"coding": 2, "comprehension": 2, "context": 1, "thinking": 1}])


def test_premium_cap_and_charge(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))  # no status-line reading of the user's
    resets = time.time() + 86400
    stream = tmp_path / "stream.jsonl"
    stream.write_text(json.dumps({"type": "rate_limit_event", "written_at": "2026-12-03T10:00:00Z",
                                  "rate_limit_info": {"unifiedWindows": {
                                      "seven_day": {"utilization": 0.2, "resetsAt": resets}}}}) + "\n")
    assert route_call.premium_cap(WHERE, [str(stream)], True) == (math.inf, "")
    cap, why = route_call.premium_cap(WHERE, [str(stream)], False)
    assert cap > fable_week.MIN_CALL_USD and why == ""
    path = route_call.fable_path()
    assert path == os.path.join(os.environ["XDG_CONFIG_HOME"], "phased-delivery", "fable-week.json")
    fable_week.save(path, {**fable_week.load(path, resets), "used": 50.0})
    assert route_call.premium_cap(WHERE, [], False) == (0.0, "Fable off: week share spent")
    call = {"plan": WHERE["plan"], "phase": "04", "stage": "04.1"}
    assert route_call.charge({**PAIR, "premium": False}, 2.0, call) is None
    assert route_call.charge(PAIR, None, call) is None
    charged = route_call.charge(PAIR, 2.0, call)
    assert charged["calls"][-1] == {**call, "model": "claude-fable-5-2", "effort": "medium", "cost": 2.0,
                                    "percent": 2.0 * fable_week.percent_per_usd(charged)}
    assert json.loads(route_call.routed_json(PAIR, {"needs": NEEDS, "dims": {"span": 5}})) == {
        "name": PAIR["name"], "needs": NEEDS, "dims": {"span": 5}}


def test_premium_cap_for(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    plan = tmp_path / "plan"
    (plan / "02-two").mkdir(parents=True)
    (plan / "plan.json").write_text(json.dumps({"phases": [{}, {}]}))
    where = route_call.where(plan / ".", plan / "02-two")
    assert where == {"plan": os.path.realpath(plan), "phase": "02-two"}
    assert route_call.premium_cap_for(plan, plan / "02-two", tmp_path / "work", True) == (math.inf, "")
    assert route_call.premium_cap_for(plan, plan / "02-two", tmp_path / "work", False) == \
        route_call.premium_cap({**where, "plan_phases": 2}, [], False)
    fable_week.save(route_call.fable_path(), {**fable_week.load(route_call.fable_path(), None), "used": 50.0})
    assert route_call.premium_cap_for(plan, plan / "02-two", tmp_path / "work", False) == (
        0.0, "Fable off: week share spent")
