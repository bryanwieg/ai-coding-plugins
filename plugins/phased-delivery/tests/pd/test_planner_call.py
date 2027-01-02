import json
import shlex
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_run_plan import LEVEL1, base, plan, repo  # noqa: F401  (base and repo are fixtures)
from test_run_throughs import fake_env, git

from pd.effects.models import Models
from pd.effects.system import Clock, Git, Runner
from pd.services.models import Routing
from pd.services.planner_call import planner_call
from pd.services.tools import RunTools

TABLE = Path(__file__).resolve().parents[2] / "models.json"
PAIR = {"name": "opus high", "model": "opus", "effort": "high", "step": 2, "premium": False, "cap_usd": 5.0,
        "tool": "claude-code",
        "split": {"tool": "claude-code", "figures": {"claude-code": None, "codex": None},
                  "override": False, "kept": False, "unavailable": None}}
PLAN = {"phases": []}


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))  # no status line reading
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    top = tmp_path / "repo"
    (top / "app").mkdir(parents=True)
    (top / "plan").mkdir()
    (top / "app" / "views.py").write_text("def login():\n    return render()\n")
    (top / "plan" / "plan.json").write_text("{}\n")
    git(top, "init", "-q")
    git(top, "add", ".")
    git(top, "commit", "-q", "-m", "base")
    (tmp_path / "work").mkdir()
    runner, clock = Runner(), Clock()
    plan = str(top / "plan")
    work = str(tmp_path / "work")
    tools = RunTools(str(top / "plan" / "models-available.json"), str(TABLE), work, clock)
    return SimpleNamespace(plan_dir=plan, top=str(top), work=work, git=Git(str(top), runner),
                           args=SimpleNamespace(spec=None, design=None),
                           models=Models(runner, clock, str(top)), clock=clock, tools=tools,
                           routing=Routing(plan, plan, str(TABLE), False, work, tools))


def run(ctx, monkeypatch, steps, asks):
    for k, v in fake_env(Path(ctx.top), steps).items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(ctx.top)
    found = [planner_call(ctx, ask, PAIR) for ask in asks]
    calls = Path(ctx.top).parent / "steps.json.calls"
    return found, [json.loads(x) for x in calls.read_text().splitlines()]


def option(argv, name):
    return argv[argv.index(name) + 1]


@pytest.mark.parametrize("kept, structured, result", [
    (True, {"item_answers": []}, "accepted"),
    (True, {"brief": {}}, "accepted"),
    (False, {"item_answers": []}, "error"),
    (True, {}, "error"),
])
def test_brief_retry_may_return_the_answers_alone_only_with_a_kept_brief(ctx, monkeypatch, kept, structured, result):
    ask = {"layer": "brief", "phase": "01", "stage": "01.1", "inputs": ["- Layer: brief"], "step": "retry",
           "kept": kept}
    [found], _ = run(ctx, monkeypatch, [{"structured": structured}], [ask])
    assert found["result"] == result


def test_planning_call_may_not_read_the_plan_runs_or_the_work_folder(ctx, monkeypatch):
    ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"], "step": "draft"}
    _, [argv] = run(ctx, monkeypatch, [{"structured": {"plan": PLAN}}], [ask])
    denied = json.loads(option(argv, "--settings"))["permissions"]["deny"]
    folders = [(Path(ctx.work).absolute(), "[0-9]*"), (Path(ctx.plan_dir).absolute() / "runs", "*/*/[0-9]*")]
    named = [f"Read(/{folder}/{glob}/**)" for folder, glob in folders]
    real = [f"Read(/{folder.resolve()}/{glob}/**)" for folder, glob in folders]
    kept = Path(ctx.plan_dir).absolute() / "runs" / "sessions"
    sessions = [f"Read(/{kept}/**)", f"Read(/{kept.resolve()}/**)"]
    assert denied == list(dict.fromkeys([*named, *real, *sessions]))
    assert not any("claude-config" in rule or rule.endswith("/runs/**") for rule in denied)


CODEX = {**PAIR, "name": "gpt-6.2-sol medium", "tool": "codex", "model": "gpt-6.2-sol", "effort": "medium",
         "price_in": 2.0, "price_cached_in": 0.1, "price_out": 10.0, "split": {**PAIR["split"], "tool": "codex"}}


def codex_call(ctx, monkeypatch, layer, answer, commands=(), act=""):
    """The fake codex really runs the shell line act; each (command, output) of commands it only reports as run."""
    top = Path(ctx.top)
    ran_ = [{"id": f"c{n}", "type": "command_execution", "command": command, "aggregated_output": output,
             "exit_code": 0} for n, (command, output) in enumerate(commands)]
    said = {"id": "m", "type": "agent_message", "text": json.dumps(answer), "phase": "final_answer"}
    usage = {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}
    events = [{"type": "thread.started", "thread_id": "4bae852f-0855-43b9-96a3-b4eeb566ff5c"},
              *({"type": kind, "item": item} for item in ran_ for kind in ("item.started", "item.completed")),
              {"type": "item.completed", "item": said}, {"type": "turn.completed", "usage": usage}]
    bin_dir = top.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    (top.parent / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    (bin_dir / "codex").write_text(f"#!/bin/sh\ncat >/dev/null\n{act}\ncat {shlex.quote(str(top.parent / 'events.jsonl'))}\n")
    (bin_dir / "codex").chmod(0o755)
    monkeypatch.setenv("PATH", str(bin_dir), prepend=":")
    monkeypatch.setenv("CODEX_HOME", str(top.parent / "codex-home"))
    monkeypatch.setenv("CODEX_BUILD_SANDBOX", "workspace-write")
    ask = {"layer": layer, "phase": None, "stage": None, "inputs": [f"- Layer: {layer}"], "step": "draft"}
    return planner_call(ctx, ask, CODEX)


@pytest.mark.parametrize("command, path", [
    ("cat plan/runs/sess'ions'/x", "plan/runs/sessions/x"),
    ("cat alias/x", "alias/x"),
], ids=["quoted-parts", "symlink"])
def test_codex_planning_call_that_reads_a_denied_path_is_rejected(ctx, monkeypatch, command, path):
    top = Path(ctx.top)
    (top / "plan/runs/sessions").mkdir(parents=True)
    (top / "plan/runs/sessions/x").write_text("data\n")
    (top / "alias").symlink_to(top / "plan/runs/sessions")
    codex_call(ctx, monkeypatch, "architecture", {"findings": []}, [(command, "data\n")])
    [run_] = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    assert (run_["result"], run_["outside"]) == ("rejected", [str(top / path)])


def test_failed_restore_halts_the_planning_run(repo):  # noqa: F811
    commands = ["echo call >> app/views.py", "echo new > app/new.py", "git add app/views.py app/new.py",
                "touch .git/index.lock"]
    found = plan(repo, [{**LEVEL1, "run": commands}])
    output = found.stdout + found.stderr
    assert found.returncode == 10 and "build-error" in output
    assert len((repo.parent / "steps.json.calls").read_text().splitlines()) == 1
    [backup] = (repo / ".git").glob("pd-base-*")
    assert all(part in output for part in ("app/views.py", "app/new.py", str(backup.resolve())))
