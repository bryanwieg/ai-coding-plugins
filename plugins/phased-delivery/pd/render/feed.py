"""The label that starts every line of the run-phase and run-plan live feed."""

EFFORT_LETTERS = {"low": "l", "medium": "m", "high": "h"}


def feed_label(job: str, scope: str | None = None, model: str | None = None, effort: str | None = None) -> str:
    """`[<job>[-<scope>]-<model>-<l|m|h>]` for a model call, or `[<job>[-<scope>]-script]` with no model; effort is
    low, medium or high."""
    named = job if scope is None else f"{job}-{scope}"
    if model is None:
        return f"[{named}-script]"
    if effort not in EFFORT_LETTERS:
        raise ValueError(f"feed label {named}: effort {effort!r} is not low, medium or high")
    return f"[{named}-{model}-{EFFORT_LETTERS[effort]}]"
