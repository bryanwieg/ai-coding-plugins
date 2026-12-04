import json
import math
from pathlib import Path

import pytest

from pd.rules.routing import (NO_NEEDS, PASS_NEEDS, PLAN_PERCENT, START_RATES, charged, current, is_top,
                              new_week, premium_cap, request, room, route, route_args)

TABLE = Path(__file__).parents[1] / "fixtures" / "routing-table.json"
# without Model G, which dominates every standard candidate of the table, so steps and roles pick apart
OFFERED = [c for c in json.loads(TABLE.read_text())["candidates"] if c["name"] != "Model G (high)"]
HARD = {"coding": 2, "comprehension": 1, "context": 1, "thinking": 0}
PLAN = "/plans/one"


def picked(role, needs=NO_NEEDS, steps=None, cap=0.0):
    """(name, cap_usd) of the pick for role's request, as the driver routes it."""
    asked = request(role, needs, steps or {}, cap)
    pair = route(OFFERED, asked["role"], asked["needs"], asked, {})
    return pair["name"], pair["cap_usd"]


def args(role, needs, steps, cap):
    asked = request(role, needs, steps, cap)
    return route_args(asked["role"], asked["needs"], asked)


def refusal(offered):
    with pytest.raises(ValueError) as error:
        route(offered, "top", None, request("top", {}, {}, 0.0), {})
    return str(error.value)


def week(used=0.0, calls=()):
    return {**new_week(None, START_RATES), "used": used, "calls": list(calls)}


def phase_call(percent, plan=PLAN):
    return {"plan": plan, "phase": "01-demo", "stage": "01.1", "cost": 1.0, "percent": percent}


def gate(record, allow=False):
    """The premium cap and Fable-off line of the record for phase 01-demo of a two-phase plan."""
    return premium_cap(record, room(record, PLAN, 2, "01-demo"), allow)


ROWS = [  # old test, the decision, what it decides
    ("review_routed_by_hardest_stage: easy stages", lambda: is_top([NO_NEEDS, HARD]), False),
    ("review_routed_by_hardest_stage: coding 2, two thinking items", lambda: is_top([{**HARD, "thinking": 2}]), True),
    ("review_routed_by_hardest_stage: every need at 2",
     lambda: is_top([{"coding": 2, "comprehension": 2, "context": 2, "thinking": 0}]), True),
    ("review_routed_by_hardest_stage: review", lambda: picked("review"), ("Model C (high)", 4.0)),
    ("review_routed_by_hardest_stage: top with room", lambda: picked("top", cap=math.inf),
     ("Model Fable (medium)", 8.0)),
    ("routes_by_load: build", lambda: picked("build", NO_NEEDS), ("Model A (high)", 0.25)),
    ("routes_by_load: fix one step up", lambda: picked("fix", NO_NEEDS, {"up": 1}), ("Model D (high)", 0.25)),
    ("routes_by_load: harder needs", lambda: picked("build", HARD), ("Model C (high)", 0.6)),
    ("routes_by_load: prompt and change lines raise the cap",
     lambda: picked("fix", HARD, {"prompt_tokens": 20000, "change_lines": 30}), ("Model C (high)", 1.92)),
    ("routes_by_load: pass", lambda: picked("pass"), ("Model C (medium)", 1.6)),
    ("routes_by_load: pass needs",
     lambda: route(OFFERED, "pass", None, request("pass", {}, {}, 0.0), {})["needs"], PASS_NEEDS),
    ("routes_by_load: fix arguments", lambda: args("fix", HARD, {"up": 1, "change_lines": 30, "prompt_tokens": 9}, 2.5),
     ["--role", "build", "--needs", "coding:2,comprehension:1,context:1,thinking:0", "--up", "1",
      "--premium-cap-usd", "2.5", "--prompt-tokens", "9", "--change-lines", "30"]),
    ("routes_by_load: review arguments",
     lambda: args("review", HARD, {}, 0.0), ["--role", "review", "--premium-cap-usd", "0.0"]),
    ("top_plus_rationed: only premium offered, no room", lambda: refusal([c for c in OFFERED if c["premium"]]),
     "only premium candidates are offered and the Fable budget has no room: "
     "rerun with --allow-fable or use a standard session model"),
    ("old_form_brief_builds", lambda: route(OFFERED, "build", NO_NEEDS, request("build", NO_NEEDS, {}, 0.0),
                                            {})["needs"]["coding"], 0),
    ("fable_week_gates_premium: week share spent", lambda: gate(week(50.0)), (0.0, "Fable off: week share spent")),
    ("fable_week_gates_premium: phase share spent",
     lambda: gate(week(PLAN_PERCENT / 2, [phase_call(PLAN_PERCENT / 2)])), (0.0, "Fable off: phase share spent")),
    ("fable_week_gates_premium: another plan's share",
     lambda: gate(week(PLAN_PERCENT / 2, [phase_call(PLAN_PERCENT / 2, "/plans/two")]))[1], ""),
    ("fable_week_gates_premium: room under one call",
     lambda: gate(week(PLAN_PERCENT / 2, [phase_call(PLAN_PERCENT / 2 - 0.3)])),
     (0.0, "Fable off: room under one useful call")),
    ("fable_week_gates_premium: fresh week",
     lambda: gate(week())[0], pytest.approx(PLAN_PERCENT / 2 / (0.10 * 1.4))),
    ("fable_week_gates_premium: --allow-fable", lambda: gate(week(50.0), allow=True), (math.inf, "")),
    ("fable_week_gates_premium: charged",
     lambda: charged(week(1.0), {"cost": 2.0})["calls"][0]["percent"], pytest.approx(2.0 * 0.10 * 1.4)),
    ("fable_week_gates_premium: week reset keeps rates",
     lambda: current({**week(9.0), "resets_at": 100, "rates": {"x": 1}}, 200, now=150),
     {"resets_at": 200, "used": 0.0, "rates": {"x": 1}, "calls": []}),
    ("fable_week_gates_premium: week not reset",
     lambda: current({**week(9.0), "resets_at": 100}, 200, now=50)["used"], 9.0),
    ("fable_week_gates_premium: reset time first known",
     lambda: current(week(9.0), 200, now=50), {**week(9.0), "resets_at": 200}),
    ("fable_week_gates_premium: no record", lambda: current(None, 200, now=50), new_week(200, START_RATES)),
    ("top_plus_rationed: top without room is the review pick", lambda: picked("top"), picked("review")),
    ("top_plus_rationed: two steps up with room", lambda: picked("fix", HARD, {"up": 2}, cap=1.0),
     ("Model Fable (medium)", 1.0)),
    ("top_plus_rationed: two steps up without room", lambda: picked("fix", HARD, {"up": 2}),
     ("Model C (high)", 0.6)),
]


@pytest.mark.parametrize("decide,expected", [r[1:] for r in ROWS], ids=[r[0] for r in ROWS])
def test_routing_table(decide, expected):
    assert decide() == expected
