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
WHERE = re.compile(r"(?:\./)?([\w./-]+):(\d+)(?:-(\d+))?")
SUBTLE = {"concurrency", "ordering", "format", "trust_boundary"}
SECURITY = {"secrets", "permissions"}
NEEDS = ("coding", "comprehension", "context", "thinking")
PROMPT_TOKENS = 35000  # a prompt estimate this large needs context handling of at least 1; 224 build tries showed
# no drop in acceptance up to 25000 (about 17000 of setup comes on top of the estimate)


def module_of(path: str) -> str:
    """The module a file is or tests: test_x.py, x_test.go and x.py are all x."""
    stem = os.path.basename(path).split(".", 1)[0].replace("-", "_")
    return re.sub(r"^test_|_test$", "", stem)


def cited(where: str) -> tuple[str, int] | None:
    """(path, line count) of a citation such as a/b.py:10-20; None when it names no lines."""
    m = WHERE.match(where.strip().strip("`"))
    return (m[1], int(m[3] or m[2]) - int(m[2]) + 1) if m else None


def check_covers(checks: list[str], path: str) -> bool:
    """A check covers a path when it names the path or a test file of the path's module."""
    named = {module_of(w) for w in " ".join(checks).split() if is_test(w.split("::")[0])}
    return any(path in c for c in checks) or module_of(path) in named


def reasoning(brief: dict) -> int:
    load = brief.get("load")
    if load is None:
        return sum(brief["model_basis"][k] == 2 for k in "PJS")
    targets = Counter(b.get("target") for b in brief["behaviour"])
    outside = [r["where"].strip().strip("`").split(":", 1)[0] for r in load["relies_on"]]
    return sum([load["pattern"] is None, bool(load["choices"]),
                any(n >= 3 for t, n in targets.items() if t is not None),
                any(not check_covers(brief["checks"], p) for p in outside),
                bool(SUBTLE & set(load["semantics"])), load["after_run"]])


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
    paths = [f["path"] for f in brief["files"] if not f["path"].endswith(DOCS) and substantive(f, moved)]
    sources = {module_of(p): os.path.splitext(p)[0] for p in paths if not is_test(p)}
    return {sources.get(module_of(p), module_of(p)) if is_test(p) else os.path.splitext(p)[0] for p in paths}


def band(value: int, low: int, high: int) -> int:
    return bisect.bisect_right([low, high], value)


def needs(dims: dict, prompt_tokens: int | None = None) -> dict:
    context = band(dims["context_lines"], 1000, 3000)
    large = prompt_tokens is not None and prompt_tokens >= PROMPT_TOKENS
    return {"coding": min(dims["reasoning"], 2),
            "comprehension": 2 if dims["modules"] >= 4 else band(dims["span"], 4, 7),
            "context": max(context, 1) if large else context, "thinking": dims["thinking"]}


def needs_arg(needs: dict) -> str:
    """The Needs trailer text, such as coding:2,comprehension:1,context:0,thinking:0."""
    return ",".join(f"{k}:{needs[k]}" for k in NEEDS)
