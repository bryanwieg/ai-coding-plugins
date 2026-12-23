"""Codex: one codex exec call's command, its events translated into claude -p's stream form as they come, its
usage, cost and session record, and its refusal kept as unavailable.json.

The translation reads only the event shapes codex-cli 0.179.0 was seen to print under --json --ignore-user-config:
thread.started, turn.completed's usage, item.started and item.completed of agent_message, reasoning,
command_execution and file_change items, and the error and turn.failed events' text.

turn.completed's usage is the thread's running total: three turns of one thread printed input 13243, 26564, 39955
and output 19, 42, 68, and a fork's first turn went on from its parent's totals. A call that resumes or forks
therefore takes the totals of the step it continues off what Codex reports."""

import glob
import json
import os
import re
import shlex
from fnmatch import fnmatchcase
from itertools import chain

from pd.data.files import json_object, save_json
from pd.data.strict import strict_schema, without_added_nulls
from pd.effects import stream_reads
from pd.effects.shell import Command, parse_commands, word_paths
from pd.effects.system import Proc

UNKNOWN = "unknown"  # as pd.effects.models holds it; that module imports this one
SANDBOXES = ("workspace-write", "danger-full-access")
REFUSED = 9  # the exit of a call Codex refused; no other call exit is 9
SANDBOX_FAILS = "bwrap: No permissions to create a new namespace"
MODEL_REFUSED = "model is not supported"  # in Codex's error for a model the account does not offer
TURN_USAGE = ("input_tokens", "cached_input_tokens", "output_tokens")
CONTINUES = ("resume", "fork")  # the session modes whose thread holds earlier steps' usage
SHELLS = ("sh", "bash", "dash", "ksh", "zsh")
HIDDEN_ENV = ("CLAUDE_CODE_SHELL_PREFIX", "CLAUDE_BUILD_COMMANDS")


def sandbox() -> str:
    """CODEX_BUILD_SANDBOX, workspace-write when unset; the caller refuses a value outside SANDBOXES."""
    return os.environ.get("CODEX_BUILD_SANDBOX") or "workspace-write"


def child_env() -> dict:
    """codex's environment: the process's, without the claude command-log wrapper."""
    return {**{k: v for k, v in os.environ.items() if k not in HIDDEN_ENV}, "PYTHONDONTWRITEBYTECODE": "1"}


def command(pair: dict, step, mode: str, repo: str, folder: str) -> list[str]:
    """The codex exec command of pair in repo, the prompt read from stdin; step is the call's session step and mode
    its sandbox, read-only in place of workspace-write when pair's tools hold neither Edit nor Write. A json_schema is
    written in its strict form to folder/schema.json for --output-schema. A new thread gets no subagent tools, and
    its resumed and forked steps keep that; codex refuses the option for them."""
    trust = ["--dangerously-bypass-hook-trust"] if mode == "danger-full-access" else []
    schema = []
    if "json_schema" in pair:
        schema = ["--output-schema", os.path.abspath(os.path.join(folder, "schema.json"))]
        save_json(schema[1], strict_schema(pair["json_schema"]))
    # exec options go before resume and fork, which take few of their own
    session = [step.mode, step.parent] if step.mode in ("resume", "fork") else []
    reads_only = mode == "workspace-write" and "tools" in pair and not {"Edit", "Write"} & set(pair["tools"])
    return ["codex", "exec", "--json", "--ignore-user-config", "--sandbox", "read-only" if reads_only else mode,
            "--cd", repo, *trust,
            "-m", pair["model"], "-c", f"model_reasoning_effort={pair['effort']}", *schema,
            *([] if step.mode else ["--ephemeral"]), *([] if session else ["--no-subagents"]), *session, "-"]


def denied_note(pair: dict) -> str:
    """What the prompt says of the paths a call of pair may not read; empty when there are none."""
    folders, files = barred(pair)
    if not folders:
        return ""
    paths = [*(f"- {x} and everything under it" for x in folders), *(f"- {x}" for x in files)]
    rule = ("You may not read these paths, `*` standing for any name. A command that names one, or prints a line that "
            "begins with one, as a search of a folder above it does, rejects this call:")
    return "\n".join(["", rule, *paths, ""])


def barred(pair: dict) -> tuple[list[str], list[str]]:
    """(folder globs, file globs) a call of pair may not read, Codex's session logs among the folders; both empty for
    a pair that denies nothing."""
    folders, files = pair.get("deny_reads") or (), pair.get("deny_files") or ()
    if not (folders or files):
        return [], []
    home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    logs = [os.path.join(glob.escape(form(home)), "sessions") for form in (os.path.abspath, os.path.realpath)]
    return [*folders, *dict.fromkeys(logs)], [*files]


