import os
from pathlib import Path
import subprocess
import time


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
    return subprocess.Popen([str(SCRIPT), string], env=full, stdin=subprocess.PIPE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)


def run(string, commands, stdin="", **env):
    proc = start(string, commands, **env)
    out, err = proc.communicate(stdin, timeout=20)
    return proc.returncode, out, err


def wait_for(check, seconds=10):
    deadline = time.monotonic() + seconds
    while not check():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.05)


def settled(path):
    """PATH's mtime once it has stopped changing for 0.3 s."""
    while True:
        seen = path.stat().st_mtime_ns
        time.sleep(0.3)
        if path.stat().st_mtime_ns == seen:
            return seen


def test_command_output_logged_and_unchanged(tmp_path):
    commands = tmp_path / "commands"
    commands.mkdir()

    code, out, err = run(bash_tool("echo out; echo err >&2; exit 3"), commands)
    assert (code, out, err) == (3, "out\n", "err\n")
    lines = (commands / "01.log").read_text().splitlines()
    assert lines[0].startswith("-- start 20") and lines[0].endswith(" echo out; echo err >&2; exit 3")
    assert sorted(lines[1:3]) == ["! err", "out"]  # two pipes: their order is not kept
    assert lines[3].startswith("-- end 20") and lines[3].endswith(" exit 3")

    quoted = "printf 'a\nb' && echo 'it'\\''s'"
    assert run(bash_tool(quoted), commands)[:2] == (0, "a\nbit's\n")
    assert (commands / "02.log").read_text().splitlines()[0].endswith(" " + quoted.replace("\n", "\\n"))

    # A background child with its output redirected does not hold the wrapper open.
    pid = tmp_path / "child.pid"
    began = time.monotonic()
    assert run(bash_tool(f"sleep 30 > /dev/null 2>&1 & echo $! > {pid}; echo bg"), commands)[:2] == (0, "bg\n")
    assert time.monotonic() - began < 10
    os.kill(int(pid.read_text()), 9)

    # Lines printed so far are in the log while the command runs.
    go = tmp_path / "go"
    running = start(bash_tool(f"echo first; while [ ! -e {go} ]; do sleep 0.05; done"), commands)
    log = commands / "04.log"
    wait_for(lambda: log.exists() and "first\n" in log.read_text())
    assert running.poll() is None
    go.touch()
    assert running.communicate(timeout=20)[0] == "first\n"

    # Commands starting together each claim their own number.
    together = [start(bash_tool(f"echo {i}"), commands) for i in range(4)]
    assert [p.communicate(timeout=20)[0] for p in together] == [f"{i}\n" for i in range(4)]
    outputs = sorted((commands / f"{n:02d}.log").read_text().splitlines()[1] for n in range(5, 9))
    assert outputs == ["0", "1", "2", "3"]
    assert len(list(commands.iterdir())) == 8


def test_other_commands_pass_through(tmp_path):
    commands = tmp_path / "commands"
    commands.mkdir()
    for string in ['sh -c "cat; echo hook-err >&2; exit 2"', "cat; echo hook-err >&2; exit 2"]:
        assert run(string, commands, stdin="in\n") == (2, "in\n", "hook-err\n")
    assert run(bash_tool("cat; exit 4"), None, stdin="in\n") == (4, "in\n", "")
    assert run(bash_tool("cat; exit 4"), tmp_path / "missing", stdin="in\n") == (4, "in\n", "")
    assert list(tmp_path.rglob("*.log")) == []


def test_log_cap(tmp_path):
    commands = tmp_path / "commands"
    commands.mkdir()
    out = tmp_path / "out"
    go = tmp_path / "go"
    command = (f"yes 0123456789 | head -c 204800; while [ ! -e {go} ]; do sleep 0.05; done; "
               "echo more; sleep 1; exit 7")
    with out.open("w") as sink:
        proc = subprocess.Popen([str(SCRIPT), bash_tool(command)], stdout=sink,
                                env={**os.environ, "CLAUDE_BUILD_COMMANDS": str(commands),
                                     "CLAUDE_BUILD_LOG_CAP": "100"})
        log = commands / "01.log"
        wait_for(lambda: out.stat().st_size == 204800 and log.read_text().endswith("-- truncated at the cap\n"))
        before = settled(log)
        go.touch()
        wait_for(lambda: log.stat().st_mtime_ns > before)
        assert proc.poll() is None
        assert proc.wait(timeout=20) == 7
    assert out.read_text() == "0123456789\n" * 18618 + "01more\n"
    text = log.read_text()
    assert len(text) < 400 and text.endswith("\n-- truncated at the cap\n")
    assert list(commands.iterdir()) == [log]
