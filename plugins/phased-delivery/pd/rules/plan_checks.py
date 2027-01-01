import collections
import itertools
import posixpath
import re

from pd.data.plan import is_test
from pd.data.records import stage_status
from pd.rules.citations import WHERE
from pd.rules.load import is_code
from pd.rules.mode import QUICK_DECISIONS, QUICK_PHASES, QUICK_STAGES
from pd.rules.plan import brief_items, build_positions, outcome_rows, registry
from pd.rules.stage_checks import problem
from pd.rules.stage_shape import shape_problems

F = "plan.json"
SHAPE_MAX = {"function": 200, "class": 200, "error": 200, "test-helper": 200, "config": 300,
             "event": 300, "cli": 300, "format": 400, "route": 500, "other": 200}
SHAPE_SLACK = 0.1  # a shape at most this fraction over its limit is a warning (shape-near), not an error
WEIGHTS = {"under 30": 0.5, "30-150": 2, "over 150": 5}  # an edited file's; a created or deleted file weighs half
STAGE_BUDGET = 12
_PRED = re.compile(r"(?:after|parallel with) (\d\d\.\d+)")
LEVELS = ["skeleton", "interfaces", "internals", "tests", "integration", "docs"]
SIZE_LABELS = {"new_code_files": "new code files in the plan", "decisions": "decisions in the plan",
               "phase_new_code_files": "new code files in the phase", "phase_contracts": "contracts provided in the phase"}


def plan_problems(plan: dict, stages: dict, present: set[str], scope: str | None, suite: str) -> list[dict]:
    """present holds the plan's paths that exist in the repository."""
    pos = build_positions(stages)
    contracts = registry(stages)
    names = [c["name"] for c in contracts] + [e["name"] for e in plan["existing"]]
    created = [(f["path"], pos[sid]) for sid, f in brief_items(stages, "files") if f["action"] == "create"]
    written = {t["test"].strip("`") for _, t in brief_items(stages, "tests")
               if t["kind"] == "outcome" and t["action"] == "writes"}
    per_stage = []
    for sid, s in stages.items():
        todo = not s["record"].get("commit") and scope in (None, s["phase"])
        earlier = {path for path, at in created if at < pos[sid]}
        files = ([problem(s["file"], sid, "files", msg) for msg in _file_msgs(s["brief"], present, earlier)]
                 + _listed_tests(sid, s))
        per_stage += (_uses(sid, s, names) + (files if todo else [])
                      + _budget(sid, s, suite) + _order(sid, stages, pos) + _tests(sid, s, written))
    kinds = _sized(plan, stages, pos)
    return (_numbering(plan) + _decisions(plan) + _registry(plan, names) + _existing_paths(plan, present, stages)
            + _plan_shapes(plan) + _contracts(stages, contracts, pos) + per_stage + _stage_depends(plan, stages, contracts)
            + _phase_depends(plan, stages, contracts) + kinds + _tests_stages(plan, stages, pos)
            + _outcome_tests(plan, stages, pos))


def plan_size_problems(plan: dict, stages: dict, scope: str | None, limits: dict) -> list[dict]:
    """limits is load_settings()'s plan_limits. A phase counts once as plan.json declares it and once as all its stage
    files do."""
    planned = itertools.chain.from_iterable(ph.get("files", []) for ph in plan["phases"])
    counts = [(F, "decisions", "decisions", len(plan["decisions"])),
              (F, "phases", "new_code_files", _new_code_files(planned))]
    for ph in [ph for ph in plan["phases"] if scope in (None, ph["phase"])]:
        n = ph["phase"]
        own = {sid: s for sid, s in stages.items() if s["phase"] == n}
        staged = f"{ph['dir']}/phase.json"
        counts += [(F, n, "phase_new_code_files", _new_code_files(ph.get("files", []))),
                   (F, n, "phase_contracts", len(ph.get("provides", []))),
                   (staged, n, "phase_new_code_files", _new_code_files(f for _, f in brief_items(own, "files"))),
                   (staged, n, "phase_contracts", len(list(brief_items(own, "provides"))))]
    over = [problem(file, where, "size-limit", f"{count} {SIZE_LABELS[key]}, over the limit of {limits[key]}")
            for file, where, key, count in counts if count > limits[key]]
    return over + _quick_decisions(plan)


