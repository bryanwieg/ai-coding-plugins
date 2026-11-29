import importlib.util
from itertools import accumulate
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
STREAMS = Path(__file__).resolve().parent / "fixtures" / "streams"

spec = importlib.util.spec_from_file_location("run_phase", SCRIPTS / "run-phase.py")
run_phase = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_phase)
spec = importlib.util.spec_from_file_location("claude_stream", SCRIPTS / "claude-stream.py")
claude_stream = importlib.util.module_from_spec(spec)
spec.loader.exec_module(claude_stream)


def start(tmp_path, fixture, pauses, stall, task_stall="30"):
    """Start claude-build.sh with a stub `claude` that replays FIXTURE, sleeping PAUSES[n] seconds after line n."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "prompt.md").write_text("Build stage 03.1.")
    stub = bin_dir / "claude"
    stub.write_text(f"""#!{sys.executable}
import os, sys, time
if "--version" in sys.argv:
    sys.exit("error: option '--thinking-display <display>' argument 'check' is invalid")
open({str(tmp_path / "claude.pid")!r}, "w").write(str(os.getpid()))
pauses = {pauses!r}
for n, line in enumerate(open({str(STREAMS / fixture)!r}), 1):
    print(line, end="", flush=True)
    time.sleep(pauses.get(n, 0))
""")
    stub.chmod(0o755)
    # a test HOME, so --settings does not depend on this machine's plugins
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path / "home"),
           "CLAUDE_BUILD_STALL": stall, "CLAUDE_BUILD_TASK_STALL": task_stall}
    for name in ("CLAUDE_BUILD_PERMISSIONS", "CLAUDE_CONFIG_DIR", "CLAUDE_BUILD_PLUGINS"):
        env.pop(name, None)
    return subprocess.Popen(
        ["sh", SCRIPTS / "claude-build.sh", str(tmp_path), str(tmp_path / "prompt.md"), "opus", "high", "2.5",
         str(tmp_path / "out")],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


def test_background_wait_survives(tmp_path):
    # the first result is line 6 of the fixture; the task is cleared, and the call goes on, after the silence
    call = start(tmp_path, "background-wait.jsonl", {6: 4}, stall="2", task_stall="10")
    stdout, _ = call.communicate()
    assert call.returncode == 0
    assert (tmp_path / "out" / "report.md").read_text() == "done"
    assert stdout == "Tokens: 90314\nCost: 0.13\n"


# line 6 of the fixture: the task is listed; line 9: the list is empty again
@pytest.mark.parametrize("line, code, verdict", [
    (9, 7, "Stopped: no progress for 1 s while the model was working (CLAUDE_BUILD_STALL)"),
    (6, 10, "Stopped: no progress for 2 s while waiting on background task `Count to 20 in background`"
            " (CLAUDE_BUILD_TASK_STALL)"),
])
def test_hangs_stopped_and_explained(tmp_path, line, code, verdict):
    call = start(tmp_path, "background-wait.jsonl", {line: 30}, stall="1", task_stall="2")
    stdout, stderr = call.communicate()
    assert call.returncode == code
    assert stdout == "Tokens: unknown\nCost: unknown\n" and verdict + "\n" in stderr
    assert (tmp_path / "out" / "stalled").exists()
    explained = (tmp_path / "out" / "stall.md").read_text().splitlines()
    assert explained[0] == verdict
    assert [x for x in explained if x.startswith("## ")] == [
        "## Timeline", "## Open tasks", "## Last output", "## What to check"]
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
    printed = [x.removeprefix("[02.1] ") for line in saved for x in run_phase.feed("02.1", json.loads(line))]
    progress = (out / "progress.log").read_text().splitlines()
    assert progress == printed
    assert progress[0].startswith("thinking: I'm multiplying 17 by 23")
    assert progress[1].startswith("Bash: ") and progress[-1] == "result: success, $0.12"
