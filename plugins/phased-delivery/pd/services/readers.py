"""Reader discovery: the tracked files that read what a stage or a phase changes, listed as `reader` items to answer.

A `reader hit` is {file, evidence, rule}: a tracked file outside the stage's `files` that reads a name the stage
changes or retires, the text that reads it and the matching rule. `stage_items` makes each an `r` item with that file.

The `plan readers` are plan.json's `readers`: the listed reader items, each an `item` with its `phase`, written by
run_plan after a plan call, ids kept by (phase, file). `reader_answers` holds an `item answer` per reader, an
`affected` one naming the item's own file; the plan output requires it, unlike `readers`. Only `check_plan` checks
them. An `affected` file absent from its phase's `files` is added as `edit`, `under 30`.
"""

import itertools
import os
import re

from pd.data.plan import is_test
from pd.services.sources import imported

CALLABLE = ("function", "class", "test-helper")
PARENT = re.compile(r"""["']([^"'\s]+)["']\s*:\s*$""")


def stage_readers(top: str, tracked: list[str], brief: dict) -> list[dict]:
    """One `reader hit` per tracked file outside brief's files that reads a name the stage changes or retires."""
    files = {f["path"] for f in brief["files"]}
    scope = {**_patterns(brief), "top": top, "stage": {p for p in files if not is_test(p)}}
    candidates = sorted(t for t in tracked if t not in files and os.path.isfile(os.path.join(top, t)))
    found = (_hit(t, scope) for t in candidates)
    return [h for h in found if h]


def _patterns(brief):
    """The stage's retired, changed and callable names as patterns: retires and deleted files' names, provides,
    provided functions and classes. `uses` names are left out: a stage that only uses a contract does not change it."""
    named = itertools.chain.from_iterable(map(_names, brief["load"]["retires"]))
    retired = list(named) + [os.path.basename(f["path"]) for f in brief["files"] if f["action"] == "delete"]
    changed = [c["name"] for c in brief["provides"]]
    called = [c["name"] for c in brief["provides"] if c["kind"] in CALLABLE]
    return {"retired": re.compile(_either(retired)), "quoted": re.compile(rf"([\"'])({_either(changed)})\1"),
            "changed": _word(changed), "called": _word(called)}


def _names(entry):
    # a prose entry names its retired things in backticks; matched whole it would hit nothing
    return re.findall(r"`([^`]+)`", entry) or [entry]


def _either(names):
    # an empty alternation would match everywhere
    return "|".join(map(re.escape, names)) or "(?!)"


def _word(names):
    return re.compile(rf"(?<!\w)(?:{_either(names)})(?!\w)")


def _hit(path, scope):
    """The file's `reader hit` under the first rule it matches, or None."""
    with open(os.path.join(scope["top"], path), errors="replace") as f:
        text = f.read()
    rule, evidence = next(((r, e) for r, e in _matches(path, text, scope) if e), ("", ""))
    return {"file": path, "evidence": evidence, "rule": rule} if rule else None


def _matches(path, text, scope):
    """(rule, evidence) of each rule in turn, lazily, so a file's imports are parsed only when no other rule hits."""
    yield "tests", _tests(path, text, scope)
    yield "keys", _keys(text, scope)
    yield "docs", _docs(path, text, scope)
    yield "callers", _callers(path, text, scope)


def _tests(path, text, scope):
    named = sorted(set(scope["retired"].findall(text))) if is_test(path) else []
    return f"names {', '.join(named)}" if named else ""


def _keys(text, scope):
    m = scope["quoted"].search(text)
    if not m:
        return ""
    parent = _parent(text, m.start())
    return f'key "{m.group(2)}" under "{parent}"' if parent else f'key "{m.group(2)}"'


def _parent(text, at):
    """The key of the innermost brace around at, or ""."""
    depth = 0
    for i in range(at - 1, -1, -1):
        depth += (text[i] == "}") - (text[i] == "{")
        if depth < 0:
            m = PARENT.search(text, 0, i)
            return m.group(1) if m else ""
    return ""


def _docs(path, text, scope):
    m = scope["changed"].search(text) if path.endswith(".md") else None
    return f"names {m.group(0)}" if m else ""


def _callers(path, text, scope):
    m = scope["called"].search(text)
    parsed = path.endswith((".py", ".go"))
    if not m or (parsed and not scope["stage"] & set(imported(scope["top"], path))):
        return ""
    return f"calls {m.group(0)}"


def plan_readers(top: str, tracked: list[str], plan: dict) -> list[dict]:
    """plan's stored `readers`, then a new reader item per (phase, test file) not stored, numbered after them."""
    stored = plan.get("readers", [])
    known = {(r["phase"], r["file"]) for r in stored}
    tests = [t for t in tracked if is_test(t) and t.endswith((".py", ".go"))]
    imports = {t: set(imported(top, t)) for t in sorted(tests)}
    hits = itertools.chain.from_iterable(_phase_hits(ph, imports) for ph in plan["phases"])
    new = [h for h in hits if (h["phase"], h["file"]) not in known]
    return stored + [{"id": f"r{len(stored) + n}", "kind": "reader", **h} for n, h in enumerate(new, 1)]


def _phase_hits(ph, imports):
    """{evidence, rule, file, phase} of each test file importing one of the phase's non-test files."""
    paths = {f["path"] for f in ph.get("files", []) if not is_test(f["path"])}
    return [{"evidence": f"{t} imports {', '.join(sorted(paths & got))}", "rule": "imports", "file": t,
             "phase": ph["phase"]} for t, got in imports.items() if paths & got]
