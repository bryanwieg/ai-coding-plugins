"""Models: one headless claude -p call, its stream followed into the call folder and stopped by the watchdog."""

import json
import os
import re
import signal
import subprocess
import sys
from typing import NamedTuple

from pd.data.files import load_json
from pd.effects import stream_reads
from pd.effects.system import STOP_GRACE, Clock, Proc, Runner
from pd.rules.watchdog import WATCHDOG, current, hung, stall_text, verdict, watch

UNKNOWN = "unknown"
OWN = "phased-delivery@ai-coding-plugins"
SHELL_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                         "scripts", "shell-log.sh")
STREAM_FILES = ("stream.jsonl", "stderr.txt", "live.log", "progress.log")
MODEL_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
PROCESS = re.compile(r"^Process: (.*)$", re.MULTILINE)
FOOTER = re.compile(r"-- end (\S+) exit (\d+(?: \(stopped\))?)")


class CallResult(NamedTuple):
    """A call's outcome; a value the call did not give is UNKNOWN, as today's records hold it."""
    exit: int
    tokens: int | str
    cost: float | str
    output_tokens: int | str
    model_seconds: int | str
    beyond_pack: int | str
    test_runs: int | str
    report: str
    line: str


class Models:
    """Runs claude -p through runner in the repository repo, timed by clock."""

    def __init__(self, runner: Runner, clock: Clock, repo: str):
        self.runner = runner
        self.clock = clock
        self.repo = repo
        self._fixed = None  # (settings JSON, thinking-display flags), read on the first call

    def call(self, guide: str, inputs: list[str], reference: str | None, pair: dict, folder: str,
             limits: dict) -> CallResult:
        """Run one call with the directions file guide and the input lines, at pair's model, effort and cap_usd.

        folder exists and receives today's call files; reference, when given, is kept there as context.md.
        limits maps each watchdog state and "hung" to its seconds without progress (pd.rules.watchdog).
        """
        given = write_inputs(folder, inputs, reference)
        with open(guide) as g:
            _write(os.path.join(folder, "prompt.md"), g.read() + given)  # the whole call, for reading
        settings, think = self._fixed_flags()
        cmd = ["claude", "-p", "--model", pair["model"], "--effort", pair["effort"],
               "--max-budget-usd", str(pair["cap_usd"]), "--settings", settings,
               "--tools", "Bash,Read,Edit,Write,LSP", "--strict-mcp-config", "--disable-slash-commands", *think,
               "--append-system-prompt-file", os.path.abspath(guide), "--exclude-dynamic-system-prompt-sections",
               "--permission-mode", os.environ.get("CLAUDE_BUILD_PERMISSIONS", "acceptEdits"),
               "--no-session-persistence", "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--forward-subagent-text"]
        env = _child_env(folder)
        status, results, stalled = _follow(self.runner.spawn(cmd, self.repo, env, given), folder, limits, self.clock,
                                           env.get("CLAUDE_BUILD_COMMANDS"))
        outcome = _stalled(folder, *stalled) if stalled else _result(status, results, folder)
        return outcome._replace(**stream_reads.measures(self.repo, folder))

    def _fixed_flags(self) -> tuple:
        if self._fixed is None:
            # --thinking-display is undocumented and claude -p fails on an unknown option: passed only while this
            # claude knows it (it then rejects the invalid value, naming the option; otherwise --version runs)
            probe = self.runner.run(["claude", "--thinking-display", "check", "--version"], self.repo, stdin="")
            known = "--thinking-display" in probe.out + probe.err
            self._fixed = (json.dumps(plugin_settings()), ["--thinking-display", "summarized"] if known else [])
        return self._fixed


def write_inputs(folder: str, inputs: list[str], reference: str | None) -> str:
    """Write folder/inputs.md from the input lines, and folder/context.md from reference; inputs.md's text."""
    context = os.path.join(os.path.abspath(folder), "context.md")
    pointer = [f"- Reference: `{context}` holds every decision and note, the whole context pack and every handoff, "
               "each under a numbered heading listed at its top; read a section only when the inputs above do not "
               "answer a question."] if reference is not None else []
    given = "\n## Inputs\n\n" + "\n".join([*inputs, *pointer]) + "\n"
    _write(os.path.join(folder, "inputs.md"), given)
    if reference is not None:
        _write(context, reference)
    return given


def _write(path: str, text: str) -> None:
    with open(path, "w") as f:
        f.write(text)


