"""Models: one headless claude -p call, its stream followed into the call folder and stopped by the watchdog."""

from typing import NamedTuple

from pd.effects.system import Clock, Runner

UNKNOWN = "unknown"


class CallResult(NamedTuple):
    """A call's outcome; a value the call did not give is UNKNOWN, as today's records hold it."""
    exit: int
    tokens: int | str
    cost: float | str
    output_tokens: int | str
    model_seconds: int | str
    beyond_pack: int | str
    test_runs: int | str
    report: str
    line: str


class Models:
    """Runs claude -p through runner in the repository repo, timed by clock."""

    def __init__(self, runner: Runner, clock: Clock, repo: str):
        self.runner = runner
        self.clock = clock
        self.repo = repo

    def call(self, guide: str, inputs: list[str], reference: str | None, pair: dict, folder: str,
             limits: dict) -> CallResult:
        """Run one call with the directions file guide and the input lines, at pair's model, effort and cap_usd.

        folder exists and receives today's call files; reference, when given, is kept there as context.md.
        limits maps each watchdog state and "hung" to its seconds without progress (pd.rules.watchdog).
        """
        raise NotImplementedError
