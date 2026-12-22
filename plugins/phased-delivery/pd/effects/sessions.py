"""A driver run's own claude config folder: open it, close it, and sweep the ones crashed runs left."""

import errno
import fcntl
import glob
import os
import shutil
import stat
import sys
import tempfile

from pd.data.files import json_object, load_json
from pd.effects.models import UUID_FORM

LINKED = (".credentials.json", ".claude.json", "plugins")
CREDENTIALS = ".credentials.json"
FOLDER = "claude-config"
LAYERS = ("plan", "outline", "architecture", "outline-review")  # the layers whose sessions a later run resumes
_held = {}  # folder -> its open .lock file; the lock lasts while the file stays open


def _user_config() -> str:
    """The user's claude config folder, found as pd.effects.models.plugin_settings finds it."""
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")


def _warn(text: str) -> None:
    # effects may not import render's feed_label, so the driver's script label is written out
    print(f"[driver-script] {text}", file=sys.stderr)


def _try_lock(folder: str):
    """The folder's .lock file opened and locked exclusively; None when another open file holds the lock."""
    lock = open(os.path.join(folder, ".lock"), "a")  # noqa: SIM115 - stays open while the lock is held (see _held)
    try:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        lock.close()
        return None
    return lock


def open_config(work: str) -> str:
    """Make <work>/claude-config linking the user's .credentials.json, .claude.json and plugins, and hold its lock:
    the folder's path."""
    folder = os.path.join(work, FOLDER)
    os.makedirs(folder, exist_ok=True)
    user = _user_config()
    for name in LINKED:
        source, link = os.path.join(user, name), os.path.join(folder, name)
        if os.path.exists(source) and not os.path.lexists(link):
            os.symlink(source, link)
    if folder not in _held:
        lock = _try_lock(folder)
        if lock is None:
            raise RuntimeError(f"pd.effects.sessions: {folder} is held by another live run")
        _held[folder] = lock
    return folder


def _refreshed(source: str, target: str) -> str | None:
    """source's text when it is a regular file, not a link, holding a JSON object and newer than target."""
    try:
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
    except OSError as error:
        if error.errno not in (errno.ENOENT, errno.ELOOP):  # missing, or still the link open_config made
            _warn(f"cannot read {source} ({error}); the user's credentials are left as they are")
        return None
    with os.fdopen(fd, encoding="utf-8") as f:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or (os.path.exists(target) and info.st_mtime <= os.path.getmtime(target)):
            return None
        try:
            text = f.read()
        except (OSError, UnicodeDecodeError) as error:
            _warn(f"cannot read {source} ({error}); the user's credentials are left as they are")
            return None
    if json_object(text) is None:
        _warn(f"{source} does not hold a JSON object; the user's credentials are left as they are")
        return None
    return text


def _replace(target: str, text: str) -> None:
    """Write text over target atomically, at mode 0600 (mkstemp's)."""
    fd, temporary = tempfile.mkstemp(dir=os.path.dirname(target), prefix=".credentials.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(temporary, target)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def _copy_back(source: str) -> bool:
    target = os.path.join(_user_config(), CREDENTIALS)
    text = _refreshed(source, target)
    if text is None:
        return False
    try:
        _replace(target, text)
    except OSError as error:
        _warn(f"cannot copy {source} over {target} ({error}); the user's credentials are left as they are")
        return False
    return True


def close_config(folder: str) -> bool:
    """Copy a regular .credentials.json newer than the user's back over it, then remove folder: whether it copied."""
    copied = _copy_back(os.path.join(folder, CREDENTIALS))
    shutil.rmtree(folder)  # removes links as links, never their targets
    lock = _held.pop(folder, None)
    if lock is not None:
        lock.close()
    return copied


def sweep_configs(runs_dir: str) -> list[str]:
    """close_config for each claude-config folder under runs_dir whose lock no process holds: the folders closed."""
    found = []
    for parent, names, _ in os.walk(runs_dir):
        names.sort()
        if FOLDER in names:
            names.remove(FOLDER)
            found.append(os.path.join(parent, FOLDER))
    closed = []
    for folder in found:
        lock = _try_lock(folder)
        if lock is not None:
            _held[folder] = lock
            close_config(folder)
            closed.append(folder)
    return closed


def _copy_file(source: str, target: str) -> bool:
    """Copy source over target with its modification time when it is a regular file, not a link: whether it copied."""
    if os.path.islink(source) or not os.path.isfile(source):
        return False
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        shutil.copy2(source, target)
    except OSError as error:
        _warn(f"cannot copy {source} to {target} ({error}); that session file is left out")
        return False
    return True


def _copy_files(source: str, target: str) -> list[str]:
    """_copy_file for each file under the folder source, links and the folders they name skipped: the paths copied."""
    copied = []
    for parent, folders, files in os.walk(source):
        folders[:] = [f for f in folders if not os.path.islink(os.path.join(parent, f))]
        for name in sorted(files):
            path = os.path.join(parent, name)
            to = os.path.join(target, os.path.relpath(path, source))
            if _copy_file(path, to):
                copied.append(to)
    return copied


def _projects(config: str) -> list[str]:
    """The project folder names under config's projects/, empty when it holds none."""
    root = os.path.join(config, "projects")
    return sorted(n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n))) if os.path.isdir(root) else []


