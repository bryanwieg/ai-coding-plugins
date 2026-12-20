"""pd's routing service (pd.services.models) over a tmp plan with the fixture models.json and a tmp config folder."""
import json
from pathlib import Path

import pytest

from pd.cli import select_models
from pd.rules import routing as rules
from pd.services import models

PLUGIN = Path(__file__).resolve().parents[2]
TABLE = PLUGIN / "tests" / "fixtures" / "models.json"
AVAILABLE = {"tool": "claude-code", "subagent_model_choice": "allowed",
             "models": [{"id": m, "efforts": ["low", "medium", "high", "max"]}
                        for m in ("claude-fable-5-2", "claude-opus-5-5", "claude-sonnet-5-5", "haiku")]}


def plan(tmp_path):
    p = tmp_path / "plan"
    (p / "02-two").mkdir(parents=True)
    (p / "plan.json").write_text(json.dumps({"phases": [{}, {}, {}]}))
    (p / "models-available.json").write_text(json.dumps(AVAILABLE))
    return p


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


@pytest.mark.parametrize("role, needs, name", [
    ("brief", "2", "sonnet high"),
    ("build", "2", "opus medium"),
])
def test_brief_call_routes_at_most_at_tier_1(tmp_path, capsys, role, needs, name):
    """The brief role takes sonnet high when the build pick is above model step 0."""
    p = plan(tmp_path)
    kinds = ("comprehension", "context", "thinking")
    argv = ["route", str(p / "models-available.json"), "--table", str(PLUGIN / "models.json"), "--role", role,
            "--needs", ",".join(f"{k}:{needs}" for k in kinds)]
    select_models.main(argv)
    assert json.loads(capsys.readouterr().out)["name"] == name


@pytest.mark.parametrize("comprehension, context, thinking, top", [
    (2, 0, 3, True), (0, 2, 3, True), (2, 2, 4, True), (2, 2, 2, False), (1, 1, 3, False), (0, 0, 4, False)])
def test_top_review_needs_wide_reading_and_three_concerns(comprehension, context, thinking, top):
    stages = [{"comprehension": comprehension, "context": context, "thinking": thinking}]
    assert rules.is_top(stages) == top


def test_route_refuses_a_coding_need(tmp_path, capsys):
    p = plan(tmp_path)
    argv = ["route", str(p / "models-available.json"), "--table", str(PLUGIN / "models.json"), "--role", "build",
            "--needs", "coding:0,comprehension:0,context:0,thinking:0"]
    with pytest.raises(SystemExit) as stopped:
        select_models.main(argv)
    assert stopped.value.code == 2