def _read(path: str) -> dict:
    try:
        value = load_json(path)
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _is_lsp(config: str, key: str, installs: list) -> bool:
    name, _, marketplace = key.partition("@")
    manifests = [_read(os.path.join(i.get("installPath", ""), ".claude-plugin", "plugin.json"))
                 for i in installs if isinstance(i, dict)]
    listing = _read(os.path.join(config, "plugins", "marketplaces", marketplace, ".claude-plugin", "marketplace.json"))
    entries = [p for p in listing.get("plugins", []) if isinstance(p, dict) and p.get("name") == name]
    return any("lspServers" in m for m in manifests + entries)


def plugin_settings() -> dict:
    """The builders' --settings: every installed plugin off but language servers and CLAUDE_BUILD_PLUGINS' own.

    phased-delivery is always off; when the plugin list or settings cannot be read, only it is, with a warning.
    """
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    listed = os.environ.get("CLAUDE_BUILD_PLUGINS", "").replace(",", " ").split()
    try:
        installed = dict(load_json(os.path.join(config, "plugins", "installed_plugins.json"))["plugins"])
        user = _read(os.path.join(config, "settings.json")).get("enabledPlugins") or {}
        kept = {k for k in installed if k in listed or _is_lsp(config, k, installed[k] or [])} - {OWN}
        plugins = {k: (user[k] if k in kept else False) for k in installed if k not in kept or k in user}
    except (ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"pd.effects.models: cannot read the plugin list or settings ({error}); only phased-delivery is off",
              file=sys.stderr)
        return {"enabledPlugins": {OWN: False}}
    return {"enabledPlugins": {**plugins, OWN: False}}


def _child_env(folder: str) -> dict:
    """claude's environment: each Bash-tool command logged to folder/commands/NN.log through shell-log.sh."""
    if "CLAUDE_CODE_SHELL_PREFIX" in os.environ:
        print("pd.effects.models: CLAUDE_CODE_SHELL_PREFIX is already set; it is kept, so no command logs are written",
              file=sys.stderr)
        return {k: v for k, v in os.environ.items() if k != "CLAUDE_BUILD_COMMANDS"}
    commands = os.path.join(os.path.abspath(folder), "commands")
    os.makedirs(commands, exist_ok=True)
    return {**os.environ, "CLAUDE_CODE_SHELL_PREFIX": SHELL_LOG, "CLAUDE_BUILD_COMMANDS": commands}


def _follow(proc: Proc, folder: str, limits: dict, clock: Clock, commands: str | None) -> tuple:
    """(exit status, result events, (stop reason, stall.md) or None) of the call, its stream written into the
    call files as it comes; commands is the command log folder, None when no logs are written."""
    tick = min(1, min(limits.values()) / 4)  # checks often enough for the short limits tests use
    for name in ("stalled", "stall.md"):
        _remove(os.path.join(folder, name))
    stream, watcher, why = _Stream(folder), _Watch(commands, limits, clock), None
    try:
        for line in proc.lines(tick):
            if line is not None:
                watcher.heard(stream.take(line) or {})
            why = watcher.check()
            if why:
                break
        stalled = (why, watcher.text(why)) if why else None  # before the stops below end the open commands
    finally:
        stream.close()
        if commands:
            _stop_commands(commands, clock)
        proc.stop_group()  # what the call left running
    return proc.wait(), stream.results, stalled


def _remove(path: str) -> None:
    if os.path.exists(path):
        os.remove(path)


def _stalled(folder: str, why: str, text: str) -> CallResult:
    """A stalled call's outcome: stalled, stall.md and an empty report.md written, its usage UNKNOWN."""
    _write(os.path.join(folder, "stalled"), "")
    _write(os.path.join(folder, "stall.md"), text)
    _write(os.path.join(folder, "report.md"), "")
    return CallResult(WATCHDOG[why].exit, *(UNKNOWN,) * 6, "", "")


def _result(status: int, results: list, folder: str) -> CallResult:
    """The call's outcome from its last result event, its report written; beyond_pack and test_runs UNKNOWN."""
    found = results[-1] if results else {}
    tokens, output = _tokens(found)
    cost, api_ms, text = found.get("total_cost_usd"), found.get("duration_api_ms"), found.get("result")
    report = text if isinstance(text, str) else ""
    _write(os.path.join(folder, "report.md"), report)
    return CallResult(_exit(status, results), tokens, round(cost, 2) if isinstance(cost, (int, float)) else UNKNOWN,
                      output, round(api_ms / 1000) if isinstance(api_ms, (int, float)) else UNKNOWN,
                      UNKNOWN, UNKNOWN, report,
                      _last(PROCESS.sub("", report)))


