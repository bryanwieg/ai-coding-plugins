"""Models runs claude -p on the fake clock: its log following, default permissions and a session's budget and
totals."""

import json

import pytest

from pd.data.agents import AGENTS
from pd.effects.commands import Watch
from pd.effects.fakes import FakeClock, FakeRunner, Spawn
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


def has(cmd, flag):
    return any(cmd[i:i + len(flag)] == flag for i in range(len(cmd)))


def call(tmp_path, script, pair=PAIR):
    clock = FakeClock(1000.0)
    runner = FakeRunner(clock, script)
    folder = tmp_path / "call"
    folder.mkdir(exist_ok=True)
    result = Models(runner, clock, str(tmp_path)).call("build", ["- Stage: 02.1", "- Check: pytest"], None,
                                                       pair, str(folder), LIMITS)
    return result, runner, clock, folder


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


def test_empty_permissions_default(tmp_path, monkeypatch):
    # a CLAUDE_BUILD_PERMISSIONS that is set but empty falls back to the default too
    monkeypatch.setenv("CLAUDE_BUILD_PERMISSIONS", "")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    _, runner, _, _ = call(tmp_path, [Spawn([INIT, RESULT]), Completed(0, "", "")])
    cmd = next(c[0] for c in runner.calls if c[0][:2] == ["claude", "-p"])
    assert has(cmd, ["--permission-mode", "acceptEdits"])


PARENT = "4bae852f-0855-43b9-96a3-b4eeb566ff5c"


def session_call(tmp_path, session, script):
    pair = {**PAIR, "cap_usd": 1.0, "session": session}
    result, runner, _clock, folder = call(tmp_path, script, pair=pair)
    claude = [c[0] for c in runner.calls if c[0][:2] == ["claude", "-p"]]
    written = folder / "session.json"
    return result, claude, json.loads(written.read_text()) if written.exists() else None


def after(tmp_path, record):
    earlier = tmp_path / "earlier"
    earlier.mkdir()
    (earlier / "session.json").write_text(record if isinstance(record, str) else json.dumps(record))
    return {"after": str(earlier)}


def resumed_result(cost, cache_read):
    return json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "ok",
                       "total_cost_usd": cost, "duration_api_ms": 90000, "session_id": PARENT,
                       "usage": {"input_tokens": 50, "output_tokens": 30, "cache_read_input_tokens": cache_read,
                                 "cache_creation_input_tokens": 120}}) + "\n"


@pytest.mark.parametrize("totals, steps", [({"cost": "unknown"}, 2)])
def test_session_after_totals_unknown_budget(tmp_path, totals, steps):
    previous = {"id": PARENT, "mode": "resume", "from": PARENT, "steps": steps, "totals": totals}
    script = [Spawn([INIT, resumed_result(0.34, 25000)]), Completed(0, "", "")]
    result, [cmd], record = session_call(tmp_path, {"mode": "resume", **after(tmp_path, previous)}, script)
    count = steps + 1 if isinstance(steps, int) else 2
    assert has(cmd, ["--max-budget-usd", str(1.0 * count)])
    assert result[1:5] == ("unknown",) * 4 and result.cache_read == "unknown"
    assert record["steps"] == count and record["totals"]["cost"] == 0.34


@pytest.mark.parametrize("mode, known", [("fork", False)])
def test_session_stalled_writes_unknown_totals(tmp_path, mode, known):
    previous = {"id": PARENT, "mode": "new", "from": None, "steps": 1, "totals": {"cost": 0.30}}
    session = {"mode": mode, **({} if mode == "new" else after(tmp_path, previous))}
    result, [_cmd], record = session_call(tmp_path, session, [Spawn([INIT, 400.0, RESULT], code=-15),
                                                             Completed(0, "", "")])
    assert result.exit == 7 and (tmp_path / "call" / "stalled").exists()
    assert record["totals"] == dict.fromkeys(
        ["tokens", "output_tokens", "cache_read", "cache_write", "cost", "model_seconds"], "unknown")
    assert (record["mode"], record["steps"]) == (mode, 1 if mode == "new" else 2)
    assert (record["id"] is not None) == known and result.session_id == record["id"]
    assert result.cost == "unknown"


def test_system_prompt_is_the_agents_guide_then_its_shared_files_in_order(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    guide, shared = tmp_path / "guide.md", [tmp_path / "second.md", tmp_path / "first.md"]
    for path, text in zip([guide, *shared], ["guide\n", "B\n", "A\n"]):
        path.write_text(text)
    monkeypatch.setitem(AGENTS, "outline", (str(guide), tuple(map(str, shared))))
    clock = FakeClock(1000.0)
    runner = FakeRunner(clock, [Spawn([INIT, RESULT]), Completed(0, "", "")])
    folder = tmp_path / "call"
    folder.mkdir()
    Models(runner, clock, str(tmp_path)).call("outline", ["- Layer: outline"], None, PAIR, str(folder), LIMITS)
    assert (folder / "system.md").read_text() == "guide\nB\nA\n"


@pytest.mark.parametrize("agent, exported, ttl", [
    ("plan", None, "1h"), ("outline-review", None, "1h"), ("build", None, "5m"), ("revise", None, "5m"),
    ("plan", "5m", "5m"), ("build", "1h", "1h"),
])
def test_prompt_cache_lifetime_is_an_hour_for_planning_calls_unless_exported(tmp_path, monkeypatch, agent, exported, ttl):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    monkeypatch.delenv("CLAUDE_CODE_PROMPT_CACHE_TTL", raising=False)
    if exported:
        monkeypatch.setenv("CLAUDE_CODE_PROMPT_CACHE_TTL", exported)
    clock = FakeClock(1000.0)
    runner = FakeRunner(clock, [Spawn([INIT, RESULT]), Completed(0, "", "")])
    folder = tmp_path / "call"
    folder.mkdir()
    result = Models(runner, clock, str(tmp_path)).call(agent, ["- Layer: x"], None, PAIR, str(folder), LIMITS)
    env = next(c[2] for c in runner.calls if c[0][:2] == ["claude", "-p"])
    assert (env["CLAUDE_CODE_PROMPT_CACHE_TTL"], result.cache) == (ttl, ttl)


@pytest.mark.parametrize("content, said", [
    ("Exit code 2\ncat: b.md: No such file", "command exit 2: cat: b.md: No such file"),
    ("Path does not exist: tests/a.py", "tool error: Path does not exist: tests/a.py"),
])
def test_feed_tells_a_failed_command_from_a_tool_error(tmp_path, content, said):
    block = {"type": "tool_result", "tool_use_id": "t1", "content": content, "is_error": True}
    failed = json.dumps({"type": "user", "message": {"role": "user", "content": [block]}}) + "\n"
    folder = call(tmp_path, [Spawn([INIT, failed, RESULT]), Completed(0, "", "")])[3]
    assert said in (folder / "progress.log").read_text()
