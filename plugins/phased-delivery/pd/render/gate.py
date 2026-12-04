"""The lines the gate prints to stderr while it checks a stage: each check's command, output and exit, the
checks reused from the builder's run, and the measurer's findings and unmeasured paths, as build-check prints them."""

import json


def check_line(stage: str, text: str) -> str:
    """A line of stage's check stream: "$ <cmd>", an output line, or "exit N"."""
    return f"[check-{stage}] {text}"


def reused_line(stage: str, cmd: str) -> str:
    """The line naming a check of stage recorded from the builder's run instead of run again."""
    return check_line(stage, f"reused $ {cmd}")


def measure_lines(stage: str, found: dict) -> list[str]:
    """The measurer's result for stage: one line per finding as JSON, then one per path it could not measure."""
    return ([f"[measure-{stage}] {json.dumps(f)}" for f in found["findings"]]
            + [f"[measure-{stage}] not measured: {path}" for path in found["not_measured"]])
