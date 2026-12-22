"""The baseline of a model call: the repository and the plan folder as they were before it, to compare and put back."""

import hashlib
import os
import shutil
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager

from pd.effects.system import Git
from pd.rules.gate import is_cache

ABSENT = ("absent",)
FOLDER = ("dir",)
INTENT = "intent-to-add"  # marks an index entry of `git add -N`, which ls-files shows as a staged empty file
FAILURES = (OSError, RuntimeError, ValueError)


class BaselineError(RuntimeError):
    """A baseline that could not be taken, compared or put back: the paths concerned, and the folder of the copies
    kept for them, None when none is kept."""

    def __init__(self, message: str, paths: list[str], backup: str | None):
        super().__init__(message)
        self.paths = paths
        self.backup = backup


class Baseline:
    """The state of git's repository and of plan_dir when made, the exempt folders left out. Paths are relative to the
    repository, those outside it starting with ../; changed and restore raise BaselineError when HEAD moved."""

    def __init__(self, git: Git, plan_dir: str, exempt: list[str]):
        self.git = git
        self.top = os.path.realpath(git.top)
        self.plan = os.path.realpath(plan_dir)
        # a folder that holds the plan or the repository would exempt what the baseline is for
        kept = [e for e in map(os.path.realpath, exempt) if not _within(self.plan, e) and not _within(self.top, e)]
        self.skipped = [os.path.join(self.plan, "runs"), *kept]
        self.backup = None
        self.keep = False
        try:
            self._capture()
        except FAILURES as e:
            self.close()
            raise BaselineError(f"no baseline: {_line(e)}", getattr(e, "paths", []), None) from e

    def changed(self) -> list[str]:
        """The paths that differ from the baseline."""
        with self._reported("cannot compare with the baseline"):
            return self._differing()

    def restore(self, paths: list[str] | None = None) -> None:
        """Put paths back as the baseline has them and verify them; None: every changed path."""
        with self._reported("restore failed"):
            wanted = None if paths is None else {p.rstrip("/") for p in paths}
            errors = self._put(self._among(wanted))
            if wanted is None:  # a restored ignore file shows again what the call hid with it
                errors = self._put(self._among(wanted))
            left = self._among(wanted)
            if left:
                raise BaselineError(f"not restored: {', '.join(left)} ({'; '.join(errors)})", left, None)

    def close(self) -> None:
        """Remove the private copies."""
        if self.backup and not self.keep:
            shutil.rmtree(self.backup)

    @contextmanager
    def _reported(self, what: str) -> Iterator[None]:
        """Any failure inside keeps the copies and raises a BaselineError naming their folder."""
        try:
            yield
        except FAILURES as e:
            self.keep = True
            raise BaselineError(f"{what}: {_line(e)}", getattr(e, "paths", []), self.backup) from e

    def _capture(self):
        self.head = self.git.head_state()
        # mkdtemp's folder is its owner's alone; not /tmp nor the working tree, as for Git.worktree
        self.backup = tempfile.mkdtemp(prefix="pd-base-", dir=self.git.common_dir())
        if os.path.exists(self.git.index_file()):
            shutil.copyfile(self.git.index_file(), os.path.join(self.backup, "index"))
        index = _index(self.git)
        self.index = {p: entries for p, entries in index.items() if not self._skips(p)}
        self.ignored = set(self.git.untracked("--ignored"))
        # shortcut: every captured file is copied for each call, a nested repository only noted as a folder;
        # upgrade when a repository's size makes calls wait, or a call has to work inside a nested one
        self.files = {p: _state(self._full(p)) for p in self._seen(index)}
        unread = [p for p, state in self.files.items() if not _readable(state)]
        if unread:
            raise BaselineError(f"cannot read {', '.join(unread)}", unread, None)
        self.modes = {}
        for p, state in self.files.items():
            self._copy(p, state)
        self._copy_staged()

    def _full(self, path: str) -> str:
        return os.path.normpath(os.path.join(self.top, path))

    def _skips(self, path: str) -> bool:
        return is_cache(path) or any(_within(self._full(path), folder) for folder in self.skipped)

    def _seen(self, index: dict) -> set[str]:
        """The paths of index, the untracked ones and the plan's files, the skipped left out."""
        plan = [os.path.relpath(f, self.top) for f in _walk(self.plan)]
        return {p for p in (*index, *self.git.untracked(), *plan) if not self._skips(p)}

    def _copy_of(self, path: str) -> str:
        if path.startswith("../"):
            return os.path.join(self.backup, "outside", self._full(path).lstrip(os.sep))
        return os.path.join(self.backup, "files", path)

    def _copy(self, path: str, state: tuple):
        if state[0] not in ("file", "link"):
            return
        full, to = self._full(path), self._copy_of(path)
        os.makedirs(os.path.dirname(to), exist_ok=True)
        shutil.copyfile(full, to, follow_symlinks=False)  # a link is copied as a link
        self.modes[path] = stat.S_IMODE(os.lstat(full).st_mode)

    def _copy_staged(self):
        """Keep the index's version of each path staged apart from HEAD, which the copied files may not hold."""
        if not self.head[1]:  # no commit yet: every entry is staged
            staged = [p for p, entries in self.index.items() if entries[0].endswith(" 0")]
        else:
            listed = self.git.output("diff-index", "--cached", "--name-only", "-z", "--no-renames",
                                     "--diff-filter=du", "HEAD")
            staged = [p for p in listed.split("\0") if p in self.index]
        if staged:
            prefix = os.path.join(self.backup, "staged", "")
            self.git.output("checkout-index", f"--prefix={prefix}", "-z", "--stdin",
                            stdin="".join(p + "\0" for p in staged))

    def _differing(self) -> list[str]:
        head = self.git.head_state()
        if head != self.head:
            raise BaselineError(f"HEAD moved during the call, from `{' '.join(self.head).strip()}` to "
                                f"`{' '.join(head).strip()}`, so nothing was restored; put HEAD back before running "
                                "again", [], None)
        index = _index(self.git)
        return sorted(p for p in self._seen(index) | set(self.files) if self._differs(p, index))

    def _differs(self, path: str, index: dict) -> bool:
        if index.get(path) != self.index.get(path):
            return True
        # ignored when the call began and shown only by an edited ignore file: not the call's
        if path in self.ignored and path not in self.files:
            return False
        return _state(self._full(path)) != self.files.get(path, ABSENT)

    def _among(self, wanted: set[str] | None) -> list[str]:
        return [p for p in self._differing() if wanted is None or p in wanted]

    def _put(self, paths: list[str]) -> list[str]:
        """Put the files of paths back, then their index entries; each failure's message."""
        errors = []
        # removals first: what the call made may stand where a captured path goes
        for path in sorted(paths, key=lambda p: self.files.get(p, ABSENT) != ABSENT):
            try:
                self._put_file(path)
            except FAILURES as e:
                errors.append(str(e))
        try:
            self._put_index(paths)
        except FAILURES as e:
            errors.append(str(e))
        return errors

    def _put_file(self, path: str):
        if path in self.ignored and path not in self.files:
            return
        want, now = self.files.get(path, ABSENT), _state(self._full(path))
        if now == want:
            return
        if want == FOLDER:
            raise OSError(f"{path}: the contents of a folder are not kept")
        if now == FOLDER and self._holds(path):
            raise OSError(f"{path}: the folder holds files from before the call")
        if now != ABSENT:
            self.git.clear(path)
        if want != ABSENT:
            self._write(path, want)

    def _holds(self, folder: str) -> bool:
        """Whether a file that was there when the call began lies under folder."""
        there = self.ignored | {p for p, state in self.files.items() if state != ABSENT}
        return any(p.startswith(folder + "/") for p in there)

    def _write(self, path: str, want: tuple):
        full = self._full(path)
        _real_folders(os.path.dirname(full))
        if want[0] == "link":
            os.symlink(want[1], full)
        else:
            shutil.copyfile(self._copy_of(path), full)
            os.chmod(full, self.modes[path])

    def _put_index(self, paths: list[str]):
        now = _index(self.git)
        differ = [p for p in paths if now.get(p) != self.index.get(p)]
        if not differ:
            return
        # mode 0 removes a path's entries, every stage of a conflict included
        lines = [f"0 {'0' * len(now[p][0].split()[1])}\t{p}" for p in differ if p in now]
        intent = [p for p in differ if INTENT in self.index.get(p, ())]
        for path in differ:
            if path not in intent:
                lines += [f"{entry}\t{path}" for entry in self.index.get(path, ())]
        self.git.output("update-index", "-z", "--index-info", stdin="".join(line + "\0" for line in lines))
        if intent:
            self.git.output("--literal-pathspecs", "add", "-N", "-f", "--", *intent)


