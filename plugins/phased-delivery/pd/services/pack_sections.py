"""The Helpers, Definitions, Headroom, Design text and Plan changes sections of a context pack.

Helpers: each registered helper's name, rules and, when it cites one, its interface lines.
Definitions: the top-level signatures of the Python and Go files in the stage files' directories and in the
modules they import, up to DEFINITIONS_CAP lines. Headroom: each function, and each module and class body with
statements or branches, of the stage's edit files against the limits. Test files are left out of Definitions and Headroom, as the measurer leaves
them out.
Design text: each spec or design section the briefs quote from, whole.
Plan changes: for a docs stage, the paths changed since the plan's start.
"""

import ast
import itertools
import os

from pd.data.plan import is_test
from pd.rules.citations import WHERE, section_text
from pd.services.plan_check import LIMITS, load_settings
from pd.services.sources import BODY_METRICS, METRICS, Git, counts, excerpt, go_counts, imported, listed, read_text

DEFINITIONS_CAP = 300  # signature lines; past it a pack spends its characters on far modules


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
    near = itertools.chain.from_iterable(listed(top, d) for d in dirs)
    imports = itertools.chain.from_iterable(imported(top, p) for p in paths)
    lines = list(itertools.chain.from_iterable(_signatures(top, p) for p in sorted(set(near) | set(imports))))
    more = [f"- {len(lines) - DEFINITIONS_CAP} more left out"] if len(lines) > DEFINITIONS_CAP else []
    return lines[:DEFINITIONS_CAP] + more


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
    """The file's line count, each of its functions' counts and each counted body's against the limits."""
    functions = [f"- {path}:{f['line']} {q}: {_counts(f, METRICS, limits)}" for q, f in found["functions"].items()]
    # most bodies hold only definitions, imports and assignments, which count 0: their lines would be noise
    bodies = [f"- {path}:{b['line']} {q}: {_counts(b, BODY_METRICS, limits)}"
              for q, b in found.get("bodies", {}).items() if b["statements"] or b["branches"]]
    return [f"- {path}: file_lines {found['lines']}/{limits['file_lines']}"] + functions + bodies


def _counts(measured, metrics, limits):
    """A function's or body's counts against the limits, as `metric count/limit` joined by commas."""
    return ", ".join(f"{m} {measured[m]}/{limits[m]}" for m in metrics)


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


def built_before(git: Git, stages: dict, sids: list[str]) -> list[str]:
    """For the pack of one stage, a line per stage of its phase committed before it: the commit and the paths it
    changed. Its brief was written before that stage was built, so what the stage did is read from its commit."""
    if len(sids) != 1:
        return []
    before = itertools.takewhile(lambda k: k != sids[0], stages)
    built = [(k, stages[k]) for k in before if k[:2] == sids[0][:2] and stages[k]["record"].get("commit")]
    return [f"- {k} {s['brief']['title']}: commit {s['record']['commit'][:10]}, changed "
            f"{', '.join(_commit_paths(git, s['record']['commit'])) or 'no file'}" for k, s in built]


def _commit_paths(git, commit):
    r = git.runner.run(["git", "-C", git.top, "show", "--name-only", "--format=", commit], git.top)
    return [] if r.code else r.out.split()


def plan_changes(git: Git, phases: list, briefs: list[dict]) -> list[str]:
    """For docs briefs, the paths changed since the first phase's start commit; else []; ValueError when git fails."""
    start = phases[0][1].get("record", {}).get("start_commit")
    if not start or not any(b.get("kind") == "docs" for b in briefs):
        return []
    try:
        names = git.changed_since(start)
    except RuntimeError as e:
        raise ValueError(str(e)) from e
    return [f"- {p}" for p in names] or ["none"]
