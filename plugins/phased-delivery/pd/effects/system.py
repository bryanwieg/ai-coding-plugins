"""Runner, Clock and Git: the process, time and git effects, as the system gives them."""

from collections.abc import Iterator
from typing import NamedTuple


class Completed(NamedTuple):
    code: int
    out: str
    err: str


class Proc:
    """A spawned process, in its own process group."""

    def lines(self, tick: float) -> Iterator[str | None]:
        """Each output line, or None after each TICK seconds of silence, until the process ends."""
        raise NotImplementedError

    def stop_group(self) -> None:
        """Stop the process and everything it started."""
        raise NotImplementedError

    def wait(self) -> int:
        """The exit status."""
        raise NotImplementedError


class Runner:
    """Runs commands."""

    def run(self, cmd: list[str], cwd: str, env: dict | None = None, stdin: str | None = None,
            timeout: float | None = None) -> Completed:
        """Run cmd in cwd to its end and give its exit status and output."""
        raise NotImplementedError

    def spawn(self, cmd: list[str], cwd: str, env: dict | None, stdin: str | None) -> Proc:
        """Start cmd in cwd in its own process group, its output read as it comes."""
        raise NotImplementedError


class Clock:
    """Wall time, monotonic time and waiting."""

    def now(self) -> float:
        """Epoch seconds."""
        raise NotImplementedError

    def monotonic(self) -> float:
        raise NotImplementedError

    def sleep(self, seconds: float) -> None:
        raise NotImplementedError


class Git:
    """The git repository at top, through runner."""

    def __init__(self, top: str, runner: Runner):
        self.top = top
        self.runner = runner

    def head(self) -> str:
        """The commit HEAD names."""
        raise NotImplementedError

    def changed_paths(self) -> list[str]:
        """The paths changed or untracked against HEAD, relative to top."""
        raise NotImplementedError

    def show(self, rev: str, path: str) -> str:
        """The text of path at rev."""
        raise NotImplementedError

    def diff(self, base: str, paths: list[str]) -> str:
        """The diff of paths from base to the working tree."""
        raise NotImplementedError

    def commit(self, paths: list[str], message: str) -> str:
        """Commit paths with message; the new commit."""
        raise NotImplementedError