def denied_by(path: str, denied: tuple) -> str | None:
    """The first glob of denied, (folder globs, file globs), that the absolute path matches, a folder glob also
    matching everything under it; else None."""
    folders, files = denied
    parts = path.split("/")
    of_depth = (x for x in files if x.count("/") == len(parts) - 1)
    return next((x for x in (*folders, *of_depth) if _fits(parts, x.split("/"))), None)


def _fits(parts: list[str], wanted: list[str]) -> bool:
    """Whether the path of parts is the glob of wanted or under it; matched by part, so no `*` crosses a `/`."""
    return len(parts) >= len(wanted) and all(map(fnmatchcase, parts, wanted))


def _expanded(text: str) -> str:
    """text with variables and `~` expanded, as a shell or a script may."""
    home = r"(?<![^\s'\"=<>;&|(])~[\w.-]*"
    return re.sub(home, lambda m: os.path.expanduser(m[0]), os.path.expandvars(text))


def _named(command: Command, place: str) -> list[str]:
    """The paths, from place, of command's words and redirections."""
    words = (*command.words, *command.reads, *command.writes)
    expanded = (w._replace(text=_expanded(w.text), glob=w.glob and _expanded(w.glob)) for w in words)
    return [*chain.from_iterable(word_paths(w, place) for w in expanded)]


def _printed(line: str, place: str, barred: tuple) -> list[str]:
    """The barred path line begins with, from place, else none: the line up to its first blank, `:` or `-<line
    number>-`, where a search ends the path, or all of it. A path that exists is taken first, then the shortest."""
    cuts = [re.split(end, line, maxsplit=1)[0] for end in (r"\s", ":", r"-\d+-")]
    paths = [os.path.normpath(os.path.join(place, x)) for x in (*cuts, line)]
    hits = [p for p in paths if denied_by(p, barred)]
    return sorted(hits, key=lambda p: (not os.path.lexists(p), len(p)))[:1]


def _reached(item: dict, repo: str, barred: tuple) -> list[str]:
    """The barred paths, absolute, that a command item names or that a line of its output begins with;
    from a folder it moves to, only those that exist, as any word or line would make a path there."""
    # shortcut: a folder given to codex as the command's working folder, which its events do not show, is not
    # followed; follow it when codex reports it
    command = _bare(str(item.get("command") or ""))
    top = os.path.abspath(repo)
    # as written, a value with blanks or quotes stays in its word; expanded, a `cd` or a wrapper can use it
    texts = dict.fromkeys((command, _expanded(command)))
    parsed = [*chain.from_iterable(parse_commands(x, top) for x in texts)]
    places = dict.fromkeys([top, *(c.folder for c in parsed if c.folder)])
    lines = dict.fromkeys(str(item.get("aggregated_output") or "").splitlines())
    found = []
    for place in places:
        words = chain.from_iterable(_named(c, place) for c in parsed if place in (top, c.folder))
        named = [p for p in words if denied_by(p, barred) or denied_by(os.path.realpath(p), barred)]
        printed = chain.from_iterable(_printed(line, place, barred) for line in lines)
        found = [*found, *(p for p in (*named, *printed) if place == top or os.path.lexists(p))]
    return found


def refuse(folder: str, reason: str, message: str) -> None:
    """folder/unavailable.json for a call Codex refused for a reason in UNAVAILABLE["codex"]."""
    save_json(os.path.join(folder, "unavailable.json"), {"reason": reason, "message": message})


def session_record(step, outcome, proc) -> dict:
    """session.json of a Codex session step run by proc: the token totals are the thread's as Codex reported them,
    unknown when no turn completed; cost, cache writes and model seconds, which Codex does not report, are the
    parent's plus this call's, unknown where either is."""
    counted = dict.fromkeys(("tokens", "output_tokens", "cache_read"), UNKNOWN)
    if proc.usage is not None:
        given, cached, output = (proc.usage[k] for k in TURN_USAGE)
        counted = {"tokens": given + output, "output_tokens": output, "cache_read": cached}
    spent = UNKNOWN if proc.spent is None else proc.spent
    added = {"cache_write": outcome.cache_write, "cost": spent, "model_seconds": outcome.model_seconds}
    totals = {**counted, **{k: _plus(step.before.get(k), v) for k, v in added.items()}}
    return {"id": proc.thread, "mode": step.mode, "from": step.parent, "steps": step.steps, "totals": totals}


