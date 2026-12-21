"""The per-build split: the tool a stage's build or fix runs on, and the split record its attempt keeps."""

import os

import pd.effects.usage as usage
from pd.rules.split import TOOLS, figure, split_tool, unavailable_line
from pd.services.models import load_available, offered_rows, recent_streams
from pd.services.run_context import Halt, read_stages

CLAUDE, CODEX = TOOLS
WEIGHED = ("off", "exhausted", "at-limit")  # reasons Codex's figure is still recorded for


def build_split(ctx, sid: str, pinned: str | None) -> tuple[str, dict | None, str | None]:
    """(tool, the split record or None when Codex was not weighed, the reason Codex is no candidate or None).

    Prints nothing; raises Halt codex-unavailable when build_tool is codex and Codex cannot run."""
    off = os.environ.get("AI_CODEX") == "off"
    build_tool = ctx.settings.get("build_tool")
    if build_tool == CLAUDE or (off and build_tool != CODEX):
        return CLAUDE, None, "off" if off else None
    entry = not off and _codex_entry(ctx)
    codex_rows = _rows(ctx, CODEX) if entry else []
    pin_rows = [*_rows(ctx, CLAUDE), *codex_rows] if pinned else []
    forced, key = _forced(pin_rows, pinned, build_tool)
    if not off and not entry and forced != CODEX:
        return CLAUDE, None, None
    now = ctx.clock.now()
    reason, windows = ("off", {}) if off else _candidacy(entry, codex_rows, now)
    _halt_forced(reason, forced, key)
    if reason not in (None, *WEIGHED):
        return CLAUDE, None, reason
    figures = {CLAUDE: _claude_figure(ctx, now), CODEX: None if off else figure(windows, now)}
    candidates = [CLAUDE] if reason else list(TOOLS)
    kept = _kept(ctx, sid)
    tool = split_tool(figures, candidates, forced if forced in candidates else None, kept)
    record = {"tool": tool, "figures": figures, "override": forced is not None,
              "kept": not reason and forced is None and tool == kept, "unavailable": reason}
    return tool, record, reason


def _halt_forced(reason, forced, key):
    """Halts codex-unavailable when key forces Codex and Codex is no candidate for a reason other than off."""
    if reason and reason != "off" and forced == CODEX:
        raise Halt("codex-unavailable", f"build.json {key} requires codex; {unavailable_line(reason)}")


def _claude_figure(ctx, now):
    reading = usage.newest(recent_streams(ctx.work))
    return figure(reading[1] if reading else {}, now)


def _codex_entry(ctx) -> bool:
    try:
        available = load_available(os.path.join(ctx.plan_dir, "models-available.json"))
    except ValueError:
        return False
    return any(e["tool"] == CODEX for e in available["tools"])


def _rows(ctx, tool):
    """tool's offered rows, [] when it offers none; a route on them raises the ValueError that names why."""
    try:
        return offered_rows(os.path.join(ctx.plan_dir, "models-available.json"), ctx.routing.table, tool)
    except ValueError:
        return []


def _forced(rows, pinned, build_tool):
    """(the tool a stage_pairs pin among rows or build_tool forces, else None; the build.json key that forces it)."""
    row = next((r for r in rows if f"{r['model']} {r['effort']}" == pinned), None)
    if row:
        return row["tool"], "stage_pairs"
    return (CODEX, "build_tool") if build_tool == CODEX else (None, None)


def _kept(ctx, sid):
    """The tool of the stage's last attempt, build or fix, None when it names neither tool."""
    attempts = read_stages(ctx)[sid]["record"].get("attempts", [])
    tool = attempts[-1].get("tool") if attempts else None
    return tool if tool in TOOLS else None


def _candidacy(entry, codex_rows, now):
    """(the CODEX_UNAVAILABLE reason Codex is no candidate, else None; Codex's windows)."""
    if not entry:
        return "no-row", {}
    reason, windows = usage.codex_reading(now)
    at_limit = any(used >= usage.LIMIT and resets > now for used, resets in windows.values())
    return reason or (not codex_rows and "no-row") or (at_limit and "at-limit") or None, windows
