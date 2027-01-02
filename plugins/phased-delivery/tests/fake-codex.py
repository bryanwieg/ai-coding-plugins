#!/usr/bin/env python3
"""Stands in for `codex exec` on PATH in the driver's tests: takes the next step of FAKE_CLAUDE_PLAN as
fake-claude.sh does, and prints its structured answer as codex's events. As `codex app-server` it gives no answer."""
import json
import os
import subprocess
import sys
import uuid

if sys.argv[1:2] == ["app-server"]:
    sys.exit()
FAKE_CLAUDE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fake-claude.sh")
done = subprocess.run(["sh", FAKE_CLAUDE], input=sys.stdin.read(), capture_output=True, text=True,
                      check=False)
sys.stderr.write(done.stderr)
if done.returncode:
    sys.exit(done.returncode)
answer = json.dumps(json.loads(done.stdout.splitlines()[-1]).get("structured_output"))
for event in ({"type": "thread.started", "thread_id": str(uuid.uuid4())},
              {"type": "item.completed", "item": {"id": "m", "type": "agent_message", "text": answer}},
              {"type": "turn.completed", "usage": {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}}):
    print(json.dumps(event))
