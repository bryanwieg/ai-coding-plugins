"""What an edit of comments, docstrings and documents must keep, and the text limits it is held to."""

import ast
import io
import itertools
import os
import re
import subprocess
import tokenize

from pd.measure import SCOPES, git
from pd.rules.load import DOCS

from .python_items import undocumented
from .text import MASKS

BOM = "\ufeff"
PYTHON_DIRECTIVE = re.compile(r"#\s*(?:(?:\w+:\s*)?noqa\b|(?:type|pragma|pylint|fmt|isort):)", re.IGNORECASE)
PYTHON_CODING = re.compile(r"\s*#.*?coding[:=][ \t]*[-\w.]")
GO_COMMENT = r"(?>//[^\n]*|/\*.*?\*/)"
# A block is the comments go/ast groups: on lines of their own, with no blank line between them.
GO_UNIT = re.compile(
    rf"(?P<block>^[ \t]*{GO_COMMENT}(?:[ \t]*\n?[ \t]*{GO_COMMENT})*)|(?P<trailing>{GO_COMMENT})|{MASKS['.go'].pattern}"
    r"|\.?\d(?:[eEpP][-+]|[\w.])*|\w+|&\^=|<<=|>>=|\.\.\.|&\^|<<|>>|<-|\+\+|--|&&|\|\||[-+*/%&|^=!<>:]=|[^ \t\r\n]",
    re.DOTALL | re.MULTILINE)
# A blank line below an `attached` directive detaches it from the code it acts on.
GO_DIRECTIVE = re.compile(r"//go:|/[/*]line\s|(?P<attached>//[ \t]*\+build\b|//export\s|//\s*nolint\b|//lint:)")
GO_OUTPUT = re.compile(r"(?:\s*//[ \t]*\n)*\s*/[/*]\s*(?:unordered )?output:", re.IGNORECASE)
GO_IMPORT_C = re.compile(r'(?:import (?:\( )?)?"C" (?!,)')
GO_ENDS_STATEMENT = re.compile(r"""[\w"'`)\]}]$|\+\+$|--$|^\d""")


def code_changes(top: str, base: str, paths: list[str]) -> tuple[list[str], list[str]]:
    """The PATHS of the repository at TOP whose code differs from commit BASE, and those not checked for their language.
    Documents are in neither."""
    commit = git(top, "rev-parse", "--verify", f"{base}^{{commit}}").strip()
    changed = [p for p in paths if p.endswith(tuple(MASKS))
               and _code_differs(p, _committed(top, commit, p), _on_disk(os.path.join(top, p)))]
    return changed, [p for p in paths if not p.endswith((*MASKS, *DOCS))]


def _committed(top, commit, path):
    """The text, bytes that do not decode kept as surrogates; None when the commit has no such file."""
    try:
        return git(top, "cat-file", "blob", f"{commit}:{path}", errors="surrogateescape")
    except subprocess.CalledProcessError:
        return None


def _on_disk(path):
    """As _committed. A lone carriage return stays: Go does not end a line there."""
    try:
        with open(path, encoding="utf-8", errors="surrogateescape", newline="") as f:
            return f.read().replace("\r\n", "\n")
    except OSError:
        return None


def _code_differs(path, was, now):
    if was is None or now is None:
        return True
    code = _python_code if path.endswith(".py") else _go_code
    try:
        return was != now and code(was) != code(now)
    except (SyntaxError, ValueError):  # UnicodeEncodeError, of a text that does not decode, is a ValueError
        return True


def _python_code(text):
    """What two sources with the same code share. The tree holds the block structure and the spacing an f-string
    prints; the tokens hold the spelling and the place of each directive."""
    source = text.removeprefix(BOM).replace("\r", "\n")
    tree = ast.parse(source)
    documented = [n for n in ast.walk(tree) if isinstance(n, (ast.Module, *SCOPES)) and undocumented(n)]
    lines = source.split("\n")
    docstrings = [_span(n.body[0], lines) for n in documented]
    for node in documented:
        del node.body[0]
    tokens = [t for t in tokenize.generate_tokens(io.StringIO(source).readline) if t.string.strip()]
    code = [t for t in tokens if t.type != tokenize.COMMENT
            and not any(start <= t.start < end for start, end in docstrings)]
    directives = [(t.start, (t.string, not t.line[:t.start[1]].strip(),
                             [c.string for c in code if c.end[0] == t.start[0]]))
                  for t in tokens if t.type == tokenize.COMMENT and _is_python_directive(t)]
    placed = sorted([*((t.start, t.string) for t in code), *directives], key=lambda item: item[0])
    return [text.startswith(BOM), ast.dump(tree), *(item for _, item in placed)]


