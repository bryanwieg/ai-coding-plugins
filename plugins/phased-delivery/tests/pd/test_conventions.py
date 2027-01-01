import json
import os
import subprocess
import sys

import pytest

from pd.data.plan import SCHEMAS, schema
from pd.rules import routing as rules
from pd.services import models
from pd.services.tools import RunTools
from test_routing_service import AVAILABLE, TABLE, plan
from test_run_throughs import (BRIEF_REVIEW, BUILD, BUILD_ONE, HAPPY, PHASE, PLAN_DIR, PLUGIN, REVIEW, REVISED_NOTHING,
                               STAGE_REVIEW, STAGES, build_report, drive, git, make_repo, read, revise_report, stage,
                               subjects)

TOP_NEEDS = {"comprehension": 2, "context": 2, "thinking": 3}


def test_reply_text_does_not_change_the_run(tmp_path):
    """Guard for `typed-exchanges`."""
    def outcome(name, reply):
        repo = make_repo(tmp_path / name)
        result = drive(repo, [{**step, "report": reply} for step in HAPPY])
        attempts = {sid: [x["result"] for x in read(repo, f"{sid}.json")["record"]["attempts"]] for sid in STAGES}
        return result.returncode, subjects(repo), attempts, read(repo, "phase.json")["record"].get("halt")

    plain = outcome("plain", "")
    assert plain[0] == 0 and plain == outcome("misleading", "FAILED: the stage is blocked. Verdict: not-ready. Halt.")


def test_a_stage_failing_the_measure_twice_goes_to_the_reviser(tmp_path):
    """Guard for `quality-goes-to-models`."""
    two = stage("Write two", "after 01.1", "src/two.py")
    two["brief"]["model_basis"].update(K=2)
    repo = make_repo(tmp_path, {"01.1": STAGES["01.1"], "01.2": two})
    available = repo / PLAN_DIR / "models-available.json"
    available.write_text(json.dumps({"tool": "claude-code", "subagent_model_choice": "allowed", "models": [
        {"id": m, "efforts": ["low", "medium", "high"]} for m in ("haiku", "sonnet", "opus")]}))
    subprocess.run([sys.executable, "-m", "pd.cli.select_models", available, "--out", repo / PLAN_DIR / "models.md"],
                   env={**os.environ, "PYTHONPATH": str(PLUGIN)}, check=True, capture_output=True)
    (repo / PLAN_DIR / "build.json").write_text(json.dumps(BUILD))
    git(repo, "commit", "-q", "-am", "tiers")
    big = {"files": {"src/two.py": "def f():\n" + "    x = 1\n" * 40}, "structured": build_report("src/two.py")}
    revised = {"brief": {PHASE + "/01.2.json": {"revision": 2}},
               "structured": {**revise_report("revised", PHASE + "/01.2.json"), "decision_confirmed": None}}
    small = {"files": {"src/two.py": "x = 1\n"}, "structured": build_report("src/two.py")}
    needed = {"file": "src/two.py", "verdict": "needed", "requirement": "O1", "closest_file": "src/base.txt",
              "finding": None}
    review = {"structured": {**REVIEW["structured"], "new_files": [needed]}}
    result = drive(repo, [BRIEF_REVIEW, REVISED_NOTHING, BUILD_ONE, STAGE_REVIEW, big, big,
                          revised, small, STAGE_REVIEW, review],
                   table=PLUGIN / "models.json")
    record = read(repo, "phase.json")["record"]
    assert (result.returncode, record.get("halt")) == (0, None), result.stdout + result.stderr
    assert [x["stage"] for x in record["runs"]].count("revise") == 1
    assert [x["result"] for x in read(repo, "01.2.json")["record"]["attempts"]] == ["failed", "failed", "accepted"]


@pytest.fixture
def routing(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setattr(models.usage, "screen_reading", lambda at: {})
    p = plan(tmp_path)
    work = str(tmp_path / "work")
    tools = RunTools(str(p / "models-available.json"), str(TABLE), work, models.Clock())
    return models.Routing(str(p), str(p / "02-two"), str(TABLE), False, work, tools)


@pytest.mark.parametrize("effort", ["xhigh", "max"])
def test_no_call_is_routed_above_high(tmp_path, routing, effort):
    """Guard for `thinking-cap-high`."""
    table = json.loads(TABLE.read_text())
    above = {**table, "candidates": [*table["candidates"], {**table["candidates"][0], "effort": effort}]}
    (tmp_path / "above.json").write_text(json.dumps(above))
    offered = {**AVAILABLE, "models": [{**m, "efforts": [*m["efforts"], effort]} for m in AVAILABLE["models"]]}
    (tmp_path / "plan" / "models-available.json").write_text(json.dumps(offered))
    routing.table = str(tmp_path / "above.json")
    with pytest.raises(ValueError):
        routing.route("build", TOP_NEEDS, {"up": 2}, "claude-code")


def test_premium_only_on_the_second_step_up_within_its_cap_and_counted(routing, monkeypatch):
    """Guard for `premium-rationed`."""
    def pair(up, cap):
        monkeypatch.setattr(routing, "premium_cap", lambda: cap)
        return routing.route("build", TOP_NEEDS, {"up": up}, "claude-code")

    assert [pair(up, 5.0)["premium"] for up in (0, 1, 2)] == [False, False, True]
    assert not pair(2, 0.0)["premium"]
    premium, standard = pair(2, 5.0), pair(1, 5.0)
    assert premium["cap_usd"] <= 5.0
    routing.charge(standard, 2.0, "02.1")
    assert models.read_week(models.fable_path()) is None
    routing.charge(premium, 2.0, "02.1")
    record = models.read_week(models.fable_path())
    assert rules.spent(record) == pytest.approx(2.0 * rules.percent_per_usd(record))


def _schema_nodes(node, path):
    if isinstance(node, dict):
        yield path, node
    children = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()
    for key, child in children:
        yield from _schema_nodes(child, f"{path}.{key}")


def _lacks_reason(node):
    kind = node.get("type")
    kinds = kind if isinstance(kind, list) else [kind]
    typed = {"enum", "pattern", "const"} & node.keys()
    return "string" in kinds and not typed and not node.get("description", "").startswith("Free text:")


def test_every_free_string_has_its_reason():
    """Guard for `free-strings-justified`."""
    missing = []
    for name in SCHEMAS:
        missing += [f"{name}: {path}" for path, node in _schema_nodes(schema(name), "$") if _lacks_reason(node)]
    assert not missing, "\n".join(missing)
