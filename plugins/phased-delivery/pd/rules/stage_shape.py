"""The shape of a plan's stages: layers, small stages, checks run later and small phases."""
import itertools
import re

from pd.data.plan import is_test
from pd.rules.check_commands import runs_program
from pd.rules.load import module_names, no_load
from pd.rules.plan import brief_items, size
from pd.rules.small_brief import is_small
from pd.rules.stage_checks import problem

# Small stages combine while the combined stage stays within the lowest model step's limit: at most this many
# load-carrying files in fewer than COMBINE_MODULES modules.
COMBINE_FILES = 3
COMBINE_MODULES = 3
# Each phase pays its own prepare, review, passes and suite, so a work phase under this many estimated
# non-test lines merges into a neighbouring one.
SMALL_PHASE = 150


def shape_problems(plan: dict, stages: dict, pos: dict) -> list[dict]:
    """The layers, small-stage, small-combine, checks-later and small-phase problems of a full plan's stages."""
    ordered = sorted(stages, key=pos.get)
    phases = [(ph, {sid: stages[sid] for sid in ordered if stages[sid]["phase"] == ph["phase"]})
              for ph in plan["phases"]]
    work = [(ph, staged) for ph, staged in phases if ph["kind"] != "docs"]
    found = itertools.chain.from_iterable(_layers(ph, staged) + _small_stages(ph, staged) + _small_combine(ph, staged)
                                          + _checks_later(ph, staged, pos) for ph, staged in phases)
    return list(found) + _small_phases(work)


def checks_none_problems(sid: str, s: dict) -> list[dict]:
    """The error of an internals stage, not small, whose checks run no program: its gate would pass any code."""
    brief = s["brief"]
    if "internals" not in brief.get("kind", "").split("+"):
        return []
    files = [f for f in brief["files"] if f["action"] in {"create", "edit"} and not no_load(f)]
    if is_small({**brief, "files": files}):
        return []
    if any(map(runs_program, brief["checks"])):
        return []
    return [problem(s["file"], sid, "checks-none", f"stage {sid} has no check that runs a program; give one that runs "
                                                   "the code it changes and fails on a wrong result")]


def _built(stages):
    return {sid for sid, s in stages.items() if s["record"].get("commit")}


def _finding(ph, where, kind, level, msg):
    return {"file": f"{ph['dir']}/{where}.json", "where": where, "kind": kind, "level": level, "msg": msg}


def _layers(ph, stages):
    # a work phase not yet built whose internals stages share work but do not follow a scaffold stage
    if ph["kind"] == "docs" or _built(stages):
        return []
    inner = [sid for sid, s in stages.items()
             if "internals" in s["brief"].get("kind", "").split("+") and not is_small(s["brief"])]
    first = next(iter(stages), None)
    if len(inner) < 2 or _scaffold(stages[first]["brief"].get("kind", "")) or not _linked(stages, inner):
        return []
    return [_finding(ph, first, "layers", "error",
                     f"phase {ph['phase']} has {len(inner)} internals stages that share files or contracts but opens "
                     f"with {stages[first]['brief'].get('kind')}; open it with a skeleton, interfaces or "
                     "skeleton+interfaces stage that lays down the files, signatures and mock bodies, or merge the "
                     "internals stages that share them into one")]


def _linked(stages, inner):
    """An internals stage uses a contract another stage of the phase provides, or two of them list one file: without
    either there is no signature or file for a scaffold stage to lay down first."""
    files = [{f["path"] for f in stages[sid]["brief"]["files"]} for sid in inner]
    shared = any(a & b for a, b in itertools.combinations(files, 2))
    return shared or any(set(stages[sid]["brief"]["uses"]) & {c["name"] for c in o["brief"]["provides"]}
                         for sid in inner for k, o in stages.items() if k != sid)


def _small_stages(ph, stages):
    # each small stage not yet built, other than a scaffold stage, that overlaps another stage of its phase
    found = []
    for sid in _small(stages):
        shared = _overlapping(sid, stages)
        if shared:
            found.append(_finding(ph, sid, "small-stage", "warning",
                                  f"stage {sid} is small (every load-carrying file under 30 lines) and shares a file, "
                                  f"a module or a contract with {', '.join(shared)}; merge it into one of them"))
    return found


