"""What an edit of comments, docstrings and documents must keep, and the text limits it is held to."""

import ast
import bisect
import io
import itertools
import os
import re
import subprocess
import tokenize
import urllib.parse

from pd.measure import SCOPES, git
from pd.rules.load import DOCS

from .go_counts import counts
from .python_items import defs, undocumented
from .text import MASKS, text_of

BOM = "\ufeff"
DOC_FOLDERS = ("docs_ai", "docs")
INDEX = "index.md"
INDEX_LIMIT, TOPIC_LIMIT = 50, 150
LINK = re.compile(r"(?:\]\(\s*|^ {0,3}\[[^\]^\n]+\]:[ \t]*)(<[^>\n]*>|[^)\s]+)", re.MULTILINE)
URL = re.compile(r"[a-z][\w+.-]+:|//", re.IGNORECASE)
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
    # UnicodeEncodeError, of a text that does not decode, is a ValueError; the last two are of too complex a source.
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return True


def _python_code(text):
    """What two sources with the same code share. The tree holds the block structure and the spacing an f-string
    prints; the tokens hold the spelling and the place of each directive."""
    source = text.removeprefix(BOM).replace("\r", "\n")
    tree = ast.parse(source)
    documented = _documented(tree)
    lines = source.split("\n")
    docstrings = [_span(n.body[0], lines) for n in documented]
    for node in documented:
        del node.body[0]
    tokens = _tokens(source)
    code = _code_tokens(tokens, docstrings)
    directives = [(t.start, _placing(t, code)) for t in tokens if t.type == tokenize.COMMENT and _is_python_directive(t)]
    placed = sorted([*((t.start, t.string) for t in code), *directives], key=lambda item: item[0])
    return [text.startswith(BOM), ast.dump(tree), *(item for _, item in placed)]


def _documented(tree):
    return [n for n in ast.walk(tree) if isinstance(n, (ast.Module, *SCOPES)) and undocumented(n)]


def _tokens(source):
    return [t for t in tokenize.generate_tokens(io.StringIO(source).readline) if t.string.strip()]


def _code_tokens(tokens, docstrings):
    return [t for t in tokens if t.type != tokenize.COMMENT
            and not any(start <= t.start < end for start, end in docstrings)]


def _span(node, lines):
    """The node's start and end as tokenize counts them, in characters; ast counts columns in UTF-8 bytes."""
    return tuple((row, len(lines[row - 1].encode()[:column].decode()))
                 for row, column in ((node.lineno, node.col_offset), (node.end_lineno, node.end_col_offset)))


def _placing(comment, code):
    """The comment's text and what shows a move: whether it is alone on its line, and the code that ends there."""
    row, column = comment.start
    return [comment.string, not comment.line[:column].strip(), [c.string for c in code if c.end[0] == row]]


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
    depths = list(itertools.accumulate({"{": 1, "}": -1}.get(u.group(), 0) for u in units))
    found = set()
    for i, (unit, after) in enumerate(itertools.pairwise(units)):
        if unit["block"] and text[unit.end():after.start()].count("\n") == 1 and _imports_c(units[i + 1:i + 5]):
            found.add(i)
        if unit.group() == "func" and after.group().startswith("Example"):
            end = next((k for k in range(i, len(units)) if units[k].group() == "}" and depths[k] == 0), len(units))
            last = next((k for k in range(end - 1, i, -1) if _is_go_comment(units[k])), i)
            if GO_OUTPUT.match(units[last].group()):
                found.add(last)
    return found


def _imports_c(units):
    return GO_IMPORT_C.match("".join(f"{u.group()} " for u in units))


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
    sources = {p: _source(os.path.join(top, p)) for p in paths
               if not p.endswith(DOCS) and os.path.isfile(os.path.join(top, p))}
    parsed = counts({p: t for p, t in sources.items() if p.endswith(".go") and t is not None})[0]
    found, unchecked = [], []
    for path, text in sources.items():
        overlong = _overlong(path, text, parsed)
        if overlong is None:
            unchecked.append(path)
        else:
            found += [f"{path}:{line}: {size} comment lines describe {code} code lines"
                      for line, size, code in sorted(overlong)]
    return found, unchecked


def _source(path):
    text = text_of(path)
    return None if text is None else text.removeprefix(BOM).replace("\r\n", "\n")


def _overlong(path, text, parsed):
    """(line, comment lines, code lines) of each overlong one; None when the file is not checked."""
    if text is None:
        return None
    if path in parsed:
        return _go_overlong(text)
    if not path.endswith(".py"):
        return None
    try:
        return _python_overlong(text.replace("\r", "\n"))
    except (SyntaxError, ValueError, RecursionError, MemoryError):  # the last two, of too complex a source
        return None


