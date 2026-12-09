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


def run(ctx, monkeypatch, steps, asks, pair=PAIR):
    """planner_call of each ask at pair with the fake claude taking steps: the results and each call's arguments."""
    for k, v in fake_env(Path(ctx.top), steps).items():
        monkeypatch.setenv(k, v)
    monkeypatch.chdir(ctx.top)
    found = [planner_call(ctx, ask, pair) for ask in asks]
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


@pytest.mark.xfail(strict=True, reason="02.2 runs each step in the draft's session")
def test_step_usage_is_the_steps_own(ctx, monkeypatch):
    """O6: the items step's run records its own usage, the difference from the draft's cumulative totals, both runs
    carry the draft's session, and the items call's budget is the draft's cost plus the cap."""
    pair = {**PAIR, "cap_usd": 1.0}
    steps = [{"structured": {"plan": PLAN}, "cost": 0.30, "cache_read": 1000},
             {"structured": {"reader_answers": []}, "cost": 0.34, "cache_read": 20000}]
    draft_ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"], "step": "draft"}
    [draft], _ = run(ctx, monkeypatch, steps, [draft_ask], pair)
    items_ask = {**draft_ask, "inputs": ["- Layer: plan", "- Step: items", "- Items:"], "step": "items",
                 "after": draft["folder"]}
    planner_call(ctx, items_ask, pair)
    argvs = [json.loads(x) for x in (Path(ctx.top).parent / "steps.json.calls").read_text().splitlines()]
    first, second = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    assert [(r["step"], r["session"]) for r in (first, second)] == [("draft", draft["session_id"]),
                                                                       ("items", draft["session_id"])]
    assert draft["session_id"]
    assert second["cost"] == pytest.approx(0.04)
    assert second["cache_read"] == 20000 - first["cache_read"] and second["cache_read"] > 0
    assert second["tokens"] == 20125 - first["tokens"]  # the fake's 100 input, 5 output, 20 written and cache read
    assert float(option(argvs[1], "--max-budget-usd")) == pytest.approx(1.3)
