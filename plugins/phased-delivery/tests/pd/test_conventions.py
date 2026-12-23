"""Guards for the CONVENTIONS.md entries marked `enforced by: test`: each runs the driver or the router and checks
the entry's effect, and names the entry it guards."""
import json
import os
import subprocess
import sys

import pytest

from pd.rules import routing as rules
from pd.services import models
from pd.services.tools import RunTools
from test_routing_service import AVAILABLE, TABLE, plan
from test_run_throughs import (BUILD, BUILD_ONE, HAPPY, PHASE, PLAN_DIR, PLUGIN, PRACTICE, REVIEW, REVISED_NOTHING,
                               STAGES, build_report, drive, git, make_repo, read, revise_report, stage, subjects)

TOP_NEEDS = {"comprehension": 2, "context": 2, "thinking": 3}


def test_reply_text_does_not_change_the_run(tmp_path):
    """Guard for `typed-exchanges`: a run whose calls end with a reply text that reads as a failure decides as the
    run with no reply text does. Blocks a driver that reads a verdict out of a model's reply."""
    def outcome(name, reply):
        repo = make_repo(tmp_path / name)
        result = drive(repo, [{**step, "report": reply} for step in HAPPY])
        attempts = {sid: [x["result"] for x in read(repo, f"{sid}.json")["record"]["attempts"]] for sid in STAGES}
        return result.returncode, subjects(repo), attempts, read(repo, "phase.json")["record"].get("halt")

    plain = outcome("plain", "")
    assert plain[0] == 0 and plain == outcome("misleading", "FAILED: the stage is blocked. Verdict: not-ready. Halt.")


def test_a_stage_failing_the_measure_twice_goes_to_the_reviser(tmp_path):
    """Guard for `quality-goes-to-models`: a stage whose builds twice leave a function over the size limit is sent
    to the reviser and built again, and the phase finishes with no halt. Blocks a halt to the user on a quality
    finding."""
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
    result = drive(repo, [REVISED_NOTHING, BUILD_ONE, big, big, revised, small, review, *PRACTICE],
                   table=PLUGIN / "models.json")
    record = read(repo, "phase.json")["record"]
    assert (result.returncode, record.get("halt")) == (0, None), result.stdout + result.stderr
    assert [x["stage"] for x in record["runs"]].count("revise") == 1
    assert [x["result"] for x in read(repo, "01.2.json")["record"]["attempts"]] == ["failed", "failed", "accepted"]


@pytest.fixture
def routing(tmp_path, monkeypatch):
    """A Routing over the fixture table and a session offering every model, with no usage reading."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setattr(models.usage, "screen_reading", lambda at: {})
    p = plan(tmp_path)
    work = str(tmp_path / "work")
    tools = RunTools(str(p / "models-available.json"), str(TABLE), work, models.Clock())
    return models.Routing(str(p), str(p / "02-two"), str(TABLE), False, work, tools)


@pytest.mark.parametrize("effort", ["xhigh", "max"])
def test_no_call_is_routed_above_high(tmp_path, routing, effort):
    """Guard for `thinking-cap-high`: a table row above high effort that the session offers is refused, so no call
    is routed to it. Blocks a table or router change that lets xhigh or max through."""
    table = json.loads(TABLE.read_text())
    above = {**table, "candidates": [*table["candidates"], {**table["candidates"][0], "effort": effort}]}
    (tmp_path / "above.json").write_text(json.dumps(above))
    offered = {**AVAILABLE, "models": [{**m, "efforts": [*m["efforts"], effort]} for m in AVAILABLE["models"]]}
    (tmp_path / "plan" / "models-available.json").write_text(json.dumps(offered))
    routing.table = str(tmp_path / "above.json")
    with pytest.raises(ValueError):
        routing.route("build", TOP_NEEDS, {"up": 2}, "claude-code")


def test_premium_only_on_the_second_step_up_within_its_cap_and_counted(routing, monkeypatch):
    """Guard for `premium-rationed`: a build takes a premium pair only two steps up the ladder and only while the
    premium cap has room, its dollar cap stays within that cap, and its cost is added to the week's premium spend.
    Blocks a route that reaches the premium model earlier, past the cap or uncounted."""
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