def _python_overlong(source):
    tree = ast.parse(source)
    lines = source.split("\n")
    documented = _documented(tree)
    tokens = _tokens(source)
    docstring_spans = [_span(n.body[0], lines) for n in documented]
    code = _filled(lines, ((t.start[0], t.end[0]) for t in _code_tokens(tokens, docstring_spans)))
    comments = {t.start[0] for t in tokens if t.type == tokenize.COMMENT and not t.line[:t.start[1]].strip()}
    definitions = [n for _, n in defs(tree.body, "")]
    described = {_first_line(n): _within(code, _first_line(n), n.end_lineno) for n in definitions}
    docstrings = [(n.body[0].lineno, n.body[0].end_lineno - n.body[0].lineno + 1,
                   len(code) if isinstance(n, ast.Module) else _within(code, _first_line(n), n.end_lineno))
                  for n in documented]
    return _long_blocks(comments, code, described) + [d for d in docstrings if d[1] > d[2]]


def _first_line(definition):
    return min(n.lineno for n in (definition, *definition.decorator_list))


def _go_overlong(text):
    breaks = [m.start() for m in re.finditer("\n", text)]
    units = [(u.lastgroup, (bisect.bisect_left(breaks, u.start()) + 1, bisect.bisect_left(breaks, u.end() - 1) + 1),
              u.group()) for u in GO_UNIT.finditer(text)]
    tokens = [(span, token) for group, span, token in units if group is None]
    code = _filled(text.split("\n"), (span for span, _ in tokens))
    comments = _covered(span for group, span, _ in units if group == "block")
    described = {first: _within(code, first, last) for first, last in _go_functions(tokens)}
    # The first code line is the package clause, whose comment describes the whole file.
    return _long_blocks(comments - code, code, {**described, min(code): len(code)})


def _go_functions(tokens):
    """(first, last) lines of each function of TOKENS, ((first, last) lines, text) pairs of all the code. Read here
    because measure-go's counts keep only one of the functions that share a name, as `init` may."""
    depths = itertools.accumulate({"{": 1, "(": 1, "[": 1, "}": -1, ")": -1, "]": -1}.get(t, 0) for _, t in tokens)
    following = [first for (first, _), _ in tokens[1:]] + [None]
    start, previous = None, 0
    for ((first, last), token), after, depth in zip(tokens, following, depths, strict=True):
        if token == "func" and depth == 0 and first > previous:
            start = first
        if start and depth == 0 and after != last:
            yield start, last
            start = None
        previous = last


def _covered(spans):
    """The numbers of the lines of SPANS, (first, last) pairs."""
    covered = set()
    for first, last in spans:
        covered.update(range(first, last + 1))
    return covered


def _filled(lines, spans):
    """The numbers of the lines of SPANS that are not blank."""
    return {n for n in _covered(spans) if lines[n - 1].strip()}


def _within(code, first, last):
    return len(code.intersection(range(first, last + 1)))


def _long_blocks(comments, code, described):
    """The overlong blocks of adjacent COMMENTS lines. DESCRIBED holds the code lines of what starts at a line; a block
    above another line describes the CODE lines that follow it without a gap."""
    found = []
    for first in (n for n in comments if n - 1 not in comments):
        below = next(n for n in itertools.count(first) if n not in comments)
        size = described.get(below) or next(n for n in itertools.count(below) if n not in code) - below
        if 0 < size < below - first:
            found.append((first, below - first, size))
    return found


def document_faults(top: str) -> tuple[list[str], list[str]]:
    """A line per fault of `docs_ai/` and `docs/` of the repository at TOP (too long, unlisted, dead index link), and the
    folders with no `index.md`."""
    found, unindexed = [], []
    for folder in DOC_FOLDERS:
        if os.path.isfile(os.path.join(top, folder, INDEX)):
            found += _folder_faults(top, folder)
        elif os.path.isdir(os.path.join(top, folder)):
            unindexed.append(folder)
    return found, unindexed


def _folder_faults(top, folder):
    index = os.path.join(top, folder, INDEX)
    links = _links(index)
    listed = {target for _, _, target in links}
    found = [f"{folder}/{INDEX}:{line}: dead link {link}" for line, link, target in links if not os.path.exists(target)]
    for root, _, names in os.walk(os.path.join(top, folder)):
        for path in (os.path.join(root, name) for name in names):
            name = os.path.relpath(path, top)
            text = text_of(path)
            limit = INDEX_LIMIT if path == index else TOPIC_LIMIT
            if text is not None and len(text.splitlines()) > limit:
                found.append(f"{name}:1: over {limit} lines")
            if path.endswith(".md") and path != index and os.path.normpath(path) not in listed:
                found.append(f"{name}:1: not listed in {folder}/{INDEX}")
    return sorted(found)


def _links(index):
    """(line, link, target path) of each link of the file INDEX to a file; a leading `/` is the repository's root."""
    text = text_of(index) or ""
    folder = os.path.dirname(index)
    found = []
    for match in LINK.finditer(text):
        link = match[1].strip("<>")
        path = urllib.parse.unquote(link.partition("#")[0])
        if path and not URL.match(link):
            base = os.path.dirname(folder) if path.startswith("/") else folder
            target = os.path.normpath(os.path.join(base, path.lstrip("/")))
            found.append((text.count("\n", 0, match.start()) + 1, link, target))
    return found