def _tokens(result: dict) -> tuple:
    """(all tokens, output tokens): modelUsage covers every model and is filled even when a budget stop leaves
    usage at zero; usage is the fallback."""
    models, usage = result.get("modelUsage"), result.get("usage")
    if isinstance(models, dict) and models:
        rows = [m for m in models.values() if isinstance(m, dict)]
        return sum(_total(m, MODEL_KEYS) for m in rows), sum(m.get("outputTokens") or 0 for m in rows)
    if isinstance(usage, dict):
        return _total(usage, USAGE_KEYS), usage.get("output_tokens") or 0
    return UNKNOWN, UNKNOWN


def _total(counts: dict, keys: tuple) -> int:
    return sum(counts.get(k) or 0 for k in keys)


def _exit(status: int, results: list) -> int:
    """8 at the budget cap; claude's status, or 1 for 0, with no result or an error one; else claude's status."""
    code = status if status >= 0 else 128 - status  # a signal's number, as a shell reports it
    result = results[-1] if results else None
    if result is None:
        return code or 1
    if result.get("subtype") == "error_max_budget_usd":
        return 8
    if result.get("is_error") or result.get("subtype") not in (None, "success"):
        return code or 1
    return code


def _last(text: str) -> str:
    lines = [x for x in text.splitlines() if x.strip()]
    return lines[-1].strip() if lines else ""


def _short(text, n: int = 300) -> str:
    flat = " ".join(str(text).split())
    return flat if len(flat) <= n else flat[:n] + "…"


def _blocks(event: dict) -> list:
    message = event.get("message")
    content = message.get("content") if isinstance(message, dict) else None
    return [b for b in content if isinstance(b, dict)] if isinstance(content, list) else []


def _tool_line(block: dict) -> str:
    args = block.get("input") or {}
    what = next((args[k] for k in ("command", "file_path", "pattern", "description", "prompt") if k in args), "")
    return f"{block.get('name')}: {_short(what, 160)}"


def progress(event: dict) -> list[str]:
    """The condensed progress.log lines for one stream event."""
    kind = event.get("type")
    if kind == "result":
        cost = event.get("total_cost_usd")
        return [f"result: {event.get('subtype')}" + (f", ${cost:.2f}" if isinstance(cost, (int, float)) else "")]
    lines = []
    for b in _blocks(event):
        if kind == "assistant" and b.get("type") == "thinking" and b.get("thinking"):
            lines.append(f"thinking: {_short(b['thinking'])}")
        elif kind == "assistant" and b.get("type") == "text" and b.get("text", "").strip():
            lines.append(f"says: {_short(b['text'])}")
        elif kind == "assistant" and b.get("type") == "tool_use":
            lines.append(_tool_line(b))
        elif kind == "user" and b.get("type") == "tool_result" and b.get("is_error"):
            lines.append(f"tool error: {_short(b.get('content'), 160)}")
    return lines


def live(event: dict, prefix: str) -> list[tuple]:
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
    calls = [(f"{prefix}-- {_tool_line(b)}", True) for b in _blocks(event) if b.get("type") == "tool_use"]
    # the session's own text has already arrived as deltas; a subagent's comes only in whole events
    said = [(prefix + str(b.get("thinking") or b.get("text") or ""), True) for b in _blocks(event)
            if prefix and b.get("type") in ("thinking", "text")]
    return said + calls


def _event(line: str) -> dict | None:
    """The stream event a line holds; None for any other line."""
    try:
        parsed = json.loads(line)
    except ValueError:
        return None
    return parsed if isinstance(parsed, dict) else None