def _copy_project(source: str, target: str, ids: list[str]) -> list[str]:
    copied = []
    for name in sorted(os.listdir(source)):
        path, to = os.path.join(source, name), os.path.join(target, name)
        if name.endswith(".jsonl") and name[:-6] in ids:
            if _copy_file(path, to):
                copied.append(to)
        elif name in ids and os.path.isdir(path) and not os.path.islink(path):
            copied += _copy_files(path, to)
    return copied


def copy_out(config: str, kept: str, ids: list[str]) -> list[str]:
    """Copy each session of ids, its <id>.jsonl and <id>/ folder under config's projects/, into kept's projects/:
    the paths copied. An id is matched against the folder's listing, never joined into a path."""
    copied = []
    for project in _projects(config):
        copied += _copy_project(os.path.join(config, "projects", project), os.path.join(kept, "projects", project), ids)
    return copied


def copy_in(kept: str, config: str) -> list[str]:
    """Copy kept's projects/ tree into config's projects/: the paths copied."""
    source = os.path.join(kept, "projects")
    if os.path.islink(source) or not os.path.isdir(source):
        return []
    return _copy_files(source, os.path.join(config, "projects"))


def sweep_kept(kept: str, now: float, older_than: float) -> list[str]:
    """Remove each kept session file older than older_than seconds at now and the folders that leaves empty: the
    file paths removed."""
    removed = []
    for parent, _, files in os.walk(kept, topdown=False):
        for name in files:
            path = os.path.join(parent, name)
            if now - os.lstat(path).st_mtime > older_than:
                os.unlink(path)
                removed.append(path)
        if parent != kept and not os.listdir(parent):
            os.rmdir(parent)
    return removed


def remove_kept(kept: str) -> None:
    """Remove the whole kept folder when it exists."""
    if os.path.isdir(kept):
        shutil.rmtree(kept)


def session_id(plan_dir: str, folder: str) -> str | None:
    """The id in the session.json of the call folder folder, relative to plan_dir; None when the file is missing or
    malformed or the id is not in UUID form."""
    try:
        sid = load_json(os.path.join(plan_dir, folder, "session.json")).get("id")
    except (ValueError, AttributeError):
        return None
    return sid if isinstance(sid, str) and UUID_FORM.fullmatch(sid) else None


def last_ids(plan_dir: str, runs: list[dict]) -> list[str]:
    """The session id each layer session's last run records in its folder's session.json, for each plan, outline,
    architecture and outline-review layer and phase; a run whose folder holds no id in UUID form is skipped."""
    found = {}
    layered = [run for run in runs if run.get("layer") in LAYERS and isinstance(run.get("folder"), str)]
    for run in layered:
        sid = session_id(plan_dir, run["folder"])
        if sid:
            found[(run["layer"], run.get("phase"))] = sid
    return list(found.values())


def session_log(config: str | None, tool: str, session_id: str) -> str | None:
    """The tool's transcript for the session id, if it exists."""
    escaped = glob.escape(session_id)
    if tool == "codex":
        home = os.environ.get("CODEX_HOME") or os.path.join(os.path.expanduser("~"), ".codex")
        pattern = os.path.join(glob.escape(home), "sessions", "*", "*", "*", f"*{escaped}*.jsonl")
    elif config:
        pattern = os.path.join(glob.escape(config), "projects", "*", f"{escaped}.jsonl")
    else:
        return None
    return next((path for path in glob.iglob(pattern) if os.path.isfile(path)), None)
