"""A run's own claude config folder against a temporary user CLAUDE_CONFIG_DIR."""

import json
import os

import pytest

from pd.effects import sessions
from pd.effects.sessions import close_config, open_config, sweep_configs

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


def test_sweep_kept_removes_files_older_than_the_limit_and_their_emptied_folders(tmp_path):
    kept = tmp_path / "sessions"
    (kept / "old-id").mkdir(parents=True)
    (kept / "old-id" / "a.txt").write_text("x")
    (kept / "new.jsonl").write_text("x")
    (kept / "stale.jsonl").write_text("x")
    for name, age in (("old-id/a.txt", 7200), ("stale.jsonl", 3601), ("new.jsonl", 100)):
        os.utime(kept / name, (1e6 - age, 1e6 - age))
    removed = sessions.sweep_kept(str(kept), 1e6, 3600)
    assert sorted(os.path.relpath(p, kept) for p in removed) == ["old-id/a.txt", "stale.jsonl"]
    assert sorted(os.listdir(kept)) == ["new.jsonl"]
