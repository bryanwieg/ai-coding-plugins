import os
import select
import shutil
import signal
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import NamedTuple

# claude -p without an entrypoint label was measured to use about 25% more subscription quota per token
ENTRYPOINT = {"CLAUDE_CODE_ENTRYPOINT": "phased-delivery"}
STOP_GRACE = 10.0  # seconds a stopped group gets to exit after TERM before KILL


class Completed(NamedTuple):
    code: int
    out: str
    err: str


class Clock:
    def now(self) -> float:
        """Epoch seconds."""
        return time.time()

    def monotonic(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class Proc:
    """A spawned process, in its own process group."""

    _expired = False

    def __init__(self, popen: subprocess.Popen, clock: Clock):
        self.popen = popen
        self.clock = clock

    def lines(self, tick: float, until: float | None = None) -> Iterator[str | None]:
        """Yield None after tick seconds of silence. With a monotonic deadline, read open output even after the
        process exits. If expired() is true afterward, call stop_group() before wait()."""
        fd = self.popen.stdout.fileno()
        rest = b""
        while True:
            if self._due(until) and (self.popen.poll() is None or not _hung_up(fd)):
                self._expired = True
                break
            if select.select([fd], [], [], self._wait_for(tick, until))[0]:
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                *whole, rest = (rest + chunk).split(b"\n")
                yield from (line.decode(errors="replace") + "\n" for line in whole)
            elif until is None and self.popen.poll() is not None:
                break
            else:
                yield None
        if rest:
            yield rest.decode(errors="replace")
        if not self._expired:
            yield from self._ending(tick, until)

    def expired(self) -> bool:
        """Whether lines() stopped at the deadline while the process or an output writer was still active."""
        return self._expired

    def _due(self, until: float | None) -> bool:
        return until is not None and self.clock.monotonic() >= until

    def _wait_for(self, tick: float, until: float | None) -> float:
        return tick if until is None else max(0.0, min(tick, until - self.clock.monotonic()))

    def _ending(self, tick: float, until: float | None) -> Iterator[None]:
        while True:
            try:
                self.popen.wait(timeout=self._wait_for(tick, until))
                return
            except subprocess.TimeoutExpired:
                if self._due(until):
                    self._expired = True
                    return
                yield None

    def stop_group(self) -> None:
        """Stop the process and everything it started: TERM, then KILL what is left after STOP_GRACE."""
        group = self.popen.pid
        _signal_group(group, signal.SIGTERM)
        deadline = self.clock.monotonic() + STOP_GRACE
        while _group_live(self.popen) and self.clock.monotonic() < deadline:
            self.clock.sleep(0.05)
        _signal_group(group, signal.SIGKILL)
        self.popen.wait()

    def wait(self) -> int:
        return self.popen.wait()


def _hung_up(fd: int) -> bool:
    """All pipe writers have closed their ends. Unread output can remain."""
    watch = select.poll()
    watch.register(fd, select.POLLIN)
    return any(event & select.POLLHUP for _, event in watch.poll(0))


def _signal_group(group: int, sig: int) -> None:
    try:
        os.killpg(group, sig)
    except ProcessLookupError:
        pass


def _group_live(popen: subprocess.Popen) -> bool:
    popen.poll()  # reaps the leader, whose zombie would keep the group alive
    try:
        os.killpg(popen.pid, 0)
        return True
    except ProcessLookupError:
        return False


class Runner:
    def __init__(self, clock: Clock | None = None):
        self.clock = clock or Clock()

    def run(self, cmd: list[str], cwd: str, env: dict | None = None, stdin: str | None = None,
            timeout: float | None = None) -> Completed:
        """env, when given, is the whole environment."""
        r = subprocess.run(cmd, cwd=cwd, env=env, input=stdin, check=False, capture_output=True, text=True,
                           timeout=timeout)
        return Completed(r.returncode, r.stdout, r.stderr)

    def spawn(self, cmd: list[str], cwd: str, env: dict | None, stdin: str | None) -> Proc:
        """The process gets its own process group; its output and errors are read together as they come."""
        # stdin from a file, so a child that reads it late never blocks the writer
        with tempfile.TemporaryFile() as given:
            given.write((stdin or "").encode())
            given.seek(0)
            popen = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=given, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, start_new_session=True)
        return Proc(popen, self.clock)