def plan_folder_problems(plan: dict, stages: dict, folder: str) -> list[dict]:
    """folder is the plan folder's path from the repository's top; a built stage is not checked."""
    listed = [(F, ph["phase"], f["path"]) for ph in plan["phases"] for f in ph.get("files", [])]
    listed += [(stages[sid]["file"], sid, f["path"]) for sid, f in brief_items(stages, "files")
               if stage_status(stages[sid]) != "done"]
    return [problem(file, where, "files", f"{path} is in the plan folder, whose files only the drivers and the session "
                                          "write: leave it out of files")
            for file, where, path in listed if posixpath.normpath(path).startswith(f"{folder}/")]


def _quick_decisions(plan):
    count = len(plan["decisions"])
    if plan["size"]["verdict"] != "quick" or count <= QUICK_DECISIONS:
        return []
    return [problem(F, "decisions", "size-limit", f"{count} decisions in a quick plan, over the limit of "
                                                  f"{QUICK_DECISIONS}: cut decisions or plan the change as full")]


def _new_code_files(files):
    return len({f["path"] for f in files if f["action"] == "create" and is_code(f["path"])})


def _sized(plan, stages, pos):
    verdict = plan["size"]["verdict"]
    if verdict == "light":
        return _light(plan, stages)
    return _quick(plan, stages) if verdict == "quick" else _kinds(plan, stages, pos)


def _light(plan, stages):
    found = []
    if [ph["kind"] for ph in plan["phases"]] != ["work"]:
        found.append(problem(F, "phases", "phase", "a light plan has exactly one phase, of kind work, and no docs phase"))
    if len(stages) != 1:
        found.append(problem(F, "phases", "stages", f"a light plan has exactly one stage, got {len(stages)}"))
    return found


def _quick(plan, stages):
    work = [ph for ph in plan["phases"] if ph["kind"] != "docs"]
    found = [problem(F, "phases", "phase", f"a quick plan has at most {QUICK_PHASES} work phase, got {len(work)}: "
                                           "merge them, or the change needs a full plan")] if len(work) > QUICK_PHASES else []
    for ph in work:
        n = sum(1 for s in stages.values() if s["phase"] == ph["phase"])
        if n > QUICK_STAGES:
            found.append(problem(f"{ph['dir']}/phase.json", ph["phase"], "stages",
                                 f"a quick plan's phase has at most {QUICK_STAGES} stages, got {n}: merge stages"))
    return found


def _numbering(plan):
    found = []
    for group, prefix in (("outcomes", "O"), ("decisions", "D")):
        ids = [x["id"] for x in plan[group]]
        if ids != [f"{prefix}{i}" for i in range(1, len(ids) + 1)]:
            found.append(problem(F, group, "id", f"ids must run {prefix}1..{prefix}{len(ids)} in order"))
    nums = [ph["phase"] for ph in plan["phases"]]
    if nums != [f"{i:02d}" for i in range(1, len(nums) + 1)]:
        found.append(problem(F, "phases", "id", f"phases must be numbered 01..{len(nums):02d} in build order, "
                                                f"got {nums}"))
    docs_last = [False] * (len(nums) - 1) + [True]
    if plan["size"]["verdict"] != "light" and [ph["kind"] == "docs" for ph in plan["phases"]] != docs_last:
        found.append(problem(F, "phases", "phase", "the last phase, and no other, must have kind docs"))
    return found + [problem(F, ph["phase"], "id", f"dir {ph['dir']} does not start with {ph['phase']}-")
                    for ph in plan["phases"] if not ph["dir"].startswith(ph["phase"] + "-")]


