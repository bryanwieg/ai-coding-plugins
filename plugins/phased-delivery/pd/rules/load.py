"""A stage's load from its brief alone: the reasoning and modules of the brief, and the needs a stage's five
dimensions set, as load.py computes them.

An old-form brief (seven model_basis scores, no `load`) counts its reasoning as the number of P, J and S at 2.
"""

import bisect
import os
import re
from collections import Counter

from pd.data.plan import is_test

MIDPOINTS = {"under 30": 15, "30-150": 90, "over 150": 200}
DOCS = (".md", ".rst", ".txt")
DATA = (".json", ".csv", ".yaml", ".yml", ".lock")
WHERE = re.compile(r"(?:\./)?([\w./-]+):(\d+)(?:-(\d+))?")
SUBTLE = {"concurrency", "ordering", "format", "trust_boundary"}  # .ai-scratchpad/reasoning-items.py imports it
SECURITY = {"secrets", "permissions"}
ORDERING = {"ordering", "concurrency"}
NEEDS = ("comprehension", "context", "thinking")
CONCERNS = ("retires", "ordering", "security", "behaviours", "untested")  # the thinking need counts those that hold
SHARED_TARGET = 3  # behaviour items on one target that make it a concern
PROMPT_TOKENS = 35000  # a prompt estimate this large needs context handling of at least 1; 224 build tries showed
# no drop in acceptance up to 25000 (about 17000 of setup comes on top of the estimate)


def is_code(path: str) -> bool:
    """True for a path that is no test, documentation or data file, in any language."""
    return not is_test(path) and not path.endswith(DOCS + DATA)


def module_of(path: str) -> str:
    """The module a file is or tests: test_x.py, x_test.go and x.py are all x."""
    stem = os.path.basename(path).split(".", 1)[0].replace("-", "_")
    return re.sub(r"^test_|_test$", "", stem)


def module_names(paths: list[str]) -> dict[str, str]:
    """Each path's module among paths: a test file's is the source among paths it names, else its stem."""
    sources = {module_of(p): os.path.splitext(p)[0] for p in paths if not is_test(p)}
    return {p: sources.get(module_of(p), module_of(p)) if is_test(p) else os.path.splitext(p)[0] for p in paths}


def no_load(f: dict) -> bool:
    """True for a brief `files` entry that carries no load: a documentation file or a comments-only change."""
    return f["path"].endswith(DOCS) or f.get("comments_only", False)


def cited(where: str) -> tuple[str, int] | None:
    """(path, line count) of a citation such as a/b.py:10-20; None when it names no lines."""
    m = WHERE.match(_unquoted(where))
    return (m[1], int(m[3] or m[2]) - int(m[2]) + 1) if m else None


def check_covers(checks: list[str], path: str) -> bool:
    """A check covers a path when it names the path or a test file of the path's module."""
    named = {module_of(w) for w in " ".join(checks).split() if is_test(w.split("::")[0])}
    return any(path in c for c in checks) or module_of(path) in named


def reasoning(brief: dict) -> int:
    if brief.get("load") is None:
        return sum(brief["model_basis"][k] == 2 for k in "PJS")
    return len(coding_items(brief))


def crossing(brief: dict) -> bool:
    """The stage crosses a boundary: it uses a contract, or works substantively in 2 or more modules."""
    return bool(brief["uses"]) or len(modules(brief)) >= 2


def coding_items(brief: dict) -> list[str]:
    """The writing-difficulty facts that hold: no-pattern on a crossing stage (where an established standard must be
    followed), after_run."""
    load = brief["load"]
    held = [("no-pattern", load["pattern"] is None and crossing(brief)), ("after_run", load["after_run"])]
    return [key for key, holds in held if holds]


def span_items(brief: dict) -> list[str]:
    """Span facts beyond modules and contracts: format, trust_boundary, and relies_on <module> once per relied-on
    module (path less extension) no check covers; with no checks field (an outline brief) every one counts covered."""
    load = brief.get("load") or {}
    relied = relied_on(brief)
    checks = brief.get("checks")
    uncovered = [m for m, p in relied.items() if checks is not None and not check_covers(checks, p)]
    return [s for s in ("format", "trust_boundary") if s in load.get("semantics", [])] + \
        [f"relies_on {m}" for m in uncovered]


def relied_on(brief: dict) -> dict[str, str]:
    """{module (path less extension): path} of the brief's relies_on entries."""
    paths = [_unquoted(r["where"]).split(":", 1)[0] for r in (brief.get("load") or {}).get("relies_on", [])]
    return {os.path.splitext(p)[0]: p for p in paths}


def _unquoted(where: str) -> str:
    return where.strip().strip("`")


def substantive(f: dict, moved: set[str]) -> bool:
    """A file the stage works in, not just touches: created, or edited by 30 lines or more (an old brief's edit
    without lines included). A deletion, an edit under 30 lines (a rename, a changed call, an import) or a move (a
    file created under the name of one the brief deletes) asks little comprehension, however many files it spans."""
    if f["action"] == "create":
        return os.path.basename(f["path"]) not in moved
    return f["action"] == "edit" and f.get("lines") != "under 30"


def modules(brief: dict) -> set[str]:
    """The modules of the brief's own substantive files, not of the files its context cites: a source file is its
    path without the extension; a test file is the source file whose stem it names, else that stem."""
    moved = {os.path.basename(f["path"]) for f in brief["files"] if f["action"] == "delete"}
    paths = [f["path"] for f in brief["files"] if not no_load(f) and substantive(f, moved)]
    return set(module_names(paths).values())


def band(value: int, low: int, high: int) -> int:
    return bisect.bisect_right([low, high], value)


def brief_concerns(brief: dict) -> list[str]:
    """The CONCERNS the brief alone shows, in CONCERNS order, never untested: that needs the repository and who wrote
    the brief (pd.services.load.concerns); none for a brief with no load or no loaded file."""
    load = brief.get("load")
    files = [f for f in brief["files"] if not no_load(f)]
    if load is None or not files:
        return []
    semantics = set(load["semantics"])
    targets = Counter(b["target"] for b in brief.get("behaviour", []) if b.get("target"))
    held = {"retires": bool(load["retires"]) or any(f["action"] == "delete" for f in files),
            "ordering": bool(ORDERING & semantics), "security": bool((SECURITY | {"trust_boundary"}) & semantics),
            "behaviours": any(n >= SHARED_TARGET for n in targets.values())}
    return [c for c in CONCERNS if held.get(c)]


def needs(dims: dict, prompt_tokens: int | None = None) -> dict:
    context = band(dims["context_lines"], 1000, 3000)
    large = prompt_tokens is not None and prompt_tokens >= PROMPT_TOKENS
    return {"comprehension": max(band(dims["span"], 4, 10), int(dims["modules"] >= 3)),
            "context": max(context, 1) if large else context, "thinking": dims["thinking"]}


def needs_arg(needs: dict) -> str:
    """The Needs trailer text, such as comprehension:1,context:0,thinking:0."""
    return ",".join(f"{k}:{needs[k]}" for k in NEEDS)
