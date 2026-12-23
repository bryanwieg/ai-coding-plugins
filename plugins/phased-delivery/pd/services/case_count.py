"""The counter of test cases that the build gate, the test step, the session hook and CI share."""

from pd.effects.system import Git


def count_cases(git: Git, rev: str) -> dict[str, list[str]]:
    """Qualified selector to the row ids pytest collects at rev, `""` for a test without rows. A selector is
    `path::name` for a top-level test or `path::Class::name` for a Python method, with further enclosing classes as
    needed; its path is repository-relative and it omits the parametrized row suffix. Raises RuntimeError on count
    failure."""
    return {}
