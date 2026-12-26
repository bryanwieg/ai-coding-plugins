import itertools
from typing import NamedTuple

from pd.data.plan import is_test
from pd.rules.driver import SIZE_KINDS, practice_line
from pd.rules.gate import TRIES, scope

PRACTICE_TYPES = ("structure", "leftover", "reuse")  # the finding types of build-check's PRACTICE_KINDS
MEASURED_KINDS = {"limit", "growth", "split", "dense", "boundary", "orphan", "unreferenced", "residue", "duplicate",
                  "forbidden", "lint"}
STEP_RANK = ("plan-gap", "fixed", "fix", "move")
AS_PLANNED = ("revise", None, None)  # the (verdict, what, named) of a step no fix try led to


class FixStep(NamedTuple):
    """One step of a round's fixes: stage the stage id, keys the (pass, round, index) of its findings, and action
    'fix' (a fixer call), 'fixed' (measured no longer, marked without a call), 'move' (a fix of moved findings, which
    are not moved again), 'revise' (findings the reviser takes as one problem) or 'plan-gap' (findings removing a
    planned contract)."""
    stage: str
    keys: list
    action: str


class FixTry(NamedTuple):
    """A fix of one stage's findings; the fields from high on are its last try's."""
    stage: str
    keys: list  # the (pass, round, index) of found, in its order
    found: list
    routed: bool  # in round 1
    moved: bool  # moved to its stage once
    tries: int = 0  # the failed ones before the last
    up: int = 0  # steps up the ladder
    high: list | tuple = ()  # its high measured findings
    tried: list | tuple = ()  # its attempt record, or none
    pair: dict | None = None
    patch: str | None = None  # the path of its kept diff
    stopped: bool = False  # by its fixer
    outside: list | tuple = ()  # the paths outside the stage its stopped report needs
    named: dict | None = None  # {decision, why} of the phase's decision its stopped report names


def entry_key(x: dict) -> tuple:
    """(pass, round, index) of a findings record entry; one without pass is conformance round 1."""
    return x.get("pass", "conformance"), x.get("round", 1), x["index"]


def first_state(key: tuple, f: dict) -> str:
    """A new finding's status: a mismeasured entry is never asked; a note is only reported, and so is anything in a
    practice pass's round 2 but a local fix or remove, as no round 3 follows; a driver finding counts as local."""
    if f["action"] == "mismeasured":
        return "mismeasured"
    local = f.get("size") == "local" or f.get("by") == "driver"
    late = key[0] != "conformance" and key[1] == 2 and not (local and f["action"] in ("remove", "fix"))
    return "noted" if f["action"] == "note" or late else "open"


def carried_findings(stages: dict) -> dict[str, dict]:
    """The rows of every stage's record.stage_review_findings by ID, in stage order."""
    rows = itertools.chain.from_iterable(s.get("record", {}).get("stage_review_findings", []) for s in stages.values())
    return {row["id"]: row for row in rows}


def review_states(doc: dict) -> dict[int, str]:
    """Each finding's first status by its index in the review DOC, by the ruling that links it, else first_state's."""
    ruled = {a["id"]: a["verdict"] for a in doc.get("stage_answers", [])}
    by_ruling = {"unresolved": "unresolved", "fix": "open", "question": "open"}
    return {i: by_ruling.get(ruled.get(f.get("carried_id"))) or first_state(("conformance", 1, i), f)
            for i, f in enumerate(doc["findings"])}


def round_entries(found: dict, old: list) -> tuple[dict, list]:
    """The statuses of a round's FOUND findings, {key: status}, and the findings record with them, sorted by round,
    pass and index; OLD, the record before, keeps its statuses."""
    known = {entry_key(x): x["status"] for x in old}
    # asked on an earlier run: the session has handled them since
    states = {k: known.get(k, first_state(k, f)).replace("asked", "answered") for k, f in found.items()}
    entries = [x for x in old if entry_key(x) not in states] + [
        {"index": k[2], "status": s, "pass": k[0], "round": k[1]} for k, s in states.items()]
    return states, sorted(entries, key=lambda x: (entry_key(x)[1], entry_key(x)[0], x["index"]))


