"""planner_call against the fake claude in a temporary repository: the read-only planning call, its structured
output, its fixed prompt prefix and the undo of what it changed."""
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_run_throughs import fake_env, git

from pd.data.plan import layer_schema
from pd.effects.models import NAVIGATION, Models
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
    prefix = "\n".join(Path(p).read_text() for p in PLANNING_GUIDES) + Path(NAVIGATION).read_text()
    assert [Path(option(a, "--append-system-prompt-file")).read_text() for a in argvs] == [prefix, prefix]
    assert [json.loads(option(a, "--json-schema")) for a in argvs] == [layer_schema("plan"), layer_schema("outline")]
    assert {option(a, "--tools") for a in argvs} == {"Read,Grep,Glob,LSP"}
    runs = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    assert [(r["layer"], r["phase"], r["role"], r["cache_read"], r["result"]) for r in runs] == \
        [("plan", None, "plan", 700, "accepted"), ("outline", "01", "outline", 900, "accepted")]
    feed = capsys.readouterr().err  # each call's progress.log is followed into the feed
    assert "[plan-opus-h] thinking: fake thinking" in feed and "[outline-01-opus-h] thinking: fake thinking" in feed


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


def test_each_step_session_mode_and_part(ctx, monkeypatch):
    """A draft starts a new session, an items and a retry step fork it with the draft's pair, and each step is
    accepted only with its own part, an items step's draft part beside its answers included."""
    draft_ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"], "step": "draft"}
    steps = [{"structured": {"reader_answers": []}}, {"structured": {"plan": PLAN}},
             {"structured": {"plan": PLAN}}, {"structured": {"plan": PLAN, "reader_answers": []}},
             {"structured": {"reader_answers": []}}, {"structured": {"plan": PLAN}}]
    [wrong, draft], _ = run(ctx, monkeypatch, steps, [draft_ask, draft_ask])
    fork = {**draft_ask, "after": draft["folder"]}
    found = [planner_call(ctx, {**fork, "step": s}, PAIR) for s in ("items", "items", "retry", "retry")]
    argvs = [json.loads(x) for x in (Path(ctx.top).parent / "steps.json.calls").read_text().splitlines()]
    assert [f["result"] for f in [wrong, draft, *found]] == ["error", "accepted", "error", "accepted", "error",
                                                               "accepted"]
    new = [option(a, "--session-id") for a in argvs[:2]]
    assert new[0] != new[1] and draft["session_id"] == new[1]
    assert all("--no-session-persistence" not in a and "--resume" not in a for a in argvs[:2])
    assert all(option(a, "--resume") == new[1] and "--fork-session" in a and "--session-id" not in a
               for a in argvs[2:])
    for name in ("--json-schema", "--model", "--effort", "--tools"):
        assert len({option(a, name) for a in argvs}) == 1, name
    # each call folder keeps its own system.md; the prompt cache needs the same text, not the same path
    assert len({Path(option(a, "--append-system-prompt-file")).read_text() for a in argvs}) == 1
    runs = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    assert [(r["step"], r["session"]) for r in runs] == [
        ("draft", new[0]), ("draft", new[1]), *[(s, new[1]) for s in ("items", "items", "retry", "retry")]]
    assert {f["session_id"] for f in found} == {new[1]}
    names = [Path(f["folder"]).name.split("-", 1)[1] for f in [wrong, draft, *found]]
    assert names == ["plan", "plan", "plan-items", "plan-items", "plan-retry", "plan-retry"]


def test_stalled_items_step_forks_again_from_the_draft(ctx, monkeypatch):
    """A stalled items step's rerun forks from the draft's folder again, the stalled try its own run, and the
    rerun's own cost is taken against the draft's totals, not the stalled try's."""
    draft_ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"], "step": "draft"}
    steps = [{"structured": {"plan": PLAN}, "cost": 0.30},
             {"structured": {"reader_answers": []}, "cost": 0.50, "exit": 7},
             {"structured": {"reader_answers": []}, "cost": 0.34}]
    [draft], _ = run(ctx, monkeypatch, steps, [draft_ask])
    items = planner_call(ctx, {**draft_ask, "step": "items", "after": draft["folder"]}, PAIR)
    argvs = [json.loads(x) for x in (Path(ctx.top).parent / "steps.json.calls").read_text().splitlines()]
    assert [option(a, "--resume") for a in argvs[1:]] == [draft["session_id"]] * 2
    assert items["result"] == "accepted" and items["cost"] == pytest.approx(0.04)
    assert Path(f"{items['folder']}.stalled-1").is_dir()
    runs = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    assert [(r["step"], r["result"], r["session"]) for r in runs] == [
        ("draft", "accepted", draft["session_id"]), ("items", "stalled", draft["session_id"]),
        ("items", "accepted", draft["session_id"])]
    assert runs[2]["cost"] == pytest.approx(0.04)


def test_stalled_draft_rerun_takes_a_new_session_id(ctx, monkeypatch):
    """A stalled draft's rerun starts a session with an id other than the stalled try's."""
    ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"], "step": "draft"}
    steps = [{"structured": {"plan": PLAN}, "exit": 7}, {"structured": {"plan": PLAN}}]
    [found], argvs = run(ctx, monkeypatch, steps, [ask])
    stalled, rerun = (option(a, "--session-id") for a in argvs)
    assert stalled != rerun and found["session_id"] == rerun and found["result"] == "accepted"
    runs = json.loads((Path(ctx.plan_dir) / "planning.json").read_text())["runs"]
    assert [(r["result"], r["session"]) for r in runs] == [("stalled", stalled), ("accepted", rerun)]


def test_a_fork_forks_again_from_its_own_folder(ctx, monkeypatch):
    """A retry after an items step forks the items step's own session, itself a fork of the draft's."""
    draft_ask = {"layer": "plan", "phase": None, "stage": None, "inputs": ["- Layer: plan"], "step": "draft"}
    steps = [{"structured": {"plan": PLAN}, "cost": 0.30}, {"structured": {"reader_answers": []}, "cost": 0.34},
             {"structured": {"plan": PLAN}, "cost": 0.40}]
    [draft], _ = run(ctx, monkeypatch, steps, [draft_ask])
    items = planner_call(ctx, {**draft_ask, "step": "items", "after": draft["folder"]}, PAIR)
    retry = planner_call(ctx, {**draft_ask, "step": "retry", "after": items["folder"]}, PAIR)
    argvs = [json.loads(x) for x in (Path(ctx.top).parent / "steps.json.calls").read_text().splitlines()]
    forked = json.loads((Path(items["folder"]) / "session.json").read_text())["id"]
    assert re.fullmatch(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", forked)
    assert forked != draft["session_id"]
    assert option(argvs[2], "--resume") == forked and "--fork-session" in argvs[2]
    assert retry["result"] == "accepted"
