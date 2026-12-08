"""O4: Models runs claude -p with today's flags and call-folder files, and its watchdog stops a stalled call on the fake clock."""

import json
from pathlib import Path
import time

import pytest

from pd.effects.commands import Watch
from pd.effects.fakes import FakeClock, FakeProc, FakeRunner, Spawn
from pd.effects.models import Models
from pd.effects.system import Completed

PAIR = {"model": "claude-sonnet-5-5", "effort": "high", "cap_usd": 3.0}
# seconds without progress per watchdog state, today's defaults (CLAUDE_BUILD_STALL 300, TASK_STALL 1800, Bash 600)
LIMITS = {"background": 1800.0, "command": 900.0, "model": 300.0, "hung": 1800.0}
INIT = json.dumps({"type": "system", "subtype": "init"}) + "\n"
RESULT = json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "built\n\nResult: done",
                     "total_cost_usd": 1.234, "duration_api_ms": 61400,
                     "usage": {"input_tokens": 10, "output_tokens": 20, "cache_read_input_tokens": 30,
                               "cache_creation_input_tokens": 40}}) + "\n"
# today's claude-build.sh flags, each with its value when it takes one
FLAGS = [["-p"], ["--model", PAIR["model"]], ["--effort", "high"], ["--max-budget-usd", "3.0"],
         ["--tools", "Bash,Read,Edit,Write,LSP"], ["--strict-mcp-config"], ["--disable-slash-commands"],
         ["--exclude-dynamic-system-prompt-sections"], ["--no-session-persistence"],
         ["--output-format", "stream-json"], ["--verbose"], ["--include-partial-messages"],
         ["--forward-subagent-text"]]


def has(cmd, flag):
    return any(cmd[i:i + len(flag)] == flag for i in range(len(cmd)))


def call(tmp_path, script, reference=None):
    clock = FakeClock(1000.0)
    runner = FakeRunner(clock, script)
    guide = tmp_path / "guide.md"
    guide.write_text("# Directions\n")
    folder = tmp_path / "call"
    folder.mkdir(exist_ok=True)
    result = Models(runner, clock, str(tmp_path)).call(str(guide), ["- Stage: 02.1", "- Check: pytest"], reference,
                                                       PAIR, str(folder), LIMITS)
    return result, runner, clock, folder


def test_structured_output_from_probe_stream(tmp_path):
    # the stream the real claude CLI wrote for a --json-schema call, ending in its StructuredOutput call
    lines = (Path(__file__).parents[1] / "fixtures" / "probe-stream.jsonl").read_text().splitlines(keepends=True)
    result, _, _, _ = call(tmp_path, [Spawn(lines), Completed(0, "", "")])
    assert result.exit == 0
    assert result.structured == json.loads(lines[-1])["structured_output"] == {"result": "done", "note": "hello"}


