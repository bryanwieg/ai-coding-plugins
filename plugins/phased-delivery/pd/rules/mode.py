import re
import symtable
from itertools import chain

from pd.rules.load import MIDPOINTS, band
from pd.rules.plan import brief_items, stage_lines
from pd.rules.stage_shape import is_scaffold

# a removal is reference fixes that fail loudly when one is missed, so it weighs as internal and has no reach
WEIGHT = {"new": 0.5, "internal": 1, "removal": 1, "interface": 2, "architecture": 3, "data": 3}
SIZE = {"under 30": 1, "30-150": 2, "over 150": 5}
UNSURE = "unsure"  # sketch only: a line count the request does not show
NOT_FILES = {"user", "disk"}  # used_by words for users that are no file, so they add no file to a part's reach
REACHES = {"interface", "architecture", "data"}
DIRECT_MAX, QUICK_MAX = 4, 15
QUICK_PHASES, QUICK_STAGES = 1, 5  # a quick plan's work phases and stages per phase; more is full
QUICK_DECISIONS = 8
MODES = ["direct", "quick", "full"]
MAX_TERMS, MAX_FILES_PER_TERM = 5, 10
GO_DEFINES = r"^(?:func\s+(?:\([^)]*\)\s*)?|type\s+|var\s+){0}\b|^\s+{0}\s+(?:struct|interface|func)\b"


def reach(n: int) -> float:
    if n == 0:
        return 1
    if n <= 3:
        return 1.5
    return 2 if n <= 9 else 3


def _part_reach(p):
    return reach(p["reach_files"]) if p["kind"] in REACHES else 1


def _weight(p):
    """The kind's weight; 0 for a part that edits documentation files only, which describe names and use none."""
    return 0 if p.get("docs_only") else WEIGHT[p["kind"]]


def _rewrites_data(p):
    return p["kind"] == "data" and bool(p.get("existing_data"))


def score(parts: list[dict], open_questions: list, unresolved: list) -> tuple[str, float, list[dict], list[str]]:
    """The mode, the total, one row per part and the reasons a floor raised the mode."""
    rows = [{"title": p["title"], "weight": _weight(p), "size": SIZE[p["lines"]], "reach": _part_reach(p)}
            for p in parts]
    scored = [{**r, "score": r["weight"] * r["size"] * r["reach"]} for r in rows]
    reasons = [f"{p['title']}: changes data already written -> full" for p in parts if _rewrites_data(p)]
    floor = 2 if reasons else 0
    if unresolved and floor < 1:
        floor = 1
        reasons.append(f"{len(unresolved)} unresolved -> at least quick")
    total = sum(r["score"] for r in scored) + len(open_questions)
    return MODES[max(MODES.index(mode_of(total)), floor)], total, scored, reasons


def mode_of(total: float) -> str:
    if total <= DIRECT_MAX:
        return MODES[0]
    return MODES[1] if total <= QUICK_MAX else MODES[2]


def _span(p):
    w = _weight(p)
    s_lo, s_hi = (1, 5) if p["lines"] == UNSURE else (SIZE[p["lines"]],) * 2
    r_hi = _part_reach(p)
    r_lo = r_hi if p["files"] else 1  # without its paths, its own files may be among the users found
    return {"title": p["title"], "low": w * s_lo * r_lo, "high": w * s_hi * r_hi,
            "reach_files": p["reach"][:MAX_FILES_PER_TERM]}


def bounds(form: dict, parts: list[dict]) -> dict:
    """The lowest and highest total a sketch allows; a mode of None means locate and read before deciding."""
    rows = [_span(p) for p in parts]
    lo = len(form["open_questions"]) + sum(r["low"] for r in rows)
    hi = len(form["open_questions"]) + sum(r["high"] for r in rows)
    mode = mode_of(lo) if mode_of(lo) == mode_of(hi) else None
    reasons = []
    if any(_rewrites_data(p) for p in parts):
        mode = "full"
        reasons.append("changes data already written -> full")
    elif form["unresolved"] and mode != "full":
        mode = None
        reasons.append("unresolved parts: locate and read before deciding")
    if mode is None and not reasons:
        reasons.append(f"{mode_of(lo)} to {mode_of(hi)}: locate and read before deciding")
    return {"mode": mode, "low": lo, "high": hi, "parts": rows, "reasons": reasons}


