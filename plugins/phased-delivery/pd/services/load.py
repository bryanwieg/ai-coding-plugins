"""A stage's five load dimensions: the brief's own (pd.rules.load) and those read from the repository at a base
commit through git, as load.py computes them.

An old-form brief (seven model_basis scores, no `load`) takes its thinking from K. An outline-only brief reads its
absent fields (behaviour, checks, context) as empty, and having no checks field is not the no-checks item.
"""

import os
import re

from pd.data.plan import is_test
from pd.effects.system import Git
from pd.rules.load import MIDPOINTS, brief_concerns, cited, module_of, modules, no_load, reasoning, span_items

DIMENSIONS = ("reasoning", "span", "modules", "context_lines", "thinking", "change_lines")
FULL_ID = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")
# git's answers at a full commit id never change, so one process asks each once per repository top folder
_KEPT: dict[tuple[str, ...], str] = {}


def _read(git: Git, *args: str) -> str:
    """Git's output for args, empty when git fails: a path missing at the base, or a grep that matches nothing."""
    r = git.runner.run(["git", "-C", git.top, *args], git.top)
    return r.out if r.code == 0 else ""


def untested(git: Git, base: str, path: str) -> bool:
    """No test file in the repository at BASE is the module's test or names the file, though the repository tests
    files of its type: some test file has the file's suffix or holds it as text. A type no test covers is no fact
    about this file, so it is not counted; a file without a suffix is."""
    tests = [p for p in _kept(git, base, "ls-tree", "-r", "--name-only", base).splitlines() if is_test(p)]
    if any(is_test(p) for p in _naming(git, base, os.path.basename(path))) or \
            any(module_of(p) == module_of(path) for p in tests):
        return False
    suffix = os.path.splitext(path)[1]
    return not suffix or any(p.endswith(suffix) for p in tests) or any(is_test(p) for p in _naming(git, base, suffix))


def _naming(git, base, text):
    """The paths at base whose text holds text."""
    return [line.split(":", 1)[1] for line in _kept(git, base, "grep", "-l", "-F", "-e", text, base, "--").splitlines()]


def _kept(git, base, *args):
    """_read of args, kept for the process when base is a full commit id; a name such as HEAD moves, so is asked."""
    if not FULL_ID.fullmatch(base):
        return _read(git, *args)
    key = (git.top, *args)
    if key not in _KEPT:
        _KEPT[key] = _read(git, *args)
    return _KEPT[key]


def by_driver(stage: dict) -> bool:
    """Whether the stage file's record says the driver wrote its brief."""
    return stage.get("record", {}).get("brief_by") == "driver"


def concerns(brief: dict, git: Git, base: str, by_driver: bool = False) -> list[str]:
    """The CONCERNS that hold for brief at base, in CONCERNS order: the brief's own, then untested when an edited
    non-test file has no test at base, or when a brief with loaded files has checks [] and the driver did not write it:
    the driver writes [] when no check rule matches."""
    held = brief_concerns(brief)
    loaded = _loaded(brief)
    if brief.get("load") is None or not loaded:
        return held
    unchecked = brief.get("checks") == [] and not by_driver
    edited = [f["path"] for f in loaded if f["action"] == "edit" and not is_test(f["path"])]
    if unchecked or any(untested(git, base, p) for p in edited):
        return held + ["untested"]
    return held


def thinking(brief: dict, git: Git, base: str, by_driver: bool = False) -> int:
    if brief.get("load") is None:
        return brief["model_basis"]["K"]
    return len(concerns(brief, git, base, by_driver))


def context_lines(brief: dict, git: Git, base: str) -> int:
    own = {f["path"] for f in brief["files"]}
    held = sum(len(_read(git, "show", f"{base}:{f['path']}").splitlines())
               for f in _loaded(brief) if f["action"] == "edit")  # a deleted file need not be held
    citations = brief.get("context", {}).get("code_read", []) + brief.get("load", {}).get("relies_on", [])
    ranges = {(c["where"], cited(c["where"])) for c in citations if cited(c["where"])}
    return held + sum(n for _, (path, n) in ranges if path not in own)


def dimensions(brief: dict, git: Git, base: str, by_driver: bool = False) -> dict:
    """reasoning, span, modules, context_lines, thinking and change_lines of the brief at base; all 0 for a brief
    whose every file is load-free, whatever its contracts, load facts and checks."""
    if not _loaded(brief):
        return dict.fromkeys(DIMENSIONS, 0)
    mods = modules(brief)
    contracts = {p["name"] for p in brief["provides"]} | set(brief["uses"])
    span = len(mods) + len(contracts) + len(span_items(brief))
    return {"reasoning": reasoning(brief), "span": span, "modules": len(mods),
            "context_lines": context_lines(brief, git, base), "thinking": thinking(brief, git, base, by_driver),
            "change_lines": sum(MIDPOINTS[f["lines"]] for f in _loaded(brief))}  # tests too: a test-only stage still works


def _loaded(brief):
    """The brief's files that carry load: neither a documentation file nor a comments-only change."""
    return [f for f in brief["files"] if not no_load(f)]
