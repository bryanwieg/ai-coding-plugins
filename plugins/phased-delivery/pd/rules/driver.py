"""The driver's decisions: the next step of a phase from its state, and the verdict on a model call.

Pure: no file, process or clock access; the loop in pd.services.run_phase reads the state and carries out
each action.
"""
from typing import NamedTuple

# The steps an action names, in the order a phase takes them.
KINDS = ("prepare", "build", "gate", "commit", "review", "round", "fix", "revise", "finish", "halt")


class State(NamedTuple):
    """What the next step is decided from.

    phase: phase.json (brief and record); stages: {stage id: stage file}; last: the previous action's outcome,
    None at the start of a run; settings: build.json and the practice settings; now: the UTC time, ISO 8601.
    """
    phase: dict
    stages: dict
    last: dict | None
    settings: dict
    now: str


class Action(NamedTuple):
    """One step for the loop: kind is one of KINDS, stage the stage id or None, args the step's arguments."""
    kind: str
    stage: str | None
    args: dict


def next_action(state: State) -> Action:
    """The step the driver takes next in state; a halt's args hold its reason and detail."""
    raise NotImplementedError("next_action: built by 04.2")


def call_verdict(exit: int, stalls: int, background: bool, refused: dict | None) -> str:
    """What follows a model call: 'done', 'rerun' (a first stall), 'wait' (a usage refusal) or a halt reason.

    exit is the call's exit, stalls the call's stalls so far, background whether a background task stalled,
    refused the usage refusal's rate-limit information or None.
    """
    raise NotImplementedError("call_verdict: built by 04.2")
