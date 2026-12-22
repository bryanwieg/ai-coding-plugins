"""Claude's and Codex's usage readings: keep model calls under a share of the 5-hour and weekly windows, waiting on a Clock."""

import datetime
import glob
import json
import os
import select
import subprocess
import time

from pd.effects.system import ENTRYPOINT, Clock
from pd.rules.usage import usage_screen

LIMIT = 95.0
SCREEN_TIMEOUT = 60  # seconds; /usage answered in about 3
SIGN_IN_TIMEOUT = 20  # seconds; `claude auth status` answers at once
WINDOWS = {"five_hour": "5h window", "seven_day": "weekly"}


def _saved_path() -> str:
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(config, "claude-usage.json")


def saved_usage() -> tuple[dict, float]:
    """claude-usage.json's object and its modified time; OSError or ValueError when unreadable."""
    with open(_saved_path(), encoding="utf-8") as saved:
        return json.load(saved), os.fstat(saved.fileno()).st_mtime


def status_line_reading():
    """(written, {window: (percent used, resets_at)}) from claude-usage.json, or None."""
    try:
        data, written = saved_usage()
        limits = data.get("rate_limits") or {}
        return written, {k: (float(limits[k]["used_percentage"]), float(limits[k]["resets_at"]))
                         for k in WINDOWS if isinstance(limits.get(k), dict)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def screen_reading(now: float) -> dict:
    """The plan's usage meters from `claude -p /usage` (see pd.rules.usage.usage_screen); {} when it cannot be run or
    shows none. Its limits load only with nonessential traffic allowed, so that setting is left out of its
    environment. TZ=UTC makes it give its reset times in UTC."""
    env = {**{k: v for k, v in os.environ.items() if k != "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"}, **ENTRYPOINT, "TZ": "UTC"}
    try:
        done = subprocess.run(["claude", "-p", "/usage"], env=env, stdin=subprocess.DEVNULL, check=False,
                              capture_output=True, text=True, timeout=SCREEN_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    return usage_screen(done.stdout, now) if done.returncode == 0 else {}


def claude_sign_in() -> str | None:
    """The reason `claude auth status` shows Claude is out, not-installed or signed-out; None when signed in or when it
    gives no readable answer."""
    try:
        done = subprocess.run(["claude", "auth", "status"], stdin=subprocess.DEVNULL, check=False,
                              capture_output=True, text=True, timeout=SIGN_IN_TIMEOUT)
        # the exit status is not read: it is 1 when signed out, with the same JSON on stdout
        status = json.loads(done.stdout)
    except FileNotFoundError:
        return "not-installed"
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return "signed-out" if isinstance(status, dict) and status.get("loggedIn") is False else None


def last_event(stream: str) -> dict | None:
    """The last rate-limit event of a stream.jsonl, or None when it holds none or cannot be read."""
    found = None
    try:
        with open(stream, encoding="utf-8") as f:
            for line in f:
                if '"rate_limit_event"' in line:
                    found = line
        return json.loads(found) if found is not None else None
    except (OSError, ValueError):
        return None


def stream_reading(stream: str):
    """(written, {window: (percent used, resets_at)}) from the last rate-limit event of a stream.jsonl, or None."""
    event = last_event(stream)
    if event is None:
        return None
    try:
        written = datetime.datetime.fromisoformat(event["written_at"]).timestamp()
        return written, windows_of(event)
    except (TypeError, ValueError, KeyError, AttributeError):
        return None


def windows_of(event: dict) -> dict:
    """{window: (percent used, resets_at)} of one rate-limit event; {} when it holds no window."""
    windows = (event.get("rate_limit_info") or {}).get("unifiedWindows") or {}
    return {k: (100 * float(windows[k]["utilization"]), float(windows[k]["resetsAt"]))
            for k in WINDOWS if isinstance(windows.get(k), dict)}


def newest(streams):
    readings = [r for r in [status_line_reading(), *map(stream_reading, streams)] if r and r[1]]
    return max(readings, key=lambda r: r[0], default=None)


def over(streams, limit: float, now: float):
    """(window name, percent used, resets_at) of a live window at or over LIMIT in the newest reading, else None."""
    reading = newest(streams)
    for key, (used, resets) in (reading[1].items() if reading else []):
        if used >= limit and resets > now:
            return WINDOWS[key], used, resets
    return None


def tool_refusal(tool: str, exit: int, folder: str) -> dict | None:
    """Return a refused call’s reason (an UNAVAILABLE key), resets_at and message, or None."""
    if exit == 0:
        return None
    if tool == "claude-code":
        refusal = rejected(os.path.join(folder, "stream.jsonl"))
        if refusal is not None:
            return {"reason": "exhausted", "resets_at": refusal["resets_at"], "message": "Claude usage limit rejected the call"}
        if claude_sign_in() == "signed-out":
            return {"reason": "signed-out", "resets_at": None, "message": "Claude is signed out"}
        return None
    if tool == "codex" and exit == 9:
        with open(os.path.join(folder, "unavailable.json"), encoding="utf-8") as f:
            refusal = json.load(f)
        reason = refusal["reason"]
        resets = None
        if reason == "exhausted":
            hit = _codex_over(time.time())
            resets = hit[2] if hit else None
        elif reason == "signed-out" and codex_reading(time.time())[0] is None:
            reason = "cannot-run"
        return {"reason": reason, "resets_at": resets, "message": refusal["message"]}
    return None


def rejected(stream: str) -> dict | None:
    """The usage refusal the stream's last rate-limit event reports: its fullest window, percent used and reset time.

    window, used and resets_at are None when the refusal names no window."""
    event = last_event(stream)
    if event is None:
        return None
    try:
        if event["rate_limit_info"].get("status") != "rejected":
            return None
        windows = windows_of(event)
    except (KeyError, TypeError, AttributeError, ValueError):
        return None
    if not windows:
        return {"window": None, "used": None, "resets_at": None}
    key = max(windows, key=lambda k: windows[k][0])
    used, resets = windows[key]
    return {"window": WINDOWS[key], "used": used, "resets_at": resets}


def wait_under_limit(tool: str, streams: list[str], clock: Clock, say) -> None:
    """Wait for the refused call's tool to be below LIMIT before trying it again."""
    name = "Codex" if tool == "codex" else "Claude"
    while True:
        now = clock.now()
        hit = _codex_over(now) if tool == "codex" else over(streams, LIMIT, now)
        if not hit:
            return
        window, used, resets = hit
        at = datetime.datetime.fromtimestamp(resets, datetime.UTC)
        say(f"{name}'s {window} is {used:g}% used (limit {LIMIT:g}%); waiting until it resets at {at:%Y-%m-%d %H:%M} UTC")
        clock.sleep(max(60.0, resets - clock.now() + 60))
        streams = []  # a reset makes the old streams' readings stale; the status line or the next call reads anew


CODEX_TIMEOUT = 20  # seconds; the app server answers at once
CODEX_KEYS = {"primary": "five_hour", "secondary": "seven_day"}


def _login_status():
    """The finished `codex login status`; None when it timed out or could not run; FileNotFoundError when codex is missing."""
    try:
        return subprocess.run(["codex", "login", "status"], stdin=subprocess.DEVNULL, check=False,
                              capture_output=True, text=True, timeout=CODEX_TIMEOUT)
    except FileNotFoundError:
        raise
    except (OSError, subprocess.TimeoutExpired):
        return None


def _codex_windows(limits: dict, percent: str, resets: str) -> dict:
    """{five_hour|seven_day: (percent used, resets_at)} from Codex's primary and secondary, keys spelled by the caller."""
    return {name: (float(limits[key][percent]), float(limits[key][resets]))
            for key, name in CODEX_KEYS.items() if isinstance(limits.get(key), dict)}


def _answer_windows(line: str) -> dict | None:
    """The windows of the id 2 answer in this line of the app server's output; None for any other line."""
    try:
        answer = json.loads(line)
        if answer.get("id") != 2:
            return None
        result = answer["result"]
        return _codex_windows(result.get("rateLimits") or result, "usedPercent", "resetsAt")
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def _app_server_windows() -> dict:
    """Codex's windows from the app server, which answers only while its stdin stays open; {} on any failure."""
    requests = [{"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "pd", "version": "1"}}},
                {"method": "initialized"},
                {"id": 2, "method": "account/rateLimits/read"}]
    try:
        proc = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return {}
    deadline = time.monotonic() + CODEX_TIMEOUT
    try:
        proc.stdin.write("".join(json.dumps(r) + "\n" for r in requests))
        proc.stdin.flush()
        while select.select([proc.stdout], [], [], max(0.0, deadline - time.monotonic()))[0]:
            line = proc.stdout.readline()
            if not line:
                break
            windows = _answer_windows(line)
            if windows is not None:
                return windows
    except OSError:
        pass
    finally:
        proc.kill()
        proc.wait()
    return {}


def _log_windows() -> dict:
    home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
    pattern = os.path.join(glob.escape(home), "sessions", "**", "*.jsonl")
    try:
        logs = sorted(glob.glob(pattern, recursive=True), key=os.path.getmtime, reverse=True)
    except OSError:
        return {}
    for path in logs[:20]:
        windows = _log_file_windows(path)
        if windows:
            return windows
    return {}


def _log_file_windows(path: str) -> dict:
    found = {}
    try:
        with open(path, encoding="utf-8") as log:
            for line in log:
                if '"rate_limits"' not in line:
                    continue
                try:
                    limits = json.loads(line)["payload"]["rate_limits"]
                    found = _codex_windows(limits, "used_percent", "resets_at") or found
                except (ValueError, KeyError, TypeError, AttributeError):
                    continue
    except OSError:
        return {}
    return found


def codex_reading(now: float) -> tuple[str | None, dict]:
    """(the reason Codex cannot run, else None; {five_hour|seven_day: (percent used, resets_at)})."""
    try:
        status = _login_status()
    except FileNotFoundError:
        return "not-installed", {}
    if status is None:
        return None, {}
    if status.returncode != 0:
        return "signed-out", {}
    return None, _app_server_windows() or _log_windows()


def _codex_over(now: float):
    _, windows = codex_reading(now)
    hits = [(WINDOWS[k], used, resets) for k, (used, resets) in windows.items() if used >= LIMIT and resets > now]
    return max(hits, key=lambda hit: hit[2], default=None)
