"""A stage's five load dimensions: the brief's own (pd.rules.load) and those read from the repository at a base
commit through git, as load.py computes them.

An old-form brief (seven model_basis scores, no `load`) takes its thinking from K. An outline-only brief reads its
absent fields (behaviour, checks, context) as empty, and having no checks field is not the no-checks item.
"""

import os

from pd.data.plan import is_test
from pd.effects.system import Git
from pd.rules.load import MIDPOINTS, SECURITY, cited, module_of, modules, no_load, reasoning, span_items

SHORT_THINKING = 2  # the most thinking items counted for a stage whose every file changes under 30 lines
DIMENSIONS = ("reasoning", "span", "modules", "context_lines", "thinking", "change_lines")


def _read(git: Git, *args: str) -> str:
    """Git's output for args, empty when git fails: a path missing at the base, or a grep that matches nothing."""
    r = git.runner.run(["git", "-C", git.top, *args], git.top)
    return r.out if r.code == 0 else ""


def untested(git: Git, base: str, path: str) -> bool:
    """No test file in the repository at BASE is the module's test or names the file, though the repository tests
    files of its type: some test file has the file's suffix or holds it as text. A type no test covers is no fact
    about this file, so it is not counted; a file without a suffix is."""
    tests = [p for p in _read(git, "ls-tree", "-r", "--name-only", base).splitlines() if is_test(p)]
    if any(is_test(p) for p in _naming(git, base, os.path.basename(path))) or \
            any(module_of(p) == module_of(path) for p in tests):
        return False
    suffix = os.path.splitext(path)[1]
    return not suffix or any(p.endswith(suffix) for p in tests) or any(is_test(p) for p in _naming(git, base, suffix))


def _naming(git, base, text):
    """The paths at base whose text holds text."""
    return [line.split(":", 1)[1] for line in _read(git, "grep", "-l", "-F", "-e", text, base, "--").splitlines()]


def thinking(brief: dict, git: Git, base: str) -> int:
    load = brief.get("load")
    if load is None:
        return brief["model_basis"]["K"]
    files = _loaded(brief)
    if not files:
        return 0
    edited = [f["path"] for f in files if f["action"] == "edit" and not is_test(f["path"])]
    distinct = {(b.get("target"), b.get("given"), b.get("when")) for b in brief.get("behaviour", [])}
    secure = bool(SECURITY & set(load["semantics"]))
    count = sum([any(untested(git, base, p) for p in edited),
                 any(f["action"] == "delete" for f in files) or bool(load["retires"]),
                 secure, brief.get("checks") == [], len(distinct) >= 5])
    # the items count facts of the brief, not work: a stage whose every file changes under 30 lines stays below the
    # top thinking rating unless it touches secrets or permissions
    short = all(f["lines"] == "under 30" for f in files)
    return min(count, SHORT_THINKING) if short and not secure else count


def context_lines(brief: dict, git: Git, base: str) -> int:
    own = {f["path"] for f in brief["files"]}
    held = sum(len(_read(git, "show", f"{base}:{f['path']}").splitlines())
               for f in _loaded(brief) if f["action"] == "edit")  # a deleted file need not be held
    citations = brief.get("context", {}).get("code_read", []) + brief.get("load", {}).get("relies_on", [])
    ranges = {(c["where"], cited(c["where"])) for c in citations if cited(c["where"])}
    return held + sum(n for _, (path, n) in ranges if path not in own)


def dimensions(brief: dict, git: Git, base: str) -> dict:
    """reasoning, span, modules, context_lines, thinking and change_lines of the brief at base; all 0 for a brief
    whose every file is load-free, whatever its contracts, load facts and checks."""
    if not _loaded(brief):
        return dict.fromkeys(DIMENSIONS, 0)
    mods = modules(brief)
    contracts = {p["name"] for p in brief["provides"]} | set(brief["uses"])
    span = len(mods) + len(contracts) + len(span_items(brief))
    return {"reasoning": reasoning(brief), "span": span, "modules": len(mods),
            "context_lines": context_lines(brief, git, base), "thinking": thinking(brief, git, base),
            "change_lines": sum(MIDPOINTS[f["lines"]] for f in _loaded(brief))}  # tests too: a test-only stage still works


def _loaded(brief):
    """The brief's files that carry load: neither a documentation file nor a comments-only change."""
    return [f for f in brief["files"] if not no_load(f)]