def _small_combine(ph, stages):
    # small stages overlapping no other stage, grouped in order while the group stays within the combine bound
    groups = [[]]
    for sid in (k for k in _small(stages) if not _overlapping(k, stages)):
        fits = _within([stages[k]["brief"] for k in groups[-1] + [sid]])
        groups = groups[:-1] + [groups[-1] + [sid]] if fits else groups + [[sid]]
    return [_finding(ph, group[0], "small-combine", "warning",
                     f"stages {', '.join(group)} are small and share no file, module or contract; combine them into "
                     f"one stage of at most {COMBINE_FILES} load-carrying files in fewer than {COMBINE_MODULES} "
                     "modules") for group in groups if len(group) > 1]


def _small(stages):
    # a scaffold stage is small by design: the layers rule asks for it
    built = _built(stages)
    return [sid for sid, s in stages.items()
            if sid not in built and is_small(s["brief"]) and not _scaffold(s["brief"].get("kind", ""))]


def _overlapping(sid, stages):
    return sorted(k for k, o in stages.items() if k != sid and _overlap(stages[sid]["brief"], o["brief"]))


def _overlap(a, b):
    # a shared file, a shared module, or a contract one provides and the other uses
    files = {f["path"] for f in a["files"]} & {f["path"] for f in b["files"]}
    contracts = set(a["uses"]) & _provided(b) or set(b["uses"]) & _provided(a)
    return bool(files or _shared_modules(a["files"], b["files"]) or contracts)


def _within(briefs):
    loaded = [f for f in itertools.chain.from_iterable(b["files"] for b in briefs) if not no_load(f)]
    return len(loaded) <= COMBINE_FILES and len(_modules([loaded])[0]) < COMBINE_MODULES


def _modules(groups):
    # the module sets of each group of files, identified together so a test finds its source in another group
    loaded = [[f["path"] for f in files if not no_load(f)] for files in groups]
    paths = list(itertools.chain.from_iterable(loaded))
    names = module_names(paths)
    return [{names[p] for p in group} for group in loaded]


def _shared_modules(a, b):
    first, second = _modules([a, b])
    return first & second


def _provided(brief):
    return {c["name"] for c in brief["provides"]}


def _checks_later(ph, stages, pos):
    # a fix reruns every check after the later stages, so a check naming a later stage's file fails on its change
    found = []
    for sid, s in stages.items():
        # test files are left out: a later stage turning on the tests a scaffold stage wrote is the intended flow
        named = {t.split("::")[0] for t in re.split(r"[\s'\"]+", " ".join(s["brief"].get("checks", [])))
                 if "/" in t and not is_test(t.split("::")[0])}
        after = {k: o for k, o in stages.items() if pos[k] > pos[sid]}
        later_files = {f["path"] for _, f in brief_items(after, "files")}
        later = sorted(later_files & named)
        if not s["record"].get("commit") and later:
            found.append(_finding(ph, sid, "check-later", "warning",
                                  f"stage {sid}'s checks name {', '.join(later)}, which a later stage of the phase "
                                  "edits; a fix reruns these checks after it, so check only this stage's own files "
                                  "and tests"))
    return found


def _small_phases(work):
    # each work phase not yet built under SMALL_PHASE non-test lines, when the plan has another to merge into
    found = []
    for i, (ph, stages) in enumerate(work):
        total = sum(size(s["brief"]) for s in stages.values())
        if len(work) < 2 or _built(stages) or total >= SMALL_PHASE:
            continue
        near = " or ".join(n["phase"] for n, _ in work[max(i - 1, 0):i] + work[i + 1:i + 2])
        first = next(iter(stages), "")
        found.append({**_finding(ph, first or "phase", "small-phase", "error",
                                 f"phase {ph['phase']} changes about {total} non-test lines in {len(stages)} "
                                 f"stage(s); each phase pays its own prepare and review, so merge it into phase "
                                 f"{near}, as stages grouped by area"), "where": ph["phase"]})
    return found


def _scaffold(kind):
    return kind in ("skeleton", "interfaces", "skeleton+interfaces")
