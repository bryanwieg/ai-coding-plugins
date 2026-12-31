import itertools

from pd.data.plan import is_test
from pd.rules.items import item_problems
from pd.services.sources import imported


def plan_readers(top: str, tracked: list[str], plan: dict) -> list[dict]:
    """A reader item per (phase, test file): plan's stored `readers` that still apply, then the new ones, numbered
    after every stored id."""
    stored = plan.get("readers", [])
    tests = [t for t in tracked if is_test(t) and t.endswith((".py", ".go"))]
    imports = {t: set(imported(top, t)) for t in sorted(tests)}
    hits = itertools.chain.from_iterable(_phase_hits(ph, imports) for ph in plan["phases"])
    found = {(h["phase"], h["file"]): h for h in hits}
    kept = [{**r, **found.pop((r["phase"], r["file"]))} for r in stored if (r["phase"], r["file"]) in found]
    last = max((int(r["id"][1:]) for r in stored), default=0)
    return kept + [{"id": f"r{n}", "kind": "reader", **h} for n, h in enumerate(found.values(), last + 1)]


def standing_answers(held: dict, readers: list[dict], given: list[dict]) -> list[dict]:
    """given, less answers to held's readers that no longer apply, and held's valid answers to the unchanged ones."""
    stored, answers = held.get("readers", []), held.get("reader_answers", [])
    gone = {r["id"] for r in stored} - {r["id"] for r in readers}
    fresh = {a["id"] for a in given}
    same = [r for r in readers if r in stored and r["id"] not in fresh]
    kept = itertools.chain.from_iterable(_valid(r, answers) for r in same)
    return [*kept, *(a for a in given if a["id"] not in gone)]


def _valid(reader, answers):
    """An answer that failed the gate is asked for again."""
    own = [a for a in answers if a["id"] == reader["id"]]
    return [] if item_problems("", "", [reader], own, {"files": None, "checks": []}) else own


def _phase_hits(ph, imports):
    paths = {f["path"] for f in ph.get("files", []) if not is_test(f["path"])}
    return [{"evidence": f"{t} imports {', '.join(sorted(paths & got))}", "rule": "imports", "file": t,
             "phase": ph["phase"]} for t, got in imports.items() if paths & got]
