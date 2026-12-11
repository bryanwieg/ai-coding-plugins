"""The label that starts every line of the run-phase and run-plan live feed."""


def feed_label(job: str, scope: str | None = None, model: str | None = None, effort: str | None = None) -> str:
    """`[<job>[-<scope>]-<model>-<l|m|h>]` for a model call, or `[<job>[-<scope>]-script]` with no model; effort is
    low, medium or high."""
    raise NotImplementedError
