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
    assert len(list(commands.glob("*.log"))) == 8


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
    go, done = tmp_path / "go", tmp_path / "done"
    # each flag holds the command until the test has looked: at the cap, then while it still runs
    command = (f"yes 0123456789 | head -c 204800; while [ ! -e {go} ]; do sleep 0.05; done; "
               f"echo more; while [ ! -e {done} ]; do sleep 0.05; done; exit 7")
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
        done.touch()
        assert proc.wait(timeout=20) == 7
    assert out.read_text() == "0123456789\n" * 18618 + "01more\n"
    text = log.read_text()
    *_, truncated, end = text.splitlines()
    # the header repeats the command; past it, the 100-byte cap leaves little
    assert len(text) - len(command) < 160 and truncated == "-- truncated at the cap"
    assert end.startswith("-- end 20") and end.endswith(" exit 7")
    assert list(commands.glob("*.log")) == [log]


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

    # The stop marker's line ends stderr and the wrapper exits 124.
    proc = start(bash_tool("echo err >&2; sleep 30"), commands)
    wait_for(lambda: (commands / "03.log").exists() and "! err" in (commands / "03.log").read_text())
    line = "[build watchdog] stopped: no output for 2 s (CLAUDE_BUILD_TASK_STALL)"
    (commands / "03.stop").write_text(line + "\n")
    os.killpg(int((commands / "03.pid").read_text()), 15)
    assert proc.communicate(timeout=20) == ("", f"err\n{line}\n") and proc.returncode == 124
    last = (commands / "03.log").read_text().splitlines()[-1]
    assert last.startswith("-- end 20") and last.endswith(" exit 124 (stopped)")


def test_child_holding_output_does_not_delay(tmp_path):
    commands = tmp_path / "commands"
    commands.mkdir()
    pid = tmp_path / "child.pid"
    out = tmp_path / "out"
    with out.open("w") as sink:
        began = time.monotonic()
        proc = subprocess.Popen([str(SCRIPT), bash_tool(f"sleep 30 & echo $! > {pid}; echo bg; exit 5")],
                                stdout=sink, env={**os.environ, "CLAUDE_BUILD_COMMANDS": str(commands)})
        assert proc.wait(timeout=20) == 5
    assert time.monotonic() - began < 5
    os.kill(int(pid.read_text()), 9)
    lines = (commands / "01.log").read_text().splitlines()
    assert lines[1] == "bg" and lines[-1].startswith("-- end 20") and lines[-1].endswith(" exit 5")