def test_call_flags_and_files(tmp_path, monkeypatch):
    # a build session sets its own prefix, which Models keeps (and then logs nothing), as claude-stream.py did
    monkeypatch.delenv("CLAUDE_CODE_SHELL_PREFIX", raising=False)
    monkeypatch.delenv("CLAUDE_CODE_PROMPT_CACHE_TTL", raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("CLAUDE_CODE_ENTRYPOINT", "cli")
    result, runner, _, folder = call(tmp_path, [Spawn([INIT, RESULT]), Completed(0, "", "")], reference="# Context\n")
    cmd, cwd, env, stdin = next(c for c in runner.calls if c[0][:2] == ["claude", "-p"])
    assert cwd == str(tmp_path)
    assert [f for f in FLAGS if not has(cmd, f)] == []
    assert has(cmd, ["--append-system-prompt-file", str(tmp_path / "guide.md")])
    assert {"--settings", "--permission-mode"} <= set(cmd)
    assert env["CLAUDE_CODE_SHELL_PREFIX"].endswith("shell-log.sh")
    assert env["CLAUDE_CODE_ENTRYPOINT"] == "phased-delivery"  # replaces an inherited "cli"
    assert env["CLAUDE_BUILD_COMMANDS"] == str(folder / "commands") and env["CLAUDE_CODE_PROMPT_CACHE_TTL"] == "5m"
    inputs = (folder / "inputs.md").read_text()
    assert stdin == inputs and "- Stage: 02.1\n- Check: pytest\n" in inputs
    assert str(folder / "context.md") in inputs and (folder / "context.md").read_text() == "# Context\n"
    assert (folder / "prompt.md").read_text() == "# Directions\n" + inputs
    assert {"stream.jsonl", "stderr.txt", "live.log", "progress.log", "report.md", "commands"} <= {
        p.name for p in folder.iterdir()}
    assert (folder / "stream.jsonl").read_text() == INIT + RESULT
    assert (folder / "report.md").read_text() == "built\n\nResult: done"
    assert (result.exit, result.tokens, result.output_tokens, result.model_seconds) == (0, 100, 20, 61)
    assert result.cost == pytest.approx(1.23)
    assert result.report == "built\n\nResult: done" and "line" not in result._fields


def test_stalls_on_fake_clock(tmp_path, monkeypatch):
    stopped, stop = [], FakeProc.stop_group
    monkeypatch.setattr(FakeProc, "stop_group", lambda proc: stopped.append(proc) or stop(proc))
    began = time.monotonic()
    result, _, clock, folder = call(tmp_path, [Spawn([INIT, 400.0, RESULT], code=-15), Completed(0, "", "")])
    assert time.monotonic() - began < 1
    assert 1300 <= clock.monotonic() < 1400
    assert result.exit == 7
    assert result[1:5] == ("unknown",) * 4
    assert (folder / "stall.md").read_text().startswith(
        "Stopped: no progress for 300 s while the model was working (CLAUDE_BUILD_STALL)")
    assert (folder / "stalled").exists()
    assert (folder / "report.md").read_text() == ""
    assert len(stopped) == 1  # the call's process group


def test_command_output_timed_on_fake_clock(tmp_path, monkeypatch):
    # a command log on disk has a real mtime far past the fake clock's; its output must still age on the fake clock
    monkeypatch.delenv("CLAUDE_CODE_SHELL_PREFIX", raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    (tmp_path / "call" / "commands").mkdir(parents=True)
    (tmp_path / "call" / "commands" / "01.log").write_text("-- start 0 make test\nrunning\n")
    started = json.dumps({"type": "system", "subtype": "task_started", "task_id": "t1", "is_backgrounded": False,
                          "task_type": "local_bash", "description": "make test"}) + "\n"
    clock = FakeClock(1000.0)
    runner = FakeRunner(clock, [Spawn([INIT, started, 1000.0, RESULT], code=-15), Completed(0, "", "")])
    (tmp_path / "guide.md").write_text("# Directions\n")
    result = Models(runner, clock, str(tmp_path)).call(str(tmp_path / "guide.md"), ["- Stage: 02.1"], None, PAIR,
                                                       str(tmp_path / "call"), LIMITS)
    assert result.exit == 7
    assert (tmp_path / "call" / "stall.md").read_text().startswith(
        "Stopped: no progress for 900 s while running the command `make test`")


def test_logs_followed_once_a_tick(tmp_path):
    # check() runs after every stream line; the logs are reread only when a tick has passed since the last follow
    log = tmp_path / "01.log"
    log.write_text("-- start 0 make test\n")
    clock = FakeClock(1000.0)
    watcher = Watch(str(tmp_path), LIMITS, clock, FakeRunner(clock, []), 30)
    watcher.check()
    assert watcher.drain()[1] == ["| 01 -- start 0 make test\n"]
    with log.open("a") as f:
        f.write("more output\n")
    watcher.check()
    assert watcher.drain()[1] == []
    clock.advance(watcher.tick)
    watcher.check()
    assert watcher.drain()[1] == ["| 01 more output\n"]


def test_last_tick_followed(tmp_path, monkeypatch):
    # a command that prints and ends after the last tick's follow, just before the result, still reaches the logs
    monkeypatch.delenv("CLAUDE_CODE_SHELL_PREFIX", raising=False)
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    log = tmp_path / "call" / "commands" / "01.log"
    log.parent.mkdir(parents=True)
    log.write_text("-- start 2026-12-03T10:00:00+00:00 make test\n")
    said = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "u1", "name": "Bash",
                       "input": {"command": "make test", "description": "run tests"}}]}}) + "\n"

    def lines():
        yield from (INIT, said, 0.5)
        with log.open("a") as f:
            f.write("ok 1\n-- end 2026-12-03T10:00:03+00:00 exit 0\n")
        yield RESULT

    result, _, _, folder = call(tmp_path, [Spawn(lines()), Completed(0, "", "")])
    assert result.exit == 0
    assert "command: run tests exit 0 (0m3s)\n" in (folder / "progress.log").read_text()
    live = (folder / "live.log").read_text()
    assert "| 01 ok 1\n" in live and "| 01 -- end 2026-12-03T10:00:03+00:00 exit 0\n" in live


def test_empty_permissions_default(tmp_path, monkeypatch):
    # claude-build.sh's ${CLAUDE_BUILD_PERMISSIONS:-acceptEdits}: a set but empty value falls back too
    monkeypatch.setenv("CLAUDE_BUILD_PERMISSIONS", "")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    _, runner, _, _ = call(tmp_path, [Spawn([INIT, RESULT]), Completed(0, "", "")])
    cmd = next(c[0] for c in runner.calls if c[0][:2] == ["claude", "-p"])
    assert has(cmd, ["--permission-mode", "acceptEdits"])
