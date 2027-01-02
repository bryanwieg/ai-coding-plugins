import json
import os
import select
import shutil
import subprocess
import time
from collections.abc import Sequence

CODEX_TIMEOUT = 20  # seconds; the app server answers at once


def app_server_answer(method: str, params: dict | None = None, flags: Sequence[str] = ()) -> dict | None:
    """The result of one request to Codex's app server, started with the options flags, which answers only while its
    stdin stays open; None on any failure."""
    requests = [{"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "pd", "version": "1"}}},
                {"method": "initialized"},
                {"id": 2, "method": method, **({} if params is None else {"params": params})}]
    try:
        proc = subprocess.Popen(["codex", "app-server", *flags], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL, text=True)
    except OSError:
        return None
    deadline = time.monotonic() + CODEX_TIMEOUT
    try:
        proc.stdin.write("".join(json.dumps(r) + "\n" for r in requests))
        proc.stdin.flush()
        while select.select([proc.stdout], [], [], max(0.0, deadline - time.monotonic()))[0]:
            line = proc.stdout.readline()
            if not line:
                break
            answer = json.loads(line)
            if answer.get("id") == 2:
                return answer.get("result")
    except (OSError, ValueError, AttributeError):
        pass
    finally:
        proc.kill()
        proc.wait()
    return None


def hooks_warning() -> str | None:
    """Report what a separate app server sees. The active session can have different trust settings."""
    if "CODEX_THREAD_ID" not in os.environ:
        return None
    if not shutil.which("codex"):
        return "WARNING: cannot check phased-delivery hooks: codex executable not found on PATH."
    answer = app_server_answer("hooks/list", {"cwds": [os.getcwd()]})
    try:
        hooks = [h for entry in answer["data"] for h in entry["hooks"]
                 if (h.get("pluginId") or "").startswith("phased-delivery@")]
        problems = [f"{h['eventName']} disabled" if not h["enabled"] else f"{h['eventName']} trust={h['trustStatus']}"
                    for h in hooks if not h["enabled"] or h["trustStatus"] not in ("trusted", "managed")]
    except (KeyError, TypeError, AttributeError):
        what = "could not check phased-delivery hook status"
    else:
        if hooks and not problems:
            return None
        what = ", ".join(problems) if hooks else "no phased-delivery hooks listed"
    return (f"WARNING: separate Codex app server: {what}. "
            "Check /hooks in the active session to verify which hooks are enabled and trusted.")
