"""The commands/NN.log and NN.pid files are written by scripts/shell-log.sh."""

import os
import re
import signal
from datetime import datetime
from typing import NamedTuple

from pd.effects.shell import executable_index, parse_commands
from pd.effects.system import STOP_GRACE, Clock, Runner
from pd.rules.watchdog import CallState, current, hung, stall_text, verdict, watch

FOOTER = re.compile(r"-- end (\S+) exit (\d+(?: \(stopped\))?)")
EXITED = re.compile(r"Exit code (-?\d+)(?:\n|$)")  # how the result of a Bash command that failed begins
CHECKED = re.compile(r"\[check-\S+-script\] (?:\$ (.*)|exit (\d+))")  # a check's command and exit, as build_check says them


def write(path: str, text: str) -> None:
    with open(path, "w") as f:
        f.write(text)


def unrunnable(runner: Runner, top: str, checks: list[str]) -> list[str]:
    """Why the gate's shell cannot start the first program of each check; a program given by its path may not be
    built yet, and a check that sets PATH finds its own, so neither is judged."""
    return list(filter(None, (_cannot_start(runner, top, check) for check in checks)))


def _cannot_start(runner, top, check):
    words = next((c.words for c in parse_commands(check, top)), [])
    at = executable_index(words)
    if at == len(words) or not words[at].known or any(w.text.startswith("PATH=") for w in words[:at]):
        return None
    program = words[at].text
    if "/" in program:
        return None
    if runner.run(["sh", "-c", 'command -v "$1"', "sh", program], top).code:
        return f"`{program}` is not found"
    if [w.text for w in words[at + 1:at + 3]] == ["-m", "pytest"] and runner.run([program, "-c", "import pytest"], top).code:
        return f"`{program}` has no pytest"
    return None


def short(text, n: int = 300) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= n else flat[:n] + "…"


def failure(content) -> str:
    text = str(content)
    exited = EXITED.match(text)
    if exited is None:
        return f"tool error: {short(text, 160)}"
    output = text[exited.end():]
    said = _failed_check(output) or _end(output, 240)
    return f"command exit {exited[1]}" + (f": {said}" if said else "")


def _failed_check(output: str) -> str:
    command = ""
    for line in map(CHECKED.fullmatch, output.splitlines()):
        if line and line[2] is None:
            command = line[1]
        elif line and line[2] != "0":
            return f"check failed: {short(command)}"
    return ""


def _end(text: str, n: int) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= n else "…" + flat[-n:]


def blocks(event: dict) -> list:
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


class _BashCall(NamedTuple):
    command: str      # as a command log's start line holds it
    description: str
    background: bool
    read: float       # seconds into the call when it was heard


class _Log(NamedTuple):  # a command log, commands/NN.log
    command: str        # as its start line holds it
    size: int           # characters read
    mtime: float        # the file's; past the log cap only it changes while the command prints
    at: float           # seconds into the call when it was first seen or last grew, on the injected clock
    seen: float         # seconds into the call when it was first seen
    shown: int          # its whole lines put into live.log
    ended: str | None   # "<exit> (<duration>)" once its end line is written
    tail: tuple         # its last 20 output lines
    tool: str | None    # the id of the Bash tool call that took it


