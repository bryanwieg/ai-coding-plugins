"""Claude session files: delete a session's transcript and folder under the config's projects folder."""

import os
import re
import shutil
import sys

from pd.data.files import json_object
from pd.effects.models import UUID_FORM


def delete_session(repo: str, session_id: str) -> list[str]:
    """Remove <CLAUDE_CONFIG_DIR or ~/.claude>/projects/<repo slug>/<session_id>.jsonl and its <session_id>/
    folder: the paths removed. An id not in UUID form removes nothing, with a warning on stderr."""
    if not UUID_FORM.fullmatch(session_id):
        print(f"pd.effects.sessions: session id {session_id!r} is not in UUID form; nothing is removed",
              file=sys.stderr)
        return []
    config = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    # claude names the project folder after its cwd with every non-alphanumeric character replaced by '-'
    project = os.path.join(config, "projects", re.sub(r"[^A-Za-z0-9]", "-", repo))
    paths = [os.path.join(project, session_id + ".jsonl"), os.path.join(project, session_id)]
    return [p for p in paths if _delete_path(p)]


def _delete_path(path: str) -> bool:
    """Remove a file, symlink or folder at path; False when nothing was there, or it vanished first."""
    try:
        if os.path.isdir(path) and not os.path.islink(path):
            shutil.rmtree(path)
        else:
            os.remove(path)
    except FileNotFoundError:
        return False
    return True


def sweep_sessions(runs_dir: str, repo: str) -> list[str]:
    """delete_session for each id a session.json under runs_dir records whose file still exists: the ids deleted."""
    ids = []
    for root, _, files in sorted(os.walk(runs_dir)):
        found = _recorded_id(os.path.join(root, "session.json")) if "session.json" in files else None
        if found is not None and found not in ids:
            ids.append(found)
    return [i for i in ids if delete_session(repo, i)]


def _recorded_id(path: str) -> str | None:
    """The string id a session.json records; None for an unreadable, non-object or id-less file."""
    try:
        with open(path, encoding="utf-8") as f:
            record = json_object(f.read())
    except (OSError, UnicodeDecodeError):
        return None
    found = (record or {}).get("id")
    return found if isinstance(found, str) else None
