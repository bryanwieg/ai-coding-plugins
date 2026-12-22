"""The run's tool choice, its split record and the wait when every tool is out."""

import os

from pd.rules.pushback import pick_name
from pd.rules.split import TOOLS, figure, split_tool, unavailable_line
from pd.services.models import offered_rows
from pd.services.run_context import Halt, read_stages, say

CODEX = "codex"


def build_split(ctx, sid: str, pinned: str | None) -> tuple[str, dict, str | None]:
    """The tool, split record and Codex's unavailable reason, if any, for a build or fix."""
    tool, record = choose_tool(ctx, "build", pinned, _kept(ctx, sid))
    return tool, record, (record["unavailable"] or {}).get(CODEX)


def _rows(ctx, tool):
    """tool's offered rows, [] when it offers none; a route on them raises the ValueError that names why."""
    try:
        return offered_rows(os.path.join(ctx.plan_dir, "models-available.json"), ctx.routing.table, tool)
    except ValueError:
        return []


def _kept(ctx, sid):
    """The tool of the stage's last attempt, build or fix, None when it names neither tool."""
    attempts = read_stages(ctx)[sid]["record"].get("attempts", [])
    tool = attempts[-1].get("tool") if attempts else None
    return tool if tool in TOOLS else None


def choose_tool(ctx, role: str, pinned: str | None, held: str | None) -> tuple[str, dict]:
    rows = {tool: _rows(ctx, tool) for tool in TOOLS}
    pinned_tool = next((tool for tool, entries in rows.items() if any(pick_name(row) == pinned for row in entries)), None)
    preferred = pinned_tool or (ctx.settings.get("build_tool") if role == "build" else None)
    costs = {tool: min(row["cost"] for row in entries) for tool, entries in rows.items() if entries}
    while True:
        statuses = ctx.tools.status()
        now = ctx.clock.now()
        tool = split_tool(statuses, costs, preferred, held, now)
        if tool is not None:
            break
        _wait_for_tool(ctx.clock, statuses)
    figures = {name: figure(status.windows, now) if status.windows else None for name, status in statuses.items()}
    unavailable = {name: status.reason for name, status in statuses.items() if status.reason is not None}
    return tool, {"tool": tool, "figures": figures, "override": preferred is not None,
                  "kept": not unavailable and preferred is None and tool == held, "unavailable": unavailable or None}


def _wait_for_tool(clock, statuses):
    until = min((status.until for status in statuses.values() if status.until is not None), default=None)
    detail = " | ".join(unavailable_line(tool, status.reason, status.until) for tool, status in statuses.items())
    if until is None:
        raise Halt("no-tool", detail)
    say(f"Waiting for a tool to return. {detail}")
    clock.sleep(max(0.0, until - clock.now() + 1))
