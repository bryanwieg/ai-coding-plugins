"""pd's routing service (pd.services.models) against python3 -m pd.cli.select_models, route_call.py and fable_week.py,
over a tmp plan with the fixture models.json and a tmp config folder."""
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from pd.effects.system import Git, Runner
from pd.render.feed import feed_label
from pd.rules import routing as rules
from pd.services import models
from test_pd_load import briefs, repository, without
from test_routing_rules import route_args

PLUGIN = Path(__file__).resolve().parents[2]
TABLE = PLUGIN / "tests" / "fixtures" / "models.json"
AVAILABLE = {"tool": "claude-code", "subagent_model_choice": "allowed",
             "models": [{"id": m, "efforts": ["low", "medium", "high", "max"]}
                        for m in ("claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "haiku")]}
STEPS = [("build", {"coding": 2, "comprehension": 1, "context": 1, "thinking": 1},
          {"up": 1, "prompt_tokens": 9000, "change_lines": 200}),
         ("fix", {"coding": 0, "comprehension": 0, "context": 0, "thinking": 0}, {"down": 1}),
         ("pass", {}, {}), ("review", {}, {}), ("top", {}, {})]


def selector(env, *args):
    return subprocess.run([sys.executable, "-m", "pd.cli.select_models", *map(str, args)],
                          env={**env, "PYTHONPATH": str(PLUGIN)}, check=False, capture_output=True, text=True)


def plan(tmp_path):
    p = tmp_path / "plan"
    (p / "02-two").mkdir(parents=True)
    (p / "plan.json").write_text(json.dumps({"phases": [{}, {}, {}]}))
    (p / "models-available.json").write_text(json.dumps(AVAILABLE))
    return p


def check_routes(routing, env):
    for role, needs, steps in STEPS:
        for cap in (0.0, 20.0):
            asked = rules.request(role, needs, steps, cap)
            argv = route_args(asked["role"], asked["needs"], asked)
            printed = selector(env, "route", routing.plan_dir + "/models-available.json", *argv, "--table", TABLE)
            want = json.loads(printed.stdout)
            assert routing.route(asked["role"], asked["needs"], asked) == want, (role, cap)


def check_stale(routing, env, tmp_path):
    # the fingerprint is of the candidates, so the other table changes a row
    table = json.loads(TABLE.read_text())
    other = {**table, "candidates": [{**table["candidates"][0], "cost": 2}, *table["candidates"][1:]]}
    (tmp_path / "other.json").write_text(json.dumps(other))
    md = Path(routing.plan_dir) / "models.md"
    available = Path(routing.plan_dir) / "models-available.json"
    for table, current in ((TABLE, True), (tmp_path / "other.json", False)):
        selector(env, available, "--table", table, "--out", md)
        printed = selector(env, "check", md, "--table", TABLE)
        assert printed.returncode == (0 if current else 1)
        assert routing.stale() == (None if current else printed.stderr.strip())


# fable-week.json after route_call.py charged 4.0 for plan /elsewhere, and the cap it gave after a second 4.0 charge
CHARGED = {"resets_at": None, "used": 0.5599999999999999, "rates": {"percent_per_usd": 0.1, "fable_weight": 1.4},
           "calls": [{"plan": "/elsewhere", "phase": "02-two", "stage": "02.1", "model": "claude-fable-5-2",
                      "effort": "medium", "cost": 4.0, "percent": 0.5599999999999999}]}
CAP = 5.718172983479106
# stage_load's dimensions of route_call.py for the first three briefs() on repository(), and its change lines after
# the two sets of fix findings
LOADS = [({"reasoning": 1, "span": 1, "modules": 1, "context_lines": 4, "thinking": 1, "change_lines": 15}, [30, 30]),
         ({"reasoning": 2, "span": 8, "modules": 5, "context_lines": 68, "thinking": 3, "change_lines": 610}, [30, 625]),
         ({"reasoning": 0, "span": 2, "modules": 2, "context_lines": 9, "thinking": 3, "change_lines": 215}, [30, 230])]


def check_charge(routing, monkeypatch, capsys):
    path = Path(models.fable_path())
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(CHARGED, indent=1) + "\n")
    renames = []
    replace = os.replace
    monkeypatch.setattr(models.os, "replace", lambda a, b: renames.append((a, b)) or replace(a, b))
    pair = {"premium": True, "model": "claude-fable-5-2", "effort": "medium", "cap_usd": 9.0}
    routing.charge({**pair, "premium": False}, 4.0, "02.1")
    routing.charge(pair, 4.0, "02.1")
    record = json.loads(path.read_text())
    assert path.read_text() == json.dumps(record, indent=1) + "\n"
    assert renames[-1] == (str(path) + ".tmp", str(path)) and not Path(str(path) + ".tmp").exists()
    assert record["calls"][-1] == {"plan": os.path.realpath(routing.plan_dir), "phase": "02-two", "stage": "02.1",
                                   "model": "claude-fable-5-2", "effort": "medium", "cost": 4.0,
                                   "percent": record["calls"][0]["percent"]}
    assert len(record["calls"]) == 2
    assert routing.premium_cap() == CAP
    routing.charge(pair, None, "02.2")
    routing.charge(pair, 40.0, "02.2")
    capsys.readouterr()
    assert routing.premium_cap() == 0.0
    assert capsys.readouterr().err == "[driver-script] Fable off: phase share spent\n"
    assert json.loads(path.read_text())["calls"][2]["cost"] == 9.0


def check_load(tmp_path):
    given = [b for b in briefs() if "context" in b and all("lines" in f for f in b["files"])][:3]
    base = repository(tmp_path / "repo", given)
    git = Git(str(tmp_path / "repo"), Runner())
    inputs = ["Stage packet:", "x" * 90000]
    for brief, (dims, change_lines) in zip(given, LOADS, strict=True):
        # pd counts only the brief's own files as its modules, so modules, span and the needs from them differ
        assert without(models.stage_load(brief, git, base, "\n".join(inputs))["dims"]) == without(dims)
        for found, lines in zip(([{"size": "local"}] * 2, [{"size": "local"}, {"size": "wide"}]), change_lines):
            assert without(models.stage_load(brief, git, base, "\n".join(inputs), found)["dims"]) == \
                {**without(dims), "change_lines": lines}


def test_route_check_charge(tmp_path, monkeypatch, capsys):
    (tmp_path / "repo").mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    p = plan(tmp_path)
    routing = models.Routing(str(p), str(p / "02-two"), str(TABLE), False, str(tmp_path / "work"))
    env = dict(os.environ)
    check_routes(routing, env)
    check_stale(routing, env, tmp_path)
    check_charge(routing, monkeypatch, capsys)
    check_load(tmp_path)


def test_premium_cap_reads_usage_screen(tmp_path, monkeypatch, capsys):
    """The /usage week meters gate Fable: the whole week ahead of pace, or the Fable week at its limit, turns it off;
    a reading is kept SCREEN_KEEP seconds."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    now = [1000.0]
    monkeypatch.setattr(models, "Clock", lambda: type("C", (), {"now": lambda self: now[0]})())
    half = now[0] + 3.5 * 86400  # the week resets with half of it elapsed
    screens = []
    monkeypatch.setattr(models.usage, "screen_reading", lambda at: screens.append(at) or screen)
    p = plan(tmp_path)
    routing = models.Routing(str(p), str(p / "02-two"), str(TABLE), False, str(tmp_path / "work"))
    screen = {"seven_day": (40.0, half), "fable_week": (5.0, half)}
    assert routing.premium_cap() > 0
    screen = {"seven_day": (60.0, half), "fable_week": (5.0, half)}
    assert routing.premium_cap() > 0 and len(screens) == 1  # kept: not read again within SCREEN_KEEP
    now[0] += models.SCREEN_KEEP
    capsys.readouterr()
    assert routing.premium_cap() == 0.0 and len(screens) == 2
    assert capsys.readouterr().err == "[driver-script] Fable off: week ahead of pace\n"
    screen = {"seven_day": (40.0, half), "fable_week": (rules.FABLE_METER_LIMIT, half)}
    now[0] += models.SCREEN_KEEP
    assert routing.premium_cap() == 0.0
    assert capsys.readouterr().err == f"[driver-script] Fable off: Fable week {rules.FABLE_METER_LIMIT:g}% used\n"


def test_planning_premium_cap(tmp_path, monkeypatch, capsys):
    """A Routing whose phase folder is the plan folder caps Fable as one phase of the plan, with no plan.json, and
    charges its calls to the plan folder's name."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    p = plan(tmp_path)
    (p / "plan.json").unlink()
    routing = models.Routing(str(p), str(p), str(TABLE), False, str(tmp_path / "work"))
    record = rules.new_week(None, rules.START_RATES)
    assert routing.premium_cap() == rules.cap_usd(record, rules.PLAN_PERCENT)
    pair = {"premium": True, "model": "claude-fable-5-2", "effort": "medium", "cap_usd": 9.0}
    routing.charge(pair, 4.0, "plan")
    charged = json.loads(Path(models.fable_path()).read_text())["calls"][-1]
    assert (charged["plan"], charged["phase"], charged["stage"]) == (os.path.realpath(p), "plan", "plan")
    left = rules.PLAN_PERCENT - charged["percent"]
    assert routing.premium_cap() == rules.cap_usd(rules.charged(record, charged), left)
    capsys.readouterr()


def test_effort_without_letter_refused(tmp_path):
    table = json.loads(TABLE.read_text())
    maxed = {**table, "candidates": [*table["candidates"], {**table["candidates"][4], "effort": "max"}]}
    (tmp_path / "maxed.json").write_text(json.dumps(maxed))
    with pytest.raises(ValueError, match=r"maxed\.json: row opus max"):
        models.offered_rows(str(plan(tmp_path) / "models-available.json"), str(tmp_path / "maxed.json"))
    with pytest.raises(ValueError, match="max"):
        feed_label("build", "02.3", "opus", "max")
