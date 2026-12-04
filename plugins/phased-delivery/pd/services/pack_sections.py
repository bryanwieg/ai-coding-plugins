"""The Helpers, Definitions, Headroom, Design text and Plan changes sections of a context pack.

Helpers: each registered helper's name, rules and, when it cites one, its interface lines.
Definitions: the top-level signatures of the Python and Go files in the stage files' directories and in the
modules they import, up to DEFINITIONS_CAP lines. Headroom: each function of the stage's edit files against
the limits. Test files are left out of Definitions and Headroom, as the measurer leaves them out.
Design text: each spec or design section the briefs quote from, whole.
Plan changes: for a docs stage, the paths changed since the plan's start.
"""

import ast
import itertools
import os
import re

from pd.data.plan import is_test
from pd.rules.citations import WHERE, section_text
from pd.services.plan_check import LIMITS, load_settings
from pd.services.sources import METRICS, Git, counts, excerpt, go_counts, read_text

DEFINITIONS_CAP = 300  # signature lines; past it a pack spends its characters on far modules
GO_IMPORTS = re.compile(r'^import\s*(?:\(([^)]*)\)|("[^"]+"))', re.M)
GO_MODULE = re.compile(r"^module\s+(\S+)", re.M)


def sections(plan_dir: str, git: Git, base: str, files: list[dict]) -> dict[str, list[str]]:
    """{helpers, definitions, headroom}: each a list of lines, ["none"] when empty; files are the briefs'."""
    settings = load_settings(git.top, plan_dir)
    paths = sorted({f["path"] for f in files if not is_test(f["path"])})
    limits = {**LIMITS, **settings["limits"]}
    return {"helpers": _helper_lines(git, base, settings["helpers"]) or ["none"],
            "definitions": _definition_lines(git.top, paths) or ["none"],
            "headroom": _headroom_lines(git.top, _edit_paths(git.top, files), limits) or ["none"]}


def _edit_paths(top, files):
    """The existing, non-test paths of the files whose action is edit, sorted; files are the briefs'."""
    return sorted({f["path"] for f in files if f["action"] == "edit" and not is_test(f["path"])
                   and os.path.isfile(os.path.join(top, f["path"]))})


def _helper_lines(git, base, helpers):
    each = ([f"- {h['name']}: {h['rules']}"] + _interface_lines(git, base, h) for h in helpers)
    return list(itertools.chain.from_iterable(each))


def _interface_lines(git, base, helper):
    if "interface" not in helper:
        return []
    where, shows = helper["interface"]["where"], helper["interface"]["shows"]
    # excerpt() raises on a where that is not a path:line citation, so such a where is reported as not found
    cited = WHERE.fullmatch(where.strip().strip("`"))
    found = excerpt(git, base, where, shows) if cited else None
    if found is None:
        return [f"  interface `{where}` (shows `{shows}`) not found"]
    path, first, last, lines = found
    return [f"  {path}:{n}: {lines[n - 1]}" for n in range(first, last + 1)]


def _definition_lines(top, paths):
    dirs = sorted({os.path.dirname(p) for p in paths})
    near = itertools.chain.from_iterable(_listed(top, d) for d in dirs)
    imports = itertools.chain.from_iterable(_imported(top, p) for p in paths)
    lines = list(itertools.chain.from_iterable(_signatures(top, p) for p in sorted(set(near) | set(imports))))
    more = [f"- {len(lines) - DEFINITIONS_CAP} more left out"] if len(lines) > DEFINITIONS_CAP else []
    return lines[:DEFINITIONS_CAP] + more


def _listed(top, directory):
    """The Python and Go files of a repository directory, less test files."""
    full = os.path.join(top, directory)
    names = sorted(os.listdir(full)) if os.path.isdir(full) else []
    found = [os.path.join(directory, n) for n in names if n.endswith((".py", ".go"))]
    return [p for p in found if not is_test(p)]


def _imported(top, path):
    """The repository files of the modules a Python or Go file imports."""
    text = _text(top, path)
    if path.endswith(".go"):
        candidates = list(itertools.chain.from_iterable(_listed(top, d) for d in _go_import_dirs(top, text)))
    else:
        roots = itertools.product(_python_imports(text), (os.path.dirname(path), ""))
        candidates = [os.path.join(root, m.replace(".", "/") + ".py") for m, root in roots]
    return [os.path.normpath(c) for c in candidates if os.path.isfile(os.path.join(top, c)) and not is_test(c)]


