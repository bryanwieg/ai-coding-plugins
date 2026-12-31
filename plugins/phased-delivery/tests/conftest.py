import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

FAKE_CLAUDE = Path(__file__).parent / "fake-claude.sh"
GIT_ENV = {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.invalid",
           "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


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
    from pd.effects import usage
    real = usage.claude_sign_in
    monkeypatch.setattr(usage, "claude_sign_in", lambda: None)
    return real


@pytest.fixture(autouse=True)
def no_codex_reading(monkeypatch):
    from pd.effects import usage
    real = usage.codex_reading
    monkeypatch.setattr(usage, "codex_reading", lambda now: (None, {}))
    return real


@pytest.fixture(autouse=True)
def no_codex_session(monkeypatch):
    # tests run by Codex must not ask the real app server about its hooks
    monkeypatch.delenv("CODEX_THREAD_ID", raising=False)


@pytest.fixture(params=["at-limit", "off"])
def only_codex(request, monkeypatch, tmp_path, no_usage_screen, no_claude_sign_in):
    """Claude is at its limit or switched off, and a fake codex is on PATH. Call the result with a repository and its
    plan folder to offer both tools there; it commits the offer and returns the path of
    a models table with claude_table's rows and the plugin's Codex rows."""
    from pd.cli import select_models
    from pd.effects import usage
    monkeypatch.delenv("AI_CODEX", raising=False)
    monkeypatch.delenv("AI_CLAUDE", raising=False)
    monkeypatch.delenv("CODEX_BUILD_SANDBOX", raising=False)
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    if request.param == "off":
        monkeypatch.setenv("AI_CLAUDE", "off")
        # the real readings, so that one taken of claude reaches the stub on PATH and is logged
        monkeypatch.setattr(usage, "screen_reading", no_usage_screen)
        monkeypatch.setattr(usage, "claude_sign_in", no_claude_sign_in)
    else:
        # so near its reset that Claude is under its pace: only the limit takes it out
        monkeypatch.setattr(usage, "screen_reading", lambda now: {"five_hour": (96.0, time.time() + 600)})

    def offer(repo, plan_dir, claude_table):
        stub = repo.parent / "bin" / "codex"
        stub.parent.mkdir(exist_ok=True)
        fake = Path(__file__).parent / "fake-codex.py"
        stub.write_text(f'#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(str(fake))} "$@"\n')
        stub.chmod(0o755)
        available = plan_dir / "models-available.json"
        codex = {"tool": "codex", "subagent_model_choice": "allowed",
                 "models": [{"id": f"gpt-{m}", "efforts": ["low", "medium", "high"]}
                            for m in ("6.2-sol", "6.3-astra")]}
        available.write_text(json.dumps({"tools": [json.loads(available.read_text()), codex]}))
        rows = json.loads(claude_table.read_text())
        codex_rows = json.loads((Path(__file__).parents[1] / "models.json").read_text())["candidates"]
        rows["candidates"] = [*(r for r in rows["candidates"] if r["tool"] != "codex"),
                              *(r for r in codex_rows if r["tool"] == "codex")]
        table = repo.parent / "models-both.json"
        table.write_text(json.dumps(rows))
        with contextlib.redirect_stdout(io.StringIO()):
            assert select_models.main([str(available), "--table", str(table), "--out", str(plan_dir / "models.md")]) == 0
        author = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
        subprocess.run(["git", "-C", str(repo), *author, "commit", "-q", "-am", "offer codex"], check=True)
        return table

    return offer


@pytest.fixture
def claude_first(monkeypatch, only_codex):
    """only_codex's offer of both tools, with Claude under its limit and ahead of Codex, so a run starts on Claude."""
    from pd.effects import usage
    monkeypatch.setattr(usage, "screen_reading", lambda now: {})
    monkeypatch.setattr(usage, "codex_reading", lambda now: (None, {"five_hour": (50.0, time.time() + 18000)}))
    return only_codex


def refused_for_usage(**step):
    """step's fields as a fake-claude.sh step that Claude refuses for usage."""
    info = {"status": "rejected", "unifiedWindows": {"five_hour": {"utilization": 1, "resetsAt": time.time() + 3600}}}
    return {**step, "exit": 1, "events": [{"type": "rate_limit_event", "rate_limit_info": info}]}


def fake_env(repo, steps):
    """Each claude command line of the run is logged to claude.log beside the repository."""
    tmp = repo.parent
    assert not noexec(tmp), f"{tmp} is mounted noexec: the stub could not run and the real claude would answer"
    (tmp / "bin").mkdir(exist_ok=True)
    stub = tmp / "bin" / "claude"
    stub.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{tmp / "claude.log"}"\nexec sh "{FAKE_CLAUDE}" "$@"\n')
    stub.chmod(0o755)
    (tmp / "steps.json").write_text(json.dumps(steps))
    Path(f"{tmp / 'steps.json'}.calls").unlink(missing_ok=True)
    return {**GIT_ENV, "PATH": f"{tmp / 'bin'}:{os.environ['PATH']}", "FAKE_CLAUDE_PLAN": str(tmp / "steps.json")}


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """A git repository on branch main, with no commit yet and none of the user's settings."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.delenv("PHASED_DELIVERY_PYTEST", raising=False)
    top = tmp_path / "repo"
    top.mkdir()
    from pd.effects.system import Git, Runner
    git = Git(str(top), Runner())
    git.output("init", "-q", "-b", "main")
    git.output("config", "user.name", "t")
    git.output("config", "user.email", "t@example.invalid")
    return git


def pytest_configure(config):
    if config.option.collectonly:
        return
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
