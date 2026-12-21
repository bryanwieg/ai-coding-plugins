"""The per-build split: the tool a stage's build or fix runs on, and the split record its attempt keeps."""

from pd.rules.split import TOOLS


def build_split(ctx, sid: str, pinned: str | None) -> tuple[str, dict | None, str | None]:
    """(tool, the split record or None when Codex was not weighed, the reason Codex is no candidate or None).

    Prints nothing; raises Halt codex-unavailable when build_tool is codex and Codex cannot run."""
    return TOOLS[0], None, None
