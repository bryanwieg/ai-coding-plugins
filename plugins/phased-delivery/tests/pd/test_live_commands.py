"""O6: run as commands, assess-run.py, audit.py, claude-usage.py, usage_gate.py and stage-stats.sh run pd, the
assess skill names --fable-rates, and the old module bodies old scripts load still load."""
import importlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

from test_audit import git

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"
COMMANDS = {"assess-run.py": "assess_run", "audit.py": "audit", "claude-usage.py": "claude_usage",
            "usage_gate.py": "usage_gate"}
# runs the script as a command, its folder first on sys.path, with an audit hook that names each pd.cli import
HOOKED = ("import os, runpy, sys\n"
          "def hook(event, args):\n"
          "    if event == 'import' and str(args[0]).startswith('pd.cli.'):\n"
          "        print('imported', args[0], file=sys.stderr)\n"
          "sys.addaudithook(hook)\n"
          "sys.argv = sys.argv[1:]\n"
          "sys.path.insert(0, os.path.dirname(sys.argv[0]))\n"
          "runpy.run_path(sys.argv[0], run_name='__main__')\n")
# what the scripts that import usage_gate as a module use of it
GATE_USES = ("windows_of", "newest", "over", "recent_streams", "wait", "rejected")


def imported(tmp_path, script):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    result = subprocess.run([sys.executable, "-c", HOOKED, str(SCRIPTS / script), "--help"], cwd=tmp_path, env=env,
                            capture_output=True, text=True)
    return [line.split()[1] for line in result.stderr.splitlines() if line.startswith("imported pd.cli.")]


def stage_stats_args(tmp_path):
    """The arguments stage-stats.sh gives python3, through a recording shim first on PATH."""
    shims, log = tmp_path / "shims", tmp_path / "python3.args"
    shims.mkdir()
    (shims / "python3").write_text(f'#!/bin/sh\necho "$@" >> "{log}"\nexec "{sys.executable}" "$@"\n')
    (shims / "python3").chmod(0o755)
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    subprocess.run(["sh", str(SCRIPTS / "stage-stats.sh")], cwd=repo, capture_output=True, text=True, check=True,
                   env={**os.environ, "PATH": f"{shims}:{os.environ['PATH']}"})
    return log.read_text().split()


def load(name, file):
    spec = importlib.util.spec_from_file_location(f"old_{name}", SCRIPTS / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_commands_run_pd(tmp_path, monkeypatch):
    assert "--fable-rates" in (PLUGIN / "skills" / "assess-delivery" / "SKILL.md").read_text()
    monkeypatch.syspath_prepend(str(SCRIPTS))
    assert callable(load("assess_run", "assess-run.py").main) and callable(load("audit", "audit.py").measure_all)
    gate = importlib.import_module("usage_gate")
    assert all(callable(getattr(gate, name)) for name in GATE_USES)
    assert importlib.import_module("assess_load") and importlib.import_module("route_call")
    assert stage_stats_args(tmp_path)[:3] == ["-P", "-m", "pd.cli.stage_stats"]
    runs = {script: imported(tmp_path, script) for script in COMMANDS}
    assert runs == {script: [f"pd.cli.{name}"] for script, name in COMMANDS.items()}


def test_last_commands_run_pd(tmp_path):
    assert imported(tmp_path, "build-check.py") == ["pd.cli.build_check"]
    assert imported(tmp_path, "plan-mode.py") == ["pd.cli.plan_mode"]
