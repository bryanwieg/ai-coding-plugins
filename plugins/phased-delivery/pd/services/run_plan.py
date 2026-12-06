"""The plan driver's loop: read the plan folder's state, take the next planning step, until the plan is done or a
step halts."""

import json
import os

from pd.render.planning import planning_report
from pd.rules.plan_driver import PlanState, next_plan_action

PLANNED, HALTED = 0, 10


def run(ctx) -> int:
    """Plan ctx.plan_dir: the exit status, PLANNED or HALTED; the planning report is printed on stdout."""
    last = None
    while True:
        action = next_plan_action(_state(ctx, last))
        if action.kind in ("finish", "halt"):
            print("\n".join(planning_report(ctx.plan_dir)))
            return PLANNED if action.kind == "finish" else HALTED
        last = _step(ctx, action)


def _state(ctx, last):
    return PlanState(_read(ctx.plan_dir, "plan.json"), {}, _read(ctx.plan_dir, "planning.json") or {}, last,
                     ctx.args.size, ctx.settings)


def _read(plan_dir, name):
    """The plan folder's JSON file name, None when it is not there yet."""
    path = os.path.join(plan_dir, name)
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def _step(ctx, action):
    """Carry out action; its outcome for the next decision."""
    raise NotImplementedError(f"plan step {action.kind}: 03.4")
