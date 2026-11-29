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
last result's text). Prints "Tokens: N" and "Cost: X.XX", or unknown.
A watchdog (the WATCHDOG table below) stops a call that makes no progress
for its state's limit: the model working, CLAUDE_BUILD_STALL; a foreground
command running, 600 s more; a background task listed,
CLAUDE_BUILD_TASK_STALL (both whole seconds, both required). It leaves
OUTDIR/stalled and OUTDIR/stall.md, which says what was stopped and what to
check.
Exits 0 built; 7 stalled while the model worked or a command ran; 10 stalled
waiting on a background task; 8 the budget was reached; with no result or an
error result, claude's status, or 1 if that was 0.

Any other arguments exit 2.
"""

import json
import os
from pathlib import Path
import select
import signal
import subprocess
import sys
import time
from typing import NamedTuple


OWN = "phased-delivery@ai-coding-plugins"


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
WATCHDOG = {
    "background": Row("background", "stream line", ("CLAUDE_BUILD_TASK_STALL",), 10, "waiting on background task",
                      "The task itself hung. Run its command by hand and see where it stops."),
    # Claude Code moves a foreground command to the background at its Bash timeout, 600 s at most
    "command": Row("foreground", "stream line", ("CLAUDE_BUILD_BASH_MAX", "CLAUDE_BUILD_STALL"), 7, "running the command",
                   "Claude Code itself hung: its own command timeout did not fire. Run the build again."),
    "model": Row(None, "stream line", ("CLAUDE_BUILD_STALL",), 7, "the model was working",
                 "Check the claude sign-in and the service status."),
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


def stall_text(limit, tasks, changes, heard, now, said):
    """stall.md for a call stopped NOW; its first line is the verdict."""
    row = WATCHDOG[state(tasks)]
    names = ", ".join(f"`{t.description}`" for t in tasks.values() if t.where == row.where)
    verdict = f"Stopped: no progress for {limit} s while {row.doing} {names}".rstrip() + f" ({row.limit[-1]})"
    timeline = [f"- {at:.0f} s: {'entered' if n else 'the call started in'} state `{name}`"
                for n, (at, name) in enumerate(changes)]
    opened = [f"- {t.where} {t.kind} `{t.description}`, running for {now - t.since:.0f} s" for t in tasks.values()]
    return "\n".join([verdict, "", "## Timeline", "", *timeline, f"- {heard:.0f} s: last {row.progress}",
                      f"- {now:.0f} s: stopped", "", "## Open tasks", "", *(opened or ["None."]), "",
                      "## Last output", "", said.strip() or "None.", "", "## What to check", "", row.check, ""])


def lines_of(proc):
    """Yield each line PROC prints, and None after each second it prints nothing, until it ends."""
    fd = proc.stdout.fileno()
    rest = b""
    while True:
        if select.select([fd], [], [], 1)[0]:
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
            proc.wait(timeout=1)
            return
        except subprocess.TimeoutExpired:
            yield None


def last_line(path):
    kept = [line for line in path.read_text(errors="replace").splitlines() if line.strip()]
    return kept[-1:]


def call(out, argv):
    # CLAUDE_BUILD_BASH_MAX is a test hook: tests cannot wait 600 s
    env = {"CLAUDE_BUILD_BASH_MAX": "600", **os.environ}
    limits = {name: sum(int(env[v]) for v in row.limit) for name, row in WATCHDOG.items()}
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
    with open(out / "stream.jsonl", "wb") as stream, open(out / "stderr.txt", "wb") as errors, \
            open(out / "live.log", "w", encoding="utf-8") as live_log, \
            open(out / "progress.log", "w", encoding="utf-8") as progress_log:
        proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                                start_new_session=True)
        began = time.monotonic()
        try:
            for line in lines_of(proc):
                now = time.monotonic() - began
                if line is None:
                    if now - heard >= limits[state(tasks)]:
                        stopped = now
                        break
                    continue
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
        finally:
            try:  # what the call left running
                os.killpg(proc.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        status = proc.wait()
    if stopped is not None:
        text = stall_text(limits[state(tasks)], tasks, changes, heard, stopped, said)
        (out / "stalled").touch()
        (out / "stall.md").write_text(text)
        (out / "report.md").write_text("")
        print("Tokens: unknown\nCost: unknown")
        print(f"{text.splitlines()[0]}\nThe call was stopped as stalled; see {out / 'stall.md'}", file=sys.stderr)
        return WATCHDOG[state(tasks)].exit
    result = results[-1] if results else None
    found = result or {}
    # modelUsage covers every model the run used and is filled even when a budget
    # stop leaves usage at zero; usage is the fallback.
    models = found.get("modelUsage")
    usage = found.get("usage")
    if isinstance(models, dict) and models:
        keys = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
        tokens = sum(m.get(k) or 0 for m in models.values() if isinstance(m, dict) for k in keys)
    elif isinstance(usage, dict):
        keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        tokens = sum(usage.get(k) or 0 for k in keys)
    else:
        tokens = "unknown"
    cost = found.get("total_cost_usd")
    text = found.get("result")
    (out / "report.md").write_text(text if isinstance(text, str) else "")
    print(f"Tokens: {tokens}")
    print(f"Cost: {cost:.2f}" if isinstance(cost, (int, float)) else "Cost: unknown")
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
