"""Citations of code and documents: where a cited range is now and the unit around it."""

import re
from collections.abc import Callable

WHERE = re.compile(r"(?:\./)?([\w./-]+):(\d+)(?:-(\d+))?")


def norm(t: str) -> str:
    """t without Markdown marks, curly quotes and runs of spaces, in lower case."""
    raise NotImplementedError


def located(path: str, lo: int, hi: int, lines: list[str], old: Callable[[], list[str]],
            shows: str) -> tuple[str, int, int, list[str]] | None:
    """(path, first, last, lines) of the shows words of lines lo-hi, widened; None if not there."""
    raise NotImplementedError


def unit(path: str, lines: list[str], line: int) -> tuple[int, int] | None:
    """(first, last) of the innermost Python function or class, or the Markdown section, holding line."""
    raise NotImplementedError


def headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(index, level, title) of each Markdown heading of lines."""
    raise NotImplementedError


def section_text(text: str, heading: str) -> str | None:
    """The Markdown section of text under heading; None when there is none."""
    raise NotImplementedError
