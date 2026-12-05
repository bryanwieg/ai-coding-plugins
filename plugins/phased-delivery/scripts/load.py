"""A stage's load: its five dimensions from the brief's load facts and the repository, and the needs they set.

An old-form brief (seven model_basis scores, no `load`) is converted when read: reasoning is the number
of P, J and S at 2 and thinking is K; span, context and change size are computed as for a new brief.
"""

import bisect
import os
import re
import subprocess
from collections import Counter

MIDPOINTS = {"under 30": 15, "30-150": 90, "over 150": 200}
TEST = re.compile(r"(^|/)tests?/|(^|/)test_[^/]*$|_test\.\w+$|\.test\.\w+$|(^|/)conftest\.py$")
DOCS = (".md", ".rst", ".txt")
WHERE = re.compile(r"(?:\./)?([\w./-]+):(\d+)(?:-(\d+))?")
SUBTLE = {"concurrency", "ordering", "format", "trust_boundary"}
SECURITY = {"secrets", "permissions"}
NEEDS = ("coding", "comprehension", "context", "thinking")
PROMPT_TOKENS = 35000  # a prompt estimate this large needs context handling of at least 1; 224 build tries showed
# no drop in acceptance up to 25000 (about 17000 of setup comes on top of the estimate)


def is_test(path):
    return TEST.search(path) is not None


def module_of(path):
    """The module a file is or tests: test_x.py, x_test.go and x.py are all x."""
    stem = os.path.basename(path).split(".", 1)[0].replace("-", "_")
    return re.sub(r"^test_|_test$", "", stem)


def cited(where):
    """(path, line count) of a citation such as a/b.py:10-20; None when it names no lines."""
    m = WHERE.match(where.strip().strip("`"))
    return (m[1], int(m[3] or m[2]) - int(m[2]) + 1) if m else None


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else ""


def check_covers(checks, path):
    """A check covers a path when it names the path or a test file of the path's module."""
    named = {module_of(w) for w in " ".join(checks).split() if is_test(w.split("::")[0])}
    return any(path in c for c in checks) or module_of(path) in named


def reasoning(brief):
    load = brief.get("load")
    if load is None:
        return sum(brief["model_basis"][k] == 2 for k in "PJS")
    targets = Counter(b.get("target") for b in brief["behaviour"])
    outside = [r["where"].strip().strip("`").split(":", 1)[0] for r in load["relies_on"]]
    return sum([load["pattern"] is None, bool(load["choices"]),
                any(n >= 3 for t, n in targets.items() if t is not None),
                any(not check_covers(brief["checks"], p) for p in outside),
                bool(SUBTLE & set(load["semantics"])), load["after_run"]])


def substantive(f, moved):
    """A file the stage works in, not just touches: created, or edited by 30 lines or more (an old brief's edit
    without lines included). A deletion, an edit under 30 lines (a rename, a changed call, an import) or a move (a
    file created under the name of one the brief deletes) asks little comprehension, however many files it spans."""
    if f["action"] == "create":
        return os.path.basename(f["path"]) not in moved
    return f["action"] == "edit" and f.get("lines") != "under 30"


def modules(brief):
    """The modules of the brief's own substantive files, not of the files its context cites: a source file is its
    path without the extension; a test file is the source file whose stem it names, else that stem."""
    moved = {os.path.basename(f["path"]) for f in brief["files"] if f["action"] == "delete"}
    paths = [f["path"] for f in brief["files"] if not f["path"].endswith(DOCS) and substantive(f, moved)]
    sources = {module_of(p): os.path.splitext(p)[0] for p in paths if not is_test(p)}
    return {sources.get(module_of(p), module_of(p)) if is_test(p) else os.path.splitext(p)[0] for p in paths}


def untested(repo, base, path):
    """No test file in the repository at BASE is the module's test or names the file."""
    tests = [p for p in git(repo, "ls-tree", "-r", "--name-only", base).splitlines() if is_test(p)]
    naming = [line.split(":", 1)[1] for line in
              git(repo, "grep", "-l", "-F", "-e", os.path.basename(path), base, "--").splitlines()]
    return not any(is_test(p) for p in naming) and \
        all(module_of(p) != module_of(path) for p in tests)


def thinking(brief, repo, base):
    load = brief.get("load")
    if load is None:
        return brief["model_basis"]["K"]
    files = brief["files"]
    edited = [f["path"] for f in files
              if f["action"] == "edit" and not is_test(f["path"]) and not f["path"].endswith(DOCS)]
    return sum([any(untested(repo, base, p) for p in edited),
                any(f["action"] == "delete" for f in files) or bool(load["retires"]),
                bool(SECURITY & set(load["semantics"])), not brief["checks"],
                len(brief["behaviour"]) >= 5])


def context_lines(brief, repo, base):
    own = {f["path"] for f in brief["files"]}
    held = sum(len(git(repo, "show", f"{base}:{f['path']}").splitlines())
               for f in brief["files"] if f["action"] == "edit")  # a deleted file need not be held
    citations = brief["context"]["code_read"] + brief.get("load", {}).get("relies_on", [])
    ranges = {(c["where"], cited(c["where"])) for c in citations if cited(c["where"])}
    return held + sum(n for _, (path, n) in ranges if path not in own)


def dimensions(brief, repo, base):
    mods = modules(brief)
    contracts = {p["name"] for p in brief["provides"]} | set(brief["uses"])
    return {"reasoning": reasoning(brief), "span": len(mods) + len(contracts), "modules": len(mods),
            "context_lines": context_lines(brief, repo, base), "thinking": thinking(brief, repo, base),
            "change_lines": sum(MIDPOINTS[f["lines"]] for f in brief["files"])}


def band(value, low, high):
    return bisect.bisect_right([low, high], value)


def needs(dims, prompt_tokens=None):
    context = band(dims["context_lines"], 1000, 3000)
    large = prompt_tokens is not None and prompt_tokens >= PROMPT_TOKENS
    return {"coding": min(dims["reasoning"], 2),
            "comprehension": 2 if dims["modules"] >= 4 else band(dims["span"], 4, 7),
            "context": max(context, 1) if large else context, "thinking": dims["thinking"]}


def needs_arg(needs):
    return ",".join(f"{k}:{needs[k]}" for k in NEEDS)
