"""Scripted pushback on a stage's routing: the load facts behind each need, the routing candidates that hold, and the
problems of a layered plan's (format 3) outline that leaves a candidate unanswered."""

import itertools

from pd.data.plan import is_outline
from pd.rules.load import NEEDS, brief_concerns, coding_items, needs, no_load, span_items
from pd.rules.plan import stage_status
from pd.rules.stage_checks import problem
from pd.rules.tiers import build_tier

DIMENSION = {"comprehension": "span", "thinking": "thinking"}  # the dimension a fact adds 1 to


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
    # git alone tells an untested edited file, so it is the thinking left over from the brief's own concerns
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


def candidates(brief: dict, dims: dict, one_fact: list[str]) -> list[str]:
    """The candidate types that hold, of one-fact, band-edge, unconnected, no-pattern-crossing and internals-modules;
    one_fact names the facts whose drop alone lowers the stage's tier."""
    many = dims["modules"] >= 2
    links = len(brief["provides"]) + len(brief["uses"])
    no_pattern = brief.get("load") is not None and "no-pattern" in coding_items(brief)
    internals = "internals" in (brief.get("kind") or "").split("+")  # bare or joined, such as interfaces+internals
    held = [("one-fact", bool(one_fact)), ("band-edge", 3 <= dims["span"] <= 8),
            ("unconnected", many and links < dims["modules"]), ("no-pattern-crossing", no_pattern),
            ("internals-modules", many and internals)]
    return [name for name, holds in held if holds]


def _one_fact(rows, facts, dims):
    dropped = [(f["key"], {**dims, DIMENSION[f["need"]]: dims[DIMENSION[f["need"]]] - 1})
               for f in facts if f["declared"]]
    tier = build_tier(rows, needs(dims))
    return [key for key, less in dropped if build_tier(rows, needs(less)) < tier]


def _droppable(f, brief):
    # a deleted loaded file keeps the retires concern standing when load.retires is dropped
    return f["key"] != "retires" or not any(x["action"] == "delete" for x in brief["files"] if not no_load(x))


def routed(rows: list[dict], brief: dict, dims: dict, tier: int) -> dict:
    """{facts, held}: the load facts and the routing candidates of a stage routed to tier, none at tier 0."""
    if tier == 0:
        return {"facts": [], "held": []}
    facts = load_facts(brief, dims)
    one_fact = _one_fact(rows, [f for f in facts if _droppable(f, brief)], dims)
    return {"facts": facts, "held": candidates(brief, dims, one_fact)}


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
    return any(x["candidate"] == candidate and (x["answer"] != "keep" or x.get("reason", "").strip())
               for x in b.get("answers", []))


def answer_problems(sid: str, s: dict, gate: bool = False) -> list[dict]:
    """The candidate-unanswered problems of the tiered outline stage s's held candidates without an answer, or answered
    keep without a reason: errors at the outline gate, else warnings; a full brief answers its facts and candidates as
    items."""
    open_ = [c for c in s["held"] if not _answered(s["brief"], c)] if is_outline(s["brief"]) else []
    found = [problem(s["file"], sid, "candidate-unanswered", f"stage {sid}: routing candidate {c} has no answer, or "
                                                             "keep without a reason") for c in open_]
    # outlines written by an older plugin pass the phase start's check, so only the outline gate fails on them (D9)
    return [{**x, "level": "error" if gate else "warning"} for x in found]


def _answerable(s, layered, scope):
    # answer problems skip done stages and those outside --phase, as plan-check's other per-stage checks do
    return layered and stage_status(s) != "done" and scope in (None, s["phase"])


def pushback_problems(stages: dict, layered: bool, scope: str | None, gate: bool) -> list[dict]:
    """The needs lines of the routed stages, and in a layered plan the answer problems of those not done in scope, at
    the outline gate's level when gate."""
    rows = [needs_lines(sid, s) + (answer_problems(sid, s, gate) if _answerable(s, layered, scope) else [])
            for sid, s in stages.items() if "tier" in s]
    return list(itertools.chain.from_iterable(rows))


def _mix_entry(rows):
    return {"stages": len(rows), "cost": sum(r["cost"] for r in rows)}


def tier_mix(stages: dict) -> dict:
    """{tier: {stages, cost}}: the routed stages and their estimated build cost per tier."""
    rows = [s["tier"] for s in stages.values() if "tier" in s]
    ordered = sorted(rows, key=lambda r: r["tier"])
    return {t: _mix_entry(list(g)) for t, g in itertools.groupby(ordered, key=lambda r: r["tier"])}
