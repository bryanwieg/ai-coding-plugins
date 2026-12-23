"""Models.call on a codex pair: the typed answer and usage of a finished turn, the own usage of a resumed or
forked step, no subagents, the watchdog's stop, a refusal, a failed command's feed line."""

import json
import shlex
from types import SimpleNamespace

import pytest

from pd.effects import codex
from pd.effects.fakes import FakeClock, FakeRunner, Spawn
from pd.effects.models import Models
from pd.effects.system import Completed

THREAD = "4bae852f-0855-43b9-96a3-b4eeb566ff5c"
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
PAIR = {"tool": "codex", "model": "gpt-6.2-sol", "effort": "medium", "cap_usd": 3.0, "price_in": 2.0,
        "price_cached_in": 0.1, "price_out": 10.0, "json_schema": SCHEMA}
LIMITS = {"background": 1800.0, "command": 900.0, "model": 300.0, "hung": 1800.0}


def event(**fields):
    return json.dumps(fields) + "\n"


STARTED = event(type="thread.started", thread_id=THREAD)
NOT_OFFERED = "The 'gpt-0.0-nonexistent' model is not supported when using Codex with a ChatGPT account."


def finished(text, usage):
    message = {"id": "m1", "type": "agent_message", "text": text, "phase": "final_answer"}
    return [event(type="item.completed", item=message), event(type="turn.completed", usage=usage)]


def call(tmp_path, lines, pair=PAIR, name="call"):
    clock = FakeClock(1000.0)
    runner = FakeRunner(clock, [Spawn(lines), Completed(0, "", "")])
    folder = tmp_path / name
    folder.mkdir()
    result = Models(runner, clock, str(tmp_path)).call("build", ["- Stage: 02.1"], None, pair, str(folder), LIMITS)
    return result, folder


def test_typed_answer_and_usage_of_a_finished_turn(tmp_path):
    usage = {"input_tokens": 1000000, "cached_input_tokens": 400000, "output_tokens": 500000}
    result, _ = call(tmp_path, [STARTED, *finished('{"ok": true}', usage)])
    assert (result.exit, result.structured) == (0, {"ok": True})
    assert (result.cost, result.output_tokens, result.cache_read) == (6.24, 500000, 400000)


def test_cached_input_is_charged_at_its_own_price(tmp_path):
    # a real build call on gpt-6.2-sol: the dashboard's price for it was $0.12, the uncached price gave $0.33
    usage = {"input_tokens": 144429, "cached_input_tokens": 112768, "output_tokens": 4441}
    result, _ = call(tmp_path, [STARTED, *finished("{}", usage)])
    assert result.cost == 0.12


def step(tmp_path, name, session, usage, thread=THREAD):
    """The result and session.json totals of one session step whose turn.completed reports usage."""
    used = dict(zip(("input_tokens", "cached_input_tokens", "output_tokens"), usage))
    lines = [event(type="thread.started", thread_id=thread), *finished("{}", used)]
    result, folder = call(tmp_path, lines, {**PAIR, "session": session}, name)
    return result, json.loads((folder / "session.json").read_text())["totals"]


def test_resumed_and_forked_steps_count_their_own_usage(tmp_path):
    # the running totals codex-cli 0.179.0 printed for three one-line turns of one thread and a fork after two
    new, _ = step(tmp_path, "1", {"mode": "new"}, (13243, 0, 19))
    resumed, totals = step(tmp_path, "2", {"mode": "resume", "after": str(tmp_path / "1")}, (26564, 13240, 42))
    fork = {"mode": "fork", "after": str(tmp_path / "2")}
    forked, forked_totals = step(tmp_path, "3", fork, (39968, 13240, 71), "5bae852f-0855-43b9-96a3-b4eeb566ff5c")
    assert [(r.tokens, r.output_tokens, r.cache_read) for r in (new, resumed, forked)] == [
        (13262, 19, 0), (13344, 23, 13240), (13433, 29, 0)]
    assert (totals["tokens"], totals["output_tokens"], totals["cache_read"]) == (26606, 42, 13240)
    assert forked_totals["tokens"] == 40039
    # each step's dollars are its own, and the session's the sum
    own = [(13243 * 2 + 19 * 10) / 1e6, (13321 - 13240) * 2 / 1e6 + 13240 * 0.1 / 1e6 + 23 * 10 / 1e6,
           (13404 * 2 + 29 * 10) / 1e6]
    assert totals["cost"] == pytest.approx(own[0] + own[1])
    assert forked_totals["cost"] == pytest.approx(sum(own))