def _span(node, lines):
    """The node's start and end as tokenize counts them, in characters; ast counts columns in UTF-8 bytes."""
    return tuple((row, len(lines[row - 1].encode()[:column].decode()))
                 for row, column in ((node.lineno, node.col_offset), (node.end_lineno, node.end_col_offset)))


def _is_python_directive(comment):
    return bool(PYTHON_DIRECTIVE.search(comment.string)
                or (comment.start == (1, 0) and comment.string.startswith("#!"))
                or (comment.start[0] <= 2 and PYTHON_CODING.match(comment.line)))


def _go_code(text):
    """The tokens with a mark where a line break ends a statement, and in their place the comments a tool acts on."""
    text.encode()  # raises for a text that does not decode
    units = list(GO_UNIT.finditer(text))
    whole = _acting_blocks(units, text)
    found, last = [], None
    for i, unit in enumerate(units):
        if i in whole:
            found.append([line.strip() for line in unit.group().split("\n")])
        elif _is_go_comment(unit):
            found += _go_directives(units, i, text)
        else:
            if last and "\n" in text[last.end():unit.start()] and GO_ENDS_STATEMENT.search(last.group()):
                found.append("\n")
            found.append(unit.group())
            last = unit
    return found


def _is_go_comment(unit):
    return unit.lastgroup is not None


def _acting_blocks(units, text):
    """The indices of the comments that act as a whole: a cgo preamble, and the expected output of an example, which is
    the last comment of its body."""
    preambles = {i for i, (unit, after) in enumerate(itertools.pairwise(units))
                 if unit["block"] and text[unit.end():after.start()].count("\n") == 1
                 and GO_IMPORT_C.match("".join(f"{u.group()} " for u in units[i + 1:i + 5]))}
    depths = list(itertools.accumulate({"{": 1, "}": -1}.get(u.group(), 0) for u in units))
    examples = [i for i, (unit, name) in enumerate(itertools.pairwise(units))
                if unit.group() == "func" and name.group().startswith("Example")]
    ends = [next((k for k in range(i, len(units)) if units[k].group() == "}" and depths[k] == 0), len(units))
            for i in examples]
    lasts = [max((k for k in range(i, end) if _is_go_comment(units[k])), default=i)
             for i, end in zip(examples, ends, strict=True)]
    return preambles | {k for k in lasts if GO_OUTPUT.match(units[k].group())}


def _go_directives(units, i, text):
    """Each directive of the comment units[i]: its text, whether it starts its line, the code before it on that line and
    whether a blank line detaches it."""
    unit = units[i]
    line = text.rfind("\n", 0, unit.start()) + 1
    on_line = itertools.takewhile(lambda u: u.end() > line, (units[k] for k in range(i - 1, -1, -1)))
    before = [u.group() for u in on_line if not _is_go_comment(u)]
    below = text[unit.end():units[i + 1].start()] if i + 1 < len(units) else ""
    comments = [(m.group(), m.start(), GO_DIRECTIVE.match(m.group()))
                for m in re.finditer(GO_COMMENT, unit.group(), re.DOTALL)]
    return [(comment, unit.group()[:start].endswith("\n") or unit.start() + start == line, before,
             bool(unit["block"] and directive["attached"]) and below.count("\n") > 1)
            for comment, start, directive in comments if directive]


def long_comments(top: str, paths: list[str]) -> tuple[list[str], list[str]]:
    """A `path:line: message` line per comment or docstring of PATHS longer than the code it describes, and the paths not
    checked for their language."""
    raise NotImplementedError


def document_faults(top: str) -> tuple[list[str], list[str]]:
    """A line per fault of `docs_ai/` and `docs/` of the repository at TOP (too long, unlisted, dead index link), and the
    folders with no `index.md`."""
    raise NotImplementedError
