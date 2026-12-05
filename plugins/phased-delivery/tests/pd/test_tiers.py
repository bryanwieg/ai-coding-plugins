"""Phase 01's outcomes for tier routing: models.json, python3 -m pd.cli.select_models writing, checking and routing,
tier 0 following the week's usage, and stage needs counting the changed modules."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest

from pd.services import models
from test_run_throughs import PHASE, PLAN_DIR, STAGES, make_repo, stage

PLUGIN = Path(__file__).resolve().parents[2]
TABLE = PLUGIN / "models.json"
ROWS = {("haiku", "high"), ("sonnet", "medium"), ("sonnet", "high"), ("opus", "medium"), ("opus", "high"),
        ("fable", "low"), ("fable", "medium")}
ROW_KEYS = {"model", "effort", "tier", "fast", "premium", "ratings", "cost", "time", "price_in", "price_out"}
AVAILABLE = {"tool": "claude-code", "subagent_model_choice": "allowed",
             "models": [{"id": m, "efforts": ["low", "medium", "high"]} for m in ("haiku", "sonnet", "opus", "fable")]}
# runs the command with an audit hook that names each routing-table or observed-levels file it opens
WATCHED = ("import runpy, sys\n"
           "def hook(event, args):\n"
           "    if event == 'open' and any(n in str(args[0]) for n in ('routing-table', 'observed-levels')):\n"
           "        print('opened', args[0], file=sys.stderr)\n"
           "sys.addaudithook(hook)\n"
           "runpy.run_module('pd.cli.select_models', run_name='__main__', alter_sys=True)\n")
DAY = 86400


def select(tmp_path, *args):
    """python3 -m pd.cli.select_models with args, its config and usage folders in tmp_path."""
    env = {**os.environ, "PYTHONPATH": str(PLUGIN), "XDG_CONFIG_HOME": str(tmp_path / "config"),
           "CLAUDE_CONFIG_DIR": str(tmp_path / "claude")}
    return subprocess.run([sys.executable, "-c", WATCHED, *map(str, args)], env=env, capture_output=True, text=True)


def available(tmp_path, ids=("haiku", "sonnet", "opus", "fable")):
    path = tmp_path / "models-available.json"
    path.write_text(json.dumps({**AVAILABLE, "models": [m for m in AVAILABLE["models"] if m["id"] in ids]}))
    return path


def picked(tmp_path, *args):
    result = select(tmp_path, "route", available(tmp_path), *args)
    assert result.returncode == 0 and "opened" not in result.stderr, result.stderr
    pick = json.loads(result.stdout)
    return pick["model"], pick["effort"]


@pytest.mark.xfail(strict=True, reason="01.3 writes the service, the command and the renderer")
def test_models_md_from_table(tmp_path):
    table = json.loads(TABLE.read_text())
    assert {(r["model"], r["effort"]) for r in table["candidates"]} == ROWS
    assert all(set(r) == ROW_KEYS and (r["tier"] is None) == r["premium"] for r in table["candidates"])
    md = tmp_path / "models.md"
    written = select(tmp_path, available(tmp_path, ("haiku", "sonnet", "opus")), "--out", md)
    assert written.returncode == 0 and "opened" not in written.stderr, written.stderr
    text = md.read_text()
    assert all(f"{m} {e}" in text for m, e in ROWS if m != "fable") and "fable" not in text, text
    assert f"Table: {models.fingerprint(table)}" in text.splitlines(), text
    assert select(tmp_path, "check", md).returncode == 0
    changed = tmp_path / "changed.json"
    changed.write_text(json.dumps({**table, "candidates": [{**table["candidates"][0], "cost": 2},
                                                           *table["candidates"][1:]]}))
    assert select(tmp_path, "check", md, "--table", changed).returncode == 1


@pytest.mark.xfail(strict=True, reason="01.2 writes the tier rules and 01.3 the command")
def test_route_cheapest_tier(tmp_path):
    build = ["--role", "build", "--needs"]
    assert picked(tmp_path, *build, "coding:1,comprehension:1,context:0,thinking:1") == ("sonnet", "high")
    assert picked(tmp_path, *build, "coding:2,comprehension:1,context:0,thinking:1") == ("opus", "high")
    assert picked(tmp_path, *build, "coding:1,comprehension:1,context:0,thinking:1", "--up", 1) == ("opus", "medium")
    assert picked(tmp_path, "--role", "fix", "--needs", "coding:1,comprehension:1,context:0,thinking:1",
                  "--up", 1) == ("opus", "medium")
    assert picked(tmp_path, "--role", "review") == ("opus", "high")
    assert picked(tmp_path, "--role", "pass") == ("sonnet", "high")
    assert picked(tmp_path, "--role", "top", "--premium-cap-usd", 20) == ("fable", "medium")
    assert picked(tmp_path, "--role", "top", "--premium-cap-usd", 0) == ("opus", "high")


@pytest.mark.xfail(strict=True, reason="01.2 writes tier0_fast and 01.3 the week reading")
def test_tier0_follows_week(tmp_path):
    asked = ["--role", "build", "--needs", "coding:0,comprehension:0,context:0,thinking:0"]
    (tmp_path / "claude").mkdir()
    reading = tmp_path / "claude" / "claude-usage.json"
    for used, want in ((20.0, ("sonnet", "medium")), (85.0, ("haiku", "high"))):
        week = {"used_percentage": used, "resets_at": time.time() + 5 * DAY}
        reading.write_text(json.dumps({"rate_limits": {"seven_day": week}}))
        assert picked(tmp_path, *asked) == want, used
    reading.unlink()
    assert picked(tmp_path, *asked) == ("haiku", "high")


@pytest.mark.xfail(strict=True, reason="01.2 counts only the changed modules")
def test_needs_count_changed_modules(tmp_path):
    cited = ["src/a.py", "src/b.py", "src/c.py", "src/d.py"]
    (tmp_path / "repo" / "src").mkdir(parents=True)
    for path in ["src/one.py", *cited]:
        (tmp_path / "repo" / path).write_text("value = 1\nother = 2\n")
    proves = {"test": "src/one.py", "kind": "outcome", "action": "writes", "proves": "one exists", "outcome": "O1"}
    one = stage("Edit one", "first", "src/one.py", [proves], "python3 src/one.py")
    one["brief"]["files"][0]["action"] = "edit"
    one["brief"]["context"]["code_read"] = [{"where": f"{p}:1-2", "shows": "value", "fact": "f"} for p in cited]
    repo = make_repo(tmp_path, {**STAGES, "01.1": one})
    env = {**os.environ, "PYTHONPATH": str(PLUGIN)}
    result = subprocess.run([sys.executable, "-m", "pd.cli.plan_check", repo / PLAN_DIR, "--repo", repo], env=env,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
    [row] = [x for x in (repo / PHASE / "phase.md").read_text().splitlines() if x.startswith("| 01.1 |")]
    needs = dict(part.split(":") for part in row.split(" | ")[2].split(","))
    assert int(needs["comprehension"]) < 2, row
