"""The command-log watcher of a model call: the watchdog's state kept from the stream and the commands/NN.log
files shell-log.sh writes, and the hung commands and those the call leaves running stopped."""

import os
import re
import signal
from typing import NamedTuple

from pd.effects.system import STOP_GRACE, Clock, Runner
from pd.rules.watchdog import current, hung, stall_text, verdict, watch

FOOTER = re.compile(r"-- end (\S+) exit (\d+(?: \(stopped\))?)")


def write(path: str, text: str) -> None:
    with open(path, "w") as f:
        f.write(text)


def short(text, n: int = 300) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= n else flat[:n] + "…"


def blocks(event: dict) -> list:
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


class _Log(NamedTuple):  # a command log, commands/NN.log
    command: str  # as its start line holds it
    size: int     # characters read
    at: float     # seconds into the call when it was first seen or last grew, on the injected clock
    ended: bool   # its end line is written
    tail: tuple   # its last 20 output lines


class Watch:
    """The watchdog applied to one call: the state verdict judges, kept from the stream and the command logs."""

    def __init__(self, commands: str | None, limits: dict, clock: Clock, runner: Runner):
        self.commands, self.limits, self.clock, self.runner = commands, limits, clock, runner
        self.began, self.now = clock.monotonic(), 0.0
        self.tick = min(1, min(limits.values()) / 4)  # checks often enough for the short limits tests use
        self.followed = float("-inf")  # seconds into the call of the last follow of the command logs
        self.state = {"tasks": {}, "changes": [(0, current({}))], "heard": 0, "grown": 0, "covered": False,
                      "quiet": {}, "stops": [], "said": ""}
        self.calls = {}    # tool_use id -> command, of the Bash tool calls
        self.links = {}    # task_id -> its tool_use id
        self.logs = {}     # NN -> _Log
        self.opened = {}   # NN -> seconds of its last output, the logs whose command still runs
        self.killing = {}  # NN -> (process group, epoch second to KILL it if still live), hung commands stopped

    def heard(self, event: dict) -> None:
        """Take one stream event."""
        now = self.clock.monotonic() - self.began
        tasks, changes = watch(self.state["tasks"], event, now), self.state["changes"]
        said = [b["text"] for b in blocks(event) if event.get("type") == "assistant"
                and not event.get("parent_tool_use_id") and b.get("type") == "text" and str(b.get("text", "")).strip()]
        started = event.get("type") == "system" and event.get("subtype") == "task_started"
        self.calls = {**self.calls, **{b.get("id"): _command(b) for b in blocks(event) if event.get("type") == "assistant"
                                       and b.get("type") == "tool_use" and b.get("name") == "Bash"}}
        self.links = {**self.links, event.get("task_id"): event.get("tool_use_id")} if started else self.links
        self.state = {**self.state, "tasks": tasks, "heard": now, "said": str(said[-1]) if said else self.state["said"],
                      "changes": changes if current(tasks) == changes[-1][1] else [*changes, (now, current(tasks))]}

    def check(self) -> str | None:
        """The stop reason now, or None; the hung commands the call outlives are stopped alone."""
        self.now = self.clock.monotonic() - self.began
        # once a tick, not on every stream line: a follow rereads the logs and scans the processes
        if self.commands and self.now >= self.followed + self.tick:
            self._follow_logs()
        why = verdict(self.state, self.now, self.limits)
        if why not in (None, "hung"):
            return why
        found, stops = hung(self.state, self.now, self.limits), self.state["stops"]
        room = 2 - len(stops)  # the third stop ends the call
        for number in found[:room]:
            self._stop(number)
        # stopped ones leave quiet now, not at the next follow, so a check before it does not stop them again
        quiet = {n: at for n, at in self.state["quiet"].items() if n not in found[:room]}
        self.state = {**self.state, "quiet": quiet, "stops": [*stops, *((self.now, short(self.logs[n].command, 160),
                                                          self.state["quiet"][n]) for n in found[:room + 1])]}
        return why

    def text(self, why: str) -> str:
        """stall.md for the call stopped now for why."""
        logs = [(self._task_of(n), short(self.logs[n].command, 160), os.path.join(self.commands, f"{n}.log"),
                 self.logs[n].command in self.calls.values(), self.logs[n].tail) for n in self.opened]
        return stall_text(why, self.state, self.now, self.limits, logs)

    def _task_of(self, number: str) -> str | None:
        return next((k for k in self.state["tasks"] if self.calls.get(self.links.get(k)) == self.logs[number].command),
                    None)

    def _follow_logs(self) -> None:
        mark, wall = _mark(self.commands), self.clock.now()
        self.followed = self.now
        self.logs = _read_logs(self.commands, self.logs, self.now)
        groups = {n: _group(self.commands, n) for n, x in self.logs.items() if not x.ended}
        # a log without its end line whose group is gone ended without one: never stopped, never counted
        self.opened = {n: self.logs[n].at for n, g in groups.items()
                       if g is None or _live_group(g, mark, self.runner)}
        running = {self.logs[n].command for n in self.opened}
        covered = all(self.calls.get(self.links.get(k)) in running
                      for k, t in self.state["tasks"].items() if t.where == "background")
        grown = max([self.state["grown"], *(self.logs[n].at for n in groups)])
        self.state = {**self.state, "covered": covered, "grown": grown,
                      "quiet": {n: at for n, at in self.opened.items() if groups[n] is not None and n not in self.killing}}
        for g, at in self.killing.values():
            if wall >= at and _live_group(g, mark, self.runner):
                _signal(g, signal.SIGKILL)
        self.killing = {n: (g, float("inf") if wall >= at else at) for n, (g, at) in self.killing.items()}

    def _stop(self, number: str) -> None:
        group = _group(self.commands, number)
        write(os.path.join(self.commands, f"{number}.stop"),
              f"[build watchdog] stopped: no output for {self.limits['hung']:g} s (CLAUDE_BUILD_TASK_STALL)\n")
        _signal(group, signal.SIGTERM)
        self.killing = {**self.killing, number: (group, self.clock.now() + STOP_GRACE)}