def _decisions(plan):
    nums = [ph["phase"] for ph in plan["phases"]]
    found = []
    for x in plan["decisions"]:
        if x.get("departs_from") and x.get("user_answer") is None:
            found.append(problem(F, x["id"], "departure",
                                 "departs from the spec or design: set user_answer to given or assumed"))
        found += [problem(F, x["id"], "ref", f"names phase {p}, which does not exist")
                  for p in x["phases"] if p != "all" and p not in nums]
    return found


def _over_shape(file, where, c):
    """A contract's shape over its kind's limit: an error, or the warning shape-near within SHAPE_SLACK of it, since
    the writer cannot count characters and a retry for a few costs more than they do."""
    size, limit = len(c["shape"]), SHAPE_MAX[c["kind"]]
    if size <= limit:
        return []
    kind = "shape-near" if size <= limit * (1 + SHAPE_SLACK) else "shape"
    return [problem(file, where, kind, f"{c['name']}: shape is {size} chars > {limit} for {c['kind']}")]


def _plan_shapes(plan):
    # the outline copies plan.json's contracts verbatim, so their shapes are limited where they are written
    over = [(ph["phase"], c) for ph in plan["phases"] for c in ph.get("provides", [])]
    return [p for num, c in over for p in _over_shape(F, num, c)]


def _registry(plan, names):
    # caught here, at the plan gate: before outlines no stage provides the name, and an outline cannot edit existing
    rebuilt = {e["name"] for e in plan["existing"]} & {c["name"] for ph in plan["phases"] for c in ph.get("provides", [])}
    found = [problem(F, name, "existing", f"{name}: in existing and in a phase's provides; existing holds no name a "
                                          "stage builds: keep it in one") for name in sorted(rebuilt)]
    found += [problem(F, name, "registry", f"{name}: more than one provider; a name in uses must resolve to exactly "
                                           "one stage's provides or one existing entry")
              for name in sorted({n for n in names if names.count(n) > 1} - rebuilt)]
    return found


def _existing_paths(plan, present, stages):
    # a built stage that deletes an existing entry's file, as planned, leaves no path to find
    deleted = {f["path"] for sid, f in brief_items(stages, "files")
               if f["action"] == "delete" and stages[sid]["record"].get("commit")}
    found = []
    for e in plan["existing"]:
        m = WHERE.fullmatch(e["path"])
        path = m.group(1) if m else e["path"]
        if path not in present and path not in deleted:
            found.append(problem(F, e["name"], "ref", f"{e['name']}: existing path {path} not found"))
    return found


def _contracts(stages, contracts, pos):
    found = []
    for c in contracts:
        w, G = c["provided_by"], stages[c["provided_by"]]["file"]
        if not c["users"] and not [u for u in c["used_by"] if c["kind"] == "test-helper" or not is_test(u)]:
            found.append(problem(G, w, "internal", f"{c['name']}: no stage uses it and no user outside the plan "
                                 "other than tests; that is internal: leave it out and state what tests observe "
                                 "as behaviour"))
        found += [problem(G, w, "order", f"{c['name']}: provided by {w}, used by {u}, which is not built after it")
                  for u in c["users"] if pos[w] >= pos[u]]
        found += _over_shape(G, w, c)
        if c["kind"] == "other":
            found.append(problem(G, w, "other", f"{c['name']}: kind other"
                                                + ("" if c.get("other_reason") else " without other_reason")))
    return found


def _uses(sid, s, names):
    return [problem(s["file"], sid, "ref", f"uses {name!r}, which no stage provides and existing does not list")
            for name in s["brief"]["uses"] if name not in names]


def _file_msgs(brief, present, earlier):
    # earlier: the paths a stage built before this one creates
    found = []
    for f in brief["files"]:
        exists = f["path"] in present
        if f["action"] == "create" and exists:
            found.append(f"creates {f['path']}, which already exists")
        if f["action"] != "create" and not exists and f["path"] not in earlier:
            found.append(f"{f['action']}s {f['path']}, which does not exist and no earlier stage creates")
    return found


