"""The lines the gate prints to stderr while it checks a stage: each check's command, output and exit, the
checks reused from the builder's run, and the measurer's findings and unmeasured paths, as build-check prints them."""

import json

from pd.render.feed import feed_label


def check_line(stage: str, text: str) -> str:
    """A line of stage's check stream: "$ <cmd>", an output line, or "exit N"."""
    return f"{feed_label(f'check-{stage}')} {text}"


def reused_line(stage: str, cmd: str) -> str:
    """The line naming a check of stage recorded from the builder's run instead of run again."""
    return check_line(stage, f"reused $ {cmd}")


def measure_lines(stage: str, found: dict) -> list[str]:
    """The measurer's result for stage: one line per finding as JSON, then one per path it could not measure."""
    label = feed_label(f"measure-{stage}")
    return ([f"{label} {json.dumps(f)}" for f in found["findings"]]
            + [f"{label} not measured: {path}" for path in found["not_measured"]])
