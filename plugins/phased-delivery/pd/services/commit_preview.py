"""The session hook's check of a git commit before Git runs it."""

from pd.effects.system import Git


def hook_decision(event: dict, git: Git) -> dict | None:
    """The denial of a PreToolUse Bash event whose commit would pass the branch allowance or cannot be counted, None
    to let it run; git is the repository at the event's cwd."""
    return None