def earlier_usage(step) -> tuple | None:
    """(input, cached input, output) tokens the thread held before step's call: zeros for a call that continues no
    session, None when the continued step's session.json lacks one of its token totals."""
    if step.mode not in CONTINUES:
        return 0, 0, 0
    held = [step.before.get(k) for k in ("tokens", "cache_read", "output_tokens")]
    if not all(number(v) for v in held):
        return None
    tokens, cached, output = held
    return tokens - output, cached, output


def number(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _plus(before, own):
    return before + own if number(before) and number(own) else UNKNOWN


def _bare(command: str) -> str:
    """command without the `<shell> -lc` or `<shell> -c` wrapper codex runs it in."""
    try:
        words = shlex.split(command)
    except ValueError:
        return command
    wrapped = len(words) == 3 and words[1] in ("-lc", "-c") and os.path.basename(words[0]) in SHELLS
    return words[2] if wrapped else command


def _assistant(block: dict) -> dict:
    return {"type": "assistant", "message": {"role": "assistant", "content": [block]}, "parent_tool_use_id": None}


def _said(kind: str, text: str) -> list[dict]:
    """A whole text or thinking block, its text first as the delta live.log shows."""
    delta = {"type": "stream_event", "event": {"type": "content_block_delta", "delta": {kind: text}}}
    stop = {"type": "stream_event", "event": {"type": "content_block_stop"}}
    return [delta, stop, _assistant({"type": kind, kind: text})]


def _command_started(item: dict) -> list[dict]:
    key, text = item.get("id"), _bare(str(item.get("command") or ""))
    return [_assistant({"type": "tool_use", "id": key, "name": "Bash", "input": {"command": text}}),
            {"type": "system", "subtype": "task_started", "task_id": key, "tool_use_id": key, "description": text,
             "task_type": "local_bash", "is_backgrounded": False}]


def _command_done(item: dict) -> list[dict]:
    key, code = item.get("id"), item.get("exit_code")
    failed = code != 0 and not (code == 1 and _ends_in_search(item))
    head = f"Exit code {code}\n" if failed and code is not None else ""  # as a failed Bash result begins
    result = {"type": "tool_result", "tool_use_id": key, "content": head + str(item.get("aggregated_output") or ""),
              "is_error": failed}
    return [{"type": "user", "message": {"role": "user", "content": [result]}, "parent_tool_use_id": None},
            {"type": "system", "subtype": "task_notification", "task_id": key, "tool_use_id": key,
             "status": "completed"}]


def _ends_in_search(item: dict) -> bool:
    """Whether the item's command ends in rg or grep, whose exit 1 says it found nothing: claude's Bash calls that no
    failure either."""
    ran = stream_reads.commands(_bare(str(item.get("command") or "")))
    last = stream_reads.bare(ran[-1][0]) if ran else []
    return bool(last) and os.path.basename(last[0]) in ("rg", "grep")


def _edited(item: dict) -> list[dict]:
    changes = [c for c in item.get("changes") or [] if isinstance(c, dict)]
    path = changes[0].get("path") if changes else ""
    return [_assistant({"type": "tool_use", "id": item.get("id"), "name": "Edit", "input": {"file_path": path}})]


class CodexProc:
    """A spawned codex exec read as a claude -p stream: lines() gives Claude-form event lines, keeping codex's own
    in folder/codex-events.jsonl, and a result event after the last line when a turn completed."""

    def __init__(self, proc: Proc, folder: str, pair: dict, repo: str, earlier: tuple | None = (0, 0, 0)):
        """repo is where the call runs; earlier is earlier_usage of the call's step."""
        self.proc, self.folder, self.repo = proc, folder, repo
        self.barred = barred(pair)
        self.denied = ()  # the paths of barred its commands named or printed, absolute, each once
        self.schema = pair.get("json_schema")
        self.prices = (pair["price_in"], pair["price_cached_in"], pair["price_out"])
        self.earlier = earlier
        self.thread = None  # the thread id of thread.started, the call's session id
        self.final = ""  # the last agent message
        self.usage = None  # the thread's running usage of the last completed turn, None until a turn completes
        self.spent = None  # the call's own dollars, None until a turn completes or when its own usage is unknown
        self.notes = []  # (text searched, message) of each error event and stderr line
        self.sandboxed = ""  # a failed command's output line telling that the sandbox cannot start

    def lines(self, tick: float):
        with open(os.path.join(self.folder, "codex-events.jsonl"), "w", encoding="utf-8") as raw:
            for line in self.proc.lines(tick):
                yield from self._translated(line, raw)
        if self.usage is not None:
            yield json.dumps(self._result()) + "\n"

    def stop_group(self) -> None:
        self.proc.stop_group()

    def wait(self) -> int:
        return self.proc.wait()

    def refusal(self) -> tuple | None:
        """(reason, Codex's last error line) when Codex refused the call, else None."""
        if self.sandboxed:
            return "sandbox", self.sandboxed
        if self.usage is not None:
            return None
        text = "\n".join(t for t, _ in self.notes)
        message = next((m for _, m in reversed(self.notes) if m), "")
        if MODEL_REFUSED in text:
            return "model-refused", message
        if "Not logged in" in text:
            return "signed-out", message
        if "hit your usage limit" in text and "Upgrade to Plus" not in text:
            return "exhausted", message
        return "cannot-run", message

    def _translated(self, line: str | None, raw) -> list:
        """The lines _follow reads for one line of codex's: a stderr line or a silence as it came."""
        event = json_object(line) if line is not None else None
        if event is None:
            self.notes = self.notes if line is None else [*self.notes, (line, line.strip())]
            return [line]
        raw.write(line if line.endswith("\n") else line + "\n")
        raw.flush()
        return [json.dumps(x) + "\n" for x in self._claude(event)]

    def _claude(self, event: dict) -> list[dict]:
        kind = event.get("type")
        if kind == "thread.started":
            self.thread = event.get("thread_id")
            return [{"type": "system", "subtype": "init", "session_id": self.thread}]
        if kind == "turn.completed":
            usage = event.get("usage") if isinstance(event.get("usage"), dict) else {}
            self.usage = {k: usage.get(k) or 0 for k in TURN_USAGE}  # running totals: the last turn's stand
        if kind in ("error", "turn.failed"):
            nested = event.get("error") if isinstance(event.get("error"), dict) else {}
            self.notes = [*self.notes, (json.dumps(event), str(event.get("message") or nested.get("message") or ""))]
        item = event.get("item") if isinstance(event.get("item"), dict) else {}
        if item.get("type") == "command_execution" and any(self.barred):
            self.denied = tuple(dict.fromkeys([*self.denied, *_reached(item, self.repo, self.barred)]))
        if kind == "item.started" and item.get("type") == "command_execution":
            return _command_started(item)
        return self._item(item) if kind == "item.completed" else []

    def _item(self, item: dict) -> list[dict]:
        kind = item.get("type")
        if kind == "command_execution":
            output = str(item.get("aggregated_output") or "")
            # a command that succeeded only printed the diagnostic
            broke = item.get("exit_code") != 0 and output.startswith(SANDBOX_FAILS)
            self.sandboxed = self.sandboxed or (output.splitlines()[0] if broke else "")
            return _command_done(item)
        if kind == "agent_message":
            self.final = str(item.get("text") or "")
            return _said("text", self.final)
        if kind == "reasoning":
            return _said("thinking", str(item.get("text") or ""))
        return _edited(item) if kind == "file_change" else []

    def _result(self) -> dict:
        """The Claude-form result event of the completed turns, with the call's own usage and cost; neither when
        its own usage is unknown."""
        answer = None
        if self.schema is not None:
            answer = without_added_nulls(json_object(self.final.strip()), self.schema)
        event = {"type": "result", "subtype": "success", "is_error": False, "result": self.final,
                 "session_id": self.thread, "structured_output": answer}
        own = self._own()
        if own is None:
            return event
        given, cached, output = own
        price_in, price_cached, price_out = self.prices
        self.spent = ((given - cached) * price_in + cached * price_cached + output * price_out) / 1e6
        usage = {"input_tokens": given - cached, "output_tokens": output, "cache_read_input_tokens": cached,
                 "cache_creation_input_tokens": 0}
        return {**event, "usage": usage, "total_cost_usd": self.spent}

    def _own(self) -> tuple | None:
        """(input, cached input, output) tokens of this call alone: the running totals less the earlier steps';
        None when those are unknown or exceed the totals, as a session.json written before 0.65.0 can."""
        if self.earlier is None:
            return None
        own = tuple(self.usage[k] - e for k, e in zip(TURN_USAGE, self.earlier))
        return own if min(own) >= 0 else None
