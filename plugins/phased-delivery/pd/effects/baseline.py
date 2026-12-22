"""The baseline of a model call: the repository and the plan folder as they were before it, to compare and put back."""

from pd.effects.system import Git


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
        pass

    def changed(self) -> list[str]:
        """The paths that differ from the baseline."""
        return []

    def restore(self, paths: list[str] | None = None) -> None:
        """Put paths back as the baseline has them and verify them; None: every changed path."""

    def close(self) -> None:
        """Remove the private copies."""


def tree_state(git: Git) -> dict[str, str]:
    """Each path changed against HEAD, caches left out, to a digest of its index entry, mode and content."""
    return {}
