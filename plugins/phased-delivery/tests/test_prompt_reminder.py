"""hooks/prompt-reminder.sh on a UserPromptSubmit input: it adds context only when the prompt itself asks for a
change, and is silent otherwise."""
import json
from pathlib import Path
import subprocess

import pytest

HOOK = Path(__file__).resolve().parents[1] / "hooks" / "prompt-reminder.sh"

# the hook's input, whether it reminds
PROMPTS = [
    ("a prompt asking for a change", {"prompt": "please refactor the parser"}, True),
    ("a prompt asking for none", {"prompt": "what does the parser do?"}, False),
    ("a matching word in another field only", {"cwd": "/work/build", "prompt": "what is this?",
                                               "transcript_path": "/t/plan.jsonl"}, False),
    ("a matching word at the start of a later line", {"prompt": "the parser is slow\nrewrite it"}, True),
]


@pytest.mark.parametrize("given, reminds", [row[1:] for row in PROMPTS], ids=[row[0] for row in PROMPTS])
def test_reminder_follows_the_prompt(given, reminds):
    done = subprocess.run(["sh", str(HOOK)], input=json.dumps(given), check=True, capture_output=True, text=True)
    if not reminds:
        assert done.stdout == ""
        return
    added = json.loads(done.stdout)["hookSpecificOutput"]
    assert added["hookEventName"] == "UserPromptSubmit" and added["additionalContext"]
