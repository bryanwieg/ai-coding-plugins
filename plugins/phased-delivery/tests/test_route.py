import json
from pathlib import Path
import subprocess
import sys

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN / "scripts" / "select-models.py"
TABLE = PLUGIN / "tests" / "fixtures" / "models.json"
EFFORTS = ["low", "medium", "high", "xhigh", "max"]


def offer(tmp_path, *models):
    """An available file offering the table models named, each as (id, efforts) or id."""
    entries = [m if isinstance(m, tuple) else (m, EFFORTS) for m in models]
    path = tmp_path / "available.json"
    path.write_text(json.dumps({"tool": "claude-code", "subagent_model_choice": "allowed", "models": [
        {"id": name.lower().replace(" ", "-"), "efforts": efforts, "match": name} for name, efforts in entries]}))
    return path


def route(available, *options, table=TABLE):
    result = subprocess.run([sys.executable, SCRIPT, "route", available, "--table", table, *options],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    [line] = result.stdout.splitlines()
    return json.loads(line)


def build(available, needs="coding:0,comprehension:0,context:0,thinking:0", *options, table=TABLE):
    return route(available, "--role", "build", "--needs", needs, *options, table=table)


def test_budgets(tmp_path):
    available = offer(tmp_path, "haiku", "Model C")
    caps = [build(available, "coding:0,comprehension:0,context:0,thinking:0", "--prompt-tokens", tokens,
                  "--change-lines", lines)["cap_tokens"]
            for tokens, lines in (("30000", "50"), ("100", "10"), ("200000", "400"))]
    assert caps == [900000, 150000, 1500000]
