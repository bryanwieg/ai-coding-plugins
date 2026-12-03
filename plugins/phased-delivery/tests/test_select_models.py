import json
import os
from pathlib import Path
import subprocess
import sys

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN / "scripts" / "select-models.py"
# Made-up rows: the weekly refresh replaces routing-table.json.
TABLE = PLUGIN / "tests" / "fixtures" / "routing-table.json"


def run(*args):
    return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True)


def test_any_age_and_check(tmp_path):
    table = tmp_path / "routing-table.json"
    table.write_text(json.dumps({**json.loads(TABLE.read_text()), "checked": "2020-01-01"}))
    available = tmp_path / "available.json"
    available.write_text(json.dumps({"tool": "claude-code", "subagent_model_choice": "allowed", "models": [
        {"id": name.lower().replace(" ", "-"), "efforts": ["low", "medium", "high", "xhigh", "max"], "match": name}
        for name in ("Model A", "Model C", "Model F", "Model E", "Model Fable")]}))
    models_md = tmp_path / "models.md"
    assert run(available, "--table", table, "--out", models_md).returncode == 0
    text = models_md.read_text()
    assert "Table: made-up observed none (data checked 2020-01-01); made-up values" in text
    picks = [line.split(" | ")[:3] for line in text.splitlines() if line.startswith("| ")][2:]
    assert picks == [["| build, needs 0", "model-a", "high"], ["| build, needs 1", "model-c", "medium"],
                     ["| build, needs 2", "model-c", "high"], ["| pass", "model-c", "medium"],
                     ["| review", "model-c", "high"], ["| top", "model-c", "high"]]
    assert "- model-a at low (Model A (low)): coding -1, intelligence -1, comprehension -1, context -1;" \
           " cost 1.0x, time 1.0x" in text
    for excluded in ("model-c at xhigh: denied: above this model's high ceiling",
                     "model-e at high: no relative cost or time", "model-f at high: no intelligence level",
                     "model-fable at high: above its model's pick ceiling"):
        assert excluded in text, excluded

    assert run("check", models_md, "--table", table).returncode == 0
    observed = Path(os.environ["XDG_CONFIG_HOME"]) / "phased-delivery" / "assessments" / "observed-levels.json"
    observed.parent.mkdir(parents=True)
    observed.write_text(json.dumps({"checked": "2026-12-03", "candidates": {"Model A high": {"comprehension": 1}}}))
    assert run("check", models_md, "--table", table).returncode == 1
    assert run(available, "--table", table, "--out", models_md).returncode == 0
    assert run("check", models_md, "--table", table).returncode == 0
    # a second same-day observed run that changes levels makes models.md stale
    observed.write_text(json.dumps({"checked": "2026-12-03", "candidates": {"Model A high": {"comprehension": 2}}}))
    assert run("check", models_md, "--table", table).returncode == 1
    observed.unlink()
    assert run(available, "--table", table, "--out", models_md).returncode == 0
    table.write_text(json.dumps({**json.loads(table.read_text()), "fingerprint": "changed"}))
    assert run("check", models_md, "--table", table).returncode == 1
    assert run("check", models_md, "--table", tmp_path / "missing.json").returncode == 3
    for old in (["--scores", "J1R1C0K0P0V0S0"], ["--review"], ["--premium-spent", "1"]):
        assert run("route", available, "--role", "build", "--table", table, *old).returncode == 2, old