def tree_state(git: Git) -> dict[str, str]:
    """Each path changed against HEAD, caches left out, to a digest of its index entry, mode and content."""
    top, index = os.path.realpath(git.top), _index(git)
    found = {}
    for path in git.changed_paths():
        if not is_cache(path):
            name = path.rstrip("/")
            state = _state(os.path.normpath(os.path.join(top, name)))
            found[path] = hashlib.sha256(repr((index.get(name), state)).encode()).hexdigest()
    return found


def _index(git: Git) -> dict[str, tuple]:
    """Each path of the index to its entries, `<mode> <object> <stage>` as ls-files shows them."""
    found = {}
    for line in git.output("ls-files", "-s", "-z").split("\0"):
        if line:
            entry, path = line.split("\t", 1)
            found[path] = (*found.get(path, ()), entry)
    for path in git.output("diff-files", "--name-only", "-z", "--diff-filter=A").split("\0"):
        if path in found:
            found[path] = (*found[path], INTENT)
    return found


def _state(full: str) -> tuple:
    """What lies at full, a link not followed: its kind, then a link's target, or a file's digest, None when
    unreadable, and executable bit."""
    folder = os.path.dirname(full)
    if os.path.realpath(folder) != folder:  # behind a link: full's own place holds nothing
        return ABSENT
    try:
        mode = os.lstat(full).st_mode
        if stat.S_ISLNK(mode):
            return ("link", os.readlink(full))
    except (FileNotFoundError, NotADirectoryError):
        return ABSENT
    except OSError:
        return ("unknown",)
    if stat.S_ISDIR(mode):
        return FOLDER
    if not stat.S_ISREG(mode):  # reading a pipe would hang
        return ("other",)
    return ("file", _digest(full), bool(mode & stat.S_IXUSR))


