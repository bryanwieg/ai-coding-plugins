"""Models: one headless claude -p or codex exec call, its stream followed into the call folder and stopped by the
watchdog."""

import json
import os
import re
import sys
import uuid
from functools import partial
from typing import NamedTuple

from pd.data.agents import AGENTS
from pd.data.files import json_object, save_json
from pd.effects import codex, stream_reads
from pd.effects.commands import Watch, blocks, short, stop_commands, write
from pd.effects.system import ENTRYPOINT, Clock, Proc, Runner
from pd.rules.watchdog import WATCHDOG

UNKNOWN = "unknown"
OWN = "phased-delivery@ai-coding-plugins"
SHELL_LOG = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
                         "scripts", "shell-log.sh")
STREAM_FILES = ("stream.jsonl", "stderr.txt", "live.log", "progress.log")
MODEL_KEYS = ("inputTokens", "outputTokens", "cacheReadInputTokens", "cacheCreationInputTokens")
USAGE_KEYS = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
BUILD_TOOLS = ("Bash", "Read", "Edit", "Write")
SESSION_TOTALS = ("tokens", "output_tokens", "cache_read", "cache_write", "cost", "model_seconds")
LONG_CACHE_AGENTS = ("plan", "outline", "architecture", "outline-review")
UUID_FORM = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE)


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
    structured: object = None  # the result event's structured_output, from a call given a --json-schema
    cache_read: int | str = UNKNOWN
    session_id: str | None = None  # the claude session of a call given pair's session key
    cache_write: int | str = UNKNOWN  # cache creation tokens of every model
    cache: str | None = None  # the prompt cache lifetime the call ran with
    denied: tuple[str, ...] = ()  # the denied paths a codex call's commands named or printed


class _Step(NamedTuple):
    """A call's session flags and budget, and for a session step what its session.json records."""
    mode: str | None  # None for a call with no session
    id: str | None  # None for a fork until its stream names the new session
    parent: str | None
    steps: int
    before: dict  # the previous step's cumulative totals, each a number or absent
    flags: list
    budget: str