def measured(found: dict) -> dict:
    """The findings of FOUND the driver made from a measurement; a reviewer's own finding of a measured kind is kept
    out, as a fresh measure cannot resolve it."""
    return {k: f for k, f in found.items() if f.get("by") == "driver" and f.get("kind") in MEASURED_KINDS}


def still_measured(found: dict, shown: set) -> set:
    """The keys of FOUND's measured findings that a fresh measure, SHOWN as (file, kind) pairs, still shows."""
    return {k for k, f in measured(found).items() if (f["file"], f["kind"]) in shown}


def fix_plan(found: dict, stages: dict, measured_now: set | None, planned: set[str], plan_rel: str) -> list[FixStep]:
    """The fix steps of a round's open findings, plan-gap steps first.

    found maps (pass, round, index) to a finding; stages maps stage id to stage file; measured_now holds the
    keys of the measured findings still measured, None when none was measured again; planned holds the plan's
    contract names; plan_rel is the plan folder relative to the repository. Steps go stage by stage in
    the order of each stage's first finding, its no-longer-measured findings before its fix and moves; conflicting
    findings and those whose fix_paths neither their own stage nor one other stage owns come last, as one revise
    step. A finding carried from a stage gets steps of its own and joins no conflict; its plan-gap step needs no
    stage.
    """
    to_fix = {k: f for k, f in found.items() if f["action"] in ("remove", "fix") and f["stage"] in stages
              or "carried_id" in f and f["action"] in ("remove", "fix", "plan-gap")}
    stale = [k for k in measured(to_fix) if measured_now is not None and k not in measured_now]
    live = {k: f for k, f in to_fix.items() if k not in stale}
    gap = [k for k, f in live.items() if f["action"] == "plan-gap" or any(_planned(n, planned) for n in f["removes"])]
    rest = {k: f for k, f in live.items() if k not in gap and f["stage"] in stages}
    clash = _conflicts({k: f for k, f in rest.items() if "carried_id" not in f})
    routes = {k: _route(f, stages, plan_rel) for k, f in rest.items() if k not in clash}
    revise = [k for k in rest if k in clash or routes[k][1] == "revise"]
    alone = [k for k in revise if "carried_id" in found[k]]
    together = [k for k in revise if k not in alone]
    reported = {k: f["stage"] for k, f in to_fix.items()}
    owner = {k: sid for k, (sid, _) in routes.items()}
    fixing = [k for k, r in routes.items() if r[1] == "fix"]
    moving = [k for k, r in routes.items() if r[1] == "move"]
    order = list(dict.fromkeys(reported.values()))
    # a move step is placed by the stage its findings were reported on, which its owner may not be
    steps = sorted(_by_stage(reported, gap, "plan-gap") + _by_stage(reported, stale, "fixed")
                   + _by_stage(reported, fixing, "fix") + _by_stage(owner, moving, "move"),
                   key=lambda s: (s.action != "plan-gap", order.index(reported[s.keys[0]]), STEP_RANK.index(s.action)))
    revised = [FixStep(reported[together[0]], together, "revise")] if together else []
    apart = itertools.chain.from_iterable(_apart(s, found) for s in steps)
    return [*apart, *revised, *(FixStep(reported[k], [k], "revise") for k in alone)]


def _apart(step, found):
    """STEP with each carried finding in a step of its own."""
    own = [k for k in step.keys if "carried_id" not in found[k]]
    alone = [step._replace(keys=[k]) for k in step.keys if k not in own]
    return ([step._replace(keys=own)] if own else []) + alone


def _planned(name, planned):
    """Whether NAME is a planned contract: equal to one, or one's last dotted part, or it has one as its own."""
    return name in planned or name.rsplit(".", 1)[-1] in planned or any(p.rsplit(".", 1)[-1] == name for p in planned)


