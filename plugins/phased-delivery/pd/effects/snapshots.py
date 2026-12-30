import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pd.effects.system import Completed, Git, Runner


class _IndexRunner(Runner):
    def __init__(self, runner: Runner, index: str):
        super().__init__(runner.clock)
        self.runner = runner
        self.index = index

    def run(self, cmd: list[str], cwd: str, env: dict | None = None, stdin: str | None = None,
            timeout: float | None = None) -> Completed:
        own = {**(os.environ if env is None else env), "GIT_INDEX_FILE": self.index}
        quiet = ["git", "-c", f"core.hooksPath={os.devnull}", "-c", "core.fsmonitor=false", *cmd[1:]]
        return self.runner.run(quiet, cwd, own, stdin, timeout)


def working_tree(git: Git, paths: list[str] | None = None, *, base: str | None = None) -> str:
    """Tree ID with working files overlaid on base (default HEAD), and paths=None selects changes against HEAD.
    The real index, files and refs stay unchanged.
    Raises RuntimeError on failure."""
    try:
        with tempfile.TemporaryDirectory(prefix="pd-index-", dir=git.common_dir()) as tmp:
            own = Git(git.top, _IndexRunner(git.runner, os.path.join(tmp, "index")))
            if paths is None:
                if os.path.exists(git.index_file()):
                    # git status refreshes the index it reads, so it gets a copy
                    shutil.copyfile(git.index_file(), os.path.join(tmp, "index"))
                paths = own.changed_paths()
            if base is None:
                own.output("read-tree", "HEAD" if git.head_state()[1] else "--empty")
            else:
                own.output("read-tree", "--", base)
            _stage(own, paths)
            return own.output("write-tree").strip()
    except (OSError, ValueError) as error:
        raise RuntimeError(f"the working files as a tree: {error}") from error


def _stage(git: Git, paths: list[str]) -> None:
    # git status ends a nested repository's path with a slash: its files are not this repository's
    files = sorted(p for p in paths if not p.endswith("/"))  # sorted: a file goes before the folder that replaced it
    present = {p for p in files if _on_disk(git.top, p)}
    git.output("update-index", "--force-remove", "-z", "--stdin", stdin=_listed(p for p in files if p not in present))
    git.output("update-index", "--add", "--remove", "--replace", "-z", "--stdin",
               stdin=_listed(p for p in files if p in present))


def _listed(paths: Iterator[str]) -> str:
    return "".join(f"{p}\0" for p in paths)


def _on_disk(top: str, path: str) -> bool:
    """Whether path exists under top with no link among its folders; git refuses a path beyond a link."""
    folder = os.path.dirname(os.path.join(top, path))
    straight = os.path.normpath(os.path.join(os.path.realpath(top), os.path.dirname(path)))
    return os.path.lexists(os.path.join(top, path)) and os.path.realpath(folder) == straight


@contextmanager
def pending_worktree(git: Git) -> Iterator[str]:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Phased Delivery", "GIT_AUTHOR_EMAIL": "phased-delivery@example.invalid",
           "GIT_COMMITTER_NAME": "Phased Delivery", "GIT_COMMITTER_EMAIL": "phased-delivery@example.invalid"}
    tree = working_tree(git)
    commit = git.output("commit-tree", tree, "-p", git.head(), "-m", "Pending files", env=env).strip()
    with git.worktree(commit, hooks=False) as where:
        checkout = Git(where, git.runner)
        if checkout.output("config", "--default", "false", "--bool", "--get", "core.sparseCheckout").strip() == "true":
            # Nested worktrees inherit these patterns even when sparse checkout is forced by command config.
            patterns = checkout.output("rev-parse", "--git-path", "info/sparse-checkout").rstrip("\n")
            Path(where, patterns).unlink(missing_ok=True)
            checkout.output("read-tree", "--empty")
            checkout.output("read-tree", "--reset", "-u", "--no-sparse-checkout", "--no-recurse-submodules", commit)
        yield where


@contextmanager
def extracted(git: Git, rev: str) -> Iterator[str]:
    """A new folder under the git common dir holding the files of rev, a commit or tree, removed on leaving."""
    # under the common dir for the reasons Git.worktree gives; not git archive, which leaves export-ignore paths out
    with tempfile.TemporaryDirectory(prefix="pd-snap-", dir=git.common_dir()) as tmp:
        top = os.path.join(os.path.realpath(tmp), "tree")
        os.mkdir(top)
        own = Git(git.top, _IndexRunner(git.runner, os.path.join(tmp, "index")))
        own.output(f"--work-tree={top}", "read-tree", "--reset", "-u", "--no-sparse-checkout",
                   "--no-recurse-submodules", rev)
        yield top
