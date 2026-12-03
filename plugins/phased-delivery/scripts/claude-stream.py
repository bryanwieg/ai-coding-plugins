#!/usr/bin/env python3
"""Claude call helpers for claude-build.sh.

Usage: claude-stream.py settings
       claude-stream.py OUTDIR -- ARGV...

settings: prints the builders' --settings JSON, {"enabledPlugins": {...}}.
Every installed plugin is off except language-server plugins (lspServers in
their plugin.json or marketplace entry) and those named in
CLAUDE_BUILD_PLUGINS (comma- or space-separated name@marketplace), which
keep the value the user's settings.json gives them (left out when it gives
none). phased-delivery is always off. Reads installed_plugins.json and
settings.json under $CLAUDE_CONFIG_DIR or ~/.claude; when either cannot be read
or used, turns off phased-delivery only and warns on stderr.
Exits 0.

OUTDIR -- ARGV...: runs ARGV (claude and its options, printing stream-json)
in the current directory, in its own process group, so whatever it starts is
stopped with it. OUTDIR receives stream.jsonl (every line claude prints
except stream_event deltas and thinking_tokens), live.log (thinking and text
as they stream, for tail -f), progress.log (one condensed line per thought,
message, tool call, tool error and result), stderr.txt and report.md (the
last result's text). Prints "Tokens: N", "Cost: X.XX", "Output-Tokens: N" and
"Model-Seconds: N" (the API time of the call), each or unknown.
A watchdog (the WATCHDOG table below) stops a call that makes no progress
for its state's limit: the model working, CLAUDE_BUILD_STALL; a foreground
command running, 600 s more; a background task listed,
CLAUDE_BUILD_TASK_STALL (both seconds, decimals allowed, both required), unless every
listed task is a logged command still running. A logged command whose log is not written
for CLAUDE_BUILD_TASK_STALL is stopped alone (exit 124, the reason on its
stderr) and the call goes on; the third such stop ends the call. It leaves
OUTDIR/stalled and OUTDIR/stall.md, which says what was stopped and what to
check.
Each Bash-tool command writes OUTDIR/commands/NN.log through shell-log.sh, the
shell prefix claude is given (a CLAUDE_CODE_SHELL_PREFIX already set is kept,
and then nothing is logged): its lines appear in live.log, its start and end in
progress.log, a "waiting:" line every CLAUDE_BUILD_HEARTBEAT s (default 30)
while a command or background task runs, and its last lines in stall.md. When
the call ends, every process group a command left running is stopped.
Exits 0 built; 7 stalled while the model worked or a command ran; 10 stalled
waiting on a background task or on the third hung command; 8 the budget was reached; with no result or an
error result, claude's status, or 1 if that was 0.

Any other arguments exit 2.
"""

from datetime import datetime
import json
import os
from pathlib import Path
import re
import select
import shutil
import signal
import subprocess
import sys
import time
from typing import NamedTuple


OWN = "phased-delivery@ai-coding-plugins"
HERE = Path(__file__).resolve().parent


def read_json(path):
    try:
        value = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def is_lsp(config, key, installs):
    name, _, marketplace = key.partition("@")
    manifests = [read_json(Path(i.get("installPath", "")) / ".claude-plugin" / "plugin.json")
                 for i in installs if isinstance(i, dict)]
    listing = read_json(config / "plugins" / "marketplaces" / marketplace / ".claude-plugin" / "marketplace.json")
    entries = [p for p in listing.get("plugins", []) if isinstance(p, dict) and p.get("name") == name]
    return any("lspServers" in m for m in manifests + entries)


def settings():
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    listed = os.environ.get("CLAUDE_BUILD_PLUGINS", "").replace(",", " ").split()
    try:
        installed = dict(json.loads((config / "plugins" / "installed_plugins.json").read_text())["plugins"])
        user = read_json(config / "settings.json").get("enabledPlugins") or {}
        kept = {k for k in installed if k in listed or is_lsp(config, k, installed[k] or [])} - {OWN}
        plugins = {k: (user[k] if k in kept else False) for k in installed if k not in kept or k in user}
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"claude-stream.py: cannot read the plugin list or settings ({error}); only phased-delivery is off",
              file=sys.stderr)
        return {"enabledPlugins": {OWN: False}}
    return {"enabledPlugins": {**plugins, OWN: False}}