def _route(f, stages, plan_rel):
    """(stage, action) of F by its fix_paths: 'fix' on its stage when the gate's scope leaves none outside, 'move'
    to the one other stage whose scope leaves none of them outside, else 'revise'."""
    sid = f["stage"]
    # outside an empty brief: the paths left once the gate's scope drops caches, the plan folder and allowed tests
    paths = scope(f["fix_paths"], {"files": []}, True, fix_tests([f]), plan_rel)[0]
    owner = _owner(paths, {sid: stages[sid], **stages}, None)
    if owner == sid:
        return sid, "fix"
    return (owner, "move") if owner else (sid, "revise")


def _owner(paths, stages, skip):
    return next((k for k, o in stages.items() if k != skip and set(paths) <= {f["path"] for f in o["brief"]["files"]}),
                None)


def _by_stage(stage_of, keys, action):
    """One step of ACTION per stage of STAGE_OF at KEYS, in the order of its first key."""
    return [FixStep(sid, [k for k in keys if stage_of[k] == sid], action)
            for sid in dict.fromkeys(stage_of[k] for k in keys)]


def _conflicts(found):
    """The keys of FOUND's findings that share a line of one file with a finding of another pass."""
    # shortcut: a finding names one line, so lines overlap only when equal; compare spans when findings carry them
    spot = {k: (f["file"], f["line"]) for k, f in found.items()}
    return [k for k in found if any(j[0] != k[0] and spot[j] == spot[k] for j in found)]


def fix_tests(found: list) -> list[str]:
    """The test paths FOUND name in `file` or `fix_paths`, in order, once each: those a fix of FOUND may change."""
    return list(dict.fromkeys(p for p in _paths(found) if is_test(p)))


def _paths(found):
    return itertools.chain.from_iterable([f["file"], *f["fix_paths"]] for f in found)


def describe(f: dict, status: str) -> str:
    return f"{status}: {f['action']} `{f['type']}` in {f['stage']} at {f['file']}:{f['line']}: {f['evidence']}"


def after_fix(fix: FixTry, why: str, stages: dict) -> tuple[str, object]:
    """What follows the try FIX; WHY is its failure, '' when it was committed.

    Returns ('fixed', None); ('move', (one FixStep per stage that covers findings of the stopped fix, (verdict,
    what, keys) of the findings none covers or None)), verdict and what as 'revise' or 'halt' give them;
    ('again', None), once more on the same pick, up to TRIES tries; ('up', None), one step up; ('climb', problem
    lines), further up the ladder and, when it is used up, the lines to the reviser; ('revise', problem lines); or
    ('halt', the fix-failed detail).
    """
    if not why:
        return "fixed", None
    # no model can fix files the stage does not own: no step up; a named decision is the reviser's to confirm first
    if fix.outside and not (fix.routed and fix.named):
        return _elsewhere(fix, stages, _stopped(fix, why))
    if fix.stopped:  # the fixer judged the findings: no model further up can change the brief or its files
        if fix.routed:
            return "revise", [*_stopped(fix, why), *map(_practiced_line, fix.found)]
        return "halt", _failed(_stopped(fix, why)[0], fix.found)
    failed = fix.tries + 1
    practiced = [f for f in fix.found if f["type"] in PRACTICE_TYPES]
    lines = [*map(practice_line, fix.high), *map(_practiced_line, practiced)]
    kinds = {f["kind"] for f in [*practiced, *fix.high]}
    climbing = failed > 2 * TRIES  # the ladder decides when it ends
    sized = failed > 1 and not climbing and kinds & set(SIZE_KINDS)  # retrying seldom resolves a size kind
    if failed % TRIES and not sized:
        return "again", None
    if failed == TRIES and not sized:
        return "up", None
    if not climbing and not (fix.routed and kinds):
        return "halt", _failed(f"{fix.stage}: {why}", fix.found)
    return ("revise" if sized else "climb"), lines


def _stopped(fix, why):
    named = (fix.named or {}).get("decision", "none")
    return [f"  - the fixer of {fix.stage} stopped: {why}", f"  - decision named: {named}"]


