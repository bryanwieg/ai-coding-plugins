"""The planning report: each planning call of planning.json and the plan's halts, for run-plan's report."""

from collections import Counter
import itertools
import json
import os

from pd.data.plan import stage_names

EMPTY = {"runs": [], "halt": None, "halts": [], "planned_tiers": {}}


def planning_report(plan_dir: str) -> list[str]:
    """The planning report's lines for the plan folder plan_dir's planning.json."""
    planning = _read(os.path.join(plan_dir, "planning.json")) or EMPTY
    plan = _read(os.path.join(plan_dir, "plan.json"))
    stages = _stage_files(plan_dir, plan["phases"]) if plan else []
    runs = planning["runs"]
    rejected = [x for x in runs if x["result"] == "rejected"]
    return (["Planning calls:", *(f"  - {run_line(x)}" for x in runs), f"Boundary rejections: {len(rejected)}",
             *(f"  - {_where(x)}: {', '.join(x['outside'])}" for x in rejected), item_verdicts_line(stages),
             driver_briefs_line(stages),
             tiers_line(planning.get("planned_tiers") or {}), _halt_line(planning.get("halt"))])


def _read(path):
    if not os.path.exists(path):
        return None
    with open(path) as f:
        return json.load(f)


def _stage_files(plan_dir, phases):
    """Each stage file in the plan's phase folders, in plan order."""
    found = []
    for d in [os.path.join(plan_dir, ph["dir"]) for ph in phases]:
        found += [_read(os.path.join(d, n)) for n in stage_names(d)] if os.path.isdir(d) else []
    return found


def _where(x):
    at = x.get("stage") or x.get("phase")
    return f"{x['layer']} {at}" if at else x["layer"]


def _known(value, fmt="{}"):
    # a stalled or uncosted call records "unknown", not a number
    return fmt.format(value) if isinstance(value, (int, float)) else "?"


def run_line(x: dict) -> str:
    """One call: layer and phase, its step when it is not a plain draft, role, model and effort, tier, tokens, cache read, cost, seconds and result."""
    outcome = [x["result"]]
    if x.get("gate"):
        outcome.append(f"gate {len(x['gate'])} problems")
    if x.get("findings") is not None:
        outcome.append(f"{len(x['findings'])} findings")
    step = x.get("step")
    named = f" {step}" if step in ("items", "retry") or x["result"] == "drafted" else ""
    return (f"{_where(x)}{named}: {x['role']} {x['model']} {x['effort']}, step {x.get('step', x.get('tier'))}, "
            f"{_known(x['tokens'])} tokens, {_known(x['cache_read'])} cache read, {_known(x['cost'], '${:.2f}')}, "
            f"{x['seconds']}s, {', '.join(outcome)}")


def item_verdicts_line(stages: list[dict]) -> str:
    """The Item verdicts line: the recorded answers of the stage files' record.items by kind, verdict, model, effort."""
    items = itertools.chain.from_iterable(s.get("record", {}).get("items", []) for s in stages)
    counts = Counter((x["kind"], *(x["answer"][k] for k in ("verdict", "model", "effort"))) for x in items if "answer" in x)
    return "Item verdicts: " + (", ".join(f"{' '.join(key)} {n}" for key, n in sorted(counts.items())) or "none")


def driver_briefs_line(stages: list[dict]) -> str:
    """The Driver briefs line: the stage files whose brief the driver wrote, of those holding a full brief."""
    full = [s for s in stages if "goal" in s["brief"]]
    driven = [s for s in full if s.get("record", {}).get("brief_by") == "driver"]
    return f"Driver briefs: {len(driven)} of {len(full)}"


def tiers_line(mix: dict) -> str:
    if not mix:
        return "Tiers as planned: none"
    counts = ", ".join(f"{t}: {m['stages']}" for t, m in sorted(mix.items()))
    return f"Tiers as planned: {counts}; estimated build cost: {sum(m['cost'] for m in mix.values()):g}"


def _halt_line(halt):
    return "Halt: " + (f"{halt['reason']}: {halt['detail']}" if halt else "none")