class Models:
    """Runs claude -p through runner in the repository repo, timed by clock; say tells the user of a warning."""

    def __init__(self, runner: Runner, clock: Clock, repo: str):
        self.runner = runner
        self.clock = clock
        self.repo = repo
        self.say = partial(print, file=sys.stderr)  # as usage.wait_under_limit's say; a service may replace it
        self._fixed = None  # (settings, thinking-display flags), read on the first call
        self.config = None  # the run's own claude config folder, CLAUDE_CONFIG_DIR of every call when set

    def call(self, agent: str, inputs: list[str], reference: str | None, pair: dict, folder: str,
             limits: dict) -> CallResult:
        """Run one call of agent, a key of AGENTS, with its guide and shared-guidance files as the system prompt and the
        input lines, at pair's model, effort and cap_usd;
        pair's json_schema, when given, is the output's --json-schema and its tools the call's tools; pair's deny_reads,
        when given, are absolute folder paths, glob characters allowed, that the call may not read; its deny_files,
        when given, absolute file paths, glob characters allowed, that the call may not read.
        pair's session, when given, is {"mode": "new"} or {"mode": "resume"|"fork", "after": an earlier call folder}.
        pair's tool "codex" runs codex exec instead, at pair's prices (price_in, price_cached_in, price_out) and
        with no dollar cap, the denied paths said in its prompt and those it reached in its result; a resumed or
        forked codex call's usage is its own, less the continued step's totals.

        folder exists and receives today's call files; reference, when given, is kept there as context.md.
        limits maps each watchdog state and "hung" to its seconds without progress (pd.rules.watchdog).
        """
        given = write_inputs(folder, inputs, reference)
        step = _step(pair.get("session"), pair["cap_usd"])
        if step is None:
            self.say(f"pd.effects.models: {pair['session'].get('after')}/session.json is missing, malformed or holds "
                     "no session id in UUID form; the call is refused")
            return CallResult(1, *(UNKNOWN,) * 6, "")
        directions = _system_text(agent)
        system = os.path.abspath(os.path.join(folder, "system.md"))
        write(system, directions)
        write(os.path.join(folder, "prompt.md"), directions + given)  # the whole call, for reading
        if pair.get("tool") == "codex":
            return self._codex(pair, folder, limits)
        settings, think = self._fixed_flags()
        schema = ["--json-schema", json.dumps(pair["json_schema"])] if "json_schema" in pair else []
        cmd = ["claude", "-p", "--model", pair["model"], "--effort", pair["effort"],
               "--max-budget-usd", step.budget, "--settings",
               _settings_json(settings, pair.get("deny_reads", ()), pair.get("deny_files", ())),
               *schema,
               "--tools", ",".join(pair.get("tools", BUILD_TOOLS)), "--strict-mcp-config", "--disable-slash-commands",
               *think,
               "--append-system-prompt-file", system, "--exclude-dynamic-system-prompt-sections",
               "--permission-mode", os.environ.get("CLAUDE_BUILD_PERMISSIONS") or "acceptEdits",
               *step.flags, "--output-format", "stream-json", "--verbose",
               "--include-partial-messages", "--forward-subagent-text"]
        env = {"CLAUDE_CODE_PROMPT_CACHE_TTL": "1h" if agent in LONG_CACHE_AGENTS else "5m",
               **_child_env(folder, self.say, self.config)}
        watcher = Watch(env.get("CLAUDE_BUILD_COMMANDS"), limits, self.clock, self.runner, _heartbeat(self.say))
        (status, results), stalled = _follow(self.runner.spawn(cmd, self.repo, env, given), folder, watcher, step)
        outcome = _stalled(folder, *stalled) if stalled else _result(status, results, folder)
        if step.mode:
            outcome, record = _own(step, outcome, results[-1] if results and not stalled else {})
            save_json(os.path.join(folder, "session.json"), record)
        cache = env["CLAUDE_CODE_PROMPT_CACHE_TTL"]
        return outcome._replace(cache=cache, **stream_reads.measures(self.repo, folder))

    def _codex(self, pair: dict, folder: str, limits: dict) -> CallResult:
        """call's codex exec run of pair, its prompt read from folder/prompt.md; a refusal exits codex.REFUSED."""
        step = _step(pair.get("session"), pair["cap_usd"])  # call has refused a session step it cannot read
        mode = codex.sandbox()
        if mode not in codex.SANDBOXES:
            self.say(f"pd.effects.models: CODEX_BUILD_SANDBOX must be one of {', '.join(codex.SANDBOXES)}, not "
                     f"{mode!r}; the call is refused")
            return CallResult(2, *(UNKNOWN,) * 6, "")
        with open(os.path.join(folder, "prompt.md"), encoding="utf-8") as f:
            prompt = f.read() + codex.denied_note(pair)
        try:
            spawned = self.runner.spawn(codex.command(pair, step, mode, self.repo, folder), self.repo,
                                        codex.child_env(), prompt)
        except FileNotFoundError as error:
            codex.refuse(folder, "not-installed", str(error))
            return CallResult(codex.REFUSED, *(UNKNOWN,) * 6, "")
        proc = codex.CodexProc(spawned, folder, pair, self.repo, codex.earlier_usage(step))
        watcher = Watch(None, limits, self.clock, self.runner, _heartbeat(self.say), pair["tool"])
        (status, results), stalled = _follow(proc, folder, watcher)
        outcome = _stalled(folder, *stalled) if stalled else _result(status, results, folder)
        refusal = None if stalled else proc.refusal()
        if refusal:
            codex.refuse(folder, *refusal)
            outcome = outcome._replace(exit=codex.REFUSED)
        if step.mode:
            save_json(os.path.join(folder, "session.json"), codex.session_record(step, outcome, proc))
            outcome = outcome._replace(session_id=proc.thread)
        return outcome._replace(denied=proc.denied, **stream_reads.measures(self.repo, folder))

    def _fixed_flags(self) -> tuple:
        if self._fixed is None:
            # --thinking-display is undocumented and claude -p fails on an unknown option: passed only while this
            # claude knows it (it then rejects the invalid value, naming the option; otherwise --version runs)
            probe = self.runner.run(["claude", "--thinking-display", "check", "--version"], self.repo, stdin="")
            known = "--thinking-display" in probe.out + probe.err
            self._fixed = (plugin_settings(self.say), ["--thinking-display", "summarized"] if known else [])
        return self._fixed


def write_inputs(folder: str, inputs: list[str], reference: str | None) -> str:
    """Write folder/inputs.md from the input lines, and folder/context.md from reference; inputs.md's text."""
    context = os.path.join(os.path.abspath(folder), "context.md")
    pointer = [(f"- Reference: `{context}` holds every decision and note, the whole context pack and every handoff, "
                "each under a numbered heading listed at its top; read a section only when the inputs above do not "
                "answer a question.")] if reference is not None else []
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


