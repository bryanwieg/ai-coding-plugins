"""The user's switch that refuses the session's own edits and commits in a repository."""

import os
import re

from pd.effects.system import Git
from pd.services.direct_work import PATH_KEY_BY_EDIT_TOOL

SWITCH = ".sandbox/block-session-edits"
OPEN_FOLDER = ".ai-scratchpad"
REFUSAL = (f"the user's switch {SWITCH} blocks direct edits and commits here. Plan changes with plan-in-phases and "
           "build them with implement-in-phases. When a workflow needs this session itself to edit or commit, stop "
           f"and ask the user to remove {SWITCH} from outside the session; do not reach the files another way.")
PATCHED = re.compile(r"^\s*\*\*\* (?:Add File|Update File|Delete File|Move to): (.*?)\s*$", re.MULTILINE)


def denial(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def blocked(repo: Git) -> bool:
    """Whether the switch is on for repo, whose top is that of a working tree."""
    common = os.path.realpath(repo.common_dir())
    # shortcut: a git directory kept apart from its main tree, as a submodule's, does not lead there, so each of its
    # trees answers for itself; follow it when the switch must cover linked worktrees of such a repository
    main = os.path.dirname(common) if os.path.basename(common) == ".git" else repo.top
    return os.path.exists(os.path.join(main, SWITCH))


def edit_decision(event: dict, git: Git) -> dict | None:
    """The denial of a PreToolUse edit event, git the repository at its cwd, else None."""
    tool = event.get("tool_name")
    if tool != "apply_patch" and tool not in PATH_KEY_BY_EDIT_TOOL:
        return None
    try:
        given = event["tool_input"]
        paths = PATCHED.findall(given["command"]) if tool == "apply_patch" else [given[PATH_KEY_BY_EDIT_TOOL[tool]]]
        refused = any(_refused(os.path.realpath(os.path.join(git.top, path)), git) for path in paths)
    except Exception as error:  # noqa: BLE001 -- an error that left the hook would let the edit run
        return denial(f"the edit could not be judged: {type(error).__name__}: {error}")
    return denial(REFUSAL) if refused else None


def _refused(path: str, git: Git) -> bool:
    folder = os.path.dirname(path)
    # git finds no working tree from inside a .git folder
    while not os.path.isdir(folder) or ".git" in folder.split(os.sep):
        folder = os.path.dirname(folder)
    top = Git(folder, git.runner).toplevel()
    if top is None or os.path.relpath(path, top).split(os.sep)[0] == OPEN_FOLDER:
        return False
    return blocked(Git(top, git.runner))