class _Stream:
    """The call folder's stream files, each line written as it arrives."""

    def __init__(self, folder: str):
        self.files = {name: open(os.path.join(folder, name), "w", encoding="utf-8") for name in STREAM_FILES}
        self.agents = {}  # tool_use id -> description, for the prefix of a subagent's events
        self.midline = False  # live.log ends inside a line
        self.results = []

    def close(self) -> None:
        for f in self.files.values():
            f.close()

    def take(self, line: str) -> dict | None:
        event = _event(line)
        if event is None:
            self._put("stderr.txt", line)  # Runner.spawn merges claude's stderr into its output
            return None
        if event.get("type") != "stream_event" and (event.get("type"), event.get("subtype")) != (
                "system", "thinking_tokens"):
            self._put("stream.jsonl", line)
        parent = event.get("parent_tool_use_id")
        prefix = f"[{self.agents.get(parent, 'subagent')}] " if parent else ""
        for text, whole in live(event, prefix):
            piece = text
            if whole:
                piece = ("\n" if self.midline else "") + (text + "\n" if text else "")
            self._put("live.log", piece)
            if piece:
                self.midline = not piece.endswith("\n")
        self._put("progress.log", "".join(f"{prefix}{x}\n" for x in progress(event)))
        self.agents.update({b.get("id"): (b.get("input") or {}).get("description", "subagent")
                            for b in _blocks(event) if event.get("type") == "assistant" and b.get("type") == "tool_use"})
        if event.get("type") == "result":
            self.results.append(event)
        return event

    def _put(self, name: str, text: str) -> None:
        self.files[name].write(text)
        self.files[name].flush()  # for tail -f


class _Log(NamedTuple):  # a command log, commands/NN.log
    command: str  # as its start line holds it
    at: float     # epoch seconds of its last write
    ended: bool   # its end line is written
    tail: tuple   # its last 20 output lines


class _Watch:
    """The watchdog applied to one call: the state verdict judges, kept from the stream and the command logs."""

    def __init__(self, commands: str | None, limits: dict, clock: Clock):
        self.commands, self.limits, self.clock = commands, limits, clock
        self.began, self.started_at, self.now = clock.monotonic(), clock.now(), 0.0
        self.state = {"tasks": {}, "changes": [(0, current({}))], "heard": 0, "grown": 0, "covered": False,
                      "quiet": {}, "stops": [], "said": ""}
        self.calls = {}    # tool_use id -> command, of the Bash tool calls
        self.links = {}    # task_id -> its tool_use id
        self.logs = {}     # NN -> _Log
        self.opened = {}   # NN -> seconds of its last output, the logs whose command still runs
        self.killing = {}  # NN -> (process group, epoch second to KILL it if still live), hung commands stopped

    def heard(self, event: dict) -> None:
        """Take one stream line: its event, or {} for a line that holds none."""
        now = self.clock.monotonic() - self.began
        tasks, changes = watch(self.state["tasks"], event, now), self.state["changes"]
        said = [b["text"] for b in _blocks(event) if event.get("type") == "assistant"
                and not event.get("parent_tool_use_id") and b.get("type") == "text" and str(b.get("text", "")).strip()]
        started = event.get("type") == "system" and event.get("subtype") == "task_started"
        self.calls = {**self.calls, **{b.get("id"): _command(b) for b in _blocks(event) if event.get("type") == "assistant"
                                       and b.get("type") == "tool_use" and b.get("name") == "Bash"}}
        self.links = {**self.links, event.get("task_id"): event.get("tool_use_id")} if started else self.links
        self.state = {**self.state, "tasks": tasks, "heard": now, "said": str(said[-1]) if said else self.state["said"],
                      "changes": changes if current(tasks) == changes[-1][1] else [*changes, (now, current(tasks))]}

    def check(self) -> str | None:
        """The stop reason now, or None; the hung commands the call outlives are stopped alone."""
        self.now = self.clock.monotonic() - self.began
        if self.commands:
            self._follow_logs()
        why = verdict(self.state, self.now, self.limits)
        if why not in (None, "hung"):
            return why
        found, stops = hung(self.state, self.now, self.limits), self.state["stops"]
        room = 2 - len(stops)  # the third stop ends the call
        for number in found[:room]:
            self._stop(number)
        self.state = {**self.state, "stops": [*stops, *((self.now, _short(self.logs[n].command, 160),
                                                          self.state["quiet"][n]) for n in found[:room + 1])]}
        return why

    def text(self, why: str) -> str:
        """stall.md for the call stopped now for why."""
        logs = [(self._task_of(n), _short(self.logs[n].command, 160), os.path.join(self.commands, f"{n}.log"),
                 self.logs[n].command in self.calls.values(), self.logs[n].tail) for n in self.opened]
        return stall_text(why, self.state, self.now, self.limits, logs)

    def _task_of(self, number: str) -> str | None:
        return next((k for k in self.state["tasks"] if self.calls.get(self.links.get(k)) == self.logs[number].command),
                    None)

    def _follow_logs(self) -> None:
        mark, wall = _mark(self.commands), self.clock.now()
        self.logs = _read_logs(self.commands, self.logs)
        groups = {n: _group(self.commands, n) for n, x in self.logs.items() if not x.ended}
        # a log without its end line whose group is gone ended without one: never stopped, never counted
        self.opened = {n: self.logs[n].at - self.started_at for n, g in groups.items()
                       if g is None or _live_group(g, mark)}
        running = {self.logs[n].command for n in self.opened}
        covered = all(self.calls.get(self.links.get(k)) in running
                      for k, t in self.state["tasks"].items() if t.where == "background")
        grown = max([self.state["grown"], *(self.logs[n].at - self.started_at for n in groups)])
        self.state = {**self.state, "covered": covered, "grown": grown,
                      "quiet": {n: at for n, at in self.opened.items() if groups[n] is not None and n not in self.killing}}
        for g, at in self.killing.values():
            if wall >= at and _live_group(g, mark):
                _signal(g, signal.SIGKILL)
        self.killing = {n: (g, float("inf") if wall >= at else at) for n, (g, at) in self.killing.items()}

    def _stop(self, number: str) -> None:
        group = _group(self.commands, number)
        _write(os.path.join(self.commands, f"{number}.stop"),
               f"[build watchdog] stopped: no output for {self.limits['hung']:g} s (CLAUDE_BUILD_TASK_STALL)\n")
        _signal(group, signal.SIGTERM)
        self.killing = {**self.killing, number: (group, self.clock.now() + STOP_GRACE)}


