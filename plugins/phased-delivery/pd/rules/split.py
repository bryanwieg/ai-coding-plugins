"""Tool choice by availability, preference and usage, with the feed lines that explain it."""

from __future__ import annotations

import datetime
import hashlib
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


def split_tool(statuses: dict[str, ToolStatus], costs: dict[str, float],
               keep: tuple[str | None, str | None], now: float, exchange: str) -> tuple[str | None, bool]:
    """The tool of the call keyed exchange and whether the final tie rule decided it; keep is (preferred, held)."""
    candidates = {tool: status.windows for tool, status in statuses.items() if status.reason is None}
    for tool in keep:
        if tool in candidates:
            return tool, False

    def rank(tool: str) -> tuple[float, float, float]:
        windows = candidates[tool]
        fullest = max((used for used, end in windows.values() if end > now), default=0.0)
        return figure(windows, now), fullest, costs[tool]

    def draw(tool: str) -> bytes:
        return hashlib.sha256(f"{exchange}:{tool}".encode()).digest()

    order = sorted(candidates, key=lambda tool: (rank(tool), draw(tool)))
    if not order:
        return None, False
    return order[0], len(order) > 1 and rank(order[0]) == rank(order[1])


def choice_line(label: str, split: dict, preference: tuple[str, str] | None) -> str:
    """The call's choice line, with the build.json preference when it applied."""
    shown = {t: "none" if split["figures"].get(t) is None else f"{split['figures'][t]:g}" for t in TOOLS}
    line = f"{label} on {split['tool']}: claude-code {shown['claude-code']}, codex {shown['codex']}"
    if split["override"] and preference:
        key, tool = preference
        if tool == split["tool"]:
            return f"{line}; override build.json {key}"
        return f"{line}; build.json {key} passed over: {tool} {split['unavailable'][tool]}"
    if "tie" in split:
        return f"{line}; final tie rule"
    return f"{line}; kept" if split["kept"] else line


def unavailable_line(tool: str, reason: str, until: float | None, fix: str | None) -> str:
    line = f"{tool} unavailable: {reason}"
    return f"{line}{_returns(until, '; ')}; fix: {fix or UNAVAILABLE[tool][reason].fix}"


def moved_line(label: str, tool: str, reason: str, until: float | None, pair: dict) -> str:
    return (f"{label} moved: {tool} {reason}{_returns(until, ', ')}; "
            f"again on {pair['tool']} {pair['model']} {pair['effort']}")


def _returns(until, separator):
    if until is None:
        return ""
    at = datetime.datetime.fromtimestamp(until, datetime.UTC)
    return f"{separator}returns {at:%Y-%m-%d %H:%M} UTC"


def run_tool(run: dict) -> str:
    return run.get("tool", "claude-code")