def _system_text(agent: str) -> str:
    """The text of agent's guide, then of each of its shared-guidance files in order."""
    guide, shared = AGENTS[agent]
    texts = []
    for path in (guide, *shared):
        with open(path) as f:
            texts.append(f.read())
    return "".join(texts)


def _settings_json(settings: dict, deny_reads, deny_files) -> str:
    """settings as --settings JSON, with a Read deny rule for each folder of deny_reads, then one for each path of
    deny_files."""
    if not (deny_reads or deny_files):
        return json.dumps(settings)
    denied = [f"Read(//{folder.lstrip('/')}/**)" for folder in deny_reads]
    denied += [f"Read(//{path.lstrip('/')})" for path in deny_files]
    return json.dumps({**settings, "permissions": {"deny": denied}})


def plugin_settings(say) -> dict:
    """The builders' --settings: every installed plugin off but CLAUDE_BUILD_PLUGINS' own.

    phased-delivery is always off; when the plugin list or settings cannot be read, only it is, with a warning.
    """
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    listed = os.environ.get("CLAUDE_BUILD_PLUGINS", "").replace(",", " ").split()
    try:
        installed = dict(_load(os.path.join(config, "plugins", "installed_plugins.json"))["plugins"])
        user = _read(os.path.join(config, "settings.json")).get("enabledPlugins") or {}
        kept = {k for k in installed if k in listed} - {OWN}
        plugins = {k: (user[k] if k in kept else False) for k in installed if k not in kept or k in user}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        say(f"pd.effects.models: cannot read the plugin list or settings ({error}); only phased-delivery is off")
        return {"enabledPlugins": {OWN: False}}
    return {"enabledPlugins": {**plugins, OWN: False}}


def _child_env(folder: str, say, config: str | None) -> dict:
    """claude's environment: each Bash-tool command logged to folder/commands/NN.log through shell-log.sh; the
    plugin's entrypoint label always; CLAUDE_CONFIG_DIR at config when it is set. The prompt cache lifetime is
    the caller's: a call's turns come seconds apart, and the 1-hour cache bills an API key's writes at 2x the
    input rate against 1.25x."""
    own = {"CLAUDE_CONFIG_DIR": config} if config else {}
    base = {**os.environ, **ENTRYPOINT, **own, "PYTHONDONTWRITEBYTECODE": "1"}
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


def _follow(proc: Proc, folder: str, watcher: Watch, step: _Step | None = None) -> tuple:
    """((exit status, result events), (stop reason, stall.md) or None) of the call, its stream written into the
    call files as it comes and judged by watcher."""
    for name in ("stalled", "stall.md"):
        _remove(os.path.join(folder, name))
    stream, why = _Stream(folder, step), None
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
    return CallResult(WATCHDOG[why].exit, *(UNKNOWN,) * 6, "")


def _result(status: int, results: list, folder: str) -> CallResult:
    """The call's outcome from its last result event, its report written; beyond_pack and test_runs UNKNOWN."""
    found = results[-1] if results else {}
    tokens, output = _tokens(found)
    cost, api_ms, text = found.get("total_cost_usd"), found.get("duration_api_ms"), found.get("result")
    report = text if isinstance(text, str) else ""
    write(os.path.join(folder, "report.md"), report)
    return CallResult(_exit(status, results), tokens, round(cost, 2) if isinstance(cost, (int, float)) else UNKNOWN,
                      output, round(api_ms / 1000) if isinstance(api_ms, (int, float)) else UNKNOWN,
                      UNKNOWN, UNKNOWN, report, found.get("structured_output"), _cache_read(found),
                      cache_write=_cache_write(found))


