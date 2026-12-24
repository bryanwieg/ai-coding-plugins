"""What an edit of comments, docstrings and documents must keep, and the text limits it is held to."""


def code_changes(top: str, base: str, paths: list[str]) -> tuple[list[str], list[str]]:
    """The PATHS of the repository at TOP whose code differs from commit BASE, and those not checked for their language.
    Documents are in neither."""
    raise NotImplementedError


def long_comments(top: str, paths: list[str]) -> tuple[list[str], list[str]]:
    """A `path:line: message` line per comment or docstring of PATHS longer than the code it describes, and the paths not
    checked for their language."""
    raise NotImplementedError


def document_faults(top: str) -> tuple[list[str], list[str]]:
    """A line per fault of `docs_ai/` and `docs/` of the repository at TOP (too long, unlisted, dead index link), and the
    folders with no `index.md`."""
    raise NotImplementedError
