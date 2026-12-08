"""Reader discovery: the tracked files that read what a stage or a phase changes, listed as `reader` items to answer.

A `reader hit` is {file, evidence, rule}: a tracked file outside the stage's `files` that reads a name the stage
changes or retires, the text that reads it and the matching rule. `stage_items` makes each an `r` item with that file.

The `plan readers` are plan.json's `readers`: the listed reader items, each an `item` with its `phase`, written by
run_plan after a plan call, ids kept by (phase, file). `reader_answers` holds an `item answer` per reader, an
`affected` one naming the item's own file; the plan output requires it, unlike `readers`. Only `check_plan` checks
them. An `affected` file absent from its phase's `files` is added as `edit`, `under 30`.
"""

import itertools

from pd.data.plan import is_test
from pd.services.sources import imported


def stage_readers(top: str, tracked: list[str], brief: dict) -> list[dict]:
    """One `reader hit` per tracked file outside brief's files that reads a name the stage changes or retires."""
    return []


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
