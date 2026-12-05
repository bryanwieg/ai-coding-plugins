#!/usr/bin/env python3
"""Keep phased-delivery's model calls under a share of Claude's usage windows.

Usage: usage_gate.py [--limit PERCENT] [STREAM ...]

Reads the newest usage reading: the status line's claude-usage.json in
$CLAUDE_CONFIG_DIR or ~/.claude, or the last rate-limit event of each
STREAM (a call's stream.jsonl), whichever was written last. Prints one line
and exits 0 when both the 5-hour and the weekly window are under PERCENT
(default 95), 5 when either is at or over it (the line names the window and
its reset time), 3 with no reading.
"""

import argparse
import datetime
import glob
import json
import os
import sys
import time

LIMIT = 95.0
WINDOWS = {"five_hour": "5h window", "seven_day": "weekly"}


def status_line_reading():
    """(written, {window: (percent used, resets_at)}) from claude-usage.json, or None."""
    path = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude"), "claude-usage.json")
    try:
        with open(path, encoding="utf-8") as f:
            limits = json.load(f).get("rate_limits") or {}
        written = os.path.getmtime(path)
        return written, {k: (float(limits[k]["used_percentage"]), float(limits[k]["resets_at"]))
                         for k in WINDOWS if isinstance(limits.get(k), dict)}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def stream_reading(path):
    """(written, {window: (percent used, resets_at)}) from the last rate-limit event of a stream.jsonl, or None."""
    found = None
    try:
        with open(path, encoding="utf-8") as f:
            for line in f:
                if '"rate_limit_event"' in line:
                    found = line
    except OSError:
        return None
    if found is None:
        return None
    try:
        event = json.loads(found)
        written = datetime.datetime.fromisoformat(event["written_at"].replace("Z", "+00:00")).timestamp()
        return written, windows_of(event)
    except (TypeError, ValueError, KeyError, AttributeError):
        return None


def windows_of(event):
    """{window: (percent used, resets_at)} of one rate-limit event; {} when it holds no window."""
    windows = (event.get("rate_limit_info") or {}).get("unifiedWindows") or {}
    return {k: (100 * float(windows[k]["utilization"]), float(windows[k]["resetsAt"]))
            for k in WINDOWS if isinstance(windows.get(k), dict)}


def newest(streams):
    readings = [r for r in [status_line_reading(), *map(stream_reading, streams)] if r and r[1]]
    return max(readings, key=lambda r: r[0], default=None)


def over(streams=(), limit=LIMIT, now=None):
    """(window name, percent used, resets_at) of a live window at or over LIMIT in the newest reading, else None."""
    reading = newest(streams)
    now = time.time() if now is None else now
    for key, (used, resets) in (reading[1].items() if reading else []):
        if used >= limit and resets > now:
            return WINDOWS[key], used, resets
    return None


def rejected(stream):
    """True when the stream's last rate-limit event says the call was refused for usage."""
    found = None
    try:
        with open(stream, encoding="utf-8") as f:
            for line in f:
                if '"rate_limit_event"' in line:
                    found = line
        return found is not None and json.loads(found)["rate_limit_info"].get("status") == "rejected"
    except (OSError, ValueError, KeyError, TypeError):
        return False


def recent_streams(folder):
    """The newest few stream.jsonl files under FOLDER, newest first."""
    paths = glob.glob(os.path.join(folder, "**", "stream.jsonl"), recursive=True)
    return sorted(paths, key=os.path.getmtime, reverse=True)[:3]


def wait(streams, say, limit=LIMIT, sleep=time.sleep, now=time.time):
    """Sleep until no window is at or over LIMIT, saying why each time it waits."""
    while True:
        hit = over(streams, limit, now())
        if not hit:
            return
        name, used, resets = hit
        at = datetime.datetime.fromtimestamp(resets, datetime.timezone.utc)
        say(f"Claude's {name} is {used:g}% used (limit {limit:g}%); waiting until it resets at {at:%Y-%m-%d %H:%M} UTC")
        sleep(max(60.0, resets - now() + 60))
        streams = ()  # a reset makes the old streams' readings stale; the status line or the next call reads anew


def main(argv):
    p = argparse.ArgumentParser(description="Keep model calls under a share of Claude's usage windows.")
    p.add_argument("--limit", type=float, default=LIMIT)
    p.add_argument("streams", nargs="*")
    a = p.parse_args(argv)
    if newest(a.streams) is None:
        print("no Claude usage reading")
        return 3
    hit = over(a.streams, a.limit)
    if hit:
        at = datetime.datetime.fromtimestamp(hit[2], datetime.timezone.utc)
        print(f"{hit[0]} {hit[1]:g}% used, at or over {a.limit:g}%; resets {at:%Y-%m-%d %H:%M} UTC")
        return 5
    print(f"under {a.limit:g}% in both windows")
    return 0


if __name__ == "__main__":  # the command runs pd; old scripts and the parity tests still load the module body
    import pd_command
    sys.exit(pd_command.run("usage_gate", sys.argv[1:]))
