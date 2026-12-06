"""Models: one headless claude -p call, its stream followed into the call folder and stopped by the watchdog."""

import json
import os
import re
import sys
from functools import partial
from typing import NamedTuple

from pd.data.files import json_object
from pd.effects import stream_reads
from pd.effects.commands import Watch, blocks, short, stop_commands, write
from pd.effects.system import Clock, Proc, Runner
from pd.rules.watchdog import WATCHDOG

UNKNOWN = "unknown"
OWN = "phased-delivery@ai-coding-plugins"
SHELL_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                         "scripts", "shell-log.sh")
STREAM_FILES = ("stream.jsonl", "stderr.txt", "live.log", "progress.log")
MODEL_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
BUILD_TOOLS = ("Bash", "Read", "Edit", "Write", "LSP")
PROCESS = re.compile(r"^Process: (.*)$", re.MULTILINE)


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
    structured: object = None  # the result event's structured_output, from a call given a --json-schema
    cache_read: int | str = UNKNOWN


class Models:
    """Runs claude -p through runner in the repository repo, timed by clock; say tells the user of a warning."""

    def __init__(self, runner: Runner, clock: Clock, repo: str):
        self.runner = runner
        self.clock = clock
        self.repo = repo
        self.say = partial(print, file=sys.stderr)  # as usage.wait_under_limit's say; a service may replace it
        self._fixed = None  # (settings JSON, thinking-display flags), read on the first call

    def call(self, guide: str, inputs: list[str], reference: str | None, pair: dict, folder: str,
             limits: dict) -> CallResult:
        """Run one call with the directions file guide and the input lines, at pair's model, effort and cap_usd;
        pair's json_schema, when given, is the output's --json-schema and its tools the call's tools.

        folder exists and receives today's call files; reference, when given, is kept there as context.md.
        limits maps each watchdog state and "hung" to its seconds without progress (pd.rules.watchdog).
        """
        given = write_inputs(folder, inputs, reference)
        with open(guide) as g:
            write(os.path.join(folder, "prompt.md"), g.read() + given)  # the whole call, for reading
        settings, think = self._fixed_flags()
        schema = ["--json-schema", json.dumps(pair["json_schema"])] if "json_schema" in pair else []
        cmd = ["claude", "-p", "--model", pair["model"], "--effort", pair["effort"],
               "--max-budget-usd", str(pair["cap_usd"]), "--settings", settings, *schema,
               "--tools", ",".join(pair.get("tools", BUILD_TOOLS)), "--strict-mcp-config", "--disable-slash-commands",
               *think,
               "--append-system-prompt-file", os.path.abspath(guide), "--exclude-dynamic-system-prompt-sections",
               "--permission-mode", os.environ.get("CLAUDE_BUILD_PERMISSIONS") or "acceptEdits",
               "--no-session-persistence", "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--forward-subagent-text"]
        env = _child_env(folder, self.say)
        watcher = Watch(env.get("CLAUDE_BUILD_COMMANDS"), limits, self.clock, self.runner, _heartbeat(self.say))
        (status, results), stalled = _follow(self.runner.spawn(cmd, self.repo, env, given), folder, watcher)
        outcome = _stalled(folder, *stalled) if stalled else _result(status, results, folder)
        return outcome._replace(**stream_reads.measures(self.repo, folder))

    def _fixed_flags(self) -> tuple:
        if self._fixed is None:
            # --thinking-display is undocumented and claude -p fails on an unknown option: passed only while this
            # claude knows it (it then rejects the invalid value, naming the option; otherwise --version runs)
            probe = self.runner.run(["claude", "--thinking-display", "check", "--version"], self.repo, stdin="")
            known = "--thinking-display" in probe.out + probe.err
            self._fixed = (json.dumps(plugin_settings(self.say)), ["--thinking-display", "summarized"] if known else [])
        return self._fixed