class Git:
    def __init__(self, top: str, runner: Runner):
        self.top = os.path.abspath(top)
        self.runner = runner

    def output(self, *args: str, stdin: str | None = None, env: dict | None = None) -> str:
        """A failure raises RuntimeError naming the command and git's message."""
        r = self.runner.run(["git", "-C", self.top, *args], self.top, env=env, stdin=stdin)
        if r.code:
            raise RuntimeError(f"git {' '.join(args)}: {(r.err + r.out).strip()}")
        return r.out

    def head(self) -> str:
        return self.output("rev-parse", "HEAD").strip()

    def head_state(self) -> tuple[str, ...]:
        """The branch HEAD is on and its commit, a part empty when there is none, as before a first commit."""
        asked = (["symbolic-ref", "-q", "HEAD"], ["rev-parse", "-q", "--verify", "HEAD"])
        return tuple(self.runner.run(["git", "-C", self.top, *args], self.top).out.strip() for args in asked)

    def common_dir(self) -> str:
        """The git directory that the repository's worktrees share."""
        return os.path.join(self.top, self.output("rev-parse", "--git-common-dir").strip())

    def index_file(self) -> str:
        return os.path.join(self.top, self.output("rev-parse", "--git-path", "index").strip())

    def untracked(self, *options: str) -> list[str]:
        """The untracked paths, the ignored ones left out; with --ignored, those alone. A folder git cannot open
        raises."""
        args = ["ls-files", "-z", "--others", "--exclude-standard", *options]
        r = self.runner.run(["git", "-C", self.top, *args], self.top)
        if r.code or "could not open directory" in r.err:
            raise RuntimeError(f"git ls-files: {r.err.strip()}")
        return [p.rstrip("/") for p in r.out.split("\0") if p]

    def show(self, rev: str, path: str) -> str | None:
        """The file at path, relative to top, as rev has it; None when git fails or top is outside a repository."""
        # shortcut: decoded as text, so a binary file raises; upgrade when a citation names one
        r = self.runner.run(["git", "-C", self.top, "show", f"{rev}:./{path}"], self.top)
        return None if r.code else r.out

    def tracked(self) -> list[str]:
        """The tracked paths, relative to top; none outside a repository."""
        r = self.runner.run(["git", "-C", self.top, "ls-files", "-z"], self.top)
        return [] if r.code else [p for p in r.out.split("\0") if p]

    def listed(self) -> list[str] | None:
        """The tracked and untracked, not ignored, paths relative to top, as git prints them; None when git fails."""
        r = self.runner.run(["git", "-C", self.top, "ls-files", "-co", "--exclude-standard"], self.top)
        return None if r.code else r.out.splitlines()

    def toplevel(self) -> str | None:
        """The top folder of the repository holding top; None outside a repository."""
        r = self.runner.run(["git", "-C", self.top, "rev-parse", "--show-toplevel"], self.top)
        return None if r.code else r.out.strip()

    def changed_paths(self) -> list[str]:
        """The paths changed or untracked against HEAD, relative to top; ignored files left out."""
        entries = iter(self.output("status", "--porcelain", "-z", "--untracked-files=all").split("\0"))
        found = []
        for entry in entries:
            if entry:
                found.append(entry[3:])
            if entry[:1] in ("R", "C"):
                found.append(next(entries))  # the rename's source path: it changed too
        return found

    def diff(self, base: str, paths: list[str]) -> str:
        """The diff of paths from base to the working tree."""
        return self.output("diff", base, "--", *paths)

    def patch(self, base: str, paths: list[str], options: tuple[str, ...] = ()) -> str:
        """The diff of paths from base to the working tree, each untracked path as a new file; options, such as
        --function-context, go before base. A failure raises `git diff BASE: <git's message>`."""
        untracked = set(self.output("ls-files", "-z", "--others", "--exclude-standard", "--", *paths).split("\0"))
        # an untracked pathspec adds nothing to `git diff BASE`, and diffing every path makes a bad base fail
        diffs = [(["diff", *options, base, "--", *paths], 0)] if paths else []
        # --no-index exits 1 when the files differ
        added = [(["diff", "--no-index", "--", "/dev/null", p], 1) for p in paths if p in untracked]
        runs = [(self.runner.run(["git", "-C", self.top, *args], self.top), ok) for args, ok in diffs + added]
        failed = [r for r, ok in runs if r.code > ok]
        if failed:
            raise RuntimeError(f"git diff {base}: {(failed[0].err + failed[0].out).strip()}")
        return "".join(r.out for r, _ in runs)

    def changed_since(self, base: str) -> list[str]:
        """The paths changed since base or untracked, relative to top, sorted; ignored files left out. A failure
        raises `git diff BASE: <git's message>`."""
        commands = (["diff", "--name-only", "-z", base], ["ls-files", "--others", "--exclude-standard", "-z"])
        runs = [self.runner.run(["git", "-C", self.top, *args], self.top) for args in commands]
        failed = [r for r in runs if r.code]
        if failed:
            raise RuntimeError(f"git diff {base}: {failed[0].err.strip()}")
        return sorted(set("".join(r.out for r in runs).split("\0")) - {""})

    def changed_with_rename_sources(self, base: str) -> list[str]:
        tracked = self.output("diff", "--name-only", "--no-renames", "-z", base, "--").split("\0")
        return sorted({*tracked, *self.changed_since(base)} - {""})

    def _inside(self, path: str) -> bool:
        """Whether path's own location, its parent folders' links followed but not its last part, is under top."""
        full = os.path.join(self.top, path)
        # a link is judged by where it lies, not by what it points to: it is unlinked, its target left whole
        last = os.path.basename(full)
        where = os.path.realpath(full) if last in ("", ".", "..") else os.path.join(os.path.realpath(os.path.dirname(full)), last)
        top = os.path.realpath(self.top)
        return where != top and os.path.commonpath([top, where]) == top

    def clear(self, path: str) -> None:
        """Unregister worktrees before deletion. Symlinks are removed without following them."""
        full = os.path.join(self.top, path)
        if os.path.isdir(full) and not os.path.islink(full):
            self.runner.run(["git", "-C", self.top, "worktree", "remove", "--force", "--", path], self.top)  # fails on a plain folder
            if os.path.lexists(full):
                shutil.rmtree(full)
        elif os.path.lexists(full):
            os.remove(full)

    def restore(self, paths: list[str]) -> list[str]:
        """Put paths back as HEAD has them: a path HEAD lacks, a folder or worktree too, is unstaged and removed; the
        failures, one `<path>: outside the repository` line per path refused."""
        failures = []
        for given in paths:
            p = given.rstrip("/") or given  # git status prints a nested worktree with a trailing slash
            if not self._inside(p):
                failures.append(f"{given}: outside the repository")
            elif self.runner.run(["git", "-C", self.top, "cat-file", "-e", f"HEAD:{p}"], self.top).code == 0:
                self.output("restore", "--source=HEAD", "--staged", "--worktree", "--", p)
            else:
                self.output("rm", "-q", "-f", "--cached", "--ignore-unmatch", "--", p)  # -f: staged by git mv, then edited
                self.clear(p)
        return failures

    @contextmanager
    def worktree(self, commit: str, *, hooks: bool = True) -> Iterator[str]:
        """Yield a detached checkout path that is removed on exit."""
        # not /tmp, which may forbid running programs, nor the working tree, where it would show as a change
        self.output("worktree", "prune")  # an interrupted run's leftover would block the add
        config = () if hooks else ("-c", f"core.hooksPath={os.devnull}")
        with tempfile.TemporaryDirectory(prefix="pd-wt-", dir=self.common_dir()) as where:
            remove = ("worktree", "remove", "--force", "--force", where)  # twice: an interrupted add leaves it locked
            try:
                self.output(*config, "worktree", "add", "-q", "--detach", where, commit)
                yield where
            except BaseException:
                # unchecked, as it fails when add registered nothing and would hide the error
                self.runner.run(["git", "-C", self.top, *remove], self.top)
                raise
            self.output(*remove)

    def source_hash(self, path) -> str:
        """Allow Git to normalize CRLF to LF while rejecting other filter changes."""
        raw = self.output("hash-object", "--no-filters", "--", str(path)).strip()
        data = path.read_bytes()
        if b"\r\n" not in data:
            return raw
        cleaned = self.output("hash-object", "--", str(path)).strip()
        normalized = subprocess.run(["git", "hash-object", "--stdin"], cwd=self.top,
                                    input=data.replace(b"\r\n", b"\n"), capture_output=True, check=True)
        return cleaned if cleaned == normalized.stdout.decode().strip() else raw

    def prepare_commit(self, tree: str, parent: str, message: str) -> str:
        cleanup = self.output("config", "--default", "default", "--get", "commit.cleanup").strip()
        if cleanup != "verbatim":
            options = ["--strip-comments"] if cleanup == "strip" else []
            message = self.output("stripspace", *options, stdin=message)
        return self.output("commit-tree", tree, "-p", parent, "-m", message).strip()

    def commit(self, paths: list[str], message: str) -> str:
        """Commit paths with message; the new commit, short. With no paths, an empty commit of HEAD's tree."""
        if not paths:
            # made from HEAD's tree, so that paths staged by someone else stay out of it
            self.output("update-ref", "HEAD", self.output("commit-tree", "HEAD^{tree}", "-p", "HEAD", "-m", message).strip())
            return self.output("rev-parse", "--short", "HEAD").strip()
        # A deletion is left to commit's pathspec because git add fails after git rm.
        present = [p for p in paths if os.path.lexists(os.path.join(self.top, p))]
        if present:
            self.output("--literal-pathspecs", "add", "-A", "--", *present)
        self.output("--literal-pathspecs", "commit", "-q", "-m", message, "--", *paths)
        return self.output("rev-parse", "--short", "HEAD").strip()


class Tee:
    def __init__(self, stream, log):
        self.stream, self.log = stream, log

    def write(self, text):
        self.log.write(text)
        return self.stream.write(text)

    def flush(self):
        self.log.flush()
        self.stream.flush()
