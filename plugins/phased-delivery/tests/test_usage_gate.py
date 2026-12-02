import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import usage_gate  # noqa: E402

FUTURE = 4102444800  # 2100-01-01


def stream(path, utilization_5h, utilization_week, written, status="allowed"):
    event = {"type": "rate_limit_event", "written_at": written,
             "rate_limit_info": {"status": status, "unifiedWindows": {
                 "five_hour": {"utilization": utilization_5h, "resetsAt": FUTURE},
                 "seven_day": {"utilization": utilization_week, "resetsAt": FUTURE}}}}
    path.write_text(json.dumps({"type": "system"}) + "\n" + json.dumps(event) + "\n")
    return str(path)


def status_line(config, five_hour, week, mtime):
    path = config / "claude-usage.json"
    path.write_text(json.dumps({"rate_limits": {
        "five_hour": {"used_percentage": five_hour, "resets_at": FUTURE},
        "seven_day": {"used_percentage": week, "resets_at": FUTURE}}}))
    os.utime(path, (mtime, mtime))


@pytest.fixture
def config(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    return tmp_path


def test_newest_reading_decides(config, tmp_path):
    # status line written 2026-12-02 23:00 at 96% of the 5h window; a call's stream at 23:30 says 40%
    status_line(config, 96, 50, 1796252400)
    later = stream(tmp_path / "s.jsonl", 0.40, 0.50, "2026-12-02T23:30:00Z")
    assert usage_gate.over([later]) is None
    # without the newer stream the status line decides
    assert usage_gate.over([]) == ("5h window", 96.0, FUTURE)
    # the weekly window counts too, at exactly the limit
    older = stream(tmp_path / "o.jsonl", 0.10, 0.95, "2026-12-03T00:00:00Z")
    assert usage_gate.over([older]) == ("weekly", 95.0, FUTURE)


def test_rejected_and_wait(config, tmp_path):
    refused = stream(tmp_path / "r.jsonl", 1, 0.8, "2026-12-02T23:26:37Z", status="rejected")
    assert usage_gate.rejected(refused)
    assert not usage_gate.rejected(stream(tmp_path / "a.jsonl", 0.2, 0.8, "2026-12-02T23:00:00Z"))
    assert not usage_gate.rejected(str(tmp_path / "missing.jsonl"))
    said, slept = [], []
    # after one sleep the stale stream is dropped and no status line exists: the wait ends
    usage_gate.wait([refused], said.append, sleep=slept.append, now=lambda: FUTURE - 3600)
    assert len(said) == 1 and "5h window is 100% used" in said[0] and slept == [3660]


def test_cli_exits(config, tmp_path):
    run = lambda *a: subprocess.run([sys.executable, SCRIPTS / "usage_gate.py", *a], capture_output=True, text=True,
                                    env={**os.environ, "CLAUDE_CONFIG_DIR": str(config)})
    assert run().returncode == 3
    status_line(config, 20, 96, 1796252400)
    hit = run()
    assert hit.returncode == 5 and "weekly 96% used" in hit.stdout
    assert run("--limit", "97").returncode == 0
