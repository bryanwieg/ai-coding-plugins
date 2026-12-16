"""scripts/codex-build.sh with a stub `codex`: its exit code and the token count it prints for the stage commit."""
import json
import os
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "codex-build.sh"
COMPLETED = {"type": "turn.completed", "usage": {"input_tokens": 100, "output_tokens": 5}}
# A lapsed subscription (plan_type "free"), captured 2026-11-22: the plan's models are refused.
REFUSED = "The 'gpt-6.2-sol' model is not supported when using Codex with a ChatGPT account."


def failed(message):
    return {"type": "turn.failed", "error": {"message": message}}


def run(tmp_path, events):
    """Run the script with a stub `codex` that prints events as JSON lines."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
    stub = bin_dir / "codex"
    stub.write_text(f'#!/bin/sh\ncat "{tmp_path / "events.jsonl"}"\n')
    stub.chmod(0o755)
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}"}
    env.pop("CODEX_BUILD_SANDBOX", None)
    return subprocess.run(
        ["sh", SCRIPT, str(tmp_path), str(tmp_path / "prompt.md"), "m", "low", str(tmp_path / "out")],
        env=env, check=False, capture_output=True, text=True)


# Codex's events, the script's exit, the tokens it prints
OUTCOMES = [
    ("a completed turn", [{"type": "turn.started"}, COMPLETED], 0, "105"),
    ("a refused model ran no turn", [{"type": "turn.started"}, {"type": "error", "message": REFUSED}, failed(REFUSED)],
     6, "unknown"),
    ("the usage limit is out of quota", [failed("You've hit your usage limit. Try again later.")], 7, "unknown"),
    ("the free plan's limit ran no turn", [failed("You've hit your usage limit. Upgrade to Plus to continue.")],
     6, "unknown"),
]


@pytest.mark.parametrize("events, code, tokens", [row[1:] for row in OUTCOMES], ids=[row[0] for row in OUTCOMES])
def test_outcomes(tmp_path, events, code, tokens):
    result = run(tmp_path, events)
    assert (result.returncode, result.stdout.split()) == (code, ["Tokens:", tokens])
