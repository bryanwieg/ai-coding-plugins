"""The tracked test files that name a file a stage edits or deletes."""

import os
import re

from pd.data.plan import is_test


def script_tests(b, ctx):
    """(kind, what, tests) for the tracked test files, named by none of the stage's files, checks and unrun_tests,
    naming a non-test file it deletes or edits by over 150 lines (an error: such tests likely break), or that it
    edits less."""
    code = [f for f in b["files"] if f["action"] in ("edit", "delete") and not is_test(f["path"])]
    big = {os.path.basename(f["path"]) for f in code if f["action"] == "delete" or f.get("lines") == "over 150"}
    small = {os.path.basename(f["path"]) for f in code if f["action"] == "edit"} - big
    removed = _naming(b, ctx, big)
    return [("script-tests-removed", "a file it deletes or rewrites", removed),
            ("script-tests", "an edited file", [t for t in _naming(b, ctx, small) if t not in removed])]


def _naming(b, ctx, names):
    """Tracked test files naming one of names, named by none of the brief's files, checks and unrun_tests."""
    if not names:
        return []
    named = {f["path"] for f in b["files"]} | {x["test"] for x in b.get("unrun_tests", [])}
    checks = "\0".join(b["checks"])
    top = ctx["git"].top
    candidates = [t for t in ctx["tracked"] if is_test(t) and t not in named and t not in checks
                  and os.path.isfile(os.path.join(top, t))]
    pattern = re.compile("|".join(map(re.escape, names)))
    return sorted(t for t in candidates if pattern.search(_text(os.path.join(top, t))))


def _text(path):
    with open(path, errors="replace") as f:
        return f.read()
