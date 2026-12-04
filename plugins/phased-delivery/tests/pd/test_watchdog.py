"""The watchdog's verdict: each state's reason at its exact time edge, and today's exits."""

import json
import os
import subprocess
import time

import pytest

from pd.effects.fakes import FakeClock, FakeRunner, Spawn
from pd.effects.models import Models
from pd.effects.system import Completed
from pd.rules.watchdog import WATCHDOG, Task, verdict

# today's defaults: CLAUDE_BUILD_TASK_STALL 1800, CLAUDE_BUILD_STALL 300, Bash's 600 s before the command stall
LIMITS = {"background": 1800.0, "command": 900.0, "model": 300.0, "hung": 1800.0}
FOREGROUND = {"t1": Task("foreground", "local_bash", "run tests", 0.0)}
BACKGROUND = {"t2": Task("background", "local_bash", "serve", 0.0), **FOREGROUND}
STOPPED = [(10.0, "make", 5.0)]
PAIR = {"model": "claude-sonnet-5-5", "effort": "high", "cap_usd": 3.0}


def state(**given):
    return {"tasks": {}, "heard": 0.0, "grown": 0.0, "covered": False, "quiet": {}, "stops": [], **given}


def test_verdict_table():
    # (state, seconds into the call, the reason)
    table = [
        (state(), 299.9, None),
        (state(), 300.0, "model"),
        (state(heard=100.0), 400.0, "model"),
        (state(grown=200.0), 300.0, "model"),  # command output is no progress for the model
        (state(tasks=FOREGROUND), 899.9, None),
        (state(tasks=FOREGROUND), 900.0, "command"),
        (state(tasks=FOREGROUND, grown=500.0), 1399.9, None),
        (state(tasks=FOREGROUND, grown=500.0), 1400.0, "command"),
        (state(tasks=BACKGROUND), 1799.9, None),
        (state(tasks=BACKGROUND), 1800.0, "background"),
        (state(tasks=BACKGROUND, heard=50.0, grown=100.0), 1900.0, "background"),
        (state(tasks=BACKGROUND, heard=50.0, grown=100.0), 1899.9, None),
        (state(tasks=BACKGROUND, covered=True), 5000.0, None),  # its own running command: the hung rule judges it
        (state(heard=1999.0, quiet={"01": 0.0, "02": 0.0}), 2000.0, None),  # two hung commands are stopped alone
        (state(heard=1999.0, quiet={"01": 0.0, "02": 0.0, "03": 0.0}), 2000.0, "hung"),
        (state(heard=1999.0, quiet={"01": 0.0, "02": 0.0, "03": 200.1}), 2000.0, None),
        (state(heard=1999.0, quiet={"03": 200.0}, stops=STOPPED * 2), 2000.0, "hung"),
        (state(heard=1999.0, quiet={"03": 200.0}, stops=STOPPED * 2), 1999.9, None),
        (state(heard=1999.0, quiet={"03": 200.0}, stops=STOPPED), 2000.0, None),
        (state(tasks=BACKGROUND, covered=True, heard=1999.0, quiet={"03": 200.0}, stops=STOPPED * 2), 2000.0, "hung"),
    ]
    assert [verdict(s, now, LIMITS) for s, now, _ in table] == [why for _, _, why in table]
    assert {name: row.exit for name, row in WATCHDOG.items()} == {"background": 10, "command": 7, "model": 7, "hung": 10}


def bash(key, command, description):
    return {"type": "tool_use", "id": key, "name": "Bash", "input": {"command": command, "description": description}}


@pytest.mark.skipif(not os.path.exists("/proc/self/environ"), reason="the hung rule asks ps through the Runner")
def test_progress_lines(tmp_path, monkeypatch):
    # 01 ended, 02 a live process group that never prints (stopped as hung at 20 s), 03 matched to no Bash call;
    # the model then says nothing past its 30 s
    monkeypatch.delenv("CLAUDE_CODE_SHELL_PREFIX", raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_BUILD_HEARTBEAT", "10")
    folder, commands = tmp_path / "call", tmp_path / "call" / "commands"
    commands.mkdir(parents=True)
    (commands / "01.log").write_text("-- start 2026-12-03T10:00:00+00:00 make test\nok 1\n"
                                     "-- end 2026-12-03T10:01:05+00:00 exit 0\n")
    (commands / "02.log").write_text("-- start 2026-12-03T10:00:00+00:00 sleep 30\n")
    (commands / "03.log").write_text("-- start 2026-12-03T10:00:00+00:00 tail -f server.log\nlistening\n")
    group = subprocess.Popen(["sleep", "30"], start_new_session=True,
                             env={**os.environ, "CLAUDE_BUILD_COMMANDS": str(commands)})
    (commands / "02.pid").write_text(f"{group.pid}\n")
    said = json.dumps({"type": "assistant", "message": {"content": [
        bash("u1", "make test", "run the tests"), bash("u2", "sleep 30", "wait for the server")]}}) + "\n"
    clock = FakeClock(1000.0)
    runner = FakeRunner(clock, [Spawn([said, 40.0], code=-15), Completed(0, "", "")])
    (tmp_path / "guide.md").write_text("# Directions\n")
    began = time.monotonic()
    try:
        result = Models(runner, clock, str(tmp_path)).call(str(tmp_path / "guide.md"), ["- Stage: 02.4"], None, PAIR,
                                                           str(folder), {**LIMITS, "model": 30.0, "hung": 20.0})
    finally:
        group.kill()
        group.wait()
    assert time.monotonic() - began < 1
    assert result.exit == 7
    lines = [x for x in (folder / "progress.log").read_text().splitlines() if x.startswith(("command:", "waiting:"))]
    assert lines == ["command: run the tests started", "command: wait for the server started",
                     "command: tail -f server.log started", "command: run the tests exit 0 (1m5s)",
                     "waiting: wait for the server 0m10s: (no output)", "waiting: tail -f server.log 0m10s: listening",
                     "command: wait for the server stopped: no output for 20 s",
                     "waiting: wait for the server 0m20s: (no output)", "waiting: tail -f server.log 0m20s: listening"]
    live = (folder / "live.log").read_text().splitlines()
    assert [x for x in live if x.startswith("| ")] == [
        "| 01 -- start 2026-12-03T10:00:00+00:00 make test", "| 01 ok 1", "| 01 -- end 2026-12-03T10:01:05+00:00 exit 0",
        "| 02 -- start 2026-12-03T10:00:00+00:00 sleep 30",
        "| 03 -- start 2026-12-03T10:00:00+00:00 tail -f server.log", "| 03 listening"]
    stall = (folder / "stall.md").read_text()
    assert stall.startswith("Stopped: no progress for 30 s while the model was working (CLAUDE_BUILD_STALL)")
    assert "- 20 s: stopped command `wait for the server`: no output for CLAUDE_BUILD_TASK_STALL" in stall
    assert f"- command `tail -f server.log`, log `{commands / '03.log'}`, matched to no tool call" in stall
    assert (commands / "02.stop").read_text().startswith("[build watchdog] stopped: no output for 20 s")
