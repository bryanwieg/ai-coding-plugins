"""The review's decisions: which findings of a round are fixed, by which stage, and which are no longer measured.

Pure: no file, process or clock access.
"""
from typing import NamedTuple


class FixStep(NamedTuple):
    """One step of a round's fixes: stage the stage id, keys the (pass, round, index) of its findings, and action
    'fix' (a fixer call), 'fixed' (measured no longer, marked without a call) or 'revise' (findings whose
    actions conflict, given to the reviser as one problem)."""
    stage: str
    keys: list
    action: str


def fix_plan(found: dict, stages: dict, measured_now: set | None) -> list[FixStep]:
    """The fix steps of a round's open findings.

    found maps (pass, round, index) to a finding; stages maps stage id to stage file; measured_now holds the
    keys of the measured findings still measured, None when none was measured again.
    """
    raise NotImplementedError("fix_plan: built by 04.3")