def _budget(sid, s, suite):
    if stage_status(s) == "done":
        return []
    b = s["brief"]
    weight = sum(WEIGHTS[f["lines"]] / (1 if f["action"] == "edit" else 2) for f in b["files"])
    heavy = [problem(s["file"], sid, "size", f"stage {sid} weighs {weight:g} > the budget {STAGE_BUDGET}; split it")
             ] if weight > STAGE_BUDGET else []
    msg = f"stage {sid} checks include build.json's suite. Run only the stage's tests."
    suited = [problem(s["file"], sid, "checks", msg)] if suite and suite in b.get("checks", []) else []
    return heavy + suited


def _order(sid, stages, pos):
    b, G = stages[sid]["brief"], stages[sid]["file"]
    m = _PRED.match(b["order"])
    if not m:
        return []
    if m.group(1) not in stages:
        return [problem(G, sid, "order", f"order names {m.group(1)}, which is not a stage")]
    listed = list(pos)  # build order
    if listed.index(m.group(1)) >= listed.index(sid):
        return [problem(G, sid, "order", f"order names {m.group(1)}, which is built after {sid}")]
    dep = stages[m.group(1)]["brief"]
    shared = {f["path"] for f in b["files"]} & {f["path"] for f in dep["files"]}
    found = [problem(G, sid, "parallel", f"shares {sorted(shared)} with parallel stage {m.group(1)}")
             ] if b["order"].startswith("parallel") and shared else []
    if (b["order"].startswith("after") and not shared and not _earlier_kind(dep, b)
            and not {c["name"] for c in dep["provides"]} & set(b["uses"])):
        found.append(problem(G, sid, "order-hint", f"ordered after {m.group(1)} but uses none of its contracts and "
                             "shares no file; if nothing else needs it first, order it after the stage it does "
                             "depend on or in parallel"))
    return found


def _listed_tests(sid, s):
    # only an unbuilt stage is refused: a committed stage's brief is history; a tests stage lists its tests
    if not s["brief"].get("tests") or s["brief"].get("kind") == "tests":
        return []
    return [problem(s["file"], sid, "tests", "lists tests; builders write no tests, so `tests` must be []")]


def _tests(sid, s, written):
    found = []
    for t in s["brief"].get("tests", []):
        if t["kind"] == "outcome" and t["action"] == "writes" and "outcome" not in t:
            found.append(problem(s["file"], sid, "tests", f"outcome test {t['test']} needs the id of its outcome "
                                                          "in `outcome`"))
        if t["kind"] == "outcome" and t["action"] == "turns on" and t["test"].strip("`") not in written:
            found.append(problem(s["file"], sid, "ref", f"turns on {t['test']}, which no stage writes"))
    return found


def _cross_uses(stages, contracts):
    # (stage id, its phase, contract name, the provider's phase) for each use of a stage's contract
    provider = {c["name"]: stages[c["provided_by"]]["phase"] for c in contracts}
    return [(sid, stages[sid]["phase"], name, provider[name])
            for sid, name in brief_items(stages, "uses") if name in provider]


def _stage_depends(plan, stages, contracts):
    declared = {ph["phase"]: ph["depends_on"] for ph in plan["phases"]}
    return [problem(stages[sid]["file"], sid, "depends",
                    f"uses {name} from phase {p}, which phase {n}'s depends_on does not list")
            for sid, n, name, p in _cross_uses(stages, contracts) if p < n and p not in declared.get(n, [])]


def _phase_depends(plan, stages, contracts):
    uses = _cross_uses(stages, contracts)
    works = [ph["phase"] for ph in plan["phases"] if ph["kind"] != "docs"]
    found = []
    for ph in plan["phases"]:
        n, deps = ph["phase"], ph["depends_on"]
        if ph["kind"] == "docs" and sorted(deps) != sorted(works):
            found.append(problem(F, n, "depends", f"docs phase depends_on must list every work phase {works}, "
                                                  f"got {deps}"))
        used = {p for _, m, _, p in uses if m == n}
        found += [_depend(n, d) for d in deps if ph["kind"] != "docs" and (d >= n or d not in used)]
    return found


def _depend(n, d):
    if d >= n:
        return problem(F, n, "depends", f"depends_on names phase {d}, which is not earlier than {n}")
    return problem(F, n, "depends", f"depends_on names phase {d}, but no stage of phase {n} uses its contracts")


