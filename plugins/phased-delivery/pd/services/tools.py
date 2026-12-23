"""The tool availability readings shared within a run."""

import math
import os
from typing import NamedTuple

from pd.effects import usage
from pd.effects.system import Clock
from pd.rules.availability import UNAVAILABLE
from pd.rules.split import TOOLS
from pd.services.models import SCREEN_KEEP, offered_rows, recent_streams

CLAUDE, CODEX = TOOLS
_ENABLE = {CLAUDE: "AI_CLAUDE", CODEX: "AI_CODEX"}
_OUT_DELAY = 900


class ToolStatus(NamedTuple):
    reason: str | None
    until: float | None
    windows: dict[str, tuple[float, float]]
    fix: str | None = None


class RunTools:
    def __init__(self, available: str, table: str, work: str, clock: Clock):
        self.available = available
        self.table = table
        self.work = work
        self.clock = clock
        self._screen = (-math.inf, {})
        self._held: dict[str, ToolStatus] = {}

    def status(self) -> dict[str, ToolStatus]:
        now = self.clock.now()
        return {tool: self._status(tool, now) for tool in TOOLS}

    def mark_out(self, tool: str, reason: str, resets_at: float | None) -> None:
        now = self.clock.now()
        if reason == "signed-out" and not _is_off(tool) and self._sign_in_reason(tool, now) is None:
            reason = "cannot-run"
        ends = UNAVAILABLE[tool][reason].ends
        if ends == "reading":
            return
        until = None if ends == "run" else now + _OUT_DELAY
        reset = _finite(resets_at)
        if ends == "reset" and reset is not None and reset > now:
            until = reset
        held = self._held.get(tool)
        if held is None or (held.until is not None and (until is None or until > held.until)):
            self._held[tool] = ToolStatus(reason, until, {})

    def week(self) -> tuple:
        readings = self._claude_readings(self.clock.now(), for_week=True)
        used, resets_at = next((windows["seven_day"] for _, windows in readings if "seven_day" in windows),
                               (None, None))
        fable = None if _is_off(CLAUDE) else self._screen[1].get("fable_week", (None, None))[0]
        return used, resets_at, fable

    def _status(self, tool: str, now: float) -> ToolStatus:
        if _is_off(tool):
            return ToolStatus("off", None, {})
        try:
            offered_rows(self.available, self.table, tool)
        except ValueError:
            return ToolStatus("no-row", None, {})
        if tool == CLAUDE:
            reason = usage.claude_sign_in()
            readings = [] if reason else self._claude_readings(now)
        else:
            reason, windows = usage.codex_reading(now)
            readings = [(now, windows)]
        if reason:
            return ToolStatus(reason, None, {})
        measured = _window_status(readings, now)
        held = self._held.get(tool)
        if held is None:
            return measured
        if held.until is not None:
            if held.until <= now:
                del self._held[tool]
                return measured
            if measured.until is not None and measured.until > held.until:
                return measured
        return held._replace(windows=measured.windows)

    def _sign_in_reason(self, tool: str, now: float) -> str | None:
        if tool == CLAUDE:
            return usage.claude_sign_in()
        return usage.codex_reading(now)[0]

    def _claude_readings(self, now: float, *, for_week: bool = False) -> list[tuple[float, dict]]:
        sources = [usage.status_line_reading(), *map(usage.stream_reading, recent_streams(self.work))]
        readings = [reading for reading in sources if reading and reading[1]]
        if not _is_off(CLAUDE):
            newest_at = self._screen[0]
            if not for_week:
                newest_at = max(newest_at, max((written for written, _ in readings), default=-math.inf))
            if now - newest_at >= SCREEN_KEEP:
                self._screen = (now, usage.screen_reading(now))
            readings = [self._screen, *readings]
        return sorted(readings, key=lambda reading: reading[0], reverse=True)


def _is_off(tool: str) -> bool:
    return os.environ.get(_ENABLE[tool]) == "off"


def _finite(resets_at: float | None) -> float | None:
    return resets_at if resets_at is not None and math.isfinite(resets_at) else None


def _window_status(readings: list[tuple[float, dict]], now: float) -> ToolStatus:
    windows = {}
    until = None
    for key in usage.WINDOWS:
        read = [(written, reading[key]) for written, reading in readings if key in reading]
        timed = [(written, (used, _finite(resets_at))) for written, (used, resets_at) in read]
        live = [(written, window) for written, window in timed if window[1] is None or window[1] > now]
        entries = live or timed  # a passed reading hides no other one; alone, it ranks as a window with no usage
        if not entries:
            continue
        known = next((window for _, window in entries if window[1] is not None), None)
        if known is not None:
            windows[key] = known
        written, (used, resets_at) = entries[0]
        end = resets_at if resets_at is not None else written + _OUT_DELAY
        if used >= usage.LIMIT and end > now:
            until = end if until is None else max(until, end)
    return ToolStatus("at-limit" if until is not None else None, until, windows)
