"""Scripted pushback on a stage's routing: the load facts behind each need, the routing candidates that hold, and the
problems of a layered plan's (format 3) outline that leaves a candidate unanswered."""

import collections
import itertools

from pd.data.plan import is_outline
from pd.rules.load import NEEDS, brief_concerns, needs, span_items
from pd.rules.plan import stage_status
from pd.rules.stage_checks import problem

KEEP_REASONS = ("one contract", "atomic change", "security boundary")  # the only reasons a top-step keep takes
KEEP_NAMES = f"{', '.join(map(repr, KEEP_REASONS[:-1]))} or {KEEP_REASONS[-1]!r}"


def _fact(key: str, declared: bool, text: str | None = None) -> dict:
    return {"key": key, "text": text or key, "declared": declared}


def _comprehension(brief, dims):
    provided = {p["name"] for p in brief["provides"]}
    counts = [(dims["modules"], "modules"), (len(provided), "provides"), (len(set(brief["uses"]) - provided), "uses")]
    counted = [_fact(name, False, f"{n} {name}") for n, name in counts if n]
    return counted + [_fact(k, True) for k in span_items(brief)]


def _context(_brief, dims):
    return [_fact("context lines", False, f"{dims['context_lines']} context lines")]


def _thinking(brief, dims):
    load = brief.get("load")
    if load is None:
        return [_fact("model_basis", False)]
    held = brief_concerns(brief)
    # untested needs git and who wrote the brief (empty checks or an untested edited file), so it is the thinking
    # left over from the brief's own concerns
    untested = ["untested"] if dims["thinking"] > len(held) else []
    # the brief's load declares retires (unless a deleted file alone raises it), ordering and security
    declared = {"ordering", "security"} | ({"retires"} if load["retires"] else set())
    return [_fact(c, c in declared) for c in held + untested]


FACTS = {"comprehension": _comprehension, "context": _context, "thinking": _thinking}


def _of_need(need, brief, dims):
    return [{"need": need, **f} for f in FACTS[need](brief, dims)]


def load_facts(brief: dict, dims: dict) -> list[dict]:
    """Each fact behind a need above 0: {need, key, text, declared}, declared when the brief's load states it."""
    level = needs(dims)
    return list(itertools.chain.from_iterable(_of_need(k, brief, dims) for k in NEEDS if level[k]))


def candidates(dims: dict) -> list[str]:
    """The candidate types that hold: top-step when comprehension or context needs 2, the top standard model step."""
    level = needs(dims)
    return ["top-step"] if 2 in (level["comprehension"], level["context"]) else []


def held_evidence(name: str, step: int) -> str:
    """The evidence of a held candidate's c item, the same for a brief and the outline items step."""
    return f"routing candidate {name} holds at model step {step}: split the stage, or keep it with reason {KEEP_NAMES}"


def routed(brief: dict, dims: dict, step: int) -> dict:
    """{facts, held}: the load facts and the routing candidates of a stage routed to the model step, none at step 0."""
    if step == 0:
        return {"facts": [], "held": []}
    return {"facts": load_facts(brief, dims), "held": candidates(dims)}


def _needs_line(sid, need, s):
    texts = [f["text"] for f in s["facts"] if f["need"] == need]
    head = f"span {s['dims']['span']} = " if need == "comprehension" else ""
    return f"{sid}: {need} {needs(s['dims'])[need]} from {head}{' + '.join(texts)}"


def needs_lines(sid: str, s: dict) -> list[dict]:
    """One info line per need of the stage's facts, naming the facts behind it."""
    held = {f["need"] for f in s["facts"]}
    msgs = [_needs_line(sid, k, s) for k in NEEDS if k in held]
    return [{"file": s["file"], "where": sid, "kind": "needs", "level": "info", "msg": m} for m in msgs]


def _answered(b, candidate):
    return any(x["candidate"] == candidate and (x["answer"] == "split" or x.get("reason") in KEEP_REASONS)
               for x in b.get("answers", []) if x["answer"] in ("split", "keep"))


def answer_problems(sid: str, s: dict, gate: bool = False) -> list[dict]:
    """The candidate-unanswered problems of the tiered outline stage s's held candidates answered neither split nor
    keep with a reason in KEEP_REASONS: errors at the outline gate, else warnings; a full brief answers its facts and
    candidates as items."""
    open_ = [c for c in s["held"] if not _answered(s["brief"], c)] if is_outline(s["brief"]) else []
    found = [problem(s["file"], sid, "candidate-unanswered", f"stage {sid}: routing candidate {c} has no answer split, "
                                                             f"or keep with reason {KEEP_NAMES}") for c in open_]
    # outlines written by an older plugin pass the phase start's check, so only the outline gate fails on them (D9)
    return [{**x, "level": "error" if gate else "warning"} for x in found]


def _answerable(s, layered, scope):
    # answer problems skip done stages and those outside --phase, as plan-check's other per-stage checks do
    return layered and stage_status(s) != "done" and scope in (None, s["phase"])


def pushback_problems(stages: dict, layered: bool, scope: str | None, gate: bool) -> list[dict]:
    """The needs lines of the routed stages, and in a layered plan the answer problems of those not done in scope, at
    the outline gate's level when gate."""
    rows = [needs_lines(sid, s) + (answer_problems(sid, s, gate) if _answerable(s, layered, scope) else [])
            for sid, s in stages.items() if "step" in s]
    return list(itertools.chain.from_iterable(rows))


def _mix_entry(rows):
    return {"stages": len(rows), "cost": sum(r["cost"] for r in rows)}


def pick_name(row: dict) -> str:
    """A row's pick, named `model effort`."""
    return f"{row['model']} {row['effort']}"


def pick_mix(stages: dict) -> dict:
    """Counts and estimated build costs per tool and pick, cheapest pick first within each tool."""
    by_tool = collections.defaultdict(list)
    for s in stages.values():
        for tool, pick in s.get("picks", {}).items():
            by_tool[tool].append(pick)
    return {tool: _tool_mix(rows) for tool, rows in by_tool.items()}


def _tool_mix(rows):
    ordered = sorted(rows, key=lambda r: (r["cost"], pick_name(r)))
    return {p: _mix_entry(list(g)) for p, g in itertools.groupby(ordered, key=pick_name)}
