"""The repository behind a plan's citations: cited code as it is now or at a base, and its measured counts."""

from pd.effects.system import Git


def excerpt(git: Git, base: str | None, where: str, shows: str) -> tuple[str, int, int, list[str]] | None:
    """(path, first line, last line, the file's lines) of a citation as the file is now, or None when not found."""
    raise NotImplementedError


def relocated(git: Git, base: str | None, where: str, shows: str,
              paths: list[str]) -> tuple[str, int, int, list[str], str | None] | None:
    """excerpt's in the cited file, paths or its directory, else at base, with the base it was found at; or None."""
    raise NotImplementedError


def counts(top: str, paths: list[str]) -> dict[str, dict]:
    """The measured counts of each of paths under top."""
    raise NotImplementedError


def over_limit_problems(sid: str, s: dict, git: Git) -> list[dict]:
    """A warning for each cited or edited function of stage sid already over a limit."""
    raise NotImplementedError