def _step(session: dict | None, cap: float) -> _Step | None:
    """The call's session step from pair's session key; None when a resume or fork's after folder holds no
    session.json with an id in UUID form. An unusable steps or total counts as unknown (decision D10)."""
    if not session:
        return _Step(None, None, None, 0, {}, ["--no-session-persistence"], str(cap))
    if session["mode"] == "new":
        new = str(uuid.uuid4())
        return _Step("new", new, None, 1, dict.fromkeys(SESSION_TOTALS, 0), ["--session-id", new], str(cap))
    after = _read(os.path.join(session["after"], "session.json"))
    parent = after.get("id")
    if not (isinstance(parent, str) and UUID_FORM.fullmatch(parent)):
        return None
    totals = after.get("totals") if isinstance(after.get("totals"), dict) else {}
    before = {k: totals[k] for k in SESSION_TOTALS if codex.number(totals.get(k))}
    done = after.get("steps")
    steps = (done if isinstance(done, int) and not isinstance(done, bool) and done > 0 else 1) + 1
    budget = before["cost"] + cap if "cost" in before else cap * steps
    fork = session["mode"] == "fork"
    return _Step(session["mode"], None if fork else parent, parent, steps, before,
                 ["--resume", parent, *(["--fork-session"] if fork else [])], str(round(budget, 6)))


def _own(step: _Step, outcome: CallResult, found: dict) -> tuple:
    """(the step's own outcome and session id, its session.json record): the result event found's cumulative
    totals less the previous step's, a total unknown on either side unknown (decision D3)."""
    cost = found.get("total_cost_usd")
    totals = {"tokens": outcome.tokens, "output_tokens": outcome.output_tokens, "cache_read": outcome.cache_read,
              "cache_write": outcome.cache_write, "cost": cost if codex.number(cost) else UNKNOWN,
              "model_seconds": outcome.model_seconds}
    reported = found.get("session_id")
    sid = reported if step.mode == "fork" and isinstance(reported, str) else step.id
    own = {k: _less(totals[k], step.before.get(k)) for k in SESSION_TOTALS if k != "cost"}
    spent = _less(totals["cost"], step.before.get("cost"))
    record = {"id": sid, "mode": step.mode, "from": step.parent, "steps": step.steps, "totals": totals}
    return outcome._replace(**own, cost=round(spent, 2) if codex.number(spent) else UNKNOWN, session_id=sid), record


def _less(total, before):
    return total - before if codex.number(total) and codex.number(before) else UNKNOWN


def _tokens(result: dict) -> tuple:
    """(all tokens, output tokens): modelUsage covers every model and is filled even when a budget stop leaves
    usage at zero; usage is the fallback."""
    return _counted(result, MODEL_KEYS, USAGE_KEYS), _counted(result, ("outputTokens",), ("output_tokens",))


def _cache_read(result: dict) -> int | str:
    """The cache read tokens of every model, counted as _tokens counts."""
    return _counted(result, ("cacheReadInputTokens",), ("cache_read_input_tokens",))


def _cache_write(result: dict) -> int | str:
    """The cache creation tokens of every model, counted as _tokens counts."""
    return _counted(result, ("cacheCreationInputTokens",), ("cache_creation_input_tokens",))


def _counted(result: dict, model_keys: tuple, usage_keys: tuple) -> int | str:
    """The keys summed over the modelUsage rows, else usage's usage_keys, else UNKNOWN."""
    models, usage = result.get("modelUsage"), result.get("usage")
    if isinstance(models, dict) and models:
        return sum(_total(m, model_keys) for m in models.values() if isinstance(m, dict))
    if isinstance(usage, dict):
        return _total(usage, usage_keys)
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


def _tool_line(block: dict) -> str:
    args = block.get("input") or {}
    what = next((args[k] for k in ("command", "file_path", "pattern", "description", "prompt") if k in args), "")
    return f"{block.get('name')}: {short(what, 160)}"


def progress(event: dict, step: _Step | None = None) -> list[str]:
    """The condensed progress.log lines for one stream event."""
    kind = event.get("type")
    if kind == "result":
        cost = event.get("total_cost_usd")
        if step and step.mode in codex.CONTINUES and codex.number(cost):
            own = _less(cost, step.before.get("cost"))
            amount = f"${own:.2f} (session ${cost:.2f})" if codex.number(own) else f"session ${cost:.2f}"
            return [f"result: {event.get('subtype')}, {amount}"]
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

    def __init__(self, folder: str, step: _Step | None = None):
        # held open for the call and shut by close()
        self.files = {name: open(os.path.join(folder, name), "w", encoding="utf-8")  # noqa: SIM115
                      for name in STREAM_FILES}
        self.agents = {}  # tool_use id -> description, for the prefix of a subagent's events
        self.midline = False  # live.log ends inside a line
        self.results = []
        self.step = step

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
        self._put("progress.log", "".join(f"{prefix}{x}\n" for x in progress(event, self.step)))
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
