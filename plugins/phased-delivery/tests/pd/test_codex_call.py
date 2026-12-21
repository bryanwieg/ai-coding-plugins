"""Models.call on a codex pair: the typed answer and usage of a finished turn, the watchdog's stop, a refusal."""

import json

import pytest

from pd.effects.fakes import FakeClock, FakeRunner, Spawn
from pd.effects.models import Models
from pd.effects.system import Completed

THREAD = "4bae852f-0855-43b9-96a3-b4eeb566ff5c"
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
PAIR = {"tool": "codex", "model": "gpt-6.2-sol", "effort": "medium", "cap_usd": 3.0, "price_in": 2.0,
        "price_out": 10.0, "json_schema": SCHEMA}
LIMITS = {"background": 1800.0, "command": 900.0, "model": 300.0, "hung": 1800.0}


def event(**fields):
    return json.dumps(fields) + "\n"


STARTED = event(type="thread.started", thread_id=THREAD)


def finished(text, usage):
    message = {"id": "m1", "type": "agent_message", "text": text, "phase": "final_answer"}
    return [event(type="item.completed", item=message), event(type="turn.completed", usage=usage)]


def call(tmp_path, lines, pair=PAIR):
    clock = FakeClock(1000.0)
    runner = FakeRunner(clock, [Spawn(lines), Completed(0, "", "")])
    folder = tmp_path / "call"
    folder.mkdir()
    result = Models(runner, clock, str(tmp_path)).call("build", ["- Stage: 02.1"], None, pair, str(folder), LIMITS)
    return result, folder


def test_typed_answer_and_usage_of_a_finished_turn(tmp_path):
    usage = {"input_tokens": 1000000, "cached_input_tokens": 400000, "output_tokens": 500000}
    result, folder = call(tmp_path, [STARTED, *finished('{"ok": true}', usage)])
    assert (result.exit, result.structured) == (0, {"ok": True})
    assert (result.cost, result.output_tokens, result.cache_read) == (7.0, 500000, 400000)


def test_stalled_codex_call_ends_with_the_watchdog_exit(tmp_path):
    result, folder = call(tmp_path, [STARTED, 400.0])
    assert result.exit == 7 and (folder / "stalled").exists() and (folder / "stall.md").exists()


@pytest.mark.parametrize("lines, reason", [
    (["Error: Not logged in. Run `codex login` or set CODEX_API_KEY.\n"], "signed-out"),
    (["You've hit your usage limit.\n"], "exhausted"),
    (["You've hit your usage limit. Upgrade to Plus to continue.\n"], "cannot-run"),
    (["something else broke\n"], "cannot-run"),
    ([event(type="item.completed", item={"type": "command_execution", "exit_code": 1,
                                         "aggregated_output": "bwrap: No permissions to create a new namespace\n"}),
      *finished("{}", {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1})], "sandbox"),
])
def test_refused_codex_call_exits_9_and_names_the_reason(tmp_path, lines, reason):
    result, folder = call(tmp_path, lines)
    written = json.loads((folder / "unavailable.json").read_text())
    assert (result.exit, written["reason"]) == (9, reason)