def write_inputs(folder: str, inputs: list[str], reference: str | None) -> str:
    """Write folder/inputs.md from the input lines, and folder/context.md from reference; inputs.md's text."""
    context = os.path.join(os.path.abspath(folder), "context.md")
    pointer = [f"- Reference: `{context}` holds every decision and note, the whole context pack and every handoff, "
               "each under a numbered heading listed at its top; read a section only when the inputs above do not "
               "answer a question."] if reference is not None else []
    given = "\n## Inputs\n\n" + "\n".join([*inputs, *pointer]) + "\n"
    write(os.path.join(folder, "inputs.md"), given)
    if reference is not None:
        write(context, reference)
    return given


def _load(path: str):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _read(path: str) -> dict:
    try:
        value = _load(path)
    except (OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _is_lsp(config: str, key: str, installs: list) -> bool:
    name, _, marketplace = key.partition("@")
    manifests = [_read(os.path.join(i.get("installPath", ""), ".claude-plugin", "plugin.json"))
                 for i in installs if isinstance(i, dict)]
    listing = _read(os.path.join(config, "plugins", "marketplaces", marketplace, ".claude-plugin", "marketplace.json"))
    entries = [p for p in listing.get("plugins", []) if isinstance(p, dict) and p.get("name") == name]
    return any("lspServers" in m for m in manifests + entries)


def plugin_settings(say) -> dict:
    """The builders' --settings: every installed plugin off but language servers and CLAUDE_BUILD_PLUGINS' own.

    phased-delivery is always off; when the plugin list or settings cannot be read, only it is, with a warning.
    """
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    listed = os.environ.get("CLAUDE_BUILD_PLUGINS", "").replace(",", " ").split()
    try:
        installed = dict(_load(os.path.join(config, "plugins", "installed_plugins.json"))["plugins"])
        user = _read(os.path.join(config, "settings.json")).get("enabledPlugins") or {}
        kept = {k for k in installed if k in listed or _is_lsp(config, k, installed[k] or [])} - {OWN}
        plugins = {k: (user[k] if k in kept else False) for k in installed if k not in kept or k in user}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        say(f"pd.effects.models: cannot read the plugin list or settings ({error}); only phased-delivery is off")
        return {"enabledPlugins": {OWN: False}}
    return {"enabledPlugins": {**plugins, OWN: False}}


def _child_env(folder: str, say) -> dict:
    """claude's environment: each Bash-tool command logged to folder/commands/NN.log through shell-log.sh, and the
    5-minute prompt cache unless the environment names a TTL: a call's turns come seconds apart, and the 1-hour
    cache a subscription defaults to bills its writes at 2x the input rate against 1.25x."""
    base = {"CLAUDE_CODE_PROMPT_CACHE_TTL": "5m", **os.environ}
    if "CLAUDE_CODE_SHELL_PREFIX" in os.environ:
        say("pd.effects.models: CLAUDE_CODE_SHELL_PREFIX is already set; it is kept, so no command logs are written")
        return {k: v for k, v in base.items() if k != "CLAUDE_BUILD_COMMANDS"}
    commands = os.path.join(os.path.abspath(folder), "commands")
    os.makedirs(commands, exist_ok=True)
    return {**base, "CLAUDE_CODE_SHELL_PREFIX": SHELL_LOG, "CLAUDE_BUILD_COMMANDS": commands}


def _heartbeat(say) -> int:
    """CLAUDE_BUILD_HEARTBEAT: the seconds between progress.log's waiting lines."""
    value = os.environ.get("CLAUDE_BUILD_HEARTBEAT", "30")
    if value.isascii() and value.isdigit() and int(value) > 0:
        return int(value)
    say(f"pd.effects.models: CLAUDE_BUILD_HEARTBEAT must be whole seconds above 0, not {value!r}; using 30")
    return 30


def _follow(proc: Proc, folder: str, watcher: Watch) -> tuple:
    """((exit status, result events), (stop reason, stall.md) or None) of the call, its stream written into the
    call files as it comes and judged by watcher."""
    for name in ("stalled", "stall.md"):
        _remove(os.path.join(folder, name))
    stream, why = _Stream(folder), None
    try:
        for line in proc.lines(watcher.tick):
            event = stream.take(line) if line is not None else None
            if event is not None:  # a stderr line is no progress, as in claude-stream.py
                watcher.heard(event)
            why = watcher.check()
            stream.note(*watcher.drain())
            if why:
                break
        if not why:  # as claude-stream.py follows on the stream's last line, after a check's once-a-tick follow
            watcher.last_follow()
            stream.note(*watcher.drain())
        stalled = (why, watcher.text(why)) if why else None  # before the stops below end the open commands
    finally:
        stream.close()
        if watcher.commands:
            stop_commands(watcher.commands, watcher.clock, watcher.runner)
        proc.stop_group()  # what the call left running
    return (proc.wait(), stream.results), stalled


def _remove(path: str) -> None:
    if os.path.exists(path):
        os.remove(path)


def _stalled(folder: str, why: str, text: str) -> CallResult:
    """A stalled call's outcome: stalled, stall.md and an empty report.md written, its usage UNKNOWN."""
    write(os.path.join(folder, "stalled"), "")
    write(os.path.join(folder, "stall.md"), text)
    write(os.path.join(folder, "report.md"), "")
    return CallResult(WATCHDOG[why].exit, *(UNKNOWN,) * 6, "", "")


def _result(status: int, results: list, folder: str) -> CallResult:
    """The call's outcome from its last result event, its report written; beyond_pack and test_runs UNKNOWN."""
    found = results[-1] if results else {}
    tokens, output = _tokens(found)
    cost, api_ms, text = found.get("total_cost_usd"), found.get("duration_api_ms"), found.get("result")
    report = text if isinstance(text, str) else ""
    write(os.path.join(folder, "report.md"), report)
    return CallResult(_exit(status, results), tokens, round(cost, 2) if isinstance(cost, (int, float)) else UNKNOWN,
                      output, round(api_ms / 1000) if isinstance(api_ms, (int, float)) else UNKNOWN,
                      UNKNOWN, UNKNOWN, report,
                      _last(PROCESS.sub("", report)), found.get("structured_output"), _cache_read(found))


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


def _cache_read(result: dict) -> int | str:
    """The cache read tokens of every model, from modelUsage as _tokens counts them, usage the fallback."""
    models, usage = result.get("modelUsage"), result.get("usage")
    if isinstance(models, dict) and models:
        return sum(m.get("cacheReadInputTokens") or 0 for m in models.values() if isinstance(m, dict))
    if isinstance(usage, dict):
        return usage.get("cache_read_input_tokens") or 0
    return UNKNOWN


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


def _tool_line(block: dict) -> str:
    args = block.get("input") or {}
    what = next((args[k] for k in ("command", "file_path", "pattern", "description", "prompt") if k in args), "")
    return f"{block.get('name')}: {short(what, 160)}"


def progress(event: dict) -> list[str]:
    """The condensed progress.log lines for one stream event."""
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
            lines.append(_tool_line(b))
        elif kind == "user" and b.get("type") == "tool_result" and b.get("is_error"):
            lines.append(f"tool error: {short(b.get('content'), 160)}")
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
    calls = [(f"{prefix}-- {_tool_line(b)}", True) for b in blocks(event) if b.get("type") == "tool_use"]
    # the session's own text has already arrived as deltas; a subagent's comes only in whole events
    said = [(prefix + str(b.get("thinking") or b.get("text") or ""), True) for b in blocks(event)
            if prefix and b.get("type") in ("thinking", "text")]
    return said + calls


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
        event = json_object(line)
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
                            for b in blocks(event) if event.get("type") == "assistant" and b.get("type") == "tool_use"})
        if event.get("type") == "result":
            self.results.append(event)
        return event

    def note(self, lines: list[str], shown: list[str]) -> None:
        """The watcher's progress.log lines and its command output for live.log, each a whole line."""
        if shown:
            self._put("live.log", ("\n" if self.midline else "") + "".join(shown))
            self.midline = False
        self._put("progress.log", "".join(lines))

    def _put(self, name: str, text: str) -> None:
        self.files[name].write(text)
        self.files[name].flush()  # for tail -f
