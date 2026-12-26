import ast
import collections
import itertools
import math
import os

from pd.measure import git
from pd.rules.load import is_code

from .python_items import defs
from .text import text_of

CUTOFF = 0.5
MIN_TOKENS = 3  # a smaller body matches by chance
TRIVIAL = ("", 0, 1)  # True and False are equal to 1 and 0


def similar_functions(top: str, base: str, paths: list[str]) -> tuple[list[dict], list[str]]:
    """({file, line, name, match_file, match_line, match_name, score} of each function that the code in PATHS adds since
    commit BASE of the repository at TOP and that resembles one BASE already had, with its best match only; the changed
    code paths not compared)."""
    code = [p for p in paths if is_code(p) and os.path.isfile(os.path.join(top, p))]
    read = {p: _functions(text_of(os.path.join(top, p))) for p in code if p.endswith(".py")}
    not_compared = [p for p in code if read.get(p) is None]
    changed = {p: found for p, found in read.items() if found is not None}
    if not changed:
        return [], not_compared
    old, lines = _base_functions(top, base)
    weight = _rarity(old.values())
    candidates = [key for key in lines if len(old[key]) >= MIN_TOKENS]
    pairs = []
    for path, found in changed.items():
        for name, (line, tokens) in found.items():
            if (path, name) in old or len(tokens) < MIN_TOKENS:
                continue
            scored = ((_score(tokens, old[key], weight), key) for key in candidates)
            score, match = max(scored, key=lambda s: s[0], default=(0, None))
            if score >= CUTOFF:
                pairs.append({"file": path, "line": line, "name": name, "match_file": match[0],
                              "match_line": lines[match], "match_name": match[1], "score": score})
    return pairs, not_compared


def _base_functions(top, base):
    """({(path, qualname): tokens} of every function of BASE's non-test Python files, {(path, qualname): line now} of
    those still there)."""
    listed = git(top, "ls-tree", "-r", "-z", "--name-only", base).split("\0")
    edited = set(git(top, "diff", "--name-only", "--no-renames", "-z", base).split("\0"))
    tokens, lines = {}, {}
    for path in (p for p in listed if p.endswith(".py") and is_code(p)):
        now = _functions(text_of(os.path.join(top, path))) or {}
        # an unedited file reads the same at BASE, without a git process for it
        was = _functions(git(top, "show", f"{base}:{path}", errors="replace")) or {} if path in edited else now
        tokens.update({(path, name): found for name, (_, found) in was.items()})
        lines.update({(path, name): now[name][0] for name in was if name in now})
    return tokens, lines


def _functions(text):
    """{qualname: (line, tokens)} of the module and class functions; None for a text that is no Python."""
    if text is None:
        return None
    try:
        return {name: (node.lineno, _tokens(node)) for name, node in defs(ast.parse(text).body, "")
                if not isinstance(node, ast.ClassDef)}
    except (SyntaxError, ValueError):
        return None


def _tokens(function):
    found = set()
    for n in ast.walk(function):
        if isinstance(n, ast.Call) and isinstance(n.func, (ast.Name, ast.Attribute)):
            found.add("()" + (n.func.id if isinstance(n.func, ast.Name) else n.func.attr))
        elif isinstance(n, ast.Attribute):
            found.add("." + n.attr)
        elif isinstance(n, ast.Constant) and isinstance(n.value, (str, int)) and n.value not in TRIVIAL:
            found.add(repr(n.value)[:40])
    return frozenset(found)


def _rarity(bodies):
    """The weight of a token: the fewer of the bodies hold it, the higher."""
    held = collections.Counter(itertools.chain.from_iterable(bodies))
    return lambda token: math.log((len(bodies) + 1) / (held[token] + 1)) + 0.1


def _score(a, b, weight):
    return round(sum(map(weight, a & b)) / sum(map(weight, a | b)), 2)
