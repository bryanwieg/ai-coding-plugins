import json
import os
import subprocess
import sys
from pathlib import Path

from pd.effects.fakes import FakeClock, FakeRunner, Spawn
from pd.effects.models import Models
from pd.effects.system import Completed

SCRIPT = Path(__file__).parents[2] / "scripts" / "read-gate.py"
PAIR = {"tool": "codex", "model": "gpt-6.2-sol", "effort": "medium", "cap_usd": 3.0, "price_in": 2.0,
        "price_cached_in": 0.1, "price_out": 10.0}
LIMITS = {"background": 1800.0, "command": 900.0, "model": 300.0, "hung": 1800.0}


def gate(cwd, tool, **given):
    """What the hook answers a PreToolUse event: a refusal's reason and the blocks it lists, or None."""
    event = json.dumps({"cwd": str(cwd), "tool_name": tool, "tool_input": given})
    out = subprocess.run([sys.executable, str(SCRIPT)], input=event, capture_output=True, text=True,
                         check=True).stdout
    if not out:
        return None
    reason = json.loads(out)["hookSpecificOutput"]["permissionDecisionReason"]
    rows = (line.split(":")[0] for line in reason.splitlines() if line[:1].isdigit())
    return reason, list(rows)


def test_a_wide_read_is_refused_with_the_blocks_and_a_block_or_short_read_runs(repo):
    top = Path(repo.top)
    path = top / "m.py"
    path.write_text("class A:\n" + "    x = 1\n" * 50 + "def b():\n" + "    y = 2\n" * 39)
    (top / "sub").mkdir()

    whole = gate(top, "Read", file_path=str(path))
    shell = gate(top / "sub", "Bash", command='f=../m.py; cat "$f"')

    assert whole[1] == ["1-51", "52-91"]
    assert shell == whole
    assert gate(top, "Read", file_path=str(path), offset=30, limit=36)[1] == ["1-51", "52-91"]
    assert gate(top, "Read", file_path=str(path), offset=30, limit=35) is None
    assert gate(top, "Bash", command="sed -n '52,91p' m.py") is None


def test_a_codex_outline_call_trusts_only_the_hook_of_its_own_options(tmp_path, monkeypatch):
    hooks = [{"source": "user", "key": "theirs", "currentHash": "sha256:1"},
             {"source": "sessionFlags", "key": "ours", "currentHash": "sha256:2"}]
    monkeypatch.setattr("pd.effects.read_gate.app_server_answer", lambda *request: {"data": [{"hooks": hooks}]})
    clock = FakeClock(1000.0)
    runner = FakeRunner(clock, [Spawn([]), Completed(0, "", "")])
    commands = []
    spawn = runner.spawn
    monkeypatch.setattr(runner, "spawn", lambda cmd, *rest: commands.append(cmd) or spawn(cmd, *rest))

    Models(runner, clock, str(tmp_path)).call("outline", [], None, PAIR, str(tmp_path), LIMITS)

    options = [value for flag, value in zip(commands[0], commands[0][1:]) if flag == "-c"]
    trust = [value for value in options if value.startswith("hooks.state=")]
    assert trust == ['hooks.state={"ours"={trusted_hash="sha256:2"}}']
