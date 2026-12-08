"""The rules of a layered plan, format 3: phase contracts and interfaces first, and which problems the plan-only
check and the level-2 gate of one phase's outline keep."""

from pd.rules.load import modules
from pd.rules.plan import brief_items, outcome_rows, registry
from pd.rules.stage_checks import problem

F = "plan.json"
CONTRACTS = "phase-contracts"
PLAN_ONLY = frozenset({"id", "phase", "departure", "ref", "registry", "shape"})  # plan.json's own rules, which need no stage


def layer_problems(plan: dict, stages: dict) -> list[dict]:
    """The phase-contracts and interfaces-first errors of the format-3 plan with stages, its loaded stage files."""
    work = [ph for ph in plan["phases"] if ph["kind"] == "work"]
    provider = {c["name"]: c["provided_by"] for c in registry(stages)}
    existing = {e["name"] for e in plan["existing"]}
    return (_phase_fields(work) + _outcome_phases(plan, work) + _unprovided(work, stages)
            + _unlisted_uses(plan, stages, provider)
            + _interfaces_first(stages, {k: v for k, v in provider.items() if k not in existing}))


def _phase_fields(work):
    missing = [(ph["phase"], [k for k in ("provides", "files") if k not in ph]) for ph in work]
    return [problem(F, n, CONTRACTS, f"work phase {n} lists no {' or '.join(keys)} in plan.json")
            for n, keys in missing if keys]


def _outcome_phases(plan, work):
    names = {ph["phase"] for ph in work}
    unnamed = [problem(F, x["id"], CONTRACTS, f"outcome {x['id']} names no phase whose outline holds its outcome test")
               for x in plan["outcomes"] if "phase" not in x]
    return unnamed + [problem(F, x["id"], CONTRACTS, f"outcome {x['id']} names phase {x['phase']}, which is not a "
                                                     "work phase of the plan")
                      for x in plan["outcomes"] if "phase" in x and x["phase"] not in names]


def _unprovided(work, stages):
    # only a phase with stage files can show a listed contract missing
    provided = {(stages[sid]["phase"], c["name"]) for sid, c in brief_items(stages, "provides")}
    staged = {s["phase"] for s in stages.values()}
    found = []
    for ph in [ph for ph in work if ph["phase"] in staged]:
        found += [problem(F, ph["phase"], CONTRACTS, f"{c['name']}: listed in plan.json for phase {ph['phase']}, "
                                                     "but no stage of the phase provides it")
                  for c in ph.get("provides", []) if (ph["phase"], c["name"]) not in provided]
    return found


def _unlisted_uses(plan, stages, provider):
    listed = {ph["phase"]: {c["name"] for c in ph.get("provides", [])} for ph in plan["phases"]}
    uses = [(sid, name, stages[provider[name]]["phase"]) for sid, name in brief_items(stages, "uses")
            if name in provider]
    return [problem(stages[sid]["file"], sid, CONTRACTS, f"{name}: provided in phase {owner} and used in phase "
                                                         f"{stages[sid]['phase']}, but plan.json's phase {owner} "
                                                         "does not list it in provides")
            for sid, name, owner in uses if owner != stages[sid]["phase"] and name not in listed[owner]]


def _interfaces_first(stages, provider):
    uses = [(sid, name, provider[name]) for sid, name in brief_items(stages, "uses") if name in provider]
    return [problem(stages[sid]["file"], sid, "interfaces-first",
                    f"{name}: {sid}, an internals stage, uses it from {by}, a stage of another module with no "
                    f"skeleton or interfaces level; provide it in a skeleton or interfaces stage built before {sid}")
            for sid, name, by in uses if _crosses(stages[sid]["brief"], stages[by]["brief"])]


def _crosses(user, by):
    # user has an internals level; by shares none of user's modules and has no skeleton or interfaces level
    levels = set(by.get("kind", "").split("+"))
    return ("internals" in user.get("kind", "").split("+") and not levels & {"skeleton", "interfaces"}
            and not modules(user) & modules(by))


def plan_only_problems(found: list[dict]) -> list[dict]:
    """Of found, the plan's problems with no stage loaded, those of plan.json alone: numbering, decisions, registry."""
    return [x for x in found if x["kind"] in PLAN_ONLY]


def outline_phase_problems(plan: dict, stages: dict, found: list[dict], phase: str) -> list[dict]:
    """Of found, those the level-2 gate of phase keeps: plan.json's and phase's own files', but coverage, other
    phases' depends_on and internal for a contract plan.json gives phase, which need phases not outlined yet; then a
    coverage error for each outcome of phase with no outcome test written in phase's stages."""
    ph = next(ph for ph in plan["phases"] if ph["phase"] == phase)
    later = {c["name"] for c in ph.get("provides", [])}  # its users may be in phases not outlined yet
    kept = [x for x in found if (x["file"].startswith(ph["dir"] + "/")
                                 and not (x["kind"] == "internal" and x["msg"].split(":", 1)[0] in later))
            or _plan_kept(x, phase)]
    tested = {t["outcome"] for t in outcome_rows(stages) if stages[t["written_in"]]["phase"] == phase}
    return kept + [problem("plan.json", x["id"], "coverage", f"outcome {x['id']} of phase {phase} has no outcome "
                                                             "test in its outline")
                   for x in plan["outcomes"] if x.get("phase") == phase and x["id"] not in tested]


def _plan_kept(x, phase):
    return x["file"] == "plan.json" and x["kind"] != "coverage" and (x["kind"] != "depends" or x["where"] == phase)
