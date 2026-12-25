import itertools

from pd.data.plan import is_test
from pd.services.sources import imported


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
    paths = {f["path"] for f in ph.get("files", []) if not is_test(f["path"])}
    return [{"evidence": f"{t} imports {', '.join(sorted(paths & got))}", "rule": "imports", "file": t,
             "phase": ph["phase"]} for t, got in imports.items() if paths & got]
