"""The split rule: which tool, Claude Code or Codex, builds a stage, and the feed lines that say why."""

import datetime

from pd.rules.availability import UNAVAILABLE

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


def split_tool(figures: dict, candidates: list[str], forced: str | None, kept: str | None) -> str:
    """forced, else kept while a candidate, else the candidate with the lower figure, ties to claude-code."""
    if forced:
        return forced
    if kept in candidates:
        return kept
    return min(candidates, key=lambda t: (figures[t], t != TOOLS[0]))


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