def _elsewhere(fix, stages, stopped):
    sid, keys, found = fix.stage, fix.keys, fix.found
    targets = [_target(fix, _needed(i, found, fix.outside), stages) for i in range(len(found))]
    stays = targets.count(sid) == len(found)  # the same fix again: they count as covered by no stage
    stage_of = {k: None if stays else t for k, t in zip(keys, targets)}
    steps = [s._replace(action="fix") if s.stage == sid and not fix.moved else s
             for s in _by_stage(stage_of, [k for k in keys if stage_of[k]], "move")]
    left = [k for k in keys if not stage_of[k]]
    if not left:
        return "move", (steps, None)
    line = f"  - the fix of {sid} needs {', '.join(fix.outside)}, outside its files and not all in one other stage"
    uncovered = [f for k, f in zip(keys, found) if not stage_of[k]]
    verdict, what = ("revise", [*stopped, line]) if fix.routed else ("halt", _failed(line, uncovered))
    return ("move", (steps, (verdict, what, left))) if steps else (verdict, what)


def _needed(i, found, named):
    """The files a stage must hold for finding I of a stopped fix of FOUND whose fixer named the paths NAMED."""
    others = set(_paths(found[:i] + found[i + 1:]))
    own = {*_paths([found[i]]), *(p for p in named if p not in others)}
    return own - set(fix_tests([found[i]]))  # the gate lets a fix on any stage change those


def _target(fix, needed, stages):
    """The stage that takes a finding needing NEEDED: its present one when that covers it, else the first other one
    that does, unless the fix was moved; None for none."""
    sid = fix.stage
    owner = _owner(needed, {sid: stages[sid], **stages}, None)
    return None if fix.moved and owner != sid else owner


def follow_ups(sid: str, what: tuple, named: dict | None) -> list[tuple[FixStep, tuple]]:
    """The (step, (verdict, what, named)) that follow a fix of stage SID: the steps of WHAT, a 'move' result, then one
    for its rest, (verdict, what, keys) or None; NAMED is the decision the fixer named."""
    steps, rest = what
    then = [(s, AS_PLANNED) for s in steps]
    if not rest:
        return then
    verdict, lines, keys = rest
    return [*then, (FixStep(sid, keys, "revise"), (verdict, lines, named))]


def _failed(first, found):
    return "\n".join([first, *map(_practiced_line, found)])


def _practiced_line(f):
    """A practice finding as a problem line for the reviser; another finding as open."""
    return (f"  - {f['level']} {f['kind']} {f['file']}:{f['line']}: {f['evidence']}" if f["type"] in PRACTICE_TYPES
            else describe(f, "open"))


def after_unfixed(record: dict, keys: list) -> tuple[str, list]:
    """What follows a fix that goes to the reviser, from phase.json's RECORD: ('revise', the passes of KEYS to
    shelve) the first time in a phase, the review then restarting; after that ('noted', [])."""
    if record.get("review_restarts", 0):
        return "noted", []
    return "revise", sorted({k[0] for k in keys})


def phase_decision(named: str, decisions: list, sid: str) -> str | None:
    """NAMED, the decision id a stopped fixer of stage SID gave, when plan.json's DECISIONS hold it for SID's phase or
    all phases; else None, as if it named none."""
    phase = sid.split(".")[0]
    return named if any(d["id"] == named and {phase, "all"} & set(d["phases"]) for d in decisions) else None


def reviser_answer(report: dict) -> tuple[str | None, str]:
    """A reviser's report as ('revised' or 'unchanged', or None for an escalation or no result; the text an
    escalation's halt shows)."""
    if report["result"] == "escalate":
        return None, f"escalate: {report['level']}: {(report['reason'] or {}).get('why')}"
    return report["result"], report["result"] or ""


def fix_halt(rnd: int, reason: str) -> str:
    """Whether a fix's halt in round RND stops the run ('halt') or, a failed fix in round 2, the last, is only
    reported ('noted')."""
    return "halt" if rnd == 1 or reason != "fix-failed" else "noted"


def suite_reused(ran: list, head: str) -> dict | None:
    """phase.json's last suite entry, of RAN, when it passed on HEAD: the review reuses it instead of running the
    suite."""
    return ran[-1] if ran and not ran[-1]["exit"] and ran[-1]["head"] == head else None