def short(text, n=300):
    flat = " ".join(str(text).split())
    return flat if len(flat) <= n else flat[:n] + "…"


def blocks(event):
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def tool_line(block):
    args = block.get("input") or {}
    what = next((args[k] for k in ("command", "file_path", "pattern", "description", "prompt") if k in args), "")
    return f"{block.get('name')}: {short(what, 160)}"


def progress(event):
    """The condensed lines for one stream event (the texts run-phase.py's feed prints)."""
    kind = event.get("type")
    if kind == "result":
        cost = event.get("total_cost_usd")
        return [f"result: {event.get('subtype')}" + (f", ${cost:.2f}" if isinstance(cost, (int, float)) else "")]
    lines = []
    for b in blocks(event):
        if kind == "assistant" and b.get("type") == "thinking" and b.get("thinking"):
            lines.append(f"thinking: {short(b['thinking'])}")
        elif kind == "assistant" and b.get("type") == "text" and b.get("text", "").strip():
            lines.append(f"says: {short(b['text'])}")
        elif kind == "assistant" and b.get("type") == "tool_use":
            lines.append(tool_line(b))
        elif kind == "user" and b.get("type") == "tool_result" and b.get("is_error"):
            lines.append(f"tool error: {short(b.get('content'), 160)}")
    return lines


def live(event, prefix):
    """The live.log pieces for one stream event: (text, whether it is a whole line)."""
    kind = event.get("type")
    if kind == "stream_event" and not prefix:
        inner = event.get("event") if isinstance(event.get("event"), dict) else {}
        delta = inner.get("delta") if isinstance(inner.get("delta"), dict) else {}
        if inner.get("type") == "content_block_stop":
            return [("", True)]
        return [(str(delta.get("thinking") or delta.get("text") or ""), False)]
    if kind != "assistant":
        return []
    calls = [(f"{prefix}-- {tool_line(b)}", True) for b in blocks(event) if b.get("type") == "tool_use"]
    # the session's own text has already arrived as deltas; a subagent's comes only in whole events
    said = [(prefix + str(b.get("thinking") or b.get("text") or ""), True) for b in blocks(event)
            if prefix and b.get("type") in ("thinking", "text")]
    return said + calls


class Task(NamedTuple):
    where: str  # "foreground": the model waits for it; "background": it runs while the model goes on or the call waits
    kind: str
    description: str
    since: float  # seconds from the call's start


class Row(NamedTuple):
    where: str | None  # the state holds while a task is open there; None: always
    progress: str      # what restarts the state's clock
    limit: tuple       # variables whose seconds add up to the time allowed without progress; the last is the user's
    exit: int
    doing: str         # the verdict's "while ..."
    check: str


# The watchdog. A call is in the first state whose row applies (state()), so background wins.
# A command's log growing is progress in the command and background states.
WATCHDOG = {
    "background": Row("background", "stream line or command output", ("CLAUDE_BUILD_TASK_STALL",), 10, "waiting on background task",
                      "The task itself hung. Run its command by hand and see where it stops."),
    # Claude Code moves a foreground command to the background at its Bash timeout, 600 s at most
    "command": Row("foreground", "stream line or command output", ("CLAUDE_BUILD_BASH_MAX", "CLAUDE_BUILD_STALL"), 7, "running the command",
                   "Claude Code itself hung: its own command timeout did not fire. Run the build again."),
    "model": Row(None, "stream line", ("CLAUDE_BUILD_STALL",), 7, "the model was working",
                 "Check the claude sign-in and the service status."),
    # Not a state (model always applies before it): the per-command rule. A logged command whose log is not
    # written for its limit is stopped alone and the call goes on; the third such stop ends the call.
    "hung": Row("log", "output of the command", ("CLAUDE_BUILD_TASK_STALL",), 10, "running the third hung command",
                "Commands keep hanging. Run the last one by hand and see where it stops."),
}


def state(tasks):
    return next(name for name, row in WATCHDOG.items()
                if row.where is None or any(t.where == row.where for t in tasks.values()))


