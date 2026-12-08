"""planner_call against the fake claude in a temporary repository: the read-only planning call, its structured
output, its fixed prompt prefix and the undo of what it changed."""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_run_throughs import fake_env, git

from pd.data.plan import layer_schema
from pd.effects.models import Models
from pd.effects.system import Clock, Git, Runner
from pd.services.models import Routing
from pd.services.planner_call import PLANNING_GUIDES, planner_call

TABLE = Path(__file__).resolve().parents[2] / "models.json"
PAIR = {"name": "opus high", "model": "opus", "effort": "high", "tier": 2, "premium": False, "cap_usd": 5.0}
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
    return SimpleNamespace(plan_dir=plan, top=str(top), work=str(tmp_path / "work"), git=Git(str(top), runner),
                           models=Models(runner, clock, str(top)), clock=clock,
                           routing=Routing(plan, plan, str(TABLE), False, str(tmp_path / "work")))


def run(ctx, monkeypatch, steps, asks):
    """planner_call of each ask with the fake claude taking steps: the results and each call's arguments."""
    for k, v in fake_env(Path(ctx.top), steps).items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(ctx.top)
    found = [planner_call(ctx, ask, PAIR) for ask in asks]
    calls = Path(ctx.top).parent / "steps.json.calls"
    return found, [json.loads(x) for x in calls.read_text().splitlines()]


def option(argv, name):
    return argv[argv.index(name) + 1]


def test_structured_output_and_prefix(ctx, monkeypatch, capsys):
    asks = [{"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"]},
            {"layer": "outline", "phase": "01", "stage": None, "inputs": ["- Layer: outline", "- Phase: 01"]}]
    outline = {"phase": {}, "stages": []}
    found, argvs = run(ctx, monkeypatch, [{"structured": {"plan": PLAN}, "cache_read": 700},
                                          {"structured": outline, "cache_read": 900}], asks)
    assert [(f["result"], f["output"], f["cache_read"], f["outside"]) for f in found] == \
        [("accepted", {"plan": PLAN}, 700, []), ("accepted", outline, 900, [])]
    prefix = "\n".join(Path(p).read_text() for p in PLANNING_GUIDES)
    assert [Path(option(a, "--append-system-prompt-file")).read_text() for a in argvs] == [prefix, prefix]
    assert [json.loads(option(a, "--json-schema")) for a in argvs] == [layer_schema("plan"), layer_schema("outline")]
    assert {option(a, "--tools") for a in argvs} == {"Read,Grep,Glob,LSP"}
    runs = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    assert [(r["layer"], r["phase"], r["role"], r["cache_read"], r["result"]) for r in runs] == \
        [("plan", None, "plan", 700, "accepted"), ("outline", "01", "outline", 900, "accepted")]
    feed = capsys.readouterr().err  # each call's progress.log is followed into the feed
    assert "[plan] thinking: fake thinking" in feed and "[outline-01] thinking: fake thinking" in feed


def test_boundary_and_plan_files_restored(ctx, monkeypatch):
    (Path(ctx.top) / "notes.txt").write_text("mine\n")  # changed before the call: left as it is
    step = {"files": {"app/views.py": "changed\n", "app/new.py": "x\n", "notes.txt": "theirs\n",
                      "plan/plan.json": "{\"phases\": 1}\n", "plan/01-x/phase.json": "{}\n"},
            "structured": {"plan": PLAN}}
    ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"]}
    [found], _ = run(ctx, monkeypatch, [step], [ask])
    assert found["result"] == "rejected"
    assert found["outside"] == ["app/new.py", "app/views.py", "plan/01-x/phase.json", "plan/plan.json"]
    top = Path(ctx.top)
    assert (top / "app" / "views.py").read_text() == "def login():\n    return render()\n"
    assert not (top / "app" / "new.py").exists() and not (top / "plan" / "01-x" / "phase.json").exists()
    assert (top / "plan" / "plan.json").read_text() == "{}\n"
    assert (top / "notes.txt").read_text() == "theirs\n"
    [recorded] = json.loads((top / "plan" / "planning.json").read_text())["runs"]
    assert (recorded["result"], recorded["outside"]) == ("rejected", found["outside"])


def test_output_without_its_answer_is_an_error(ctx, monkeypatch):
    ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"]}
    [found], _ = run(ctx, monkeypatch, [{"structured": {}}], [ask])
    assert found["result"] == "error"
