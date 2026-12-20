"""A driver run's own claude config folder: open it, close it, and sweep the ones crashed runs left."""

import errno
import fcntl
import os
import shutil
import stat
import sys
import tempfile

from pd.data.files import json_object

LINKED = (".credentials.json", ".claude.json", "plugins")
CREDENTIALS = ".credentials.json"
FOLDER = "claude-config"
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


def copy_out(config: str, kept: str, ids: list[str]) -> list[str]:
    """Copy each session of ids, its <id>.jsonl and <id>/ folder under config's projects/, into kept's projects/:
    the paths copied."""
    return []


def copy_in(kept: str, config: str) -> list[str]:
    """Copy kept's projects/ tree into config's projects/: the paths copied."""
    return []


def sweep_kept(kept: str, now: float, older_than: float | None) -> list[str]:
    """Remove each kept session older than older_than seconds at now, every one for None: the paths removed."""
    return []