def watch(tasks, event, now):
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
        return {**{k: t for k, t in tasks.items() if t.where == "foreground"},
                **{t.get("task_id"): Task("background", str(t.get("task_type")), str(t.get("description")),
                                          tasks[t.get("task_id")].since if t.get("task_id") in tasks else now)
                   for t in listed}}
    return tasks


def stall_text(why, limit, tasks, changes, heard, now, said, logs, stops):
    """stall.md for a call stopped NOW by WATCHDOG[WHY]; its first line is the verdict.
    LOGS: the open command logs, (task_id or None, name, path, whether a tool call took it, last lines).
    STOPS: the hung commands stopped, (seconds from the start, name); after a "hung" stop, its last is the call's."""
    row = WATCHDOG[why]
    names = (f"`{stops[-1][1]}`" if why == "hung" else
             ", ".join(f"`{t.description}`" for t in tasks.values() if t.where == row.where))
    verdict = f"Stopped: no progress for {limit:g} s while {row.doing} {names}".rstrip() + f" ({row.limit[-1]})"
    earlier = stops[:-1] if why == "hung" else stops
    timeline = [f"- {at:.0f} s: {text}" for at, text in sorted(
        [(at, f"{'entered' if n else 'the call started in'} state `{name}`") for n, (at, name) in enumerate(changes)]
        + [(at, f"stopped command `{name}`: no output for {WATCHDOG['hung'].limit[-1]}") for at, name in earlier])]
    paths = {key: path for key, _, path, _, _ in logs if key}
    opened = [f"- {t.where} {t.kind} `{t.description}`, running for {now - t.since:.0f} s"
              + (f", log `{paths[key]}`" if key in paths else "") for key, t in tasks.items()]
    loose = [f"- command `{name}`, log `{path}`" + ("" if taken else ", matched to no tool call")
             for key, name, path, taken, _ in logs if key not in tasks]
    tails = [x for _, _, path, _, tail in logs for x in (f"`{path}`, last {len(tail)} lines:", "", "```", *tail, "```", "")]
    return "\n".join([verdict, "", "## Timeline", "", *timeline, f"- {heard:.0f} s: last {row.progress}",
                      f"- {now:.0f} s: stopped", "", "## Open tasks", "", *(opened + loose or ["None."]), "",
                      "## Last output", "", *tails, said.strip() or "None.", "", "## What to check", "", row.check, ""])


def lines_of(proc, tick):
    """Yield each line PROC prints, and None after each TICK seconds it prints nothing, until it ends."""
    fd = proc.stdout.fileno()
    rest = b""
    while True:
        if select.select([fd], [], [], tick)[0]:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            *whole, rest = (rest + chunk).split(b"\n")
            yield from (line + b"\n" for line in whole)
        elif proc.poll() is not None:
            break
        else:
            yield None
    if rest:
        yield rest
    while True:  # stdout closed: claude ends now, or hangs
        try:
            proc.wait(timeout=tick)
            return
        except subprocess.TimeoutExpired:
            yield None


def last_line(path):
    kept = [line for line in path.read_text(errors="replace").splitlines() if line.strip()]
    return kept[-1:]


def opened(folder, logs, mark):
    """The logs whose command still runs: no end line, and its group not yet recorded or still live."""
    return [n for n, x in logs.items() if not x.ended
            and ((g := recorded(folder, n)) is None or live_group(g, mark))]


def last(logs, number):
    return (logs[number].tail or ("(no output)",))[-1] if number else "(no log)"


def heartbeat():
    value = os.environ.get("CLAUDE_BUILD_HEARTBEAT", "30")
    if value.isascii() and value.isdigit() and int(value) > 0:
        return int(value)
    print(f"claude-stream.py: CLAUDE_BUILD_HEARTBEAT must be whole seconds above 0, not {value!r}; using 30",
          file=sys.stderr)
    return 30


def clock(seconds):
    return f"{int(seconds) // 60}m{int(seconds) % 60}s"


class Call(NamedTuple):  # a Bash tool call
    command: str      # as a command log's start line holds it
    description: str
    background: bool
    read: int         # the whole second (epoch) it was read


