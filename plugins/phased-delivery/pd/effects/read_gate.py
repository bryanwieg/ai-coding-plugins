"""The rule on how much of a file one Read or shell call may print, and the hook that applies it."""


def refusal(top: str, event: dict) -> str | None:
    """Why the PreToolUse event's call is refused, with each refused file's blocks as `first-last: line`; None when it
    may run. top is the repository."""
    return None


def claude_hooks() -> dict:
    """The `hooks` value of Claude's settings."""
    return {}


def codex_flags(repo: str) -> list[str] | None:
    """The `-c` options giving codex the hook and trust in it alone; None without a usable `hooks/list` answer."""
    return None
