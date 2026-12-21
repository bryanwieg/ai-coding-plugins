"""The watchdog of a model call as a pure rule: whether a call that has made no progress for a while is stalled.

A call is in one of three states, first match wins: a background task is listed ("background"), a foreground
command runs ("command"), or the model works ("model"). Each state allows limits[state] seconds without
progress; a logged command without output for limits["hung"] seconds is stopped alone, and the third such
stop ends the call ("hung").
"""

from typing import NamedTuple

from pd.rules.split import TOOL_COMMANDS, TOOLS


class Task(NamedTuple):  # an open task of the call
    where: str        # "foreground" or "background"
    kind: str
    description: str
    since: float      # seconds from the call's start


class Row(NamedTuple):
    where: str | None  # the state holds while a task is open there; None: always
    progress: str      # what restarts the state's clock
    limit: tuple       # variables whose seconds add up to the time allowed without progress; the last is the user's
    exit: int
    doing: str         # the verdict's "while ..."
    check: str         # stall.md's "What to check"; {product} and {cli} are the call's tool's name and command


PRODUCTS = dict(zip(TOOLS, ("Claude Code", "Codex")))  # the name stall.md gives each tool


# A command's log growing is progress in the command and background states.
WATCHDOG = {
    "background": Row("background", "stream line or command output", ("CLAUDE_BUILD_TASK_STALL",), 10,
                      "waiting on background task",
                      "The task itself hung. Run its command by hand and see where it stops."),
    # Claude Code moves a foreground command to the background at its Bash timeout, 600 s at most
    "command": Row("foreground", "stream line or command output", ("CLAUDE_BUILD_BASH_MAX", "CLAUDE_BUILD_STALL"), 7,
                   "running the command",
                   "{product} itself hung: its own command timeout did not fire. Run the build again."),
    "model": Row(None, "stream line", ("CLAUDE_BUILD_STALL",), 7, "the model was working",
                 "Check the {cli} sign-in and the service status."),
    # Not a state (model always applies before it): the per-command rule.
    "hung": Row("log", "output of the command", ("CLAUDE_BUILD_TASK_STALL",), 10, "running the third hung command",
                "Commands keep hanging. Run the last one by hand and see where it stops."),
}


def current(tasks: dict) -> str:
    """The state of a call with the open tasks {task_id: Task}."""
    return next(name for name, row in WATCHDOG.items()
                if row.where is None or any(t.where == row.where for t in tasks.values()))


def watch(tasks: dict, event: dict, now: float) -> dict:
    """The open tasks, {task_id: Task}, after one stream event that arrived NOW seconds into the call."""
    if event.get("type") != "system":
        return tasks
    subtype, key = event.get("subtype"), event.get("task_id")
    if subtype == "task_started" and event.get("is_backgrounded") is False:
        return {**tasks, key: Task("foreground", str(event.get("task_type")), str(event.get("description")), now)}
    if subtype == "task_notification":  # a background task stays until the list drops it
        return {k: t for k, t in tasks.items() if k != key or t.where != "foreground"}
    if subtype == "task_updated" and key in tasks:
        patch = event.get("patch")
        moved = isinstance(patch, dict) and patch.get("is_backgrounded") is True
        return {**tasks, key: tasks[key]._replace(where="background")} if moved else tasks
    if subtype == "background_tasks_changed":  # the whole current list
        listed = [t for t in event.get("tasks") or [] if isinstance(t, dict)]
        kept = {k: t for k, t in tasks.items() if t.where == "foreground"}
        return {**kept, **{t.get("task_id"): Task("background", str(t.get("task_type")), str(t.get("description")),
                                                  tasks[t.get("task_id")].since if t.get("task_id") in tasks else now)
                           for t in listed}}
    return tasks


def hung(state: dict, now: float, limits: dict) -> list[str]:
    """The quiet commands without output for limits["hung"] seconds at NOW, by number."""
    return sorted(n for n, at in state["quiet"].items() if now - at >= limits["hung"])


def verdict(state: dict, now: float, limits: dict) -> str | None:
    """None while the call works, else the stop reason: the watchdog state that stalled at NOW seconds into the call.

    state: "tasks" {task_id: Task}; "heard" and "grown", the seconds of the last stream line and of the last
    command output; "covered", whether every background task's own command still runs (the hung rule judges
    it then); "quiet" {NN: seconds of its last output}, the running commands not yet stopped; "stops", the hung
    commands stopped so far. limits maps each state name and "hung" to its seconds without progress.
    """
    name = current(state["tasks"])
    row = WATCHDOG[name]
    if now - _since(row, state) >= limits[name] and not (row.where == "background" and state["covered"]):
        return name
    return "hung" if len(state["stops"]) + len(hung(state, now, limits)) > 2 else None


def stall_text(why: str, state: dict, now: float, limits: dict, logs: list, tool: str = "claude-code") -> str:
    """stall.md for a call of tool, one of TOOLS, stopped NOW by WATCHDOG[why]; its first line is the verdict.

    state is verdict's, with "changes", the (seconds, state entered) of the call, "said", the builder's last
    text, and "stops" as (seconds, name, seconds of its last output), the call's last after a "hung" stop.
    logs: the open command logs, (task_id or None, name, path, whether a tool call took it, last lines).
    """
    row, tasks, stops = WATCHDOG[why], state["tasks"], state["stops"]
    names = (f"`{stops[-1][1]}`" if why == "hung" else
             ", ".join(f"`{t.description}`" for t in tasks.values() if t.where == row.where))
    first = f"Stopped: no progress for {limits[why]:g} s while {row.doing} {names}".rstrip() + f" ({row.limit[-1]})"
    heard = stops[-1][2] if why == "hung" else _since(row, state)
    paths = {key: path for key, _, path, _, _ in logs if key}
    opened = [f"- {t.where} {t.kind} `{t.description}`, running for {now - t.since:.0f} s"
              + (f", log `{paths[key]}`" if key in paths else "") for key, t in tasks.items()]
    loose = [f"- command `{name}`, log `{path}`" + ("" if taken else ", matched to no tool call")
             for key, name, path, taken, _ in logs if key not in tasks]
    tails = [x for _, _, path, _, tail in logs for x in (f"`{path}`, last {len(tail)} lines:", "", "```", *tail, "```", "")]
    return "\n".join([first, "", "## Timeline", "", *_timeline(why, state),
                      f"- {heard:.0f} s: last {row.progress}", f"- {now:.0f} s: stopped", "", "## Open tasks", "",
                      *(opened + loose or ["None."]), "", "## Last output", "", *tails,
                      state["said"].strip() or "None.", "", "## What to check", "", _check(row, tool), ""])


def _check(row: Row, tool: str) -> str:
    return row.check.format(product=PRODUCTS[tool], cli=TOOL_COMMANDS[tool])


def _timeline(why: str, state: dict) -> list[str]:
    stops = state["stops"]
    earlier = stops[:-1] if why == "hung" else stops
    entered = [(at, f"{'entered' if n else 'the call started in'} state `{name}`")
               for n, (at, name) in enumerate(state["changes"])]
    stopped = [(at, f"stopped command `{name}`: no output for {WATCHDOG['hung'].limit[-1]}") for at, name, _ in earlier]
    return [f"- {at:.0f} s: {text}" for at, text in sorted(entered + stopped)]


def _since(row: Row, state: dict) -> float:
    """The seconds of the last progress in row's state."""
    return max(state["heard"], state["grown"]) if row.where else state["heard"]
