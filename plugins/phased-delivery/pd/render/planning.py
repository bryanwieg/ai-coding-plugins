"""The planning report: each planning call of planning.json and the plan's halts, for run-plan's report."""

from collections import Counter
import json
import os

from pd.data.plan import stage_names

EMPTY = {"runs": [], "halt": None, "halts": [], "planned_tiers": {}}


def planning_report(plan_dir: str) -> list[str]:
    """The planning report's lines for the plan folder plan_dir's planning.json."""
    planning = _read(os.path.join(plan_dir, "planning.json")) or EMPTY
    plan = _read(os.path.join(plan_dir, "plan.json"))
    briefs = _briefs(plan_dir, plan["phases"]) if plan else []
    runs = planning["runs"]
    rejected = [x for x in runs if x["result"] == "rejected"]
    return (["Planning calls:", *(f"  - {run_line(x)}" for x in runs), f"Boundary rejections: {len(rejected)}",
             *(f"  - {_where(x)}: {', '.join(x['outside'])}" for x in rejected), candidates_line(briefs),
             kept_line(briefs), tiers_line(planning.get("planned_tiers") or {}), _halt_line(planning.get("halt"))])


def _read(path):
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def _briefs(plan_dir, phases):
    """(stage id, brief) of each stage file in the plan's phase folders, in plan order."""
    found = []
    for d in [os.path.join(plan_dir, ph["dir"]) for ph in phases]:
        found += [(n[:-5], _read(os.path.join(d, n))["brief"]) for n in stage_names(d)] if os.path.isdir(d) else []
    return found


def _where(x):
    at = x.get("stage") or x.get("phase")
    return f"{x['layer']} {at}" if at else x["layer"]


def _known(value, fmt="{}"):
    # a stalled or uncosted call records "unknown", not a number
    return fmt.format(value) if isinstance(value, (int, float)) else "?"


def run_line(x: dict) -> str:
    """One call: layer and phase, role, model and effort, tier, tokens, cache read, cost, seconds and result."""
    outcome = [x["result"]]
    if x.get("gate"):
        outcome.append(f"gate {len(x['gate'])} problems")
    if x.get("findings") is not None:
        outcome.append(f"{len(x['findings'])} findings")
    return (f"{_where(x)}: {x['role']} {x['model']} {x['effort']}, tier {x['tier']}, "
            f"{_known(x['tokens'])} tokens, {_known(x['cache_read'])} cache read, {_known(x['cost'], '${:.2f}')}, "
            f"{x['seconds']}s, {', '.join(outcome)}")


def candidates_line(briefs: list[tuple[str, dict]]) -> str:
    counts = Counter((a["candidate"], a["answer"]) for _, a in _each(briefs, "answers"))
    return "Candidates: " + (", ".join(f"{c} {a} {n}" for (c, a), n in sorted(counts.items())) or "none")


def kept_line(briefs: list[tuple[str, dict]]) -> str:
    kept = [f"{sid} {k['fact']} ({k['reason']})" for sid, k in _each(briefs, "kept")]
    return "Kept facts: " + ("; ".join(kept) or "none")


def _each(briefs, key):
    """(stage id, item) of each item of the briefs' list key."""
    found = []
    for sid, b in briefs:
        found += [(sid, x) for x in b.get(key, [])]
    return found


def tiers_line(mix: dict) -> str:
    if not mix:
        return "Tiers as planned: none"
    counts = ", ".join(f"{t}: {m['stages']}" for t, m in sorted(mix.items()))
    return f"Tiers as planned: {counts}; estimated build cost: {sum(m['cost'] for m in mix.values()):g}"


def _halt_line(halt):
    return "Halt: " + (f"{halt['reason']}: {halt['detail']}" if halt else "none")
