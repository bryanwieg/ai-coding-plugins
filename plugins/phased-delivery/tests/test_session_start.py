import json
import os
from pathlib import Path
import subprocess
import sys

GATE = Path(__file__).resolve().parents[1] / "scripts" / "case-gate.py"


def hook_context(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    stub = bin_dir / "codex"
    stub.write_text("#!/bin/sh\nexit 0\n")
    stub.chmod(0o755)
    base = {k: v for k, v in os.environ.items() if k != "AI_CODEX"}
    result = subprocess.run(
        [sys.executable, str(GATE), "start"], input=json.dumps({"cwd": str(tmp_path)}), capture_output=True, text=True, check=True,
        env={**base, "CLAUDE_CONFIG_DIR": str(tmp_path), "CODEX_HOME": str(tmp_path),
             "PATH": f"{bin_dir}{os.pathsep}{base['PATH']}"},
    )
    return json.loads(result.stdout)["hookSpecificOutput"]["additionalContext"]


def test_lists_phase_folders(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text(".ai-scratchpad/\n")
    for where, name, status in (("docs/plans", "01-a", "planned"), ("docs/plans", "02-b", "built abc123"),
                                (".ai-scratchpad/plans", "01-c", "planned"),
                                (".ai-scratchpad/plans/archive", "01-d", "planned")):
        d = tmp_path / where / "x" / name
        d.mkdir(parents=True)
        (d / "phase.md").write_text(
            f"# Phase\n\nImplement with the implement-in-phases skill; do not build.\nStatus: {status}\n")
    context = hook_context(tmp_path)
    assert "- docs/plans/x/01-a/phase.md (planned)" in context
    assert "02-b" not in context
    assert "- .ai-scratchpad/plans/x/01-c/phase.md (planned)" in context  # ignored, still listed
    assert "01-d" not in context
