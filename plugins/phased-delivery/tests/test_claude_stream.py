import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
STREAMS = Path(__file__).resolve().parent / "fixtures" / "streams"

spec = importlib.util.spec_from_file_location("run_phase", SCRIPTS / "run-phase.py")
run_phase = importlib.util.module_from_spec(spec)
spec.loader.exec_module(run_phase)


def start(tmp_path, fixture, pauses, stall):
    """Start claude-build.sh with a stub `claude` that replays FIXTURE, sleeping PAUSES[n] seconds after line n."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (tmp_path / "prompt.md").write_text("Build stage 03.1.")
    stub = bin_dir / "claude"
    stub.write_text(f"""#!{sys.executable}
import sys, time
if "--version" in sys.argv:
    sys.exit("error: option '--thinking-display <display>' argument 'check' is invalid")
pauses = {pauses!r}
for n, line in enumerate(open({str(STREAMS / fixture)!r}), 1):
    print(line, end="", flush=True)
    time.sleep(pauses.get(n, 0))
""")
    stub.chmod(0o755)
    # a test HOME, so --settings does not depend on this machine's plugins
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "HOME": str(tmp_path / "home"),
           "CLAUDE_BUILD_STALL": stall}
    for name in ("CLAUDE_BUILD_PERMISSIONS", "CLAUDE_CONFIG_DIR", "CLAUDE_BUILD_PLUGINS"):
        env.pop(name, None)
    return subprocess.Popen(
        ["sh", SCRIPTS / "claude-build.sh", str(tmp_path), str(tmp_path / "prompt.md"), "opus", "high", "2.5",
         str(tmp_path / "out")],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )


# the single silence limit stops a call that waits on its background task; 02.2 removes the mark
@pytest.mark.xfail(strict=True)
def test_background_wait_survives(tmp_path):
    # the first result is line 6 of the fixture; the task is cleared, and the call goes on, after the silence
    call = start(tmp_path, "background-wait.jsonl", {6: 3}, stall="1")
    stdout, _ = call.communicate()
    assert call.returncode == 0
    assert (tmp_path / "out" / "report.md").read_text() == "done"
    assert stdout == "Tokens: 90314\nCost: 0.13\n"


def test_partial_messages_seen_not_saved(tmp_path):
    out = tmp_path / "out"
    # the stub stops for a while in the middle of the thinking deltas (line 9 of the fixture)
    call = start(tmp_path, "partial-messages.jsonl", {9: 2}, stall="30")
    def seen():
        return (out / "live.log").read_text() if (out / "live.log").exists() else ""
    deadline = time.monotonic() + 1.5
    while time.monotonic() < deadline and "23 to" not in seen():
        time.sleep(0.05)
    assert seen() == "I'm multiplying 17 by 23 to"
    assert call.poll() is None  # seen while the call runs
    call.communicate()
    assert call.returncode == 0

    fixture = (STREAMS / "partial-messages.jsonl").read_text().splitlines(keepends=True)
    saved = [line for line in fixture if '"type":"stream_event"' not in line and '"subtype":"thinking_tokens"' not in line]
    assert len(saved) < len(fixture) and (out / "stream.jsonl").read_text() == "".join(saved)

    live = (out / "live.log").read_text()
    assert "I'm multiplying 17 by 23 to get 391." in live
    assert "The background job is running. I'll wait for it to finish.\n" in live
    assert "\n-- Bash: " in live

    # progress.log holds the texts run-phase.py prints behind its label
    printed = [x.removeprefix("[02.1] ") for line in saved for x in run_phase.feed("02.1", json.loads(line))]
    progress = (out / "progress.log").read_text().splitlines()
    assert progress == printed
    assert progress[0].startswith("thinking: I'm multiplying 17 by 23")
    assert progress[1].startswith("Bash: ") and progress[-1] == "result: success, $0.12"
