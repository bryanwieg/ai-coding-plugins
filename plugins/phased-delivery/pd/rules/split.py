"""Tool choice by availability, preference and usage, with the feed lines that explain it."""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from pd.rules.availability import UNAVAILABLE

if TYPE_CHECKING:
    from pd.services.tools import ToolStatus

TOOLS = ("claude-code", "codex")
TOOL_COMMANDS = dict(zip(TOOLS, ("claude", "codex")))  # the command that runs each tool
LENGTHS = {"five_hour": 5 * 3600, "seven_day": 7 * 86400}


def figure(windows: dict, now: float) -> float:
    """The higher of percent used minus percent of the window elapsed over windows {five_hour|seven_day:
    (percent used, resets_at)}; 0 with no window. A window already reset is left out, as nothing is used in it."""
    paces = []
    for key, (used, resets_at) in windows.items():
        if resets_at > now:
            left = min(max((resets_at - now) / LENGTHS[key], 0.0), 1.0)
            paces.append(used - 100 * (1 - left))
    return max(paces, default=0.0)


def split_tool(statuses: dict[str, ToolStatus], costs: dict[str, float], preferred: str | None,
               held: str | None, now: float) -> str | None:
    candidates = {tool: status.windows for tool, status in statuses.items() if status.reason is None}
    if preferred in candidates:
        return preferred
    if held in candidates:
        return held

    def rank(tool: str) -> tuple[float, float, float]:
        windows = candidates[tool]
        fullest = max((used for used, end in windows.values() if end > now), default=0.0)
        return figure(windows, now), fullest, costs[tool]

    return min(candidates, key=rank, default=None)


def split_line(sid: str, split: dict, key: str | None) -> str:
    """The stage's split feed line; key names the build.json key that overrode, None when none did."""
    shown = {t: "none" if split["figures"].get(t) is None else f"{split['figures'][t]:g}" for t in TOOLS}
    line = f"stage {sid}: build on {split['tool']}: claude-code {shown['claude-code']}, codex {shown['codex']}"
    if split["override"] and key:
        line += f"; override build.json {key}"
    return line + ("; kept" if split["kept"] else "")


def unavailable_line(tool: str, reason: str, until: float | None) -> str:
    line = f"{tool} unavailable: {reason}"
    if until is not None:
        line += f"; returns {datetime.datetime.fromtimestamp(until, datetime.UTC):%Y-%m-%d %H:%M} UTC"
    return f"{line}; fix: {UNAVAILABLE[tool][reason].fix}"


def run_tool(run: dict) -> str:
    return run.get("tool", "claude-code")
