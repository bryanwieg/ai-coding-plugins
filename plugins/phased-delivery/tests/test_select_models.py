import importlib.util
import json
from pathlib import Path
import subprocess
import sys

from pd.services.models import fingerprint
from test_run_phase import PHASE, PLAN, PLAN_DIR, STAGES, make_repo

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN / "scripts" / "select-models.py"
TABLE = PLUGIN / "tests" / "fixtures" / "models.json"


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


def load(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), PLUGIN / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_commands_run_pd(tmp_path, monkeypatch):
    # any age of the table: its fingerprint, not its checked date, keeps models.md current
    table = tmp_path / "models.json"
    table.write_text(json.dumps({**json.loads(TABLE.read_text()), "checked": "2020-01-01"}))
    available = tmp_path / "available.json"
    available.write_text(json.dumps({"tool": "claude-code", "subagent_model_choice": "allowed",
                                     "models": [{"id": m, "efforts": ["medium", "high"]} for m in ("haiku", "sonnet")]}))
    models_md = tmp_path / "models.md"
    assert run(available, "--table", table, "--out", models_md).returncode == 0
    assert f"Table: {fingerprint(json.loads(table.read_text()))}" in models_md.read_text().splitlines()
    assert run("check", models_md, "--table", table).returncode == 0
    assert run("check", models_md, "--table", tmp_path / "missing.json").returncode == 3
    repo = make_repo(tmp_path, PLAN, {f"01-demo/{sid}.json": s for sid, s in STAGES.items()})
    (repo / PLAN_DIR / "models-available.json").write_text(available.read_text())  # rows of the plugin's models.json
    checked = subprocess.run([sys.executable, PLUGIN / "scripts" / "plan-check.py", repo / PLAN_DIR, "--repo", repo],
                             capture_output=True, text=True)
    assert checked.returncode == 0 and "| Tier |" in (repo / PHASE / "phase.md").read_text(), checked.stdout
    driver = subprocess.run([sys.executable, PLUGIN / "scripts" / "run-phase.py", "--help"], capture_output=True,
                            text=True)
    assert driver.returncode == 0 and driver.stdout.startswith("usage: python3 -m pd.cli.run_phase"), driver.stderr
    # the old scripts load these files as modules for their bodies, with their own folder on sys.path
    monkeypatch.syspath_prepend(PLUGIN / "scripts")
    assert callable(load("select-models").default_observed) and load("select-models").DEFAULT_TABLE
    assert callable(load("plan-check").read_json) and callable(load("run-phase").parse_args)