def _digest(full: str) -> str | None:
    try:
        with open(full, "rb") as f:
            return hashlib.file_digest(f, "sha256").hexdigest()
    except OSError:
        return None


def _readable(state: tuple) -> bool:
    return state[0] not in ("unknown", "other") and state[:2] != ("file", None)


def _within(path: str, folder: str) -> bool:
    return path == folder or path.startswith(os.path.join(folder, ""))


def _line(error: Exception) -> str:
    """error's message on one line, as a halt's detail is."""
    return " ".join(str(error).split())


def _walk(folder: str) -> Iterator[str]:
    """The files and links under folder, git's own folders left out; a folder that cannot be listed raises."""
    if os.path.realpath(folder) != folder:  # replaced by a link: what it points to is not the plan
        return
    for root, folders, files in os.walk(folder, onerror=_unlisted):
        folders[:] = [d for d in folders if d != ".git"]
        links = [d for d in folders if os.path.islink(os.path.join(root, d))]
        yield from (os.path.join(root, name) for name in (*files, *links) if name != ".git")


def _unlisted(error: OSError):
    if not isinstance(error, FileNotFoundError):
        raise error


def _real_folders(folder: str) -> None:
    """Make folder and its parents real folders, removing a link or file that took the place of one."""
    parent = os.path.dirname(folder)
    if parent == folder:
        return
    _real_folders(parent)
    if os.path.islink(folder) or os.path.isfile(folder):
        os.remove(folder)
    if not os.path.isdir(folder):
        os.mkdir(folder)