def _holds(texts, contract):
    # code writes a member without its class: Models.call is defined as call
    member = contract["kind"] in ("function", "class")
    name = contract["name"].rsplit(".", 1)[-1] if member else contract["name"]
    word = re.compile(rf"(?<!\w){re.escape(name)}(?!\w)")
    for path, text in texts.items():
        if not word.search(text):
            continue
        if member and path.endswith(".go"):
            if re.search(GO_DEFINES.format(re.escape(name)), text, re.MULTILINE):
                return True
            continue
        if not member or not path.endswith(".py"):
            return True
        try:
            table = symtable.symtable(text, path, "exec")
        except (SyntaxError, ValueError):
            return True
        if _binds(table, name):
            return True
    return False


def _binds(table, name):
    """Whether the module or a class in it defines or assigns name; a function's own names and imports do not count."""
    if name in table.get_identifiers() and table.lookup(name).is_assigned():
        return True
    return any(_binds(t, name) for t in table.get_children() if t.get_type() == "class")


def _stage_part(sid, b, texts):
    # as in the estimate, deleted lines do not count and what names a deleted file is fixed with it: a deleted file
    # adds no size and no changed name, and a stage of deletions alone is a removal
    kept = [f for f in b["files"] if f["action"] != "delete"]
    paths = {f["path"] for f in kept}
    # a name the edited files do not hold yet is new: nothing uses it, and the edits that will are the plan's own
    edited = {p: texts.get(p, "") for p in paths}
    changed = [c for c in b["provides"] if c["used_by"] and _holds(edited, c)]
    listed = set().union(*(c["used_by"] for c in changed))
    if changed:
        kind = "interface"
    elif not kept:
        kind = "removal"
    elif all(f["action"] == "create" for f in kept):
        kind = "new"
    else:
        kind = "internal"
    return {"title": f"{sid} {b['title']}", "kind": kind, "files": b["files"],
            "lines": stage_lines({**b, "files": kept}), "changes": [c["name"] for c in changed],
            "listed": listed - paths - NOT_FILES}


def plan_parts(phases: list[dict], texts: dict[str, str]) -> list[dict]:
    """texts holds the repository's files by path as they are before the build."""
    return list(chain.from_iterable(_phase_parts(stages, texts) for stages in phases))


def _phase_parts(stages, texts):
    scaffold = {sid: s for sid, s in stages.items() if is_scaffold(s["brief"].get("kind"))}
    shared = {f["path"]: dict(f) for _, f in brief_items(scaffold, "files") if f["action"] != "delete"}
    parts, folded = {}, {}
    for sid, stage in stages.items():
        b = stage["brief"]
        if sid in scaffold:
            continue
        part = _stage_part(sid, b, texts)
        if "internals" in b.get("kind", "").split("+") and part["kind"] == "internal":
            edits = [f for f in b["files"] if f["path"] in shared and f["action"] == "edit"]
            for f in edits:
                folded[f["path"]] = folded.get(f["path"], 0) + MIDPOINTS[f["lines"]]
            other = [f for f in b["files"] if f not in edits]
            if not other:
                continue
            part = _stage_part(sid, {**b, "files": other}, texts)
        parts[sid] = part
    for path, lines in folded.items():  # the internals stages' edits add up; the scaffold's are among them
        summed = list(MIDPOINTS)[band(lines, 30, 151)]
        shared[path]["lines"] = max(shared[path]["lines"], summed, key=SIZE.get)
    for sid, stage in scaffold.items():
        b = stage["brief"]
        files = [shared.get(f["path"], f) for f in b["files"]]
        parts[sid] = _stage_part(sid, {**b, "files": files}, texts)
    return [parts[sid] for sid in stages if sid in parts]
