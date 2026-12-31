"""The rules of a layered plan, one of format 3."""

from pd.rules.load import module_names, modules
from pd.rules.plan import brief_items, registry
from pd.rules.stage_checks import problem

F = "plan.json"
CONTRACTS = "phase-contracts"
# plan-format.md's `outcomes` entry says the same
OUTCOME_FIX = ("name the work phase whose stages deliver it, or remove an outcome that only says what the "
               "documentation holds: the docs phase covers documentation without an outcome")
LEVELS = frozenset({"skeleton", "interfaces"})  # the levels that provide a contract to another module
PLAN_ONLY = frozenset({"id", "phase", "departure", "ref", "registry", "existing", "shape", "shape-near"})  # plan.json's own rules, which need no stage


def layer_problems(plan: dict, stages: dict) -> list[dict]:
    work = [ph for ph in plan["phases"] if ph["kind"] == "work"]
    provider = {c["name"]: c["provided_by"] for c in registry(stages)}
    existing = {e["name"] for e in plan["existing"]}
    return (_phase_fields(work) + _outcome_phases(plan, work) + _unprovided(work, stages)
            + _unlisted_uses(plan, stages, provider)
            + _interfaces_first(stages, {k: v for k, v in provider.items() if k not in existing})
            + _later_users(work, stages, existing))


def outline_files(phase: dict, stages: dict) -> list[dict]:
    planned = {f["path"] for f in phase.get("files", [])}
    actual = {f["path"] for _, f in brief_items(stages, "files")}
    path = f"{phase['dir']}/phase.json"
    missing = [problem(path, phase["phase"], "files", f"{p}: listed in the phase but absent from its stages")
               for p in sorted(planned - actual)]
    return missing + [problem(path, phase["phase"], "files", f"{p}: absent from the phase, request it with files_request")
                      for p in sorted(actual - planned)]


def _phase_fields(work):
    missing = [(ph["phase"], [k for k in ("provides", "files") if k not in ph]) for ph in work]
    return [problem(F, n, CONTRACTS, f"work phase {n} lists no {' or '.join(keys)} in plan.json")
            for n, keys in missing if keys]


def _outcome_phases(plan, work):
    names = {ph["phase"] for ph in work}
    unnamed = [problem(F, x["id"], CONTRACTS, f"outcome {x['id']} names no phase; {OUTCOME_FIX}")
               for x in plan["outcomes"] if "phase" not in x]
    return unnamed + [problem(F, x["id"], CONTRACTS, f"outcome {x['id']} names phase {x['phase']}, which is not a "
                                                     f"work phase of the plan; {OUTCOME_FIX}")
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
    levels = set(by.get("kind", "").split("+"))
    return ("internals" in user.get("kind", "").split("+") and not levels & LEVELS
            and not modules(user) & modules(by))


def _later_users(work, stages, existing):
    # the interfaces-first error a later phase's internals stage would raise, at the provider's own outline gate:
    # plan.json already lists the later phases' files, though their stages are not outlined yet
    later = {ph["phase"]: {f["path"] for after in work[i + 1:] for f in after.get("files", [])}
             for i, ph in enumerate(work)}
    found = []
    for sid, c in brief_items(stages, "provides"):
        b = stages[sid]["brief"]
        used = later.get(stages[sid]["phase"], set()) & set(c.get("used_by", []))
        users = sorted(p for p in used if module_names([p])[p] not in modules(b))
        if users and c["name"] not in existing and not set(b.get("kind", "").split("+")) & LEVELS:
            found.append(problem(stages[sid]["file"], sid, "interfaces-first",
                                 f"{c['name']}: a later phase edits {', '.join(users)}, another module that uses it, "
                                 f"but {sid} has no skeleton or interfaces level; give {sid} one, or provide it in "
                                 f"a skeleton or interfaces stage before {sid}"))
    return found


def plan_only_problems(found: list[dict]) -> list[dict]:
    """found holds the plan's problems with no stage loaded."""
    return [x for x in found if x["kind"] in PLAN_ONLY]


def outline_phase_problems(plan: dict, found: list[dict], phase: str) -> list[dict]:
    """Of found, those the level-2 gate of phase keeps: plan.json's and phase's own files', but other phases'
    depends_on and internal for a contract plan.json gives phase, which need phases not outlined yet."""
    ph = next(ph for ph in plan["phases"] if ph["phase"] == phase)
    later = {c["name"] for c in ph.get("provides", [])}
    return [x for x in found if (x["file"].startswith(ph["dir"] + "/")
                                 and not (x["kind"] == "internal" and x["msg"].split(":", 1)[0] in later))
            or _plan_kept(x, phase)]


def _plan_kept(x, phase):
    return x["file"] == "plan.json" and (x["kind"] != "depends" or x["where"] == phase)
