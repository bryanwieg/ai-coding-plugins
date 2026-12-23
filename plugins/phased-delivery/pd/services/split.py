"""The run's tool choice, its split record and the wait when every tool is out."""

import os

from pd.rules.pushback import pick_name
from pd.rules.split import TOOLS, figure, split_tool, unavailable_line
from pd.services.models import offered_rows
from pd.services.run_context import Halt, say


def tool_rows(ctx) -> dict[str, list[dict]]:
    return {tool: _rows(ctx, tool) for tool in TOOLS}


def pin_tool(rows: dict[str, list[dict]], pinned: str | None) -> str | None:
    return next((tool for tool, entries in rows.items() if any(pick_name(row) == pinned for row in entries)), None)


def _rows(ctx, tool):
    """tool's offered rows, [] when it offers none; a route on them raises the ValueError that names why."""
    try:
        return offered_rows(os.path.join(ctx.plan_dir, "models-available.json"), ctx.routing.table, tool)
    except ValueError:
        return []


def choose_tool(ctx, role: str, pinned: str | None, held: str | None, work: str) -> tuple[str, dict]:
    """The call's tool and its split record; work is the parts of the exchange's key after the role."""
    exchange = f"{role}:{work}"
    rows = tool_rows(ctx)
    preferred = pin_tool(rows, pinned) or (ctx.settings.get("build_tool") if role == "build" else None)
    costs = {tool: min(row["cost"] for row in entries) for tool, entries in rows.items() if entries}
    while True:
        statuses = ctx.tools.status()
        now = ctx.clock.now()
        tool, tied = split_tool(statuses, costs, (preferred, held), now, exchange)
        if tool is not None:
            break
        _wait_for_tool(ctx.clock, statuses)
    _say_unavailable(ctx, statuses)
    figures = {name: figure(status.windows, now) if status.windows else None for name, status in statuses.items()}
    unavailable = {name: status.reason for name, status in statuses.items() if status.reason is not None}
    return tool, {"tool": tool, "figures": figures, "override": preferred is not None,
                  "kept": not unavailable and preferred is None and tool == held, "unavailable": unavailable or None,
                  **({"tie": exchange} if tied else {})}


def _say_unavailable(ctx, statuses):
    said = getattr(ctx, "unavailable_said", set())
    for tool, status in statuses.items():
        key = tool, status.reason
        if status.reason not in (None, "off") and key not in said:
            say(unavailable_line(tool, status.reason, status.until, status.fix))
            said.add(key)
    ctx.unavailable_said = said


def _wait_for_tool(clock, statuses):
    until = min((status.until for status in statuses.values() if status.until is not None), default=None)
    detail = " | ".join(unavailable_line(tool, status.reason, status.until, status.fix)
                        for tool, status in statuses.items())
    if until is None:
        raise Halt("no-tool", detail)
    if until <= clock.now():
        return  # it passed while the tools were read: they are read again at once
    say(f"Waiting for a tool to return. {detail}")
    clock.sleep(max(0.0, until - clock.now() + 1))
