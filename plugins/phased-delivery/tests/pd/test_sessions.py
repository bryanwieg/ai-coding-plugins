"""A run's own claude config folder against a temporary user CLAUDE_CONFIG_DIR."""

import fcntl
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


def test_open_links_three_entries(tmp_path, monkeypatch):
    home = user(tmp_path, monkeypatch)
    folder = open_config(str(tmp_path / "work"))
    assert folder == str(tmp_path / "work" / "claude-config")
    links = {p.name: p for p in (tmp_path / "work" / "claude-config").iterdir() if p.name != ".lock"}
    assert sorted(links) == [".claude.json", ".credentials.json", "plugins"]
    assert all(p.is_symlink() and p.resolve() == (home / n).resolve() for n, p in links.items())
    assert open_config(str(tmp_path / "work")) == folder  # a rerun reuses it
    close_config(folder)
    (home / "plugins" / "installed_plugins.json").unlink()
    (home / "plugins").rmdir()
    partial = open_config(str(tmp_path / "again"))
    assert sorted(p.name for p in (tmp_path / "again" / "claude-config").iterdir()) == [
        ".claude.json", ".credentials.json", ".lock"]
    close_config(partial)
    monkeypatch.delenv("CLAUDE_CONFIG_DIR")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home" / ".claude").mkdir(parents=True)
    (tmp_path / "home" / ".claude" / ".claude.json").write_text("{}")
    fallback = open_config(str(tmp_path / "third"))
    assert (tmp_path / "third" / "claude-config" / ".claude.json").resolve() == (
        tmp_path / "home" / ".claude" / ".claude.json").resolve()
    close_config(fallback)


def test_open_holds_lock(tmp_path, monkeypatch):
    user(tmp_path, monkeypatch)
    folder = open_config(str(tmp_path / "work"))
    with open(os.path.join(folder, ".lock")) as other:
        with pytest.raises(BlockingIOError):
            fcntl.flock(other.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    close_config(folder)


def test_close_removes_folder_keeps_targets(tmp_path, monkeypatch):
    home = user(tmp_path, monkeypatch)
    folder = open_config(str(tmp_path / "work"))
    (tmp_path / "work" / "claude-config" / "projects" / "-repo").mkdir(parents=True)
    (tmp_path / "work" / "claude-config" / "sessions").mkdir()
    assert close_config(folder) is False
    assert not os.path.lexists(folder) and (tmp_path / "work").exists()
    assert json.loads((home / ".credentials.json").read_text()) == TOKEN
    assert (home / ".claude.json").read_text() == "{}"
    assert (home / "plugins" / "installed_plugins.json").read_text() == "{}"


def test_close_copies_refreshed_credentials(tmp_path, monkeypatch):
    home = user(tmp_path, monkeypatch)
    folder = open_config(str(tmp_path / "work"))
    new = json.dumps({"claudeAiOauth": {"accessToken": "new"}})
    refreshed(tmp_path / "work" / "claude-config", new, 60)
    assert close_config(folder) is True
    assert (home / ".credentials.json").read_text() == new
    assert os.stat(home / ".credentials.json").st_mode & 0o777 == 0o600
    assert not os.path.lexists(folder)
    assert sorted(p.name for p in home.iterdir()) == [
        ".claude.json", ".credentials.json", "plugins", "projects", "settings.json"]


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
