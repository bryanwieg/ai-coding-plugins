import datetime
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "codex-usage.py"


def run(tmp_path, stub_status=0, *args, **env):
    """Run the script with only a stub `codex` (exiting stub_status) on PATH; None means no codex.

    The stub appends its arguments to bin/codex.calls; the cache lives in tmp_path, never ~/.claude.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir(exist_ok=True)
    if stub_status is not None:
        stub = bin_dir / "codex"
        stub.write_text('#!/bin/sh\necho "$*" >> "$0.calls"\nexit "$STUB_STATUS"\n')
        stub.chmod(0o755)
    base = {k: v for k, v in os.environ.items() if k != "AI_CODEX"}
    return subprocess.run(
        [sys.executable, SCRIPT, *args],
        env={**base, "CODEX_HOME": str(tmp_path), "CLAUDE_CONFIG_DIR": str(tmp_path),
             "PATH": str(bin_dir), "STUB_STATUS": str(stub_status or 0), **env},
        check=False, capture_output=True, text=True,
    )


def write_log(tmp_path, primary_used=10, weekly_used=10, primary_reset=3600, weekly_reset=86400):
    now = time.time()
    limits = {
        "primary": {"used_percent": primary_used, "window_minutes": 300, "resets_at": now + primary_reset},
        "secondary": {"used_percent": weekly_used, "window_minutes": 10080, "resets_at": now + weekly_reset},
    }
    log = tmp_path / "sessions/2026/11/20/s.jsonl"
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"payload": {"rate_limits": limits}}) + "\n")


def test_no_sessions(tmp_path):
    assert run(tmp_path).returncode == 2


@pytest.mark.parametrize(
    "stub_status, args, code, cause",
    [
        (1, (), 4, "not signed in; run codex login --device-auth"),
    ],
)
def test_daily_cache(tmp_path, stub_status, args, code, cause):
    write_log(tmp_path)
    cache = tmp_path / "codex-availability.json"
    calls = tmp_path / "bin" / "codex.calls"
    today = datetime.date.today().isoformat()

    assert run(tmp_path, stub_status, AI_CODEX="off").returncode == 3
    assert not cache.exists()

    assert run(tmp_path, stub_status, *args).returncode == code
    assert json.loads(cache.read_text()) == {"date": today, "on": False, "cause": cause}

    calls.unlink(missing_ok=True)
    cached = run(tmp_path, 0)
    assert cached.returncode == 3
    assert cached.stdout == (f"Codex is off today: {cause} "
                             "(cached; run codex-usage.py --recheck after fixing it)\n")
    assert not calls.exists()

    rechecked = run(tmp_path, 0, "--recheck")
    assert rechecked.returncode == 0 and "room left" in rechecked.stdout
    assert json.loads(cache.read_text()) == {"date": today, "on": True}

    calls.unlink()
    assert run(tmp_path, 1).returncode == 0
    assert not calls.exists()

    cache.write_text(json.dumps({"date": "2000-01-01", "on": False, "cause": "old"}))
    assert run(tmp_path, 0).returncode == 0
    assert calls.read_text() == "login status\n"
