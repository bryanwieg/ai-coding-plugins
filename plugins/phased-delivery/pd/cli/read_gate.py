"""The PreToolUse hook on Read and Bash: reads the event on stdin and prints a `deny` answer for a refused read.

Usage:
  python3 scripts/read-gate.py [EXEMPT_DOCUMENT...]

A read of an EXEMPT_DOCUMENT, an absolute path, may run at any length.

Always exit 0.
"""

import json
import sys

from pd.effects.read_gate import refusal
from pd.effects.system import Git, Runner
from pd.services.session_edits import denial


def main(argv: list[str]) -> int:
    try:
        event = json.load(sys.stdin.buffer)
        top = Git(event["cwd"], Runner()).toplevel()
    except (KeyError, OSError, RecursionError, TypeError, ValueError) as error:
        print(f"read-gate.py: the hook event on stdin is unusable, so nothing was checked: {error}", file=sys.stderr)
        return 0
    why = top and refusal(top, event, argv)
    if why:
        print(json.dumps(denial(why)))
    return 0