class Log(NamedTuple):  # a command log, CLAUDE_BUILD_COMMANDS/NN.log
    command: str
    began: float      # epoch seconds, from its start line
    read: int         # bytes read so far
    tool: str | None  # the id of the tool call that took it
    ended: str | None # "<exit> (<duration>)" once its end line is written
    tail: tuple       # its last 20 output lines


def bash_calls(event, wall):
    found = [b for b in blocks(event) if event.get("type") == "assistant" and b.get("type") == "tool_use"
             and b.get("name") == "Bash"]
    return {b.get("id"): Call(str((b.get("input") or {}).get("command", "")).replace("\n", "\\n")[:500],
                              str((b.get("input") or {}).get("description") or ""),
                              (b.get("input") or {}).get("run_in_background") is True, int(wall))
            for b in found}


FOOTER = re.compile(r"-- end (\S+) exit (\d+(?: \(stopped\))?)")


def footer(line):
    """The match when LINE is a log's footer line."""
    found = FOOTER.fullmatch(line)
    if found:
        try:
            datetime.fromisoformat(found[1])
        except ValueError:
            return None
    return found


def follow(folder, logs):
    """LOGS after reading what each unfinished log in FOLDER gained, and the whole lines read: (logs, [(NN, line)])."""
    found, shown = dict(logs), []
    for path in sorted(folder.glob("*.log")):
        old = logs.get(path.stem)
        if old and old.ended:
            continue
        with open(path, "rb") as f:
            f.seek(old.read if old else 0)
            data = f.read()
        cut = data.rfind(b"\n") + 1
        whole = data[:cut].decode(errors="replace").splitlines()
        if not old and not whole:
            continue  # its start line is not written yet
        stamp, _, command = ("", "", "") if old else whole[0].removeprefix("-- start ").partition(" ")
        base = old or Log(command, datetime.fromisoformat(stamp).timestamp(), 0, None, None, ())
        body = whole if old else whole[1:]
        # a background child's output may follow the footer, so the first footer ends the command
        ends = [(i, m) for i, m in enumerate(map(footer, body)) if m]
        at, end = ends[0] if ends else (len(body), None)
        ended = end and "{} ({})".format(end[2], clock(datetime.fromisoformat(end[1]).timestamp() - base.began))
        output = [x for x in body[:at] if x != "-- truncated at the cap"]
        found[path.stem] = base._replace(read=base.read + cut, ended=ended, tail=(base.tail + tuple(output))[-20:])
        shown += [(path.stem, x) for x in whole]
    return found, shown


def match(logs, calls):
    """Give each of CALLS, in stream order, the first free log that started after it was read with its command."""
    for key, c in calls.items():
        free = [n for n, log in sorted(logs.items()) if log.tool is None and log.command == c.command and log.began >= c.read]
        logs = {**logs, free[0]: logs[free[0]]._replace(tool=key)} if free else logs
    return logs


def live_group(group, mark):
    """Whether a member of process group GROUP carries MARK, this call's CLAUDE_BUILD_COMMANDS, so it is this call's."""
    if Path("/proc/self/environ").exists():
        for d in Path("/proc").glob("[0-9]*"):
            try:
                if (int((d / "stat").read_text().rpartition(")")[2].split()[2]) == group
                        and mark.encode() in (d / "environ").read_bytes().split(b"\0")):
                    return True
            except (OSError, ValueError, IndexError):
                pass  # gone, or another user's
        return False
    listing = subprocess.run(["ps", "-AEww", "-o", "pgid=,command="], capture_output=True, text=True, check=True).stdout
    return any(x.split()[0] == str(group) and f" {mark} " in x + " " for x in listing.splitlines() if x.strip())


def recorded(folder, number):
    """The process group NN.pid names, or None while it is not written yet."""
    text = (folder / f"{number}.pid").read_text().strip() if (folder / f"{number}.pid").exists() else ""
    return int(text) if text.isdigit() else None


