"""The split rule: which tool, Claude Code or Codex, builds a stage, and the feed lines that say why."""

TOOLS = ("claude-code", "codex")


def figure(windows: dict, now: float) -> float:
    """The higher of percent used minus percent of the window elapsed over windows {five_hour|seven_day:
    (percent used, resets_at)}; 0 with no window."""
    return 0.0


def split_tool(figures: dict, candidates: list[str], forced: str | None, kept: str | None) -> str:
    """forced, else kept while a candidate, else the candidate with the lower figure, ties to claude-code."""
    return TOOLS[0]


def split_line(sid: str, split: dict, key: str | None) -> str:
    """The stage's split feed line; key names the build.json key that overrode, None when none did."""
    return ""


def unavailable_line(reason: str) -> str:
    """`codex unavailable: <reason>; fix: <its CODEX_UNAVAILABLE fix>`."""
    return ""
