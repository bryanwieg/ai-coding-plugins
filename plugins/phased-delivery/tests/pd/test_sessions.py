"""A run's own claude config folder against a temporary user CLAUDE_CONFIG_DIR."""

import json
import os
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from pd.effects import sessions
from pd.effects.fakes import FakeClock
from pd.effects.sessions import close_config, open_config, sweep_configs
from pd.rules.driver import Action
from pd.services import run_phase, run_plan
from test_run_phase_service import make_ctx, stage

TOKEN = {"claudeAiOauth": {"accessToken": "old"}}


def user(tmp_path, monkeypatch):
    """A user config folder holding the three linked entries and others that must not be linked."""
    folder = tmp_path / "user"
    (folder / "plugins").mkdir(parents=True)
    (folder / "plugins" / "installed_plugins.json").write_text("{}")
    (folder / "projects").mkdir()
    (folder / ".credentials.json").write_text(json.dumps(TOKEN))
    (folder / ".claude.json").write_text("{}")
    (folder / "settings.json").write_text("{}")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(folder))
    return folder


def refreshed(folder, text, age):
    """Replace the folder's credentials link with a regular file holding text, age seconds from now."""
    path = folder / ".credentials.json"
    path.unlink()
    path.write_text(text)
    when = os.path.getmtime(path) + age
    os.utime(path, (when, when))


@pytest.mark.parametrize("text, age, warned", [(json.dumps({"claudeAiOauth": {}}), -60, False),
                                               ("[1, 2]", 60, True), ("{not json", 60, True)])
def test_close_keeps_user_credentials_when_not_newer(tmp_path, monkeypatch, capsys, text, age, warned):
    home = user(tmp_path, monkeypatch)
    folder = open_config(str(tmp_path / "work"))
    refreshed(tmp_path / "work" / "claude-config", text, age)
    assert close_config(folder) is False
    assert json.loads((home / ".credentials.json").read_text()) == TOKEN
    assert not os.path.lexists(folder)
    assert ("JSON object" in capsys.readouterr().err) == warned


def test_sweep_closes_unlocked_folders(tmp_path, monkeypatch):
    home = user(tmp_path, monkeypatch)
    runs = tmp_path / "runs"
    crashed = [open_config(str(runs / "a")), open_config(str(runs / "b" / "c" / "d"))]
    for folder in crashed:  # a crashed run's lock went with its process
        sessions._held.pop(folder).close()
    bare = runs / "e" / "claude-config"
    bare.mkdir(parents=True)
    live = open_config(str(runs / "live"))
    assert sweep_configs(str(runs)) == [*crashed, str(bare)]
    assert os.path.isdir(live) and not any(os.path.lexists(f) for f in [*crashed, str(bare)])
    assert json.loads((home / ".credentials.json").read_text()) == TOKEN
    close_config(live)
    assert sweep_configs(str(tmp_path / "missing")) == []


def plan_ctx(tmp_path):
    plan_dir = tmp_path / "plan"
    work = plan_dir / "runs" / "plan" / "now"
    work.mkdir(parents=True)
    return SimpleNamespace(plan_dir=str(plan_dir), top=str(tmp_path), work=str(work), args=SimpleNamespace(size=None),
                           settings={}, clock=FakeClock(datetime(2026, 12, 9, tzinfo=UTC).timestamp()),
                           models=SimpleNamespace(config=None))


def phase_ctx(tmp_path, monkeypatch):
    ctx, _, _, _ = make_ctx(tmp_path, monkeypatch, [], stage("Two", "after 01.1", "src/two.txt", "true"), [])
    ctx.work = str(tmp_path / "work")  # a --work folder outside runs/
    (tmp_path / "work").mkdir()
    return ctx


def drive(tmp_path, monkeypatch, kind, end):
    """The ctx of the driver kind ("plan" or "phase") and the user folder, with a crashed run's unlocked
    claude-config under runs/; the driver's first step checks the folders, then ends as end says: "halt" or "raise"."""
    ctx = plan_ctx(tmp_path) if kind == "plan" else phase_ctx(tmp_path, monkeypatch)
    home = user(tmp_path, monkeypatch)
    crashed = open_config(os.path.join(ctx.plan_dir, "runs", "crashed"))
    sessions._held.pop(crashed).close()  # a crashed run's lock went with its process
    halt = {"step": "plan" if kind == "plan" else "prepare", "reason": "r", "detail": "d", "next": "n",
            "layer": "plan", "phase": None, "stage": None}

    def step(_state):
        assert not os.path.lexists(crashed)  # closed before the first step
        assert ctx.models.config == os.path.join(ctx.work, "claude-config") and os.path.isdir(ctx.models.config)
        if end == "raise":
            raise RuntimeError("step failed")
        return Action("halt", None if kind == "plan" else "01.1", halt)

    monkeypatch.setattr(run_plan if kind == "plan" else run_phase,
                        "next_plan_action" if kind == "plan" else "next_action", step)
    return ctx, home
