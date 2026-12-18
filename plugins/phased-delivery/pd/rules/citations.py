"""Citations of code and documents: where a cited range is now and the unit around it."""

import ast
import itertools
import re
from collections.abc import Callable

WHERE = re.compile(r"(?:\./)?([\w./-]+):(\d+)(?:-(\d+))?")
HEADING = re.compile(r"(#{1,6})\s+(.*?)\s*")
UNIT_MAX = 150  # lines of a function, class or section an excerpt widens to; a longer one would crowd out the rest
_MARKS = (("’", "'"), ("‘", "'"), ("“", '"'), ("”", '"'), ("—", "-"), ("–", "-"))
_DEFS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def norm(t: str) -> str:
    """t without Markdown marks, curly quotes and runs of spaces, in lower case."""
    plain = t
    for a, b in _MARKS:
        plain = plain.replace(a, b)
    return re.sub(r"\s+", " ", re.sub(r"[`*_]", "", plain)).strip().lower()


def _starts(lines, shows, width):
    # indexes of the lines on which the shows words begin within `width` lines
    s = norm(shows)
    plain = list(map(norm, lines))  # each line normalized once; a line norm empties adds no space to a window

    def has(lo, hi):
        return s in " ".join(filter(None, plain[lo:hi]))
    if not has(0, len(plain)):
        return []  # one pass for a file without the words, as is every other file tried for a moved citation
    return [i for i in range(len(lines)) if has(i, i + width) and not has(i + 1, i + width)]


def located(path: str, lo: int, hi: int, lines: list[str], old: Callable[[], list[str]],
            shows: str) -> tuple[str, int, int, list[str]] | None:
    """(path, first, last, lines) of the shows words of lines lo-hi, widened; None if not there."""
    width = hi - lo + 5
    now = _starts(lines, shows, width)
    if not now:
        return None
    start = max(0, lo - 3)
    then = [start + j for j in _starts(old()[start:hi + 2], shows, width)]
    # the range shifts by as far as the shows line moved, so the line keeps its offset in it; else the nearest
    was = min(then, key=lambda j: abs(j - lo + 1), default=lo - 1)
    first = lo + min(now, key=lambda i: abs(i - was)) - was
    u = unit(path, lines, first) or (first, first)
    return path, min(max(1, first - 3), u[0]), max(min(len(lines), first + hi - lo + 3), u[1]), lines


def _python_unit(lines, line):
    try:
        tree = ast.parse("\n".join(lines))
    except (SyntaxError, ValueError):
        return None
    return max(((n.lineno, n.end_lineno) for n in ast.walk(tree)
                if isinstance(n, _DEFS) and n.lineno <= line <= n.end_lineno), default=None)


def _markdown_unit(lines, line):
    heads = [(i + 1, level) for i, level, _ in headings(lines)]
    above = [h for h in heads if h[0] <= line]
    if not above:
        return None
    first, level = above[-1]
    return first, min((n - 1 for n, at in heads if n > first and at <= level), default=len(lines))


def unit(path: str, lines: list[str], line: int) -> tuple[int, int] | None:
    """(first, last) of the innermost Python function or class, or the Markdown section, holding line."""
    finder = next((f for suffix, f in ((".py", _python_unit), (".md", _markdown_unit)) if path.endswith(suffix)), None)
    found = finder(lines, line) if finder else None
    return found if found and found[1] - found[0] < UNIT_MAX else None


def headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """(index, level, title) of each Markdown heading of lines; a '#' line inside a code fence is not one."""
    fenced = list(itertools.accumulate((t.lstrip().startswith(("```", "~~~")) for t in lines), lambda x, y: x != y))
    return [(i, len(m.group(1)), m.group(2)) for i, t in enumerate(lines) if not fenced[i] and (m := HEADING.fullmatch(t))]


def section_text(text: str, heading: str) -> str | None:
    """The Markdown section of text under heading; None when there is none."""
    lines = text.splitlines()
    heads = headings(lines)
    found = [(i, level) for i, level, title in heads if title == heading]
    if not found:
        return None
    start, level = found[0]
    end = next((i for i, n, _ in heads if i > start and n <= level), len(lines))
    return "\n".join(lines[start + 1:end]).strip("\n")