def _levels(kind):
    # (first, last) index in LEVELS of a stage kind such as skeleton+interfaces
    parts = kind.split("+")
    return LEVELS.index(parts[0]), LEVELS.index(parts[-1])


def _earlier_kind(dep, b):
    return bool(dep.get("kind") and b.get("kind")) and _levels(dep["kind"])[0] < _levels(b["kind"])[0]


def _kinds(plan, stages, pos):
    phase_kind = {ph["phase"]: ph["kind"] for ph in plan["phases"]}
    found = []
    for sid, s in stages.items():
        kind, G, pk = s["brief"].get("kind"), s["file"], phase_kind[s["phase"]]
        later = [] if kind is None else _later_levels(stages, sid, pos)
        if kind is None:
            found.append(problem(G, sid, "kind", "a stage of a full plan needs a kind"))
        elif (pk == "docs") != (kind == "docs"):
            found.append(problem(G, sid, "kind", f"kind {kind} in a {pk} phase: kind docs belongs to the docs "
                                                 "phase, and only it"))
        elif later:
            found.append(problem(G, sid, "order", f"kind {kind} is built after {', '.join(later)}, of a later level; "
                                                  f"within a phase stage kinds follow the order "
                                                  f"{', '.join(LEVELS[:-1])}"))
    return found + shape_problems(plan, stages, pos)


def _tests_stages(plan, stages, pos):
    # full and quick plans alike: the gate lets a tests stage change test files only, whatever the plan's size
    docs = {ph["phase"] for ph in plan["phases"] if ph["kind"] == "docs"}
    found = []
    for sid, s in stages.items():
        if s["brief"].get("kind") != "tests":
            continue
        G = s["file"]
        found += [problem(G, sid, "tests-file", f"kind tests lists {f['path']}, which is not a test file; a tests "
                                                "stage changes test files only")
                  for f in s["brief"]["files"] if not is_test(f["path"])]
        found += [problem(G, sid, "tests-order", f"kind tests is built at or after integration stage {p} of its "
                                                 "phase; order it before every integration stage")
                  for p, x in stages.items() if x["phase"] == s["phase"] and pos[p] <= pos[sid]
                  and "integration" in (x["brief"].get("kind") or "").split("+")]
        if s["phase"] in docs:
            found.append(problem(G, sid, "tests-phase", "kind tests belongs to a work phase, not the docs phase"))
    return found


def write_limit_problems(plan: dict, stages: dict, scope: str | None, limit: int) -> list[dict]:
    live = {sid: s for sid, s in stages.items() if s["brief"].get("kind") == "tests" and stage_status(s) != "done"}
    writes = collections.Counter(stages[sid]["phase"] for sid, t in brief_items(live, "tests")
                                 if t["action"] == "writes")
    return [problem(f"{ph['dir']}/phase.json", ph["phase"], "tests-limit",
                    f"unbuilt tests stages declare {writes[ph['phase']]} test writes, the phase may add {limit}")
            for ph in plan["phases"] if scope in (None, ph["phase"]) and writes[ph["phase"]] > limit]


def _later_levels(stages, sid, pos):
    s = stages[sid]
    first = _levels(s["brief"]["kind"])[0]
    return [p for p, x in stages.items() if x["phase"] == s["phase"] and pos[p] < pos[sid]
            and x["brief"].get("kind") and _levels(x["brief"]["kind"])[1] > first]


def _outcome_tests(plan, stages, pos):
    known = {x["id"] for x in plan["outcomes"]}
    found = []
    for t in outcome_rows(stages):
        G = stages[t["written_in"]]["file"]
        if t["outcome"] not in known:
            found.append(problem(G, t["test"], "ref", f"outcome {t['outcome']} is not in outcomes"))
        if pos[t["written_in"]] > pos[t["passes_from"]]:
            found.append(problem(G, t["test"], "order", f"written in {t['written_in']}, after it must pass "
                                                        f"({t['passes_from']})"))
    return found