def stop_commands(folder, mark):
    """TERM every live group a command of this call recorded, after leaving its NN.stop; KILL it 10 s later."""
    groups = [(n, g) for n in sorted(p.stem for p in folder.glob("*.pid"))
              if (g := recorded(folder, n)) is not None and live_group(g, mark)]
    for n, g in groups:
        (folder / f"{n}.stop").write_text("claude-stream.py: the call ended, so the command was stopped\n")
        try:
            os.killpg(g, signal.SIGTERM)
        except ProcessLookupError:
            pass
    drain([g for _, g in groups], mark)


def drain(groups, mark):
    """Wait up to 10 s for this call's members of GROUPS to exit, then KILL what is left."""
    deadline = time.monotonic() + 10
    while any(live_group(g, mark) for g in groups) and time.monotonic() < deadline:
        time.sleep(0.1)
    for g in groups:
        try:
            if live_group(g, mark):
                os.killpg(g, signal.SIGKILL)
        except ProcessLookupError:
            pass


def call(out, argv):
    # CLAUDE_BUILD_BASH_MAX is a test hook: tests cannot wait 600 s
    env = {"CLAUDE_BUILD_BASH_MAX": "600", **os.environ}
    limits = {name: sum(float(env[v]) for v in row.limit) for name, row in WATCHDOG.items()}
    tick = min(1, min(limits.values()) / 4)  # checks often enough for the short limits tests use
    every = heartbeat()
    if "CLAUDE_CODE_SHELL_PREFIX" in os.environ:
        print("claude-stream.py: CLAUDE_CODE_SHELL_PREFIX is already set; it is kept, so no command logs are written",
              file=sys.stderr)
        folder = None
        child = {k: v for k, v in os.environ.items() if k != "CLAUDE_BUILD_COMMANDS"}
    else:
        folder = (out / "commands").absolute()
        shutil.rmtree(folder, ignore_errors=True)  # a previous call's logs
        folder.mkdir()
        child = {**os.environ, "CLAUDE_CODE_SHELL_PREFIX": str(HERE / "shell-log.sh"), "CLAUDE_BUILD_COMMANDS": str(folder)}
    mark = f"CLAUDE_BUILD_COMMANDS={folder}"
    (out / "stalled").unlink(missing_ok=True)
    (out / "stall.md").unlink(missing_ok=True)
    tasks = {}
    changes = [(0, state(tasks))]  # (seconds from the start, the state entered)
    heard = 0       # seconds from the start to the last line
    said = ""       # the builder's last text
    stopped = None  # seconds from the start to the stall
    agents = {}   # tool_use id -> description, for the prefix of a subagent's events
    results = []
    midline = False  # live.log ends inside a line
    calls = {}      # tool_use id -> Call, Bash tool calls in stream order
    dropped = set() # tool_use ids whose result came without a log
    links = {}      # task_id -> its tool_use id
    logs = {}       # NN -> Log
    beat = 0        # seconds from the start to the last waiting lines
    grown = 0       # seconds from the start to the last write to a command log
    stops = []      # (seconds from the start, name) of each hung command stopped
    killing = {}    # NN -> (process group, epoch second to KILL it if still live), for hung commands stopped
    why = None      # the WATCHDOG row that stopped the call
    with open(out / "stream.jsonl", "wb") as stream, open(out / "stderr.txt", "wb") as errors, \
            open(out / "live.log", "w", encoding="utf-8") as live_log, \
            open(out / "progress.log", "w", encoding="utf-8") as progress_log:
        # stdin passes through: claude-build.sh gives the prompt file there
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=errors,
                                start_new_session=True, env=child)
        began = time.monotonic()
        started_at = time.time()
        try:
            for line in lines_of(proc, tick):
                now = time.monotonic() - began
                event = {}
                if line is None:
                    row = WATCHDOG[state(tasks)]
                    since = max(heard, grown) if row.where else heard
                    # an ended log no longer judges its task: the background limit applies to it
                    running = opened(folder, logs, mark) if folder else []
                    mine = all(any(n in running and x.tool and x.tool == links.get(k) for n, x in logs.items())
                               for k, t in tasks.items() if t.where == "background")
                    if now - since >= limits[state(tasks)] and not (row.where == "background" and mine):
                        why, stopped = state(tasks), now
                        open_now = opened(folder, logs, mark) if folder else []  # before the stop ends them
                        break
                else:
                    heard = now
                    try:
                        parsed = json.loads(line)
                    except ValueError:
                        parsed = None
                    event = parsed if isinstance(parsed, dict) else {}  # anything else is kept and not interpreted
                    if event.get("type") != "stream_event" and (event.get("type"), event.get("subtype")) != ("system", "thinking_tokens"):
                        stream.write(line)
                        stream.flush()
                    parent = event.get("parent_tool_use_id")
                    prefix = f"[{agents.get(parent, 'subagent')}] " if parent else ""
                    for text, whole in live(event, prefix):
                        piece = ("\n" if midline else "") + (text + "\n" if text else "") if whole else text
                        live_log.write(piece)
                        midline = not piece.endswith("\n") if piece else midline
                    live_log.flush()
                    progress_log.writelines(f"{prefix}{x}\n" for x in progress(event))
                    progress_log.flush()
                    agents.update({b.get("id"): (b.get("input") or {}).get("description", "subagent")
                                   for b in blocks(event) if event.get("type") == "assistant" and b.get("type") == "tool_use"})
                    if event.get("type") == "result":
                        results.append(event)
                    tasks = watch(tasks, event, now)
                    changes = changes if state(tasks) == changes[-1][1] else changes + [(now, state(tasks))]
                    texts = [b["text"] for b in blocks(event) if event.get("type") == "assistant" and not parent
                             and b.get("type") == "text" and str(b.get("text", "")).strip()]
                    said = str(texts[-1]) if texts else said
                    calls = {**calls, **bash_calls(event, time.time())}
                    started = event.get("type") == "system" and event.get("subtype") == "task_started"
                    links = {**links, event.get("task_id"): event.get("tool_use_id")} if started else links
                if folder is None:
                    continue
                read, shown = follow(folder, logs)
                found = match(read, {k: c for k, c in calls.items()
                                     if k not in dropped and all(x.tool != k for x in read.values())})
                names = {n: short((calls[x.tool].description if x.tool else "") or x.command, 160) for n, x in found.items()}
                live_log.write(("\n" if midline and shown else "") + "".join(f"| {n} {x}\n" for n, x in shown))
                midline = midline and not shown
                live_log.flush()
                progress_log.writelines([*(f"command: {names[n]} started\n" for n in found if n not in logs),
                                         *(f"command: {names[n]} exit {x.ended}\n" for n, x in found.items()
                                           if x.ended and not (logs.get(n) and logs[n].ended))])
                logs = found
                wall = time.time()
                written = {n: (folder / f"{n}.log").stat().st_mtime for n, x in logs.items() if not x.ended}
                grown = max([grown, *(at - started_at for at in written.values())])
                # a log without its footer whose group is gone ended without one: never stopped, never counted
                quiet = [(n, g) for n, at in written.items() if n not in killing and wall - at >= limits["hung"]
                         and (g := recorded(folder, n)) is not None and live_group(g, mark)]
                room = 2 - len(stops)  # the third stop ends the call
                for n, g in quiet[:room]:
                    (folder / f"{n}.stop").write_text(
                        f"[build watchdog] stopped: no output for {limits['hung']:g} s (CLAUDE_BUILD_TASK_STALL)\n")
                    try:
                        os.killpg(g, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    progress_log.write(f"command: {names[n]} stopped: no output for {limits['hung']:g} s\n")
                killing = {**killing, **{n: (g, wall + 10) for n, g in quiet[:room]}}
                stops = stops + [(now, names[n]) for n, _ in quiet[:room + 1]]
                for n, (g, at) in killing.items():
                    try:
                        if wall >= at and live_group(g, mark):
                            os.killpg(g, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                killing = {n: (g, float("inf") if wall >= at else at) for n, (g, at) in killing.items()}
                if len(quiet) > room:
                    why, stopped, third = "hung", now, quiet[room][0]
                    open_now = opened(folder, logs, mark)
                    break
                # a background call's result comes before its log may exist
                taken = {x.tool for x in logs.values()}
                dropped = dropped | {b.get("tool_use_id") for b in blocks(event) if event.get("type") == "user"
                                     and b.get("type") == "tool_result" and b.get("tool_use_id") in calls
                                     and b.get("tool_use_id") not in taken and not calls[b.get("tool_use_id")].background}
                if now - beat >= every:
                    beat = now
                    of_task = {k: next((n for n, x in logs.items() if x.tool and x.tool == links.get(k)), None) for k in tasks}
                    loose = [n for n in opened(folder, logs, mark) if n not in of_task.values()]
                    progress_log.writelines(
                        [*(f"waiting: {t.description} {clock(now - t.since)}: {last(logs, of_task[k])}\n"
                           for k, t in tasks.items()),
                         *(f"waiting: {names[n]} {clock(time.time() - logs[n].began)}: {last(logs, n)}\n" for n in loose)])
                progress_log.flush()
        finally:
            try:  # what the call left running
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            if folder is not None:
                stop_commands(folder, mark)
        status = proc.wait()
        drain([proc.pid], mark)  # shell-log.sh wrappers in claude's group outlive it to write their end lines
    if stopped is not None:
        of_log = {n: k for k in tasks for n, x in logs.items() if x.tool and x.tool == links.get(k)}
        open_logs = [(of_log.get(n), short((calls[logs[n].tool].description if logs[n].tool else "") or logs[n].command, 160),
                      folder / f"{n}.log", logs[n].tool is not None, logs[n].tail) for n in open_now]
        last_progress = written[third] - started_at if why == "hung" else (max(heard, grown) if WATCHDOG[why].where else heard)
        text = stall_text(why, limits[why], tasks, changes, last_progress, stopped, said, open_logs, stops)
        (out / "stalled").touch()
        (out / "stall.md").write_text(text)
        (out / "report.md").write_text("")
        print("Tokens: unknown\nCost: unknown\nOutput-Tokens: unknown\nModel-Seconds: unknown")
        print(f"{text.splitlines()[0]}\nThe call was stopped as stalled; see {out / 'stall.md'}", file=sys.stderr)
        return WATCHDOG[why].exit
    result = results[-1] if results else None
    found = result or {}
    # modelUsage covers every model the run used and is filled even when a budget
    # stop leaves usage at zero; usage is the fallback.
    models = found.get("modelUsage")
    usage = found.get("usage")
    if isinstance(models, dict) and models:
        keys = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
        tokens = sum(m.get(k) or 0 for m in models.values() if isinstance(m, dict) for k in keys)
        output = sum(m.get("outputTokens") or 0 for m in models.values() if isinstance(m, dict))
    elif isinstance(usage, dict):
        keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        tokens = sum(usage.get(k) or 0 for k in keys)
        output = usage.get("output_tokens") or 0
    else:
        tokens = output = "unknown"
    api_ms = found.get("duration_api_ms")
    cost = found.get("total_cost_usd")
    text = found.get("result")
    (out / "report.md").write_text(text if isinstance(text, str) else "")
    print(f"Tokens: {tokens}")
    print(f"Cost: {cost:.2f}" if isinstance(cost, (int, float)) else "Cost: unknown")
    print(f"Output-Tokens: {output}")
    print(f"Model-Seconds: {round(api_ms / 1000)}" if isinstance(api_ms, (int, float)) else "Model-Seconds: unknown")
    code = status if status >= 0 else 128 - status  # a signal's number, as a shell reports it
    if result is None:
        print(*last_line(out / "stderr.txt"), sep="", file=sys.stderr)
        return code or 1
    if result.get("subtype") == "error_max_budget_usd":
        print("The budget was reached; the build was stopped", file=sys.stderr)
        return 8
    if result.get("is_error") or result.get("subtype") not in (None, "success"):
        print("claude reported an error result; the build did not finish", file=sys.stderr)
        print(*last_line(out / "stderr.txt"), sep="", file=sys.stderr)
        return code or 1
    return code


if __name__ == "__main__":
    if sys.argv[1:] == ["settings"]:
        print(json.dumps(settings()))
    elif len(sys.argv) > 3 and sys.argv[2] == "--":
        sys.exit(call(Path(sys.argv[1]), sys.argv[3:]))
    else:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
