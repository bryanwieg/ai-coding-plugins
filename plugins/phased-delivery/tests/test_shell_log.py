import os
from pathlib import Path
import subprocess
import time

from conftest import noexec


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "shell-log.sh"


def bash_tool(command):
    """The string Claude Code passes the prefix for a Bash-tool command (seen 2026-11-29)."""
    quoted = command.replace("'", "'\"'\"'")
    return ("source /home/u/.claude/shell-snapshots/snapshot-bash-1-x.sh 2>/dev/null || true && "
            f"\\builtin shopt -u extglob 2>/dev/null || true && eval '{quoted}' && pwd -P >| /dev/null")


def start(string, commands, **env):
    full = {**os.environ, **env}
    full.pop("CLAUDE_BUILD_COMMANDS", None)
    if commands:
        full["CLAUDE_BUILD_COMMANDS"] = str(commands)
    wrapper = ["bash", str(SCRIPT)] if noexec(SCRIPT) else [str(SCRIPT)]
    return subprocess.Popen([*wrapper, string], env=full, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def run(string, commands, **env):
    proc = start(string, commands, **env)
    out, err = proc.communicate("", timeout=20)
    return proc.returncode, out, err


def wait_for(check):
    deadline = time.monotonic() + 10
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def test_stop_marker(tmp_path):
    commands = tmp_path / "commands"
    commands.mkdir()
    server = tmp_path / "server.pid"

    # A server the command leaves running stays in the group NN.pid names.
    assert run(bash_tool(f"sleep 30 > /dev/null 2>&1 & echo $! > {server}; echo up"), commands)[:2] == (0, "up\n")
    group = int((commands / "01.pid").read_text())
    assert os.getpgid(int(server.read_text())) == group != os.getpgid(0)
    os.killpg(group, 9)

    # A TERM to the wrapper goes to the group and, with no NN.stop, the status is the command's.
    hang = f"sleep 30 > /dev/null 2>&1 & echo $! > {server}; echo waiting; sleep 30"
    proc = start(bash_tool(hang), commands)
    # a whole line: the start header holds the command's text, "waiting" included
    wait_for(lambda: (commands / "02.log").exists() and "waiting" in (commands / "02.log").read_text().splitlines())
    child = int(server.read_text())
    assert os.getpgid(child) == int((commands / "02.pid").read_text())
    proc.terminate()
    assert proc.communicate(timeout=20) == ("waiting\n", "") and proc.returncode == 143
    wait_for(lambda: not Path(f"/proc/{child}").exists() or "Z" in Path(f"/proc/{child}/stat").read_text().split()[2])
    assert (commands / "02.log").read_text().splitlines()[-1].endswith(" exit 143")

    proc = start(bash_tool("echo err >&2; sleep 30"), commands)
    wait_for(lambda: (commands / "03.log").exists() and "! err" in (commands / "03.log").read_text())
    line = "[build watchdog] stopped: no output for 2 s (CLAUDE_BUILD_TASK_STALL)"
    (commands / "03.stop").write_text(line + "\n")
    os.killpg(int((commands / "03.pid").read_text()), 15)
    assert proc.communicate(timeout=20) == ("", f"err\n{line}\n") and proc.returncode == 124
    last = (commands / "03.log").read_text().splitlines()[-1]
    assert last.startswith("-- end 20") and last.endswith(" exit 124 (stopped)")