def test_step_after_totals_it_cannot_subtract_has_unknown_usage(tmp_path):
    # a session.json of 0.64.0 summed each step's running total, so its totals can exceed the thread's
    step(tmp_path, "1", {"mode": "new"}, (13243, 0, 19))
    record = tmp_path / "1" / "session.json"
    held = json.loads(record.read_text())
    record.write_text(json.dumps({**held, "totals": {**held["totals"], "tokens": 90000}}))
    result, totals = step(tmp_path, "2", {"mode": "resume", "after": str(tmp_path / "1")}, (26564, 13240, 42))
    assert (result.exit, result.tokens, result.cost) == (0, "unknown", "unknown")
    assert (totals["tokens"], totals["cost"]) == (26606, "unknown")


@pytest.mark.parametrize("mode, given", [(None, 1), ("new", 1), ("resume", 0), ("fork", 0)])
def test_a_new_codex_thread_gets_no_subagents(tmp_path, mode, given):
    # codex-cli 0.179.0 keeps the choice for a thread's later steps, and exits 1 when they are given the option
    cmd = codex.command(PAIR, SimpleNamespace(mode=mode, parent=THREAD), "workspace-write", str(tmp_path), str(tmp_path))
    assert cmd.count("--no-subagents") == given


def test_stalled_codex_call_ends_with_the_watchdog_exit(tmp_path):
    result, folder = call(tmp_path, [STARTED, 400.0])
    assert result.exit == 7 and (folder / "stalled").exists()
    check = (folder / "stall.md").read_text().split("## What to check")[1]
    assert "codex sign-in" in check and "laude" not in check


@pytest.mark.parametrize("lines, reason", [
    (["Error: Not logged in. Run `codex login` or set CODEX_API_KEY.\n"], "signed-out"),
    (["You've hit your usage limit.\n"], "exhausted"),
    (["You've hit your usage limit. Upgrade to Plus to continue.\n"], "cannot-run"),
    (["something else broke\n"], "cannot-run"),
    ([STARTED, event(type="error", message=NOT_OFFERED), event(type="turn.failed", error={"message": NOT_OFFERED})],
     "model-refused"),
    ([event(type="item.completed", item={"type": "command_execution", "exit_code": 1,
                                         "aggregated_output": "bwrap: No permissions to create a new namespace\n"}),
      *finished("{}", {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1})], "sandbox"),
])
def test_refused_codex_call_exits_9_and_names_the_reason(tmp_path, lines, reason):
    result, folder = call(tmp_path, lines)
    written = json.loads((folder / "unavailable.json").read_text())
    assert (result.exit, written["reason"]) == (9, reason)


def test_sandbox_diagnostic_printed_by_a_successful_command_keeps_the_call(tmp_path):
    printed = event(type="item.completed", item={"type": "command_execution", "exit_code": 0,
                                                 "aggregated_output": "bwrap: No permissions to create a new namespace\n"})
    usage = {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}
    result, folder = call(tmp_path, [STARTED, printed, *finished('{"ok": true}', usage)])
    assert (result.exit, (folder / "unavailable.json").exists()) == (0, False)


CHECKS = """[check-01.1-script] $ pytest tests/a.py
[check-01.1-script] exit 0
[check-01.1-script] $ pytest tests/b.py
[check-01.1-script] E   assert 1 == 2
[check-01.1-script] exit 1
[check-01.1-script] $ pytest tests/c.py
[check-01.1-script] exit 0
"""


@pytest.mark.parametrize("command, code, output, said", [
    ("cat a.md && rg --files -g AGENTS.md", 1, "# Conventions\n", []),
    ("rg '(' src", 2, "regex parse error\n", ["command exit 2: regex parse error"]),
    ("cat a.md b.md", 1, "# Conventions\n" * 40 + "cat: b.md: No such file\n", ["cat: b.md: No such file"]),
    ("python3 -m pd.cli.build_check checks plan 01.1", 1, CHECKS,
     ["command exit 1: check failed: pytest tests/b.py"]),
    ("make", None, "not started", ["tool error: not started"]),
], ids=["search-found-nothing", "search-failed", "end-of-output", "failed-check", "not-run"])
def test_feed_says_what_failed_in_a_codex_command(tmp_path, command, code, output, said):
    item = {"id": "c1", "type": "command_execution", "command": f"/bin/bash -lc {shlex.quote(command)}",
            "exit_code": code, "aggregated_output": output}
    _, folder = call(tmp_path, [STARTED, event(type="item.completed", item=item)])
    lines = [line for line in (folder / "progress.log").read_text().splitlines()
             if "command exit" in line or "tool error" in line]
    assert len(lines) == len(said) and all(line.endswith(end) for line, end in zip(lines, said))
