import os
import tempfile
from pathlib import Path

import pytest


def noexec(path):
    return bool(os.statvfs(path).f_flag & os.ST_NOEXEC)


@pytest.fixture(autouse=True)
def config_home(tmp_path, monkeypatch):
    # no test reads or writes the user's routing records, and no two tests share them
    home = tmp_path / "config-home"
    home.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(home))


@pytest.fixture(autouse=True)
def no_usage_screen(monkeypatch):
    # no in-process test runs the real `claude -p /usage`; a test of the reading takes the real one from the fixture
    from pd.effects import usage
    real = usage.screen_reading
    monkeypatch.setattr(usage, "screen_reading", lambda now: {})
    return real


@pytest.fixture(autouse=True)
def no_claude_sign_in(monkeypatch):
    # no in-process test runs the real `claude auth status`; a test of the reading takes the real one from the fixture
    from pd.effects import usage
    real = usage.claude_sign_in
    monkeypatch.setattr(usage, "claude_sign_in", lambda: None)
    return real


@pytest.fixture(autouse=True)
def no_codex_reading(monkeypatch):
    # no in-process test runs the real `codex`; a test of the reading takes the real one from the fixture
    from pd.effects import usage
    real = usage.codex_reading
    monkeypatch.setattr(usage, "codex_reading", lambda now: (None, {}))
    return real


def pytest_configure(config):
    # Inside a build call the driver sets these for the builder; a stub call would see the prefix
    # as the user's and log nothing, so the suite runs as it does outside one.
    for name in ("CLAUDE_CODE_SHELL_PREFIX", "CLAUDE_BUILD_COMMANDS"):
        os.environ.pop(name, None)
    # The tests put stub claude and codex scripts on PATH. On a noexec temp directory
    # (the ai-coding sandbox's /tmp) a stub cannot run and the real CLI answers instead,
    # so keep the temp files in the repository's ignored .pytest-tmp.
    if config.option.basetemp is None and noexec(tempfile.gettempdir()):
        config.option.basetemp = str(Path(__file__).parent / ".pytest-tmp")
        # and stop git there, so a test directory is never taken as part of this repository
        os.environ["GIT_CEILING_DIRECTORIES"] = config.option.basetemp
    base = Path(config.option.basetemp or tempfile.gettempdir())
    base.mkdir(parents=True, exist_ok=True)
    if noexec(base):
        raise pytest.UsageError(f"{base} is mounted noexec: pass --basetemp on a mount that can run files")
    # no test reads the user's saved Claude usage: the driver would wait for a reset at 95% or more
    os.environ["CLAUDE_CONFIG_DIR"] = tempfile.mkdtemp(prefix="claude-config-", dir=base)
