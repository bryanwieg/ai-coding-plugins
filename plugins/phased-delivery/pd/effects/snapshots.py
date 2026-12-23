"""Snapshots of a repository's uncommitted files as git trees."""

from pd.effects.system import Git


def working_tree(git: Git, paths: list[str] | None = None) -> str:
    """Id of HEAD's tree with paths, None for all changed, as the files stand; index, files and refs stay unchanged.
    Raises RuntimeError on failure."""
    return ""