def _python_imports(text):
    try:
        nodes = list(ast.walk(ast.parse(text)))
    except (SyntaxError, ValueError):
        return []
    plain = itertools.chain.from_iterable(n.names for n in nodes if isinstance(n, ast.Import))
    return [a.name for a in plain] + [n.module for n in nodes if isinstance(n, ast.ImportFrom) and n.module and not n.level]


def _go_import_dirs(top, text):
    # shortcut: only the repository root's go.mod resolves imports; upgrade when a target nests Go modules
    module = GO_MODULE.search(_text(top, "go.mod"))
    blocks = (block + one for block, one in GO_IMPORTS.findall(text))
    found = itertools.chain.from_iterable(re.findall(r'"([^"]+)"', b) for b in blocks)
    return [q[len(module.group(1)) + 1:] for q in found if module and q.startswith(module.group(1) + "/")]


def _signatures(top, path):
    text = _text(top, path)
    if not text:
        return []
    if path.endswith(".go"):
        found, _ = go_counts.counts({path: text})
        return [f"- {path}:{f['line']}: {f['signature']}" for f in found.get(path, {}).get("functions", {}).values()]
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError):
        return []
    return [f"- {path}:{n.lineno}: {_signature(n)}" for n in tree.body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))]


def _signature(node):
    if isinstance(node, ast.ClassDef):
        bases = ", ".join(ast.unparse(b) for b in node.bases)
        return f"class {node.name}({bases})" if bases else f"class {node.name}"
    returns = f" -> {ast.unparse(node.returns)}" if node.returns else ""
    keyword = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    return f"{keyword} {node.name}({ast.unparse(node.args)}){returns}"


def _headroom_lines(top, paths, limits):
    each = (_file_headroom(p, c, limits) for p, c in sorted(counts(top, paths).items()))
    return list(itertools.chain.from_iterable(each))


def _file_headroom(path, found, limits):
    """The file's line count and each of its functions' counts against the limits."""
    functions = [f"- {path}:{f['line']} {q}: {_function_counts(f, limits)}" for q, f in found["functions"].items()]
    return [f"- {path}: file_lines {found['lines']}/{limits['file_lines']}"] + functions


def _function_counts(function, limits):
    """One function's counts against the limits, as `metric count/limit` joined by commas."""
    return ", ".join(f"{m} {function[m]}/{limits[m]}" for m in METRICS)


def _text(top, path):
    """The file's text; empty when it is missing or does not decode."""
    try:
        return read_text(os.path.join(top, path))
    except (OSError, ValueError):
        return ""


def design_sections(repo: str, docs: dict, quoted: list[dict]) -> tuple[list[tuple[str, list[str]]], list[str]]:
    """([(text, [name])] of each quoted section found, [names not found]); a name is `<doc>: <section>`."""
    texts = {d["doc"]: _text(repo, docs[d["doc"]]) if d["doc"] in docs else "" for d in quoted}
    found = {f"{d['doc']}: {d['section']}": section_text(texts[d["doc"]], d["section"]) for d in quoted}
    return ([(f"### {n}\n{t}", [n]) for n, t in found.items() if t is not None],
            [n for n, t in found.items() if t is None])


def plan_changes(git: Git, phases: list, briefs: list[dict]) -> list[str]:
    """For docs briefs, the paths changed since the first phase's start commit; else []; ValueError when git fails."""
    start = phases[0][1].get("record", {}).get("start_commit")
    if not start or not any(b.get("kind") == "docs" for b in briefs):
        return []
    commands = (["diff", "--name-only", "-z", start], ["ls-files", "--others", "--exclude-standard", "-z"])
    runs = [git.runner.run(["git", "-C", git.top, *args], git.top) for args in commands]
    failed = [r for r in runs if r.code]
    if failed:
        raise ValueError(f"git diff {start}: {failed[0].err.strip()}")
    names = set("".join(r.out for r in runs).split("\0")) - {""}
    return [f"- {p}" for p in sorted(names)] or ["none"]
