"""The tool availability readings shared within a run."""

from typing import NamedTuple

from pd.effects.system import Clock
from pd.rules.split import TOOLS


class ToolStatus(NamedTuple):
    reason: str | None
    until: float | None
    windows: dict[str, tuple[float, float]]


class RunTools:
    def __init__(self, available: str, table: str, work: str, clock: Clock):
        self.available = available
        self.table = table
        self.work = work
        self.clock = clock

    def status(self) -> dict[str, ToolStatus]:
        return {tool: ToolStatus(None, None, {}) for tool in TOOLS}

    def mark_out(self, tool: str, reason: str, resets_at: float | None) -> None:
        return None

    def week(self) -> tuple:
        return None, None, None
