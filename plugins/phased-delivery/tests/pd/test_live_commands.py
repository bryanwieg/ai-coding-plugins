"""Run as commands, assess-run.py, audit.py, claude-usage.py, usage_gate.py and stage-stats.sh run pd, and the
assess skill names --fable-rates."""
import os
from pathlib import Path
import subprocess
import sys

from test_pd_audit import git

PLUGIN = Path(__file__).resolve().parents[2]
SCRIPTS = PLUGIN / "scripts"
COMMANDS = {"assess-run.py": "assess_run", "audit.py": "audit", "claude-usage.py": "claude_usage",
            "usage_gate.py": "usage_gate"}
CONTRACTS = {**COMMANDS, "run-phase.py": "run_phase", "run-plan.py": "run_plan", "build-check.py": "build_check",
             "plan-check.py": "plan_check", "select-models.py": "select_models", "plan-mode.py": "plan_mode"}
# runs the script as a command, its folder first on sys.path, with an audit hook that names each pd.cli import
HOOKED = ("import os, runpy, sys\n"
          "def hook(event, args):\n"
          "    if event == 'import' and str(args[0]).startswith('pd.cli.'):\n"
          "        print('imported', args[0], file=sys.stderr)\n"
          "sys.addaudithook(hook)\n"
          "sys.argv = sys.argv[1:]\n"
          "sys.path.insert(0, os.path.dirname(sys.argv[0]))\n"
          "runpy.run_path(sys.argv[0], run_name='__main__')\n")


def imported(tmp_path, script):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    result = subprocess.run([sys.executable, "-c", HOOKED, str(SCRIPTS / script), "--help"], cwd=tmp_path, env=env,
                            check=False, capture_output=True, text=True)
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


def test_commands_run_pd(tmp_path):
    assert "--fable-rates" in (PLUGIN / "skills" / "assess-delivery" / "SKILL.md").read_text()
    assert stage_stats_args(tmp_path)[:3] == ["-P", "-m", "pd.cli.stage_stats"]
    runs = {script: imported(tmp_path, script) for script in COMMANDS}
    assert runs == {script: [f"pd.cli.{name}"] for script, name in COMMANDS.items()}


def test_entry_points_are_thin(tmp_path):
    for script, name in CONTRACTS.items():
        lines = (SCRIPTS / script).read_text().splitlines()
        imports = [line for line in lines if line.startswith(("import ", "from "))]
        assert len(lines) <= 10 and imports == ["import sys", "import pd_command"], script
        assert imported(tmp_path, script) == [f"pd.cli.{name}"], script