class Watch:
    def __init__(self, commands: str | None, limits: dict, clock: Clock, runner: Runner, every: int,
                 tool: str = "claude-code"):
        """every is the seconds between waiting lines; tool is the one the call runs on, which stall.md names."""
        self.commands, self.limits, self.clock, self.runner, self.tool = commands, limits, clock, runner, tool
        self.began, self.now, self.every, self.beat = clock.monotonic(), 0.0, every, 0.0
        self.tick = min(1, min(limits.values()) / 4)  # checks often enough for the short limits tests use
        self.followed = float("-inf")  # seconds into the call of the last follow of the command logs
        self.state = CallState(tasks={}, changes=[(0, current({}))], heard=0, grown=0, covered=False, quiet={},
                               stops=[], said="")
        self.calls = {}         # tool_use id -> _BashCall, in stream order
        self.answered = set()   # tool_use ids whose result came since the last follow
        self.dropped = set()    # tool_use ids whose result came without a log
        self.links = {}         # task_id -> its tool_use id
        self.logs = {}          # NN -> _Log
        self.opened = {}        # NN -> seconds of its last output, the logs whose command still runs
        self.killing = {}       # NN -> (process group, epoch second to KILL it if still live), hung commands stopped
        self.lines, self.shown = [], []  # progress.log and live.log lines not yet drained

    def heard(self, event: dict) -> None:
        now = self.clock.monotonic() - self.began
        tasks, changes = watch(self.state.tasks, event, now), self.state.changes
        said = [b["text"] for b in blocks(event) if event.get("type") == "assistant"
                and not event.get("parent_tool_use_id") and b.get("type") == "text" and str(b.get("text", "")).strip()]
        started = event.get("type") == "system" and event.get("subtype") == "task_started"
        self.calls = {**self.calls, **_bash_calls(event, now)}
        self.answered = self.answered | {b.get("tool_use_id") for b in blocks(event)
                                         if event.get("type") == "user" and b.get("type") == "tool_result"}
        self.links = {**self.links, event.get("task_id"): event.get("tool_use_id")} if started else self.links
        self.state = self.state._replace(
            tasks=tasks, heard=now, said=str(said[-1]) if said else self.state.said,
            changes=changes if current(tasks) == changes[-1][1] else [*changes, (now, current(tasks))])

    def check(self) -> str | None:
        """The stop reason now, or None; the hung commands the call outlives are stopped alone."""
        self.now = self.clock.monotonic() - self.began
        # once a tick, not on every stream line: a follow rereads the logs and scans the processes
        followed = bool(self.commands) and self.now >= self.followed + self.tick
        if followed:
            self._follow_logs()
        why = verdict(self.state, self.now, self.limits)
        if why not in (None, "hung"):
            return why
        found, stops = hung(self.state, self.now, self.limits), self.state.stops
        room = 2 - len(stops)  # the third stop ends the call
        for number in found[:room]:
            self._stop(number)
        # stopped ones leave quiet now, not at the next follow, so a check before it does not stop them again
        quiet = {n: at for n, at in self.state.quiet.items() if n not in found[:room]}
        stopped = [(self.now, self._name(n), self.state.quiet[n]) for n in found[:room + 1]]
        self.state = self.state._replace(quiet=quiet, stops=[*stops, *stopped])
        if followed and not why:
            self._beat()
        return why

    def last_follow(self) -> None:
        """Follow the command logs once more as the call ends, so the lines written since the last tick are read."""
        if self.commands:
            self.now = self.clock.monotonic() - self.began
            self._follow_logs()

    def drain(self) -> tuple:
        """(progress.log lines, live.log lines) since the last drain, each ending in a newline."""
        lines, shown = self.lines, self.shown
        self.lines, self.shown = [], []
        return lines, shown

    def text(self, why: str) -> str:
        """stall.md for the call stopped now for why."""
        logs = [(self._task_of(n), self._name(n), os.path.join(self.commands, f"{n}.log"),
                 self.logs[n].tool is not None, self.logs[n].tail) for n in self.opened]
        return stall_text(why, self.state, self.now, self.limits, logs, self.tool)

    def _name(self, number: str) -> str:
        log = self.logs[number]
        return short((self.calls[log.tool].description if log.tool else "") or log.command, 160)

    def _task_of(self, number: str) -> str | None:
        tool = self.logs[number].tool
        return next((k for k in self.state.tasks if tool and tool == self.links.get(k)), None)

    def _take_logs(self) -> None:
        read, shown = _read_logs(self.commands, self.logs, self.now)
        taken = {x.tool for x in read.values()}
        logs = _match(read, {k: c for k, c in self.calls.items() if k not in self.dropped and k not in taken})
        # a background call's result comes before its log may exist
        took = {x.tool for x in logs.values()}
        self.dropped = self.dropped | {k for k in self.answered if k in self.calls and k not in took
                                       and not self.calls[k].background}
        old, self.answered, self.logs = self.logs, set(), logs
        self.shown = [*self.shown, *shown]
        self.lines = [*self.lines, *(f"command: {self._name(n)} started\n" for n in logs if n not in old),
                      *(f"command: {self._name(n)} exit {x.ended}\n" for n, x in logs.items()
                        if x.ended and not (n in old and old[n].ended))]

    def _follow_logs(self) -> None:
        mark, wall = _mark(self.commands), self.clock.now()
        self.followed = self.now
        self._take_logs()
        groups = {n: _group(self.commands, n) for n, x in self.logs.items() if not x.ended}
        # a log without its end line whose group is gone ended without one: never stopped, never counted
        self.opened = {n: self.logs[n].at for n, g in groups.items()
                       if g is None or _live_group(g, mark, self.runner)}
        running = {self.logs[n].tool for n in self.opened} - {None}
        covered = all(self.links.get(k) in running for k, t in self.state.tasks.items() if t.where == "background")
        grown = max([self.state.grown, *(self.logs[n].at for n in groups)])
        quiet = {n: at for n, at in self.opened.items() if groups[n] is not None and n not in self.killing}
        self.state = self.state._replace(covered=covered, grown=grown, quiet=quiet)
        for g, at in self.killing.values():
            if wall >= at and _live_group(g, mark, self.runner):
                _signal(g, signal.SIGKILL)
        self.killing = {n: (g, float("inf") if wall >= at else at) for n, (g, at) in self.killing.items()}

    def _beat(self) -> None:
        if self.now - self.beat < self.every:
            return
        self.beat, tasks = self.now, self.state.tasks
        first = {}
        for n in self.logs:
            first.setdefault(self._task_of(n), n)
        of_task = {k: first.get(k) for k in tasks}
        loose = [n for n in self.opened if n not in of_task.values()]
        self.lines = [*self.lines,
                      *(f"waiting: {t.description} {_duration(self.now - t.since)}: {self._last(of_task[k])}\n"
                        for k, t in tasks.items()),
                      *(f"waiting: {self._name(n)} {_duration(self.now - self.logs[n].seen)}: {self._last(n)}\n"
                        for n in loose)]

    def _last(self, number: str | None) -> str:
        return (self.logs[number].tail or ("(no output)",))[-1] if number else "(no log)"

    def _stop(self, number: str) -> None:
        group = _group(self.commands, number)
        write(os.path.join(self.commands, f"{number}.stop"),
              f"[build watchdog] stopped: no output for {self.limits['hung']:g} s (CLAUDE_BUILD_TASK_STALL)\n")
        _signal(group, signal.SIGTERM)
        self.lines = [*self.lines, f"command: {self._name(number)} stopped: no output for {self.limits['hung']:g} s\n"]
        self.killing = {**self.killing, number: (group, self.clock.now() + STOP_GRACE)}


