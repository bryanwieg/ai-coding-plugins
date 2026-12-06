"""The plan driver's decisions: the next planning step from the plan folder's state.

Pure: no file, process or clock access; the loop in pd.services.run_plan reads the state and carries out each
action.
"""
from typing import NamedTuple

from pd.rules.driver import Action

# The steps an action names, in the order a plan takes them.
KINDS = ("plan", "architecture", "revise", "outline", "outline-review", "finish", "halt")


class PlanState(NamedTuple):
    """What the next planning step is decided from.

    plan: plan.json, None before level 1 wrote it; phases: {phase number: phase folder's files}; planning:
    planning.json; last: the previous action's outcome, None at the start of a run; size: full or quick;
    settings: build.json's keys.
    """
    plan: dict | None
    phases: dict
    planning: dict
    last: dict | None
    size: str
    settings: dict


def next_plan_action(state: PlanState) -> Action:
    """The next planning step for state."""
    return Action("finish", None, {})
