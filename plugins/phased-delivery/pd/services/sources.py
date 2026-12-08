"""The repository behind a plan's citations: cited code as it is now or at a base, and its measured counts."""

import ast
import itertools
import os
import re
from pathlib import PurePosixPath

from pd.data.plan import is_test
from pd.effects.system import Git
from pd.measure import METRICS, allowed, go_counts, python_parsed, read_text
from pd.rules.citations import WHERE, located
from pd.rules.stage_checks import problem

GO_IMPORTS = re.compile(r'^import\s*(?:\(([^)]*)\)|("[^"]+"))', re.M)
GO_MODULE = re.compile(r"^module\s+(\S+)", re.M)


def excerpt(git: Git, base: str | None, where: str, shows: str) -> tuple[str, int, int, list[str]] | None:
    """(path, first line, last line, the file's lines) of a citation as the file is now, or None when not found."""
    m = WHERE.fullmatch(where.strip().strip("`"))
    try:
        with open(os.path.join(git.top, m.group(1)), errors="replace") as f:
            lines = f.read().splitlines()
    except OSError:
        return None
    lo, hi = int(m.group(2)), int(m.group(3) or m.group(2))
    return located(m.group(1), lo, hi, lines, lambda: _base_lines(git, base, m.group(1)), shows)


def _base_lines(git, base, path):
    """The file's lines at base; none when it is not there or there is no base."""
    text = git.show(base, path) if base else None
    return [] if text is None else text.splitlines()


def relocated(git: Git, base: str | None, where: str, shows: str,
              paths: list[str]) -> tuple[str, int, int, list[str], str | None] | None:
    """excerpt's in the cited file, paths or its directory, else at base, with the base it was found at; or None."""
    m = WHERE.fullmatch(where.strip().strip("`"))
    path, lo, hi = m.group(1), m.group(2), m.group(3) or m.group(2)
    folder = os.path.dirname(path)
    here = os.path.join(git.top, folder)
    near = {os.path.join(folder, n) for n in os.listdir(here)} if os.path.isdir(here) else set()
    others = sorted(p for p in (set(paths) | near) - {path} if WHERE.fullmatch(f"{p}:1"))
    now = next(filter(None, (excerpt(git, base, f"{p}:{lo}-{hi}", shows) for p in [path] + others)), None)
    if now:
        return (*now, None)
    then = located(path, int(lo), int(hi), _base_lines(git, base, path), lambda: [], shows) if base else None
    return then and (*then, base)


def counts(top: str, paths: list[str]) -> dict[str, dict]:
    """The measured counts of each of paths under top: its Python and Go files that parse; the others left out."""
    python, _ = python_parsed([p for p in paths if p.endswith(".py")], lambda p: read_text(os.path.join(top, p)))
    texts = {p: _read(top, p) for p in paths if p.endswith(".go")}
    go, _ = go_counts.counts({p: t for p, t in texts.items() if t})
    return {**python, **go}


def _read(top, path):
    """The file's text, or None when it is missing or does not decode."""
    try:
        return read_text(os.path.join(top, path))
    except (OSError, ValueError):
        return None


def imported(top: str, path: str) -> list[str]:
    """The repository files, less test files, of the modules a Python or Go file imports."""
    text = _read(top, path) or ""
    if path.endswith(".go"):
        candidates = list(itertools.chain.from_iterable(listed(top, d) for d in _go_import_dirs(top, text)))
    else:
        stems = [m.replace(".", "/") for m in _python_imports(text)]
        modules = [f"{s}.py" for s in stems] + [f"{s}/__init__.py" for s in stems]
        # packages may sit under a subdirectory of the repository, so every ancestor of the file is a candidate root
        roots = itertools.product(map(str, PurePosixPath(path).parents), modules)
        candidates = [os.path.join(root, m) for root, m in roots]
    found = {os.path.normpath(c) for c in candidates if os.path.isfile(os.path.join(top, c)) and not is_test(c)}
    return sorted(found)


def listed(top: str, directory: str) -> list[str]:
    """The Python and Go files of a repository directory, less test files."""
    full = os.path.join(top, directory)
    names = sorted(os.listdir(full)) if os.path.isdir(full) else []
    found = [os.path.join(directory, n) for n in names if n.endswith((".py", ".go"))]
    return [p for p in found if not is_test(p)]


def _python_imports(text):
    try:
        nodes = list(ast.walk(ast.parse(text)))
    except (SyntaxError, ValueError):
        return []
    plain = itertools.chain.from_iterable(n.names for n in nodes if isinstance(n, ast.Import))
    froms = [n for n in nodes if isinstance(n, ast.ImportFrom) and n.module and not n.level]
    return [a.name for a in plain] + list(itertools.chain.from_iterable(map(_from_modules, froms)))


def _from_modules(node):
    """`from X import Y` names module X, or module X.Y when Y is a submodule."""
    return [node.module] + [f"{node.module}.{a.name}" for a in node.names if a.name != "*"]


def _go_import_dirs(top, text):
    # shortcut: only the repository root's go.mod resolves imports; upgrade when a target nests Go modules
    module = GO_MODULE.search(_read(top, "go.mod") or "")
    blocks = (block + one for block, one in GO_IMPORTS.findall(text))
    found = itertools.chain.from_iterable(re.findall(r'"([^"]+)"', b) for b in blocks)
    return [q[len(module.group(1)) + 1:] for q in found if module and q.startswith(module.group(1) + "/")]


def over_limit_problems(sid: str, s: dict, git: Git) -> list[dict]:
    """A warning for each value of stage sid's edit files past s["limits"] that its allow does not cover, and a cite
    error for each allow entry whose citation is not found."""
    brief = s["brief"]
    allow = brief.get("allow", [])
    edits = sorted({f["path"] for f in brief["files"] if f["action"] == "edit" and not is_test(f["path"])
                    and os.path.isfile(os.path.join(git.top, f["path"]))})
    over = [f for f in _over_limits(git.top, edits, s["limits"]) if not allowed(f, allow)]
    rows = [problem(s["file"], f"{sid}/files", "over-limit",
                    f"{f['file']}{':' + f['name'] if f['name'] else ''} {f['metric']} {f['value']}/{f['limit']} "
                    "before the stage") for f in over]
    return rows + [problem(s["file"], f"{sid}/allow/{i}", "cite",
                           f"{a['cites']['where']} (shows {a['cites']['shows']!r}) is not found")
                   for i, a in enumerate(allow) if not _cited(git, a["cites"])]


def _over_limits(top, paths, limits):
    """{file, name, metric, value, limit} of each value of the paths' files and functions past its limit."""
    values = itertools.chain.from_iterable(_file_values(p, c) for p, c in counts(top, paths).items())
    return [{**v, "limit": limits[v["metric"]]} for v in values if v["value"] > limits[v["metric"]]]


def _file_values(path, found):
    functions = [{"file": path, "name": q, "metric": m, "value": f[m]}
                 for (q, f), m in itertools.product(found["functions"].items(), METRICS)]
    return [{"file": path, "name": "", "metric": "file_lines", "value": found["lines"]}] + functions


def _cited(git, cites):
    # base HEAD: only the citation as the file is now matters; outside a git repository excerpt reads it alone
    return bool(WHERE.fullmatch(cites["where"].strip().strip("`"))) \
        and excerpt(git, "HEAD", cites["where"], cites["shows"]) is not None
