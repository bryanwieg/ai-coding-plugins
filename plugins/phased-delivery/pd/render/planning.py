"""The planning report: each planning call of planning.json and the plan's halts, for run-plan's report."""

from collections import Counter
import itertools
import json
import os

from pd.data.plan import stage_names
from pd.render.report import calls_line
from pd.rules.plan_entries import is_check
from pd.rules.split import run_tool

EMPTY = {"runs": [], "halt": None, "halts": [], "planned_picks": {}}


def planning_report(plan_dir: str) -> list[str]:
    """The planning report's lines for the plan folder plan_dir's planning.json."""
    planning = _read(os.path.join(plan_dir, "planning.json")) or EMPTY
    plan = _read(os.path.join(plan_dir, "plan.json"))
    stages = _stage_files(plan_dir, plan["phases"]) if plan else []
    runs = planning["runs"]
    rejected = [x for x in runs if x["result"] == "rejected"]
    return (["Planning calls:", *(f"  - {run_line(x)}" for x in runs),
             *(f"  - {line}" for line in revise_lines(runs)), calls_line(runs), f"Boundary rejections: {len(rejected)}",
             *(f"  - {_where(x)}: {', '.join(x['outside'])}" for x in rejected), item_verdicts_line(stages),
             driver_briefs_line(stages),
             planned_line(planning), _halt_line(planning.get("halt"))])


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
    """One call: layer and phase, its step when it is not a plain draft, role, tool, model and effort, tokens,
    cache read, cost, seconds and result."""
    outcome = [x["result"]]
    if x.get("gate"):
        outcome.append(f"gate {len(x['gate'])} problems")
    if x.get("findings") is not None:
        outcome.append(f"{len(x['findings'])} findings")
    step = x.get("step")
    named = f" {step}" if step in ("items", "retry", "check") or x["result"] == "drafted" else ""
    return (f"{_where(x)}{named}: {x['role']} {run_tool(x)} {x['model']} {x['effort']}, "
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


def planned_line(planning: dict) -> str:
    """The Picks as planned line, per tool or in the flat form written before, or the Tiers as planned line of an older
    planning.json holding only planned_tiers."""
    old = "planned_picks" not in planning and "planned_tiers" in planning
    title = "Tiers" if old else "Picks"
    mix = planning.get("planned_tiers" if old else "planned_picks") or {}
    if set(mix) <= {"claude-code", "codex"}:
        found = "; ".join(f"{tool}: {_counts(m)} (estimated build cost: {_cost(m)})" for tool, m in mix.items() if m)
    else:
        found = f"{_counts(mix)}; estimated build cost: {_cost(mix)}"
    return f"{title} as planned: {found or 'none'}"


def _counts(mix):
    return ", ".join(f"{t}: {m['stages']}" for t, m in mix.items())


def _cost(mix):
    return f"{sum(m['cost'] for m in mix.values()):g}"


def _halt_line(halt):
    return "Halt: " + (f"{halt['reason']}: {halt['detail']}" if halt else "none")


def revise_lines(runs: list[dict]) -> list[str]:
    """One line per revise after a review and one per step-up try of runs, in call order; none for a 0.62.0 file."""
    lines = []
    for i, x in enumerate(runs):
        if x.get("revise"):
            lines.append(_revise_line(runs, i))
        if "stepped_from" in x and x["result"] != "drafted":
            lines.append(_step_up_line(x))
    return lines


def _step_up_line(x):
    left = x["stepped_from"] or "unknown"
    return (f"{_where(x)} step-up: ran on {x.get('pick', '?')}, left {left}, "
            f"{len(x.get('failed') or [])} failed tries, {x['result']}")


def _of(layer, phase, r):
    return (r["layer"], r.get("phase")) == (layer, phase)


def _type_of(before, found_id):
    """The type of the latest finding with found_id on the runs before, else unknown."""
    held = list(itertools.chain.from_iterable(r.get("findings") or [] for r in before))
    return next((f.get("type", "unknown") for f in reversed(held) if f.get("id") == found_id), "unknown")


def _check_verdicts(runs, i, review):
    """The verdicts of the accepted check after revise run i and before the next revise of its layer and phase."""
    x = runs[i]
    for r in runs[i + 1:]:
        if r.get("revise") and _of(x["layer"], x.get("phase"), r):
            return []
        if is_check(r, review, x.get("phase")):
            return r.get("verdicts") or []
    return []


def _fresh_ran(runs, i, review):
    x = runs[i]
    if x["revise"].get("session") == "fresh":
        return True
    for r in runs[i + 1:]:
        if _of(review, x.get("phase"), r) and r.get("step") != "check":
            return False
        if r.get("revise") and _of(x["layer"], x.get("phase"), r) and r["revise"].get("session") == "fresh":
            return True
    return False


def _revise_line(runs, i):
    """The line of revise run i: its answers with the check's verdict of each and whether the fresh revise ran; a
    try that failed its gate went to no check, so its line says `gate failed` and gives no verdict word."""
    x = runs[i]
    rev = x["revise"]
    review = rev.get("review")
    failed = x.get("result") == "failed"
    verdicts = {}
    for v in _check_verdicts(runs, i, review):
        verdicts.setdefault(v.get("id"), v.get("verdict"))
    answers = x.get("answers") or []
    counts = Counter(a.get("answer") for a in answers)
    before = [r for r in runs[:i] if _of(review, x.get("phase"), r)]
    words = ("" if failed else " " + verdicts.get(a.get("id"), "unchecked") for a in answers)
    shown = "; ".join(f"{a.get('id')} {_type_of(before, a.get('id'))}{word}" for a, word in zip(answers, words))
    first = runs[i - 1] if x.get("step") == "items" and i else x
    after = (f"gate failed, {len(x.get('gate') or [])} problems" if failed else
             f"fresh revise {'ran' if _fresh_ran(runs, i, review) else 'did not run'}")
    return (f"{_where(x)} revise ({rev.get('session')}, {rev.get('why')}): {counts['changed']} changed, "
            f"{counts['disputed']} disputed, answers [{shown}], {after}, "
            f"cache {_known(first.get('cache_read'))} read / {_known(first.get('cache_write'))} written")