def _command(block: dict) -> str:
    """A Bash tool call's command as a command log's start line holds it."""
    return str((block.get("input") or {}).get("command", "")).replace("\n", "\\n")[:500]


def _bash_calls(event: dict, now: float) -> dict:
    """tool_use id -> _BashCall."""
    found = [b for b in blocks(event) if event.get("type") == "assistant" and b.get("type") == "tool_use"
             and b.get("name") == "Bash"]
    return {b.get("id"): _BashCall(_command(b), str((b.get("input") or {}).get("description") or ""),
                               (b.get("input") or {}).get("run_in_background") is True, now) for b in found}


def _match(logs: dict, calls: dict) -> dict:
    """logs with each of calls, in stream order, given the first free log of its command seen since it was heard."""
    taken = dict(logs)
    for key, c in calls.items():
        # the start line's time is in whole seconds, so a log may seem to start in the second before its call
        free = [n for n, x in sorted(taken.items()) if x.tool is None and x.command == c.command and x.seen >= c.read - 1]
        taken = {**taken, free[0]: taken[free[0]]._replace(tool=key)} if free else taken
    return taken


def _duration(seconds: float) -> str:
    return f"{int(seconds) // 60}m{int(seconds) % 60}s"


def _read_logs(commands: str, logs: dict, now: float) -> tuple:
    """(logs, NN -> _Log, with each log in commands that has not ended read again at now seconds into the call;
    the whole lines read since, as live.log's | NN lines)."""
    # shortcut: rereads each running log whole once a tick; read on from an offset if logs grow large
    numbers = [name[:-4] for name in sorted(os.listdir(commands)) if name.endswith(".log")]
    read = {n: _read_log(os.path.join(commands, f"{n}.log"), now, logs.get(n)) for n in numbers
            if not (n in logs and logs[n].ended)}
    found = {n: x for n, x in read.items() if x}
    return ({**logs, **{n: log for n, (log, _) in found.items()}},
            [f"| {n} {line}\n" for n, (_, new) in found.items() for line in new])


def _read_log(path: str, now: float, old: _Log | None) -> tuple | None:
    """(the command log at path read at now, its whole lines not shown before); None while its start line is not
    written. old is its last reading."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    mtime = os.stat(path).st_mtime
    lines = text[:text.rfind("\n") + 1].splitlines()
    if not lines:
        return None
    stamp, _, command = lines[0].removeprefix("-- start ").partition(" ")
    body = lines[1:]
    # a background child's output may follow the end line, so the first one ends the command
    ends = [(i, m) for i, m in enumerate(map(_footer, body)) if m]
    cut, end = ends[0] if ends else (len(body), None)
    output = [x for x in body[:cut] if x != "-- truncated at the cap"]
    ended = end and f"{end[2]} ({_duration(_epoch(end[1]) - _epoch(stamp))})"
    # timed on the clock, not the file's mtime, so a fake clock judges command output too
    grew = old is None or (old.size, old.mtime) != (len(text), mtime)
    return (_Log(command, len(text), mtime, now if grew else old.at, old.seen if old else now, len(lines), ended,
                 tuple(output[-20:]), old.tool if old else None), lines[old.shown if old else 0:])


def _footer(line: str) -> re.Match | None:
    found = FOOTER.fullmatch(line)
    if found:
        try:
            datetime.fromisoformat(found[1])
        except ValueError:
            return None
    return found


def _epoch(stamp: str) -> float:
    return datetime.fromisoformat(stamp).timestamp()


def _mark(commands: str) -> str:
    return f"CLAUDE_BUILD_COMMANDS={commands}"


def _group(commands: str, number: str) -> int | None:
    """None while commands/NN.pid is not written."""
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
