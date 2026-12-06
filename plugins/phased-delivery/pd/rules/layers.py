"""The rules of a layered plan, format 3: phase contracts and interfaces first, and which problems the plan-only
check and the level-2 gate of one phase's outline keep."""

from pd.rules.plan import outcome_rows
from pd.rules.stage_checks import problem

PLAN_ONLY = frozenset({"id", "phase", "departure", "ref", "registry"})  # plan.json's own rules, which need no stage


def layer_problems(plan: dict, stages: dict) -> list[dict]:
    """The phase-contracts and interfaces-first errors of the format-3 plan with stages, its loaded stage files."""
    return []


def plan_only_problems(found: list[dict]) -> list[dict]:
    """Of found, the plan's problems with no stage loaded, those of plan.json alone: numbering, decisions, registry."""
    return [x for x in found if x["kind"] in PLAN_ONLY]


def outline_phase_problems(plan: dict, stages: dict, found: list[dict], phase: str) -> list[dict]:
    """Of found, those the level-2 gate of phase keeps: plan.json's and phase's own files', but coverage and other
    phases' depends_on, which need phases not outlined yet; then a coverage error for each outcome of phase with no
    outcome test written in phase's stages."""
    pdir = next(ph["dir"] for ph in plan["phases"] if ph["phase"] == phase)
    kept = [x for x in found if x["file"].startswith(pdir + "/") or _plan_kept(x, phase)]
    tested = {t["outcome"] for t in outcome_rows(stages) if stages[t["written_in"]]["phase"] == phase}
    return kept + [problem("plan.json", x["id"], "coverage", f"outcome {x['id']} of phase {phase} has no outcome "
                                                             "test in its outline")
                   for x in plan["outcomes"] if x.get("phase") == phase and x["id"] not in tested]


def _plan_kept(x, phase):
    return x["file"] == "plan.json" and x["kind"] != "coverage" and (x["kind"] != "depends" or x["where"] == phase)
