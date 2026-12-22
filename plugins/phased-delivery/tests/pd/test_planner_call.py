"""planner_call against the fake claude in a temporary repository: the session a stalled draft's rerun takes."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_run_throughs import fake_env, git

from pd.effects.models import Models
from pd.effects.system import Clock, Git, Runner
from pd.services.models import Routing
from pd.services.planner_call import planner_call
from pd.services.tools import RunTools

TABLE = Path(__file__).resolve().parents[2] / "models.json"
PAIR = {"name": "opus high", "model": "opus", "effort": "high", "step": 2, "premium": False, "cap_usd": 5.0}
PLAN = {"phases": []}


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    """A repository with app/views.py committed and an empty plan folder; the call's context for that folder."""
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
                           models=Models(runner, clock, str(top)), clock=clock, tools=tools,
                           routing=Routing(plan, plan, str(TABLE), False, work, tools))


def run(ctx, monkeypatch, steps, asks):
    """planner_call of each ask at pair with the fake claude taking steps: the results and each call's arguments."""
    for k, v in fake_env(Path(ctx.top), steps).items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(ctx.top)
    found = [planner_call(ctx, ask, PAIR) for ask in asks]
    calls = Path(ctx.top).parent / "steps.json.calls"
    return found, [json.loads(x) for x in calls.read_text().splitlines()]


def option(argv, name):
    return argv[argv.index(name) + 1]


def test_stalled_draft_rerun_takes_a_new_session_id(ctx, monkeypatch):
    """A stalled draft's rerun starts a session with an id other than the stalled try's."""
    ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"], "step": "draft"}
    steps = [{"structured": {"plan": PLAN}, "exit": 7}, {"structured": {"plan": PLAN}}]
    [found], argvs = run(ctx, monkeypatch, steps, [ask])
    stalled, rerun = (option(a, "--session-id") for a in argvs)
    assert stalled != rerun and found["session_id"] == rerun and found["result"] == "accepted"
    runs = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    assert [(r["result"], r["session"]) for r in runs] == [("stalled", stalled), ("accepted", rerun)]


@pytest.mark.parametrize("kept, structured, result", [
    (True, {"item_answers": []}, "accepted"),   # the caller keeps the failed brief: the answers alone are enough
    (True, {"brief": {}}, "accepted"),
    (False, {"item_answers": []}, "error"),     # no brief kept: a retry has to return one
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
