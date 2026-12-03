import json
from pathlib import Path
import subprocess
import sys

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN / "scripts" / "select-models.py"
# Made-up rows, one routing rule visible in each.
TABLE = PLUGIN / "tests" / "fixtures" / "routing-table.json"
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


def pair(picked):
    return picked["model"], picked["effort"]


def test_vector_match(tmp_path):
    every = offer(tmp_path, "Model A", "Model B", "Model C", "Model D", "Model F")
    # F high has coding 2 at a fifth of C high's cost but no intelligence level, so no comprehension.
    picked = build(every, "coding:0,comprehension:2,context:0,thinking:0")
    assert pair(picked) == ("model-c", "high") and picked["levels"]["comprehension"] == 2
    # All-zero needs: A high, the cheapest qualifying; A low is below level 0.
    assert pair(build(offer(tmp_path, "Model A", "Model C"))) == ("model-a", "high")
    # Another creator's cheaper, stronger rows that the tool does not offer change nothing.
    table = json.loads(TABLE.read_text())
    other = tmp_path / "other.json"
    other.write_text(json.dumps({**table, "candidates": [
        dict(c, creator="Other") if c["model"] == "Model G" else c for c in table["candidates"]]}))
    assert pair(build(every, "coding:0,comprehension:2,context:0,thinking:0", table=other)) == ("model-c", "high")
    # No offered candidate meets context 2: the router falls back and says so.
    unmet = build(offer(tmp_path, "Model A", "Model B"), "coding:0,comprehension:0,context:2,thinking:0")
    assert "no candidate meets the needs" in unmet["why"]


def test_escalation(tmp_path):
    available = offer(tmp_path, "Model A", ("Model C", ["high"]), "Model Fable")
    assert pair(build(available)) == ("model-a", "high")
    assert pair(route(available, "--role", "build", "--up", "1")) == ("model-c", "high")
    premium = route(available, "--role", "build", "--up", "2", "--premium-cap-usd", "5")
    assert pair(premium) == ("model-fable", "medium") and premium["premium"]  # Fable high is over its ceiling
    assert pair(route(available, "--role", "build", "--up", "2", "--premium-cap-usd", "0")) == ("model-c", "high")
    top = route(available, "--role", "top", "--premium-cap-usd", "5")
    assert pair(top) == ("model-fable", "medium") and top["cap_usd"] <= 5
    assert pair(route(available, "--role", "top")) == ("model-c", "high")


def test_time_and_cap(tmp_path):
    # Slowed down, A high is still cheapest by expected cost (16.5) but its expected time, 21, is over
    # 1.5 times C medium's 5.5.
    table = json.loads(TABLE.read_text())
    slow = tmp_path / "slow.json"
    slow.write_text(json.dumps({**table, "candidates": [
        dict(c, time_rel=20.0) if c["name"] == "Model A (high)" else c for c in table["candidates"]]}))
    assert pair(build(offer(tmp_path, "Model A", "Model C"), table=slow)) == ("model-c", "medium")
    # C xhigh ranks above C high and the tool offers xhigh and max; nothing goes above high.
    available = offer(tmp_path, "Model A", "Model C")
    for options in (("--role", "top"), ("--role", "build", "--needs", "coding:2,comprehension:2,context:2,thinking:2",
                                        "--up", "3")):
        assert route(available, *options)["effort"] in ("low", "medium", "high"), options


def test_budgets(tmp_path):
    available = offer(tmp_path, "Model A", "Model C")
    caps = [build(available, "coding:0,comprehension:0,context:0,thinking:0", "--prompt-tokens", tokens,
                  "--change-lines", lines)["cap_tokens"]
            for tokens, lines in (("30000", "50"), ("100", "10"), ("200000", "400"))]
    assert caps == [900000, 150000, 1500000]
