"""Helper candidates: the modules of a repository imported from 3 or more other directories that no registry
helper names and no reference glob matches."""
import ast
import collections
import fnmatch
import itertools
import os
import re
import sys

from pd.data.plan import is_test
from pd.measure import module_files, read_text

# The Go import rules of pd/services/sources.py, re-written here: services is a higher layer than measure.
GO_IMPORTS = re.compile(r'^import\s*(?:\(([^)]*)\)|((?:[\w.]+\s+)?"[^"]+"))', re.MULTILINE)
GO_MODULE = re.compile(r"^module\s+(\S+)", re.MULTILINE)
MIN_IMPORTERS = 3


def helper_candidates(top: str, listed: list[str], settings: dict) -> list[dict]:
    """[{module, importers, draft: {name, rules, interface: {where, shows}}}] of the listed non-test files, sorted by
    module."""
    files = [p for p in listed if not is_test(p)]
    credits = set(_python_credits(top, [p for p in files if p.endswith(".py")]) + _go_credits(top, files))
    outside = sorted(c for c in credits if os.path.dirname(c[2]) != os.path.dirname(c[1]))
    importers = collections.defaultdict(list)
    for module, where, importer in outside:
        importers[(module, where)].append(importer)
    named = {h["interface"]["where"].split(":")[0] for h in settings["helpers"] if "interface" in h}
    excluded = named | {os.path.dirname(n) for n in named}
    references = settings.get("reference", [])
    return [{"module": m, "importers": found,
             "draft": {"name": os.path.basename(m).removesuffix(".py"), "rules": "",
                       "interface": {"where": f"{where}:1", "shows": ""}}}
            for (m, where), found in importers.items()
            if len(found) >= MIN_IMPORTERS and m not in excluded and not any(fnmatch.fnmatch(m, g) for g in references)]


def _python_credits(top, python):
    """(module file, module file, importer) of each import in the python files that resolves to one of them."""
    credits = []
    for path in python:
        nodes = [n for n in ast.walk(_tree(top, path)) if isinstance(n, (ast.Import, ast.ImportFrom))]
        tried = itertools.chain.from_iterable(_import_tries(n) for n in nodes)
        resolved = {_resolved(path, tries, python) for tries in tried} - {None}
        credits.extend((f, f, path) for f in resolved)
    return credits


def _import_tries(node):
    """Per imported name, the modules it may be, first tried first: `from X import Y` is X.Y, else X."""
    if isinstance(node, ast.Import):
        return [[a.name] for a in node.names]
    base = "." * node.level + (node.module or "")
    joined = base if base.endswith(".") else base + "."
    return [[joined + a.name, base] for a in node.names]


def _resolved(path, tries, python):
    """The one file the first module of tries with a match resolves to; None for standard library or ambiguity."""
    if not tries[0].startswith(".") and tries[0].split(".")[0] in sys.stdlib_module_names:
        return None
    matches = next((m for m in (module_files(path, t, python) for t in tries) if m), [])
    return matches[0] if len(matches) == 1 else None


def _go_credits(top, files):
    """(package directory, its first non-test .go file, importer) of each import the root go.mod resolves."""
    # shortcut: only the repository root's go.mod resolves imports; upgrade when a target nests Go modules
    module = GO_MODULE.search(_text(top, "go.mod"))
    if not module:
        return []
    go = sorted(p for p in files if p.endswith(".go"))
    first = {os.path.dirname(p): p for p in reversed(go)}
    prefix = module.group(1) + "/"
    credits = []
    for path in go:
        blocks = (block + one for block, one in GO_IMPORTS.findall(_text(top, path)))
        quoted = set(itertools.chain.from_iterable(re.findall(r'"([^"]+)"', b) for b in blocks))
        dirs = {q[len(prefix):] for q in quoted if q.startswith(prefix)}
        credits.extend((d, first[d], path) for d in dirs if d in first)
    return credits


def _tree(top, path):
    try:
        return ast.parse(_text(top, path))
    except (SyntaxError, ValueError):
        return ast.Module(body=[], type_ignores=[])


def _text(top, path):
    """The file's text, or "" when it is missing or does not decode."""
    try:
        return read_text(os.path.join(top, path))
    except (OSError, ValueError):
        return ""
