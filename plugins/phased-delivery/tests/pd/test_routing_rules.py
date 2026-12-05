import math

import pytest

from pd.rules.routing import (NO_NEEDS, PLAN_PERCENT, START_RATES, build_cap, charged, current, is_top,
                              new_week, pace_room, premium_cap, request, room)
from pd.rules.load import needs_arg
from pd.rules.tiers import WEEK

# Route options taken from a request, in this order; those not in KEEP_ZERO are left out when 0.
REQUEST_OPTIONS = (("up", "--up"), ("down", "--down"), ("premium_cap_usd", "--premium-cap-usd"),
                   ("prompt_tokens", "--prompt-tokens"), ("change_lines", "--change-lines"))
KEEP_ZERO = {"premium_cap_usd"}
HARD = {"coding": 2, "comprehension": 1, "context": 1, "thinking": 0}
PLAN = "/plans/one"


def route_args(role, needs, request):
    """select-models.py route's arguments for role, needs (None to leave them out) and request."""
    head = ["--role", role] + ([] if needs is None else ["--needs", needs_arg(needs)])
    return sum(([option, str(request[key])] for key, option in REQUEST_OPTIONS
                if key in request and (request[key] or key in KEEP_ZERO)), head)


def args(role, needs, steps, cap):
    asked = request(role, needs, steps, cap)
    return route_args(asked["role"], asked["needs"], asked)


def week(used=0.0, calls=()):
    return {**new_week(None, START_RATES), "used": used, "calls": list(calls)}


def phase_call(percent, plan=PLAN):
    return {"plan": plan, "phase": "01-demo", "stage": "01.1", "cost": 1.0, "percent": percent}


def gate(record, allow=False, pace=None, fable=None):
    """The premium cap and Fable-off line of the record for phase 01-demo of a two-phase plan."""
    return premium_cap(record, room(record, PLAN, 2, "01-demo", pace), allow, pace, fable)


HALF_WEEK = 0.5 * WEEK  # seconds to the reset at half the week elapsed


ROWS = [  # old test, the decision, what it decides
    ("review_routed_by_hardest_stage: easy stages", lambda: is_top([NO_NEEDS, HARD]), False),
    ("review_routed_by_hardest_stage: coding 2, two thinking items", lambda: is_top([{**HARD, "thinking": 2}]), True),
    ("review_routed_by_hardest_stage: every need at 2",
     lambda: is_top([{"coding": 2, "comprehension": 2, "context": 2, "thinking": 0}]), True),
    ("routes_by_load: prompt and change lines raise the cap",
     lambda: build_cap(request("fix", HARD, {"prompt_tokens": 20000, "change_lines": 30}, 0.0)), 480000),
    ("routes_by_load: fix arguments", lambda: args("fix", HARD, {"up": 1, "change_lines": 30, "prompt_tokens": 9}, 2.5),
     ["--role", "build", "--needs", "coding:2,comprehension:1,context:1,thinking:0", "--up", "1",
      "--premium-cap-usd", "2.5", "--prompt-tokens", "9", "--change-lines", "30"]),
    ("routes_by_load: review arguments",
     lambda: args("review", HARD, {}, 0.0), ["--role", "review", "--premium-cap-usd", "0.0"]),
    ("fable_week_gates_premium: week share spent", lambda: gate(week(50.0, [phase_call(50.0, "/plans/two")])),
     (0.0, "Fable off: week share spent")),
    ("fable_week_gates_premium: phase share spent",
     lambda: gate(week(PLAN_PERCENT / 2, [phase_call(PLAN_PERCENT / 2)])), (0.0, "Fable off: phase share spent")),
    ("fable_week_gates_premium: another plan's share",
     lambda: gate(week(PLAN_PERCENT / 2, [phase_call(PLAN_PERCENT / 2, "/plans/two")]))[1], ""),
    ("fable_week_gates_premium: room under one call",
     lambda: gate(week(PLAN_PERCENT / 2, [phase_call(PLAN_PERCENT / 2 - 0.3)])),
     (0.0, "Fable off: room under one useful call")),
    ("fable_week_gates_premium: fresh week",
     lambda: gate(week())[0], pytest.approx(PLAN_PERCENT / 2 / (0.10 * 1.4))),
    ("fable_week_gates_premium: --allow-fable", lambda: gate(week(50.0, [phase_call(50.0)]), allow=True),
     (math.inf, "")),
    ("fable_week_gates_premium: charged",
     lambda: charged(week(1.0), {"cost": 2.0})["calls"][0]["percent"], pytest.approx(2.0 * 0.10 * 1.4)),
    ("fable_week_gates_premium: week reset keeps rates",
     lambda: current({**week(9.0), "resets_at": 100, "rates": {"x": 1}}, 200, now=150),
     {"resets_at": 200, "used": 0.0, "rates": {"x": 1}, "calls": []}),
    ("fable_week_gates_premium: week not reset",
     lambda: current({**week(9.0), "resets_at": 100}, 200, now=50)["used"], 9.0),
    ("fable_week_gates_premium: reset time first known",
     lambda: current(week(9.0), 200, now=50), {**week(9.0), "resets_at": 200}),
    ("pace: half the week elapsed, 40% used", lambda: pace_room(40.0, HALF_WEEK, 0), 15.0),
    ("pace: no reading", lambda: pace_room(None, None, 0), None),
    ("pace: on pace leaves the plan's share", lambda: gate(week(), pace=15.0)[0],
     pytest.approx(PLAN_PERCENT / 2 / (0.10 * 1.4))),
    ("pace: ahead of pace", lambda: gate(week(), pace=pace_room(60.0, HALF_WEEK, 0)),
     (0.0, "Fable off: week ahead of pace")),
    ("pace: little pace room caps the call", lambda: gate(week(), pace=0.7)[0], pytest.approx(0.7 / (0.10 * 1.4))),
    ("Fable meter at its limit", lambda: gate(week(), pace=15.0, fable=50.0), (0.0, "Fable off: Fable week 50% used")),
    ("Fable meter under its limit", lambda: gate(week(), fable=49.0)[1], ""),
    ("a stored total without calls blocks nothing", lambda: gate(week(50.0))[1], ""),
    ("fable_week_gates_premium: no record", lambda: current(None, 200, now=50), new_week(200, START_RATES)),
]


@pytest.mark.parametrize("decide,expected", [r[1:] for r in ROWS], ids=[r[0] for r in ROWS])
def test_routing_table(decide, expected):
    assert decide() == expected