def _command(block: dict) -> str:
    """A Bash tool call's command as a command log's start line holds it."""
    return str((block.get("input") or {}).get("command", "")).replace("\n", "\\n")[:500]


def _read_logs(commands: str, logs: dict) -> dict:
    """logs, NN -> _Log, with each log in commands that has not ended read again."""
    # shortcut: rereads each running log whole every tick; read on from an offset if logs grow large
    numbers = [name[:-4] for name in sorted(os.listdir(commands)) if name.endswith(".log")]
    read = {n: _read_log(os.path.join(commands, f"{n}.log")) for n in numbers if not (n in logs and logs[n].ended)}
    return {**logs, **{n: x for n, x in read.items() if x}}


def _read_log(path: str) -> _Log | None:
    """The command log at path; None while its start line is not written."""
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read().splitlines()
    if not lines:
        return None
    body = lines[1:]
    # a background child's output may follow the end line, so the first one ends the command
    cut = next((i for i, x in enumerate(body) if FOOTER.fullmatch(x)), None)
    output = [x for x in body[:cut] if x != "-- truncated at the cap"]
    return _Log(lines[0].removeprefix("-- start ").partition(" ")[2], os.path.getmtime(path), cut is not None,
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


def _live_group(group: int, mark: str) -> bool:
    """Whether a member of process group group carries mark, the call's CLAUDE_BUILD_COMMANDS, so it is the call's."""
    if os.path.exists("/proc/self/environ"):
        return any(_member(pid, group, mark) for pid in os.listdir("/proc") if pid.isdigit())
    listing = subprocess.run(["ps", "-AEww", "-o", "pgid=,command="], capture_output=True, text=True, check=True).stdout
    return any(x.split()[0] == str(group) and f" {mark} " in x + " " for x in listing.splitlines() if x.strip())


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


def _stop_commands(commands: str, clock: Clock) -> None:
    """TERM every live group a command of the call recorded, after leaving its NN.stop; KILL it after STOP_GRACE."""
    mark = _mark(commands)
    numbers = sorted(name[:-4] for name in os.listdir(commands) if name.endswith(".pid"))
    groups = [(n, g) for n in numbers if (g := _group(commands, n)) is not None and _live_group(g, mark)]
    for n, g in groups:
        _write(os.path.join(commands, f"{n}.stop"), "pd.effects.models: the call ended, so the command was stopped\n")
        _signal(g, signal.SIGTERM)
    deadline = clock.monotonic() + STOP_GRACE
    while any(_live_group(g, mark) for _, g in groups) and clock.monotonic() < deadline:
        clock.sleep(0.1)
    for _, g in groups:
        if _live_group(g, mark):
            _signal(g, signal.SIGKILL)
