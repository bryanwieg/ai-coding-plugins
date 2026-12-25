import json
import os
import select
import subprocess
import time

CODEX_TIMEOUT = 20  # seconds; the app server answers at once


def app_server_answer(method: str, params: dict | None = None) -> dict | None:
    """The result of one request to Codex's app server, which answers only while its stdin stays open; None on any
    failure."""
    requests = [{"id": 1, "method": "initialize", "params": {"clientInfo": {"name": "pd", "version": "1"}}},
                {"method": "initialized"},
                {"id": 2, "method": method, **({} if params is None else {"params": params})}]
    try:
        proc = subprocess.Popen(["codex", "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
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
    """What to tell the user when this command runs in a Codex session that skips hooks of this plugin; None when it
    runs them all, and in a Claude session, as Claude asks for no approval of a plugin's hooks."""
    if "CODEX_THREAD_ID" not in os.environ:
        return None
    answer = app_server_answer("hooks/list", {"cwds": [os.getcwd()]})
    try:
        hooks = [h for entry in answer["data"] for h in entry["hooks"]
                 if (h.get("pluginId") or "").startswith("phased-delivery@")]
        skipped = [h["eventName"] for h in hooks
                   if not h["enabled"] or h["trustStatus"] not in ("trusted", "managed")]
    except (KeyError, TypeError, AttributeError):
        return ("WARNING: could not check whether Codex runs the phased-delivery hooks. Tell the user to open /hooks "
                "in Codex and see that each is trusted.")
    if hooks and not skipped:
        return None
    what = f"skips {len(skipped)} of the {len(hooks)} phased-delivery hooks ({', '.join(skipped)})" if hooks else \
        "has no phased-delivery hooks"
    fix = "open /hooks in Codex, then trust and enable them" if hooks else "install and enable the plugin in Codex"
    return f"WARNING: Codex {what}, so checks of edits, turns or commits are missing. Tell the user now to {fix}."