def _command(block: dict) -> str:
    """A Bash tool call's command as a command log's start line holds it."""
    return str((block.get("input") or {}).get("command", "")).replace("\n", "\\n")[:500]


def _read_logs(commands: str, logs: dict, now: float) -> dict:
    """logs, NN -> _Log, with each log in commands that has not ended read again at now seconds into the call."""
    # shortcut: rereads each running log whole once a tick; read on from an offset if logs grow large
    numbers = [name[:-4] for name in sorted(os.listdir(commands)) if name.endswith(".log")]
    read = {n: _read_log(os.path.join(commands, f"{n}.log"), now) for n in numbers
            if not (n in logs and logs[n].ended)}
    # timed on the clock, not the file's mtime, so a fake clock judges command output too
    return {**logs, **{n: x._replace(at=logs[n].at) if n in logs and logs[n].size == x.size else x
                       for n, x in read.items() if x}}


def _read_log(path: str, now: float) -> _Log | None:
    """The command log at path, read at now; None while its start line is not written."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    lines = text.splitlines()
    if not lines:
        return None
    body = lines[1:]
    # a background child's output may follow the end line, so the first one ends the command
    cut = next((i for i, x in enumerate(body) if FOOTER.fullmatch(x)), None)
    output = [x for x in body[:cut] if x != "-- truncated at the cap"]
    return _Log(lines[0].removeprefix("-- start ").partition(" ")[2], len(text), now, cut is not None,
                tuple(output[-20:]))


def _mark(commands: str) -> str:
    return f"CLAUDE_BUILD_COMMANDS={commands}"


def _group(commands: str, number: str) -> int | None:
    """The process group commands/NN.pid names, or None while it is not written."""
    try:
        with open(os.path.join(commands, f"{number}.pid")) as f:
            text = f.read().strip()
    except FileNotFoundError:
        return None
    return int(text) if text.isdigit() else None


def _live_group(group: int, mark: str, runner: Runner) -> bool:
    """Whether a member of process group group carries mark, the call's CLAUDE_BUILD_COMMANDS, so it is the call's."""
    if os.path.exists("/proc/self/environ"):
        return any(_member(pid, group, mark) for pid in os.listdir("/proc") if pid.isdigit())
    listing = runner.run(["ps", "-AEww", "-o", "pgid=,command="], "/")
    if listing.code:
        raise RuntimeError(f"ps: {listing.err.strip()}")
    return any(x.split()[0] == str(group) and f" {mark} " in x + " " for x in listing.out.splitlines() if x.strip())


def _member(pid: str, group: int, mark: str) -> bool:
    try:
        with open(f"/proc/{pid}/stat") as stat, open(f"/proc/{pid}/environ", "rb") as environ:
            return (int(stat.read().rpartition(")")[2].split()[2]) == group
                    and mark.encode() in environ.read().split(b"\0"))
    except (OSError, ValueError, IndexError):
        return False  # gone, or another user's


def _signal(group: int, sig: int) -> None:
    try:
        os.killpg(group, sig)
    except ProcessLookupError:
        pass  # already gone


def stop_commands(commands: str, clock: Clock, runner: Runner) -> None:
    """TERM every live group a command of the call recorded, after leaving its NN.stop; KILL it after STOP_GRACE."""
    mark = _mark(commands)
    numbers = sorted(name[:-4] for name in os.listdir(commands) if name.endswith(".pid"))
    groups = [(n, g) for n in numbers if (g := _group(commands, n)) is not None and _live_group(g, mark, runner)]
    for n, g in groups:
        write(os.path.join(commands, f"{n}.stop"), "pd.effects.commands: the call ended, so the command was stopped\n")
        _signal(g, signal.SIGTERM)
    deadline = clock.monotonic() + STOP_GRACE
    while any(_live_group(g, mark, runner) for _, g in groups) and clock.monotonic() < deadline:
        clock.sleep(0.1)
    for _, g in groups:
        if _live_group(g, mark, runner):
            _signal(g, signal.SIGKILL)
