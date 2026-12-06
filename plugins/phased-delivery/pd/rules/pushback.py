"""Scripted pushback on a stage's routing: the load facts behind each need, the routing candidates that hold, and the
errors of a layered plan (format 3) that leaves one of them unanswered."""

import itertools

from pd.rules.load import NEEDS, SECURITY, coding_items, needs, span_items
from pd.rules.plan import stage_status
from pd.rules.stage_checks import problem
from pd.rules.tiers import build_tier

DIMENSION = {"coding": "reasoning", "comprehension": "span", "thinking": "thinking"}  # the dimension a fact adds 1 to
# the facts that share one thinking flag: retires or a deleted file, secrets or permissions
FLAG = {"retires": "retires", "deletes": "retires", "secrets": "security", "permissions": "security"}


def _fact(key: str, declared: bool, text: str | None = None) -> dict:
    return {"key": key, "text": text or key, "declared": declared}


def _coding(brief, _dims):
    if brief.get("load") is None:
        return [_fact("model_basis", False)]
    return [_fact(k, True) for k in coding_items(brief)]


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
    deletes = any(f["action"] == "delete" for f in brief["files"])
    behaviours = {(b.get("target"), b.get("given"), b.get("when")) for b in brief.get("behaviour", [])}
    held = [("retires", bool(load["retires"]), True), ("deletes", deletes, False),
            *[(k, k in load["semantics"], True) for k in sorted(SECURITY)],
            ("no checks", brief.get("checks") == [], False), ("5+ behaviours", len(behaviours) >= 5, False)]
    flags = sum([bool(load["retires"]) or deletes, bool(SECURITY & set(load["semantics"])), brief.get("checks") == [],
                 len(behaviours) >= 5])
    # git alone tells an untested edited file, so it is the thinking left over from the brief's own flags
    untested = [("untested files", dims["thinking"] > flags, False)]
    return [_fact(k, declared) for k, holds, declared in held + untested if holds]


FACTS = {"coding": _coding, "comprehension": _comprehension, "context": _context, "thinking": _thinking}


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


def _alone(f, facts):
    # a fact sharing its thinking flag with another leaves the flag, and so thinking, standing when dropped
    flag = FLAG.get(f["key"])
    return flag is None or not any(g["key"] != f["key"] and FLAG.get(g["key"]) == flag for g in facts)


def _one_fact(rows, facts, dims):
    dropped = [(f["key"], {**dims, DIMENSION[f["need"]]: dims[DIMENSION[f["need"]]] - 1})
               for f in facts if f["declared"] and _alone(f, facts)]
    tier = build_tier(rows, needs(dims))
    return [key for key, less in dropped if build_tier(rows, needs(less)) < tier]


def routed(rows: list[dict], brief: dict, dims: dict, tier: int) -> dict:
    """{facts, held}: the load facts and the routing candidates of a stage routed to tier, none at tier 0."""
    if tier == 0:
        return {"facts": [], "held": []}
    facts = load_facts(brief, dims)
    return {"facts": facts, "held": candidates(brief, dims, _one_fact(rows, facts, dims))}


def _needs_line(sid, need, s):
    texts = [f["text"] for f in s["facts"] if f["need"] == need]
    head = f"span {s['dims']['span']} = " if need == "comprehension" else ""
    return f"{sid}: {need} {needs(s['dims'])[need]} from {head}{' + '.join(texts)}"


def needs_lines(sid: str, s: dict) -> list[dict]:
    """One info line per need of the stage's facts, naming the facts behind it."""
    held = {f["need"] for f in s["facts"]}
    msgs = [_needs_line(sid, k, s) for k in NEEDS if k in held]
    return [{"file": s["file"], "where": sid, "kind": "needs", "level": "info", "msg": m} for m in msgs]


def _kept(b, key):
    return any(x["fact"] == key for x in b.get("kept", []))


def _answered(b, candidate):
    return any(x["candidate"] == candidate and (x["answer"] != "keep" or x.get("reason", "").strip())
               for x in b.get("answers", []))


def answer_problems(sid: str, s: dict) -> list[dict]:
    """The fact-unanswered errors of the tiered stage s's declared facts without a kept reason and the
    candidate-unanswered errors of its held candidates without an answer, or answered keep without a reason."""
    b = s["brief"]
    bare = [f["key"] for f in s["facts"] if f["declared"] and not _kept(b, f["key"])]
    open_ = [c for c in s["held"] if not _answered(b, c)]
    return ([problem(s["file"], sid, "fact-unanswered", f"stage {sid}: load fact {k} has no kept reason; keep it "
                                                        "with a reason or drop it from load") for k in bare]
            + [problem(s["file"], sid, "candidate-unanswered", f"stage {sid}: routing candidate {c} has no answer, or "
                                                               "keep without a reason") for c in open_])


def _answerable(s, layered, scope):
    # answer errors skip done stages and those outside --phase, as plan-check's other per-stage checks do
    return layered and stage_status(s) != "done" and scope in (None, s["phase"])


def pushback_problems(stages: dict, layered: bool, scope: str | None) -> list[dict]:
    """The needs lines of the routed stages, and in a layered plan the answer errors of those not done in scope."""
    rows = [needs_lines(sid, s) + (answer_problems(sid, s) if _answerable(s, layered, scope) else [])
            for sid, s in stages.items() if "tier" in s]
    return list(itertools.chain.from_iterable(rows))


def _mix_entry(rows):
    return {"stages": len(rows), "cost": sum(r["cost"] for r in rows)}


def tier_mix(stages: dict) -> dict:
    """{tier: {stages, cost}}: the routed stages and their estimated build cost per tier."""
    rows = [s["tier"] for s in stages.values() if "tier" in s]
    ordered = sorted(rows, key=lambda r: r["tier"])
    return {t: _mix_entry(list(g)) for t, g in itertools.groupby(ordered, key=lambda r: r["tier"])}
