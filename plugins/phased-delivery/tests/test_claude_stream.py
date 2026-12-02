import importlib.util
from itertools import accumulate
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from test_shell_log import bash_tool


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
STREAMS = Path(__file__).resolve().parent / "fixtures" / "streams"

spec = importlib.util.spec_from_file_location("claude_stream", SCRIPTS / "claude-stream.py")
claude_stream = importlib.util.module_from_spec(spec)
spec.loader.exec_module(claude_stream)


def start(tmp_path, fixture, pauses, stall, task_stall="30", runs=None, **extra):
    """Start claude-build.sh with a stub `claude` that replays FIXTURE, sleeping PAUSES[n] seconds after line n.
    After line n it also starts each string of RUNS[n] through the shell prefix, as Claude Code runs a command;
    their (stdout, stderr, status) go to results.json when the replay ends."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "prompt.md").write_text("Build stage 03.1.")
    stub = bin_dir / "claude"
    stub.write_text(f"""#!{sys.executable}
import os, sys, time
if "--version" in sys.argv:
    sys.exit("error: option '--thinking-display <display>' argument 'check' is invalid")
open({str(tmp_path / "claude.pid")!r}, "w").write(str(os.getpid()))
import json, subprocess
names = ("CLAUDE_CODE_SHELL_PREFIX", "CLAUDE_BUILD_COMMANDS")
json.dump({{k: os.environ.get(k) for k in names}}, open({str(tmp_path / "env.json")!r}, "w"))
pauses, runs, started = {pauses!r}, {runs or {}!r}, []
for n, line in enumerate(open({str(STREAMS / fixture)!r}), 1):
    print(line, end="", flush=True)
    started += [subprocess.Popen([os.environ["CLAUDE_CODE_SHELL_PREFIX"], x], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for x in runs.get(n, [])]
    time.sleep(pauses.get(n, 0))
json.dump([(*p.communicate(), p.returncode) for p in started], open({str(tmp_path / "results.json")!r}, "w"))
""")
    stub.chmod(0o755)
    # a test HOME, so --settings does not depend on this machine's plugins
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path / "home"),
           "CLAUDE_BUILD_STALL": stall, "CLAUDE_BUILD_TASK_STALL": task_stall}
    for name in ("CLAUDE_BUILD_PERMISSIONS", "CLAUDE_CONFIG_DIR", "CLAUDE_BUILD_PLUGINS", "CLAUDE_CODE_SHELL_PREFIX",
                 "CLAUDE_BUILD_COMMANDS", "CLAUDE_BUILD_HEARTBEAT"):
        env.pop(name, None)
    env.update(extra)
    return subprocess.Popen(
        ["sh", SCRIPTS / "claude-build.sh", str(tmp_path), str(tmp_path / "prompt.md"), "opus", "high", "2.5",
         str(tmp_path / "out")],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


def test_background_wait_survives(tmp_path):
    # the first result is line 6 of the fixture; the task is cleared, and the call goes on, after the silence
    call = start(tmp_path, "background-wait.jsonl", {6: 1}, stall="0.5", task_stall="2")
    stdout, _ = call.communicate()
    assert call.returncode == 0
    assert (tmp_path / "out" / "report.md").read_text() == "done"
    assert stdout == "Tokens: 90314\nCost: 0.13\nOutput-Tokens: 268\nModel-Seconds: 13\n"


COUNT = "for i in $(seq 1 20); do echo bg $i; sleep 1; done"  # the fixture's background command


# line 6 of the fixture: the task is listed; line 9: the list is empty again
@pytest.mark.parametrize("pauses, runs, code, verdict", [
    # its command runs on after the list empties: a second's pause at line 6 lets its first lines be read
    ({6: 1.5, 9: 30}, {1: [bash_tool(COUNT)]}, 7,
     "Stopped: no progress for 0.5 s while the model was working (CLAUDE_BUILD_STALL)"),
    # not run: a printing log is progress, and a silent one is stopped alone at the same limit
    ({6: 30}, {}, 10, "Stopped: no progress for 2 s while waiting on background task `Count to 20 in background`"
                      " (CLAUDE_BUILD_TASK_STALL)"),
])
def test_hangs_stopped_and_explained(tmp_path, pauses, runs, code, verdict):
    call = start(tmp_path, "background-wait.jsonl", pauses, stall="0.5", task_stall="2", runs=runs)
    stdout, stderr = call.communicate()
    assert call.returncode == code
    assert stdout == "Tokens: unknown\nCost: unknown\nOutput-Tokens: unknown\nModel-Seconds: unknown\n" and verdict + "\n" in stderr
    assert (tmp_path / "out" / "stalled").exists()
    explained = (tmp_path / "out" / "stall.md").read_text().splitlines()
    assert explained[0] == verdict
    assert [x for x in explained if x.startswith("## ")] == [
        "## Timeline", "## Open tasks", "## Last output", "## What to check"]
    if runs:
        log = tmp_path / "out" / "commands" / "01.log"
        assert f"- command `Count to 20 in background`, log `{log}`" in explained
        shown = explained[explained.index("## Last output"):explained.index("## What to check")]
        tail = shown[shown.index("```") + 1:shown.index("```", shown.index("```") + 1)]
        assert any(x.startswith(f"`{log}`, last ") for x in shown) and tail[0] == "bg 1"
        assert "The background job is running. I'll wait for it to finish." in shown[shown.index("```", shown.index("```") + 1):]
    with pytest.raises(ProcessLookupError):
        os.killpg(int((tmp_path / "claude.pid").read_text()), 0)


# copied from a recorded stream: a foreground command, then one Claude Code moved to the background at its timeout
FOREGROUND = [
    {"type": "system", "subtype": "task_started", "task_id": "bm4w5to98", "description": "Run foreground loop for 6 seconds",
     "is_backgrounded": False, "task_type": "local_bash"},
    {"type": "system", "subtype": "task_notification", "task_id": "bm4w5to98", "status": "completed"},
]
MOVED = [
    {"type": "system", "subtype": "task_started", "task_id": "br4rphzdf", "description": "Run slow loop with 5s timeout",
     "is_backgrounded": False, "task_type": "local_bash"},
    {"type": "system", "subtype": "task_updated", "task_id": "br4rphzdf", "patch": {"is_backgrounded": True}},
    {"type": "system", "subtype": "background_tasks_changed",
     "tasks": [{"task_id": "br4rphzdf", "task_type": "local_bash", "description": "Run slow loop with 5s timeout"}]},
    {"type": "system", "subtype": "task_updated", "task_id": "br4rphzdf", "patch": {"is_backgrounded": True}},
    {"type": "system", "subtype": "background_tasks_changed", "tasks": []},
]


def test_watchdog_states():
    def states(events):
        return [claude_stream.state(tasks)
                for tasks in accumulate(events, lambda tasks, e: claude_stream.watch(tasks, e, 0), initial={})]
    fixture = [json.loads(line) for line in (STREAMS / "background-wait.jsonl").read_text().splitlines()]
    # listed at line 2, the list empty at line 9
    assert states(fixture) == ["model"] * 2 + ["background"] * 7 + ["model"] * 3
    assert states(FOREGROUND) == ["model", "command", "model"]
    assert states(MOVED) == ["model", "command", "background", "background", "background", "model"]
    # the foreground command goes on while a background task is listed, and after the list empties
    assert states([FOREGROUND[0], MOVED[2], MOVED[4], FOREGROUND[1]]) == ["model", "command", "background", "command", "model"]


def test_partial_messages_seen_not_saved(tmp_path):
    out = tmp_path / "out"
    # the stub stops for a while in the middle of the thinking deltas (line 9 of the fixture)
    call = start(tmp_path, "partial-messages.jsonl", {9: 2}, stall="30")
    def seen():
        return (out / "live.log").read_text() if (out / "live.log").exists() else ""
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and "23 to" not in seen():
        time.sleep(0.05)
    assert seen() == "I'm multiplying 17 by 23 to"
    assert call.poll() is None  # seen while the call runs
    call.communicate()
    assert call.returncode == 0

    fixture = (STREAMS / "partial-messages.jsonl").read_text().splitlines(keepends=True)
    saved = [line for line in fixture if '"type":"stream_event"' not in line and '"subtype":"thinking_tokens"' not in line]
    assert len(saved) < len(fixture) and (out / "stream.jsonl").read_text() == "".join(saved)

    live = (out / "live.log").read_text()
    assert "I'm multiplying 17 by 23 to get 391." in live
    assert "The background job is running. I'll wait for it to finish.\n" in live
    assert "\n-- Bash: " in live

    # progress.log holds the texts run-phase.py prints behind its label
    progress = (out / "progress.log").read_text().splitlines()
    assert progress == [
        "thinking: I'm multiplying 17 by 23 to get 391. Next I'll run the foreground step, then the background one.",
        "Bash: for i in $(seq 1 20); do echo fg $i; sleep 1; done",
        "says: The background job is running. I'll wait for it to finish.",
        "result: success, $0.12"]
    assert progress[0].startswith("thinking: I'm multiplying 17 by 23")
    assert progress[1].startswith("Bash: ") and progress[-1] == "result: success, $0.12"


def fixture_of(tmp_path, events):
    path = tmp_path / "fixture.jsonl"
    path.write_text("".join(json.dumps(e) + "\n" for e in events))
    return path


def bash_use(key, command, description):
    return {"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": key, "name": "Bash", "input": {"command": command, "description": description}}]}}


RESULT = {"type": "result", "subtype": "success", "result": "done", "total_cost_usd": 0.01}


def test_command_output_shown(tmp_path):
    out = tmp_path / "out"
    command = "echo out; sleep 2; echo err >&2; exit 3"
    events = [bash_use("toolu_1", command, "Print two lines"),
              {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "toolu_1"}]}}, RESULT]
    # line 1: the command, and a hook (no shell snapshot), run through the prefix
    call = start(tmp_path, fixture_of(tmp_path, events), {1: 3}, stall="30", runs={1: [bash_tool(command), "echo hook"]},
                 CLAUDE_BUILD_HEARTBEAT="1")
    deadline = time.monotonic() + 2.5
    while time.monotonic() < deadline and "| 01 out\n" not in ((out / "live.log").read_text() if (out / "live.log").exists() else ""):
        time.sleep(0.05)
    assert "| 01 out\n" in (out / "live.log").read_text()
    assert "-- end" not in (out / "commands" / "01.log").read_text()  # seen while it runs
    _, stderr = call.communicate()
    assert call.returncode == 0, stderr

    env = json.loads((tmp_path / "env.json").read_text())
    assert env == {"CLAUDE_CODE_SHELL_PREFIX": str(SCRIPTS / "shell-log.sh"), "CLAUDE_BUILD_COMMANDS": str(out / "commands")}
    assert json.loads((tmp_path / "results.json").read_text()) == [["out\n", "err\n", 3], ["hook\n", "", 0]]
    assert sorted(p.name for p in (out / "commands").glob("*.log")) == ["01.log"]
    lines = (out / "commands" / "01.log").read_text().splitlines()
    assert lines[0].startswith("-- start 20") and lines[0].endswith(f" {command}")
    assert lines[1:3] == ["out", "! err"] and lines[3].startswith("-- end 20") and lines[3].endswith(" exit 3")
    assert "| 01 ! err\n" in (out / "live.log").read_text()
    progress = (out / "progress.log").read_text().splitlines()
    assert "command: Print two lines started" in progress
    assert any(x.startswith("command: Print two lines exit 3 (0m") for x in progress)
    assert any(x.startswith("waiting: Print two lines 0m") and x.endswith(": out") for x in progress)


def test_command_children_stopped_with_call(tmp_path):
    child = tmp_path / "child.pid"
    command = f"sleep 300 > /dev/null 2>&1 & echo $! > {child}"
    call = start(tmp_path, fixture_of(tmp_path, [bash_use("toolu_1", command, "Leave a child"), RESULT]), {1: 1},
                 stall="30", runs={1: [bash_tool(command)]})
    call.communicate()
    assert call.returncode == 0
    with pytest.raises(ProcessLookupError):
        os.kill(int(child.read_text()), 0)


def test_reused_group_id_not_signalled(tmp_path):
    out = tmp_path / "out"
    other = subprocess.Popen(["sleep", "300"], start_new_session=True)
    try:
        call = start(tmp_path, fixture_of(tmp_path, [RESULT]), {1: 2}, stall="30")
        deadline = time.monotonic() + 1.5
        while time.monotonic() < deadline and not (out / "commands").is_dir():
            time.sleep(0.05)
        (out / "commands" / "01.pid").write_text(f"{other.pid}\n")
        call.communicate()
        assert call.returncode == 0
        assert other.poll() is None and not (out / "commands" / "01.stop").exists()
    finally:
        other.kill()
        other.wait()


def background(key, command, description, task):
    """A run_in_background Bash call and the task events Claude Code sends for it."""
    return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": key, "name": "Bash", "input": {
                "command": command, "description": description, "run_in_background": True}}]}},
            {"type": "system", "subtype": "task_started", "task_id": task, "tool_use_id": key, "description": description,
             "is_backgrounded": True, "task_type": "local_bash"},
            {"type": "system", "subtype": "background_tasks_changed",
             "tasks": [{"task_id": task, "task_type": "local_bash", "description": description}]}]


def test_hung_command_stopped_call_goes_on(tmp_path):
    stop = "[build watchdog] stopped: no output for 0.5 s (CLAUDE_BUILD_TASK_STALL)\n"
    # a listed background command printing past the cap, then a silent one; the stream is silent 1.5 s from line 4
    printer = "for i in $(seq 1 40); do echo line $i; sleep 0.025; done"
    events = [*background("toolu_1", printer, "Print past the cap", "b1"), bash_use("toolu_2", "sleep 30", "Hang once"), RESULT]
    call = start(tmp_path, fixture_of(tmp_path, events), {4: 1.5}, stall="0.5", task_stall="0.5",
                 runs={1: [bash_tool(printer)], 4: [bash_tool("sleep 30")]}, CLAUDE_BUILD_LOG_CAP="100")
    _, stderr = call.communicate()
    assert call.returncode == 0, stderr
    printed = "".join(f"line {i}\n" for i in range(1, 41))
    assert json.loads((tmp_path / "results.json").read_text()) == [[printed, "", 0], ["", stop, 124]]
    # the two commands start together, so either may take 01.log: find each by its command
    logs = {x.read_text().splitlines()[0].endswith(" sleep 30"): x.read_text()
            for x in (tmp_path / "out" / "commands").glob("*.log")}
    assert "-- truncated at the cap" in logs[False]
    assert logs[True].endswith(" exit 124 (stopped)\n")
    progress = (tmp_path / "out" / "progress.log").read_text().splitlines()
    assert [x for x in progress if " stopped: " in x] == ["command: Hang once stopped: no output for 0.5 s"]

    # two silent commands stopped, then a third, a listed background task, ends the call
    other = tmp_path / "third"
    other.mkdir()
    events = [bash_use("toolu_1", "sleep 30", "Hang one"), bash_use("toolu_2", "sleep 31", "Hang two"),
              *background("toolu_3", "echo third; sleep 30", "Hang third", "b3"), RESULT]
    call = start(other, fixture_of(other, events), {2: 1.25, 5: 30}, stall="30", task_stall="0.5",
                 runs={1: [bash_tool("sleep 30")], 2: [bash_tool("sleep 31")], 3: [bash_tool("echo third; sleep 30")]})
    stdout, stderr = call.communicate()
    verdict = "Stopped: no progress for 0.5 s while running the third hung command `Hang third` (CLAUDE_BUILD_TASK_STALL)"
    assert call.returncode == 10 and stdout == "Tokens: unknown\nCost: unknown\nOutput-Tokens: unknown\nModel-Seconds: unknown\n" and verdict + "\n" in stderr
    explained = (other / "out" / "stall.md").read_text().splitlines()
    assert explained[0] == verdict
    timeline = explained[explained.index("## Timeline"):explained.index("## Open tasks")]
    assert [x.split(": ", 1)[1] for x in timeline if "stopped command" in x] == [
        "stopped command `Hang one`: no output for CLAUDE_BUILD_TASK_STALL",
        "stopped command `Hang two`: no output for CLAUDE_BUILD_TASK_STALL"]
    log = other / "out" / "commands" / "03.log"
    opened = explained[explained.index("## Open tasks") + 2:explained.index("## Last output") - 1]
    assert len(opened) == 1 and opened[0].startswith("- background local_bash `Hang third`") and opened[0].endswith(f", log `{log}`")
    shown = explained[explained.index("## Last output"):explained.index("## What to check")]
    assert f"`{log}`, last 1 lines:" in shown and "third" in shown

    # a listed background command that already ended is no longer judged by its log: the task's limit stops the call
    ended = tmp_path / "ended"
    ended.mkdir()
    events = [*background("toolu_1", "echo hi", "Say hi", "b1"), RESULT]
    call = start(ended, fixture_of(ended, events), {3: 12}, stall="30", task_stall="0.5", runs={1: [bash_tool("echo hi")]})
    stdout, stderr = call.communicate()
    verdict = "Stopped: no progress for 0.5 s while waiting on background task `Say hi` (CLAUDE_BUILD_TASK_STALL)"
    assert call.returncode == 10 and stdout == "Tokens: unknown\nCost: unknown\nOutput-Tokens: unknown\nModel-Seconds: unknown\n" and verdict + "\n" in stderr
