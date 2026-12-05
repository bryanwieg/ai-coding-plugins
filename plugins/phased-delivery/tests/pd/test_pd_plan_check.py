"""O2: python3 -m pd.cli.plan_check checks and renders a plan as plan-check.py does."""

import copy
import importlib.util
import inspect
import json
import re
from pathlib import Path
import shutil
import subprocess
import sys

from pd.services.plan_check import check, render_plan
import test_plan_check as plan_tests

TESTS = Path(__file__).resolve().parents[1]
SCRIPT = TESTS.parent / "scripts" / "plan-check.py"
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "plan"
# the old plan-check.py body's outputs on these plans, captured before it went; {root} and {base} stand for the
# temporary repository and its base commit
OLD = json.loads((Path(__file__).resolve().parent / "fixtures" / "plan_check_old.json").read_text())
# the packet, pack and relocate modes are phase 02's; their scenarios run against pd there
OTHER_MODES = ("--packet", "--pack", "--relocate", "packet(", "pack(", "relocate(")
VARIANTS = [[], ["--outline"], ["--phase", "01"]]
LOAD_NEEDS = re.compile(r"(?m)^(Load: .*?)span \d+, (.*?); needs \S+$")


def old_tests(name):
    spec = importlib.util.spec_from_file_location(f"old_{name}", TESTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def arguments(f):
    """The keyword arguments of each case of f; shortcut: one parametrize mark, as the old tests have."""
    marks = [m for m in getattr(f, "pytestmark", []) if m.name == "parametrize"]
    if not marks:
        return [{}]
    names, rows = marks[0].args
    return [dict(zip([n.strip() for n in names.split(",")], row)) for row in rows]


def scenarios(module):
    """(name, function, arguments) of each check-mode test of module that starts a script as a process."""
    functions = {n: f for n, f in vars(module).items() if inspect.isfunction(f) and f.__module__ == module.__name__}
    starters = [f"{n}(" for n, f in functions.items() if "subprocess" in inspect.getsource(f)] + ["subprocess"]
    for name, f in functions.items():
        source = inspect.getsource(f)
        if name.startswith("test_") and any(w in source for w in starters) and not any(w in source for w in OTHER_MODES):
            yield from ((name, f, args) for args in arguments(f))


def failures(module, root):
    failed = []
    for i, (name, f, args) in enumerate(scenarios(module)):
        tmp = root / str(i)
        tmp.mkdir(parents=True)
        try:
            f(tmp, **args)
        except Exception as e:  # every scenario runs, so the report names each that fails
            failed.append(f"{name} {sorted(args.items())[:1]}: {e!r}"[:400])
    return failed


def unloaded(text):
    """text with each Load line's span and needs, and each comprehension need, left out: pd counts only a stage's
    own substantive files as its modules."""
    return re.sub(r"comprehension:\d", "comprehension:_", LOAD_NEEDS.sub(r"\1\2", text))


def unloaded_all(value):
    """value with each string in it unloaded."""
    if isinstance(value, str):
        return unloaded(value)
    if isinstance(value, dict):
        return {k: unloaded_all(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unloaded_all(v) for v in value]
    return value


def rendered(root):
    return {f.relative_to(root).as_posix(): f.read_bytes() for f in sorted(root.glob("plan/**/*.md"))}


def old(name, root, base=""):
    """The captured old output name, unloaded, with the temporary root and base commit put back in."""
    text = json.dumps(OLD[name]).replace("{root}", json.dumps(str(root))[1:-1]).replace("{base}", base)
    return unloaded_all(json.loads(text))


def texts(files):
    return {name: data.decode() for name, data in files.items()}


def fixture_outputs(root, args):
    shutil.copytree(FIXTURE, root / "plan")
    p = subprocess.run([sys.executable, str(SCRIPT), str(root / "plan"), "--repo", str(root), *args],
                       capture_output=True, text=True)
    return [p.stdout, p.returncode, texts(rendered(root))]


def plan_outputs(root, args):
    root.mkdir(parents=True)
    return [list(plan_tests.run(root, plan_tests.FILES, *args)), texts(rendered(root))]


def test_same_check_output(tmp_path):
    for k, args in enumerate(VARIANTS):
        assert unloaded_all(fixture_outputs(tmp_path / f"f{k}", args)) == old("fixture", tmp_path / f"f{k}")[k], args
        assert unloaded_all(plan_outputs(tmp_path / f"p{k}", args)) == old("plan", tmp_path / f"p{k}")[k], args


def two_phases():
    """The old tests' plan with a docs phase 02 whose stage cites a missing file: a check renders phase 01 only."""
    f = copy.deepcopy(plan_tests.FILES)
    f["plan.json"]["phases"] = [{**f["plan.json"]["phases"][0], "kind": "work"},
                                {"phase": "02", "dir": "02-more", "name": "more", "kind": "docs", "depends_on": ["01"]}]
    for sid in ("01.1", "01.2"):
        plan_tests.brief(f, sid)["kind"] = "skeleton"
    late = plan_tests.stage("docs", "first", "under 30",
                            [{"path": "docs/limit.md", "action": "create", "role": "says the limit"}], [], [])
    late["brief"]["context"]["code_read"] = [{"where": "app/nowhere.py:1", "fact": "f", "shows": "s"}]
    return {**f, "02-more/phase.json": plan_tests.PHASE, "02-more/02.1.json": late}


def cleared(root):
    """The rendered files under root, which it then deletes."""
    found = rendered(root)
    for f in root.glob("plan/**/*.md"):
        f.unlink()
    return found


def test_render_matches(tmp_path):
    plan = tmp_path / "plan"
    _, _, summary = plan_tests.run(tmp_path, two_phases())
    captured = old("render", tmp_path)
    assert unloaded_all(texts(cleared(tmp_path))) == captured["checked"]
    checked = check(str(plan), str(tmp_path), {"spec": str(tmp_path / "spec.md"), "design": None}, False, None)
    assert summary["rendered"] == ["01-rate-limit/phase.md", "plan.md"]
    assert (checked.rendered, unloaded_all(texts(cleared(tmp_path)))) == (summary["rendered"], captured["checked"])
    assert render_plan(str(plan)) == captured["paths"]
    assert unloaded_all(texts(rendered(tmp_path))) == captured["rendered"]
    assert "02-more/phase.md" in "".join(captured["rendered"])


def test_tier_lines(tmp_path):
    offered = [{"id": m, "efforts": ["medium", "high"]} for m in ("haiku", "sonnet", "opus")]
    files = copy.deepcopy(plan_tests.FILES)
    for f in plan_tests.brief(files, "01.2")["files"]:  # a substantive edit, so 01.2 needs comprehension 1
        f["lines"] = "30-150" if f["action"] == "edit" else f["lines"]
    files = {**files, "models-available.json": {"tool": "claude", "subagent_model_choice": "allowed",
                                                           "models": offered}}
    code, rows, _ = plan_tests.run(tmp_path, files)
    phase_md = (tmp_path / "plan" / plan_tests.P1 / "phase.md").read_text()
    assert code == 0, rows
    assert "| Stage | Goal | Needs | Tier | Order | Status | Kind |" in phase_md
    assert "| coding:0,comprehension:1,context:0,thinking:1 | sonnet high | after 01.1 |" in phase_md
    assert "\nTiers: 0: 1, 1: 1; estimated build cost: 11\n" in phase_md
    assert [(x["where"], x["level"], x["msg"]) for x in rows if x["kind"] == "tier-near"] == [
        ("01.2", "warning", "stage 01.2 routes to tier 1; tier 0 meets its needs but for comprehension, one level short")]
